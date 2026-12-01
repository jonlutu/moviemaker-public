"""ltx_local.py — free draft clips with LTX-2.5 on the local machine itself (with sound, lower quality).

The work is done by a separate small program, engines_local/ltx25/ltx_runner.py, started once
per take. It waits until the machine is quiet, runs the two-stage recipe on a ComfyUI TEST copy
(port 8198) and always stops that copy again. This file only starts the runner, reads its
status file and collects the clip. One draft at a time (the runner holds a lock).

Sizes and lengths are clamped to what was measured to fit in memory (config.LTX):
up to 5 s at 896x512 (or 512x896 / 640x640), longer shots only at 640x384.
"""
import json
import os
import signal
import subprocess
import sys
import time

import config
from lib import budget, store
from lib.engines.base import Engine, EngineError

RUNNER_DIR = os.path.dirname(config.LTX["runner"])


def _runner():
    """The runner module (for its read-only checks: quiet(), stop_stale(), frame counts)."""
    if RUNNER_DIR not in sys.path:
        sys.path.insert(0, RUNNER_DIR)
    import ltx_runner
    return ltx_runner


class ENGINE(Engine):
    paid = False
    ready = True
    note = ("Free drafts made on the local machine. Lower quality than H3; needs the machine to be quiet "
            "(it waits for Studio's image engine and the careful model to unload).")
    prompt_style = "prose"
    caps = {"min_s": 4, "max_s": config.LTX["max_s"], "fps": 24, "sizes": config.LTX["sizes"], "first_frame": True,
            "references": False, "audio_reference": False, "audio": True, "speech": True}

    def health(self):
        if not os.path.isfile(config.LTX["runner"]):
            return {"ok": False, "code": "not_ready", "credit_usd": None, "queue": None, "note": "The LTX runner is missing."}
        ok, reason = _runner().quiet()
        note = "The local machine is quiet: a draft can start now." if ok else \
            "The local machine is busy (%s). A draft will wait up to %d minutes for it." % (
                reason.replace("waiting for ", ""), config.LTX["wait_quiet_s"] // 60)
        return {"ok": True, "credit_usd": None, "queue": None, "quiet": ok, "note": note}

    def plan(self, project, shot, opts, cast):
        seconds = min(config.LTX["max_s"], max(4, int(shot.get("duration_s") or config.DEFAULT_SHOT_S)))
        full, small = config.LTX["sizes"][project.get("aspect") or "9:16"]
        width, height = full if seconds <= config.LTX["full_size_max_s"] else small
        frames = _runner().ltx_graph.frames_for(seconds)
        still = store.still_path(project["id"], shot["id"])
        use_still = bool(shot.get("still") and still and os.path.isfile(still) and (opts.get("mode") or "auto") != "text")
        models = _runner().ltx_graph.MODELS
        return {"mode": "first" if use_still else "text", "size": "%dx%d" % (width, height), "width": width,
                "height": height, "frames": frames, "fps": 24, "seconds": round(frames / 24.0, 2),
                "steps": _runner().ltx_graph.STEPS, "sampler": "euler_ancestral / manual sigmas",
                "slots": [{"kind": "image", "role": "first_frame", "name": "storyboard still", "path": still,
                           "tag": "first frame"}] if use_still else [],
                "model_files": sorted(models.values()), "loras": [], "shift": None}

    def prompt_key(self, plan):
        return self.id + ":prose"

    def estimate(self, plan, first=False):
        r = budget.rates(self.id)
        return {"usd": 0.0, "seconds": int(r["exec_s_per_video_s"] * plan["seconds"])}

    # ── one take ──
    def submit(self, job):
        plan = job["plan"]
        work = os.path.join(RUNNER_DIR, "work", "jobs")
        os.makedirs(work, exist_ok=True)
        name = "mm" + store.new_id(10)
        image = plan["slots"][0]["path"] if plan["slots"] else None
        spec = {"name": name, "prompt": job["prompt"], "width": plan["width"], "height": plan["height"],
                "frames": plan["frames"], "seed": int(job["seed"]) % (2 ** 31), "image": image,
                "out": os.path.join(work, name + ".mp4"), "status": os.path.join(work, name + ".status.json"),
                "wait_quiet_s": config.LTX["wait_quiet_s"]}
        spec_file = os.path.join(work, name + ".job.json")
        store.write_json(spec_file, spec)
        try:
            proc = subprocess.Popen([sys.executable, "-I", config.LTX["runner"], "--job", spec_file],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
        except OSError as e:
            raise EngineError("could not start the LTX runner: %s" % e, stop_batch=True) from None
        return {"name": name, "pid": proc.pid, "status": spec["status"], "out": spec["out"], "spec": spec_file,
                "submitted": time.time()}

    def poll(self, handle):
        s = store.read_json(handle["status"], None)
        if not isinstance(s, dict):
            if time.time() - handle["submitted"] > 30 and not _alive(handle["pid"]):
                return {"state": "failed", "error": "the LTX runner stopped before it could start", "infra": False}
            return {"state": "queued", "progress": 0, "message": "starting"}
        if s["state"] in ("queued", "running") and not _alive(handle["pid"]):
            return {"state": "failed", "error": "the LTX runner stopped unexpectedly", "infra": False}
        handle["last"] = {k: s.get(k) for k in ("waited_s", "sample_s", "decode_s")}
        out = {"state": s["state"], "progress": s.get("progress"), "message": s.get("message") or s.get("phase")}
        if s["state"] in ("failed", "cancelled"):
            out.update(error=s.get("error") or "the draft failed", infra=False,
                       stop_batch=s.get("code") in ("busy", "watchdog"), code=s.get("code") or "")
        return out

    def fetch(self, handle, dest):
        if not os.path.isfile(handle["out"]):
            raise EngineError("the LTX runner finished without a video file")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.replace(handle["out"], dest)
        last = handle.get("last") or {}
        rendered = round((last.get("sample_s") or 0) + (last.get("decode_s") or 0), 1)
        return {"job_id": handle["name"], "waited_s": last.get("waited_s") or 0, "rendered_s": rendered,
                "cost_usd": 0.0, "cost_measured": True}

    def cancel(self, handle):
        try:
            os.kill(handle["pid"], signal.SIGTERM)          # the runner stops its ComfyUI and tidies up itself
            return True
        except OSError:
            return False

    def cleanup(self, handle):
        for key in ("status", "spec", "out"):
            store.remove(handle.get(key) or "")


def _alive(pid):
    try:
        os.waitpid(pid, os.WNOHANG)                         # collect it if it is our finished child
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def startup_cleanup():
    """Server start: if a previous run died mid-draft, make sure our test ComfyUI is not left running."""
    try:
        return _runner().stop_stale()
    except Exception:
        return False
