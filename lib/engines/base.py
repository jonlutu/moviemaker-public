"""base.py — what every video engine must be able to do (the "engine adapter" interface).

One engine = one file in lib/engines/ with a class that extends Engine, plus one line in
config.ENGINES["shots"]. The rest of the app (lib/shots.py, lib/shot_batch.py, lib/budget.py)
only ever calls the methods below, so a new engine needs no other change.

Life of one take:
    plan    = engine.plan(project, shot, opts, cast)      what would be sent: mode, size, frames, reference slots
    prompt  = engine.format_prompt(project, shot, cast, plan)
    cost    = engine.estimate(plan, first=True)            {"usd", "seconds"}
    handle  = engine.submit({"project", "shot", "plan", "prompt", "seed", "opts"})   -> small JSON dict, saved to disk
    state   = engine.poll(handle)                          {"state", "progress", "message", "error"}
    meta    = engine.fetch(handle, "/path/to/take.mp4")    downloads the video, returns timings / cost facts
    engine.cleanup(handle)                                 delete remote leftovers AFTER the download was verified
    engine.cancel(handle)

States returned by poll(): queued, running, done, failed, cancelled, timed_out.
"""
import time

import config

STATES = ("queued", "running", "done", "failed", "cancelled", "timed_out")


class EngineError(Exception):
    """An engine could not do its job.

    infra=True       an infrastructure hiccup (network, worker crash): the batch retries once
    stop_batch=True  no point trying the next shot either (no GPU, unreachable, machine busy)
    code             short machine word for the screen: "no_gpu", "unreachable", "busy", "unsafe", …
    """

    def __init__(self, message, infra=False, stop_batch=False, code=""):
        super().__init__(message)
        self.infra, self.stop_batch, self.code = infra, stop_batch, code


class Engine:
    id = ""                 # same id as in config.ENGINES["shots"]
    label = ""
    paid = False            # True: costs money -> budget check + approval code
    ready = True            # False: listed but cannot render yet (see note)
    note = ""               # plain words shown under the engine picker
    prompt_style = "prose"  # "prose" (phase-1 video_prompt) or "h3_structured"
    caps = {"min_s": 4, "max_s": 15, "fps": 24, "sizes": {}, "first_frame": False, "references": False,
            "audio_reference": False, "audio": False, "speech": False}

    # ── describing itself ──
    def info(self):
        return {"id": self.id, "label": self.label, "paid": self.paid, "ready": self.ready, "note": self.note,
                "prompt_style": self.prompt_style, "caps": self.caps}

    def health(self):
        """{"ok": bool, "credit_usd": float|None, "queue": int|None, "note": plain words}. Must not raise."""
        return {"ok": self.ready, "credit_usd": None, "queue": None, "note": self.note}

    # ── planning one take (no network, no spending) ──
    def plan(self, project, shot, opts, cast):
        """Decide mode, size, frame count and which reference files would be sent."""
        raise NotImplementedError

    def prompt_key(self, plan):
        """Pinned / polished prompts are stored per key: a prompt written for one mode is not reused for another."""
        return "%s:%s" % (self.id, plan.get("mode") or "")

    def format_prompt(self, project, shot, cast, plan):
        """The exact text this engine would send for the shot (rule-based, deterministic)."""
        from lib import video_prompt
        return video_prompt.build_video_prompt(project, shot, cast)

    def check_prompt(self, prompt, plan, pinned=False):
        """Problems with a prompt, as plain sentences ([] = fine). pinned=True: The user's own text,
        which only has to match the files that are sent."""
        return []

    def estimate(self, plan, first=False):
        """{"usd": float, "seconds": int} for one take. first=True: the first take of a batch (cold start)."""
        return {"usd": 0.0, "seconds": 0}

    def queue_limit_s(self):
        """Cancel a take that is still 'queued' after this many seconds (None = the engine decides itself)."""
        return None

    # ── doing the work ──
    def batch_begin(self, batch_id):
        """Called once before the first take of a batch."""

    def batch_end(self, batch_id):
        """Called once when a batch ends, fails or is cancelled. May return {"overhead_usd": float}:
        what the batch cost besides its takes (idle worker time, failed tries)."""
        return {}

    def submit(self, job):
        raise EngineError("%s is not set up yet" % self.label, stop_batch=True, code="not_ready")

    def poll(self, handle):
        raise NotImplementedError

    def fetch(self, handle, dest):
        raise NotImplementedError

    def cancel(self, handle):
        return False

    def cleanup(self, handle):
        """Remove remote leftovers of a finished take (only after the download was verified)."""


def provenance(engine, plan, prompt, prompt_source, seed, meta):
    """The record saved with every take (project.json + clips/<shot>/<take>.json): how exactly it was made."""
    meta = meta or {}
    return {
        "engine": engine.id, "engine_label": engine.label, "mode": plan.get("mode"),
        "model_files": plan.get("model_files") or [], "loras": plan.get("loras") or [],
        "steps": plan.get("steps"), "sampler": plan.get("sampler"), "shift": plan.get("shift"),
        "seed": seed, "prompt": prompt, "prompt_source": prompt_source,
        "refs": [{"tag": s.get("tag"), "role": s.get("role"), "name": s.get("name")} for s in plan.get("slots") or []],
        "size": [plan.get("width"), plan.get("height")], "frames": plan.get("frames"), "fps": plan.get("fps"),
        "seconds": plan.get("seconds"),
        "waited_s": meta.get("waited_s"), "rendered_s": meta.get("rendered_s"),
        "cost_usd": meta.get("cost_usd", 0.0), "cost_measured": bool(meta.get("cost_measured")),
        "job_id": meta.get("job_id"), "made": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def fits(seconds):
    """A shot length inside the app-wide limits."""
    return max(config.MIN_SHOT_S, min(config.MAX_SHOT_S, int(seconds or config.DEFAULT_SHOT_S)))
