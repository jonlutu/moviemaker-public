"""h3_runpod.py — MiniMax H3 on the Runpod serverless endpoint (paid, best quality, sound included).

Modes (plan["mode"]), chosen automatically unless the shot overrides it:
    "reference"  Ref2VA: the cast portraits are sent as <Picture N> so faces stay the same from shot
                 to shot; optional voice sample per speaker as <Audio N> (timbre only); optional
                 storyboard still as a composition guide
    "first"      FL2VA: the storyboard still is the first frame
    "text"       no pictures at all
Automatic = reference when a cast member in the shot has a portrait, else first frame when the
shot has a still, else text.

Money: this engine only renders. Whether a batch may start (balance, budget, approval code) is
decided before it in lib/budget.py + lib/shots.py. batch_begin() keeps one worker warm between
shots (idle timeout up), batch_end() ALWAYS puts the timeout back and measures the real cost.
"""
import base64
import os
import time

import config
from lib import budget, h3_prompt, media, runpod, s3sig, settings, speech, store, studio_api
from lib.engines import h3_graph
from lib.engines.base import Engine, EngineError

STATE = {"IN_QUEUE": "queued", "IN_PROGRESS": "running", "COMPLETED": "done", "FAILED": "failed",
         "CANCELLED": "cancelled", "TIMED_OUT": "timed_out"}
# FAILED answers that are worth one retry (the worker died); everything else would just fail (and bill) again
INFRA_WORDS = ("not reachable", "websocket", "connection", "worker exited", "out of memory", "oom", "timed out")


