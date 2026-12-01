"""A pretend video engine for the unit tests: no network, no GPU, makes a tiny real MP4 with ffmpeg.

install(paid=True, script=[...]) registers it as engine id "fake" (the same two steps a real new
engine needs: a module with a class ENGINE + one entry in config.ENGINES["shots"]).
script: what poll() answers, one entry per call, e.g. ["queued", "running", "done"]; the last entry repeats.
        An entry may be a dict like {"state": "failed", "error": "boom", "infra": True}.
"""
import subprocess
import sys
import types

import config
from lib import engines
from lib.engines.base import Engine, EngineError

LOG = []          # everything the batch worker asked the engine to do, in order


class ENGINE(Engine):
    paid = True
    ready = True
    prompt_style = "prose"
    script = ["queued", "running", "done"]
    queue_limit = None
    balance = 10.0
    healthy = True
    usd_per_take = 0.25

    def health(self):
        return {"ok": self.healthy, "code": "" if self.healthy else "unhealthy", "credit_usd": self.balance, "queue": 0,
                "note": "fine" if self.healthy else "The engine is unhealthy."}

    def plan(self, project, shot, opts, cast):
        return {"mode": "text", "size": "tiny", "width": 96, "height": 160, "frames": 24, "fps": 24, "seconds": 1.0,
                "steps": opts["steps"] if isinstance(opts.get("steps"), int) else 4, "slots": [], "model_files": ["fake.safetensors"], "loras": []}

    def estimate(self, plan, first=False):
        return {"usd": self.usd_per_take if self.paid else 0.0, "seconds": 3}

    def queue_limit_s(self):
        return self.queue_limit

    def batch_begin(self, batch_id):
        LOG.append(("begin", batch_id))

    def batch_end(self, batch_id):
        LOG.append(("end", batch_id))
        return {"idle_restored": True, "overhead_usd": 0.05, "overhead_s": 50} if self.paid else {}

    def submit(self, job):
        LOG.append(("submit", job["shot"]["id"], job["seed"], job["prompt"]))
        return {"n": 0, "submits": sum(1 for x in LOG if x[0] == "submit")}

    def poll(self, handle):
        script = self.script[handle["submits"] - 1] if self.script and isinstance(self.script[0], list) else self.script
        step = script[min(handle["n"], len(script) - 1)]
        handle["n"] += 1
        return dict(step) if isinstance(step, dict) else {"state": step, "progress": 50, "message": step}

    def fetch(self, handle, dest):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=96x160:rate=24", "-f", "lavfi",
                        "-i", "sine=frequency=440:sample_rate=32000", "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-movflags", "+faststart", dest], check=True)
        LOG.append(("fetch", dest))
        return {"job_id": "fake-job", "waited_s": 1, "rendered_s": 2, "cost_usd": self.usd_per_take if self.paid else 0,
                "cost_measured": True}

    def cancel(self, handle):
        LOG.append(("cancel",))
        return True

    def cleanup(self, handle):
        LOG.append(("cleanup",))


def install(**attrs):
    """Register the fake engine (id "fake") and set class attributes: paid, script, queue_limit, balance, healthy."""
    defaults = dict(paid=True, script=["queued", "running", "done"], queue_limit=None, balance=10.0, healthy=True)
    for k, v in dict(defaults, **attrs).items():
        setattr(ENGINE, k, v)
    module = types.ModuleType("lib.engines.fake")
    module.ENGINE = ENGINE
    sys.modules["lib.engines.fake"] = module
    if not any(e["id"] == "fake" for e in config.ENGINES["shots"]):
        config.ENGINES["shots"].append({"id": "fake", "label": "Fake engine", "ready": True, "module": "fake"})
    engines.reset()
    del LOG[:]
    return engines.get("fake")


def uninstall():
    config.ENGINES["shots"][:] = [e for e in config.ENGINES["shots"] if e["id"] != "fake"]
    engines.reset()


__all__ = ["ENGINE", "EngineError", "LOG", "install", "uninstall"]