class ENGINE(Engine):
    paid = True
    ready = True
    note = "Best quality, with speech and sound. Costs Runpod credit; every batch needs your approval code."
    prompt_style = "h3_structured"
    caps = {"min_s": 4, "max_s": 15, "fps": 24, "sizes": config.H3_SIZES, "first_frame": True, "references": True,
            "audio_reference": True, "audio": True, "speech": True}

    def __init__(self):
        self._batch = {}                # batch id -> {"base_per_hr", "rate", "first_submit", "last_end", "counted_s"}

    # ── health ──
    def health(self):
        try:
            bal = runpod.balance()
            h = runpod.health()
        except runpod.RunpodError as e:
            return {"ok": False, "code": "unreachable", "credit_usd": None, "queue": None,
                    "note": "Runpod cannot be reached right now (%s). Nothing was spent." % e}
        w = h.get("workers") or {}
        queue = int((h.get("jobs") or {}).get("inQueue") or 0)
        if int(w.get("unhealthy") or 0) > 0 and runpod.workers_available(h) == 0:
            return {"ok": False, "code": "unhealthy", "credit_usd": bal["balance"], "queue": queue, "workers": w,
                    "note": "The Runpod endpoint reports unhealthy workers. Try again in a few minutes or make free drafts."}
        return {"ok": True, "credit_usd": bal["balance"], "queue": queue, "workers": w,
                "note": "Runpod is reachable. Balance $%.2f." % bal["balance"]}

    def queue_limit_s(self):
        return settings.get()["queue_limit_s"]

    # ── planning ──
    def plan(self, project, shot, opts, cast):
        h3 = config.H3
        portraits = [c for c in shot.get("characters") or [] if c in cast and _portrait(c)]
        still = store.still_path(project["id"], shot["id"])
        still = still if (shot.get("still") and still and os.path.isfile(still)) else None
        want = opts.get("mode") or "auto"
        if want in ("auto", "reference") and portraits:
            mode = "reference"
        elif want != "text" and still:
            mode = "first"
        else:
            mode = "text"
        slots = []
        if mode == "reference":
            for cid in portraits[:h3["max_ref_images"]]:
                slots.append({"kind": "image", "role": "cast", "cast": cid, "name": cast[cid]["name"], "path": _portrait(cid)})
            if still and opts.get("still_ref"):
                slots.append({"kind": "image", "role": "still", "name": "storyboard still", "path": still})
            if opts.get("voice_ref"):
                for cid in list(h3_prompt.speaker_ids(shot))[:h3["max_ref_audios"]]:
                    path = _voice_file(cast.get(cid))
                    if path:
                        slots.append({"kind": "audio", "role": "voice", "cast": cid, "name": cast[cid]["name"] + " voice",
                                      "path": path})
        elif mode == "first":
            slots.append({"kind": "image", "role": "first_frame", "name": "storyboard still", "path": still})
        n = {"image": 0, "audio": 0}
        for s in slots:                                   # numbering = upload order = <Picture N> / <Audio N>
            n[s["kind"]] += 1
            s["tag"] = "<%s %d>" % ("Picture" if s["kind"] == "image" else "Audio", n[s["kind"]])
            s["file"] = "mm_%s_%d.%s" % (s["kind"], n[s["kind"]], "jpg" if s["kind"] == "image" else "wav")
        size = opts.get("size") if opts.get("size") in config.H3_SIZES else "768p"
        width, height = config.H3_SIZES[size][project.get("aspect") or "9:16"]
        family = h3["reference" if mode == "reference" else "first"]
        steps = opts.get("steps") if opts.get("steps") in family["turbo"] else family["auto_steps"][size]     # "auto" lands here
        turbo = family["turbo"][steps]
        frames = h3_graph.frames_for(shot.get("duration_s") or config.DEFAULT_SHOT_S)
        wants_realism = family["auto_realism"] if opts.get("realism") == "auto" else bool(opts.get("realism"))
        realism = float(opts.get("realism_strength") or 0.6) if wants_realism else 0
        shift = (float(opts["shift_video"]), turbo["shift"][1]) if opts.get("shift_video") else turbo["shift"]
        return {"mode": mode, "size": size, "width": width, "height": height, "frames": frames, "fps": h3["fps"],
                "seconds": round(frames / h3["fps"], 2), "steps": steps, "slots": slots,
                "language": speech.language(project),        # the tag every <d>[…] block must carry
                "model": family["model"], "turbo_lora": turbo["lora"], "shift": list(shift), "realism": realism,
                "sampler": "%s / %s" % (h3["sampler"], h3["scheduler"]),
                "model_files": [family["model"], h3["text_encoder"], h3["video_vae"], h3["audio_vae"]],
                "loras": [{"file": turbo["lora"], "strength": 1.0}] +
                         ([{"file": h3["realism_lora"], "strength": realism}] if realism else [])}

    def format_prompt(self, project, shot, cast, plan):
        return h3_prompt.build(project, shot, cast, plan)

    def check_prompt(self, prompt, plan, pinned=False):
        return h3_prompt.check(prompt, plan, strict=not pinned)

    def estimate(self, plan, first=False):
        r = budget.rates(self.id)
        key = "exec:%s:%s:%d" % (plan["mode"], plan["size"], plan["steps"])
        if key in r:
            exec_s = r[key] * plan["seconds"]
        else:                                             # not measured yet: scale the basic rate
            pixels = plan["width"] * plan["height"] / float(768 * 1344)
            exec_s = r["exec_s_per_video_s"] * plan["seconds"] * (0.5 + 0.5 * plan["steps"] / 4.0) * (0.4 + 0.6 * pixels)
        seconds = exec_s + (r["cold_extra_s"] + r["tail_s"] if first else 0)
        return {"usd": round(seconds * r["usd_per_gpu_s"], 4), "seconds": int(seconds)}

    # ── one take ──
    def submit(self, job):
        plan = job["plan"]
        files = []
        try:
            for s in plan["slots"]:
                if s["kind"] == "audio":
                    blob = media.voice_wav(s["path"], config.H3["voice_ref_s"])
                elif s["role"] == "first_frame":
                    blob = media.image_jpeg(s["path"], plan["width"], plan["height"])
                else:
                    blob = media.image_fit_jpeg(s["path"], 1344)
                files.append({"name": s["file"], "image": base64.b64encode(blob).decode()})
        except media.MediaError as e:
            raise EngineError("could not prepare a reference file: %s" % e) from None
        graph = h3_graph.build(plan, job["prompt"], job["seed"])
        try:
            jid = runpod.run(graph, files)
        except runpod.RunpodError as e:
            raise EngineError(str(e), infra=e.infra, stop_batch=not e.infra, code="unreachable") from None
        b = self._batch.get(job.get("batch")) or {}
        b.setdefault("first_submit", time.time())
        return {"job": jid, "batch": job.get("batch"), "submitted": time.time(), "started": None, "errors": 0,
                "first": bool(job.get("first")),
                "expected_s": self.estimate(plan)["seconds"] + (budget.rates(self.id)["cold_extra_s"] if job.get("first") else 0)}

    def _rate(self, batch_id, measure=False):
        """Dollars per second for this endpoint's worker. Measured once per batch while a worker is
        running: Runpod's "current spend per hour" minus what the account spent before the batch."""
        b = self._batch.get(batch_id)
        if b is not None and measure and not b.get("rate"):
            try:
                now = runpod.balance()["spend_per_hr"] - b["base_per_hr"]
                if 0.5 < now < 20:                         # a sane GPU price per hour
                    b["rate"] = now / 3600.0
                    budget.learn(self.id, "usd_per_gpu_s", b["rate"], 0.0002, 0.006, weight=0.7)
            except runpod.RunpodError:
                pass
        return (b or {}).get("rate") or budget.rates(self.id)["usd_per_gpu_s"]

    def poll(self, handle):
        try:
            s = runpod.status(handle["job"])
            handle["errors"] = 0
        except runpod.RunpodError as e:
            handle["errors"] = handle.get("errors", 0) + 1
            if handle["errors"] >= 6:                     # half a minute of silence: give up on this try
                raise EngineError("lost contact with Runpod: %s" % e, infra=True, code="unreachable") from None
            return {"state": "running" if handle.get("started") else "queued", "progress": None,
                    "message": "Runpod is not answering, trying again…"}
        state = STATE.get(s.get("status"), "queued")
        handle["last"] = {k: s.get(k) for k in ("status", "delayTime", "executionTime")}
        if state == "queued":
            return {"state": state, "progress": 0, "message": "waiting for a GPU worker to start"}
        if state == "running":
            if not handle.get("started"):
                handle["started"] = time.time()
                self._rate(handle.get("batch"), measure=True)
            pct = min(95, int(100 * (time.time() - handle["started"]) / max(30, handle["expected_s"])))
            return {"state": state, "progress": pct,
                    "message": "loading the models, then rendering" if handle.get("first") and pct < 60 else "rendering"}
        if state == "done":
            out = [o for o in ((s.get("output") or {}).get("images") or []) if o.get("type") == "volume_path"]
            if not out:
                return {"state": "failed", "error": "the worker finished without a video: %s"
                        % str((s.get("output") or {}).get("error") or s.get("output"))[:200], "infra": False}
            handle["remote"] = {"key": out[0]["data"], "bytes": out[0].get("bytes")}
            return {"state": "done", "progress": 100, "message": "downloading"}
        error = str(s.get("error") or (s.get("output") or {}).get("error") or s.get("status"))[:300]
        infra = state == "timed_out" or any(w in error.lower() for w in INFRA_WORDS)
        return {"state": state, "error": error, "infra": infra}

    def fetch(self, handle, dest):
        remote = handle.get("remote") or {}
        try:
            n = s3sig.download(remote["key"], dest)
        except (s3sig.S3Error, KeyError) as e:
            raise EngineError("the video could not be downloaded from Runpod: %s" % e, infra=True) from None
        if remote.get("bytes") and int(remote["bytes"]) != n:
            store.remove(dest)
            raise EngineError("the downloaded video is incomplete", infra=True)
        last = handle.get("last") or {}
        waited = round((last.get("delayTime") or 0) / 1000.0, 1)
        rendered = round((last.get("executionTime") or 0) / 1000.0, 1)
        b = self._batch.get(handle.get("batch"))
        if b is not None:
            b["last_end"] = time.time()
            b["counted_s"] = b.get("counted_s", 0) + waited + rendered
        # Runpod bills the worker for the wait (start-up) and the rendering, at its per-second rate
        cost = round(self._rate(handle.get("batch")) * (waited + rendered), 4)
        return {"job_id": handle["job"], "waited_s": waited, "rendered_s": rendered, "bytes": n,
                "cold": bool(handle.get("first")), "cost_usd": cost, "cost_measured": True}

    def cancel(self, handle):
        return runpod.cancel(handle["job"])

    def cleanup(self, handle):
        key = (handle.get("remote") or {}).get("key")
        if key and s3sig.own_output_key(key):
            try:
                s3sig.delete(key)
            except s3sig.S3Error:
                pass                                      # a leftover file on the volume costs almost nothing

    # ── batch: warm worker + real cost ──
    def batch_begin(self, batch_id):
        try:
            bal = runpod.balance()
            self._batch[batch_id] = {"base_per_hr": bal["spend_per_hr"], "balance": bal["balance"]}
            runpod.raise_idle(batch_id)
        except runpod.RunpodError as e:
            runpod.restore_idle()
            self._batch.pop(batch_id, None)
            raise EngineError("Runpod cannot be reached (%s) - nothing was spent" % e, stop_batch=True,
                              code="unreachable") from None

    def batch_end(self, batch_id):
        """ALWAYS called when a batch ends. Puts the idle timeout back and works out what the worker
        cost besides the takes themselves (time between shots, failed or cancelled tries, switching off).

        The Runpod balance is NOT used for this: it lags several minutes behind,
        so cost = seconds the worker was on x the per-second rate read from Runpod during the batch."""
        restored = runpod.restore_idle()
        b = self._batch.pop(batch_id, None) or {}
        out = {"idle_restored": restored}
        if b.get("first_submit"):
            on_s = time.time() - b["first_submit"] + budget.rates(self.id)["tail_s"]
            extra_s = max(0.0, on_s - b.get("counted_s", 0))
            rate = b.get("rate") or budget.rates(self.id)["usd_per_gpu_s"]
            out.update(overhead_usd=round(rate * extra_s, 4), overhead_s=round(extra_s), rate_usd_per_s=round(rate, 6))
        return out


def _portrait(cast_id):
    path = store.data_path("cast", cast_id + ".png")
    return path if os.path.isfile(path) else None


def _voice_file(character):
    """The character's voice-library sample, only when the voice is still on the allowed list
    (only saved voices are offered)."""
    voice = (character or {}).get("voice") or {}
    if not voice.get("id"):
        return None
    try:
        allowed = studio_api.find_voice(voice["id"])
    except studio_api.StudioError:
        return None
    if not allowed or not allowed.get("file"):
        return None
    root = os.path.realpath(config.VOICELAB_ROOT)
    full = os.path.realpath(os.path.join(root, allowed["file"]))
    return full if full.startswith(root + os.sep) and os.path.isfile(full) else None
