"""stills.py — storyboard preview stills: one Z-Image picture per shot card, made by Studio.

start(pid, shots) queues a background job (kind "stills") that goes through the wanted shots
ONE AT A TIME: submit to Studio -> wait -> copy the picture to data/projects/<pid>/stills/<shotid>.png
-> delete Studio's copy (it was ours: see studio_api ledger). Cancel stops after the current
picture and cancels the Studio job that is waiting or rendering.
"""
import threading
import time

import config
from lib import cast, jobs, projects, safety, store, studio_api, video_prompt

_one_at_a_time = threading.Lock()        # the whole app submits one still at a time


def start(pid, body):
    """body["shots"]: "missing" (default) or a list of shot ids to (re)do."""
    p = projects.load(pid)
    if p is None:
        return {"ok": False, "error": "no such project"}
    want = body.get("shots") or "missing"
    shots = projects.all_shots(p)
    if want == "missing":
        ids = [s["id"] for s in shots if not s.get("still")]
    else:
        ids = [s["id"] for s in shots if isinstance(want, list) and s["id"] in want]
    if not ids:
        return {"ok": False, "error": "every shot already has a still" if want == "missing" else "no such shot"}
    job = jobs.start("stills", pid, lambda j: _work(j, pid, ids), title=p["title"])
    return {"ok": True, "job": job}


def _find(p, sid):
    return next((s for s in projects.all_shots(p) if s["id"] == sid), None)


def _work(job, pid, ids):
    done, failed = [], []
    job.set(phase="Waiting for another Movie Maker picture job…", pct=0)
    with _one_at_a_time:
        for n, sid in enumerate(ids):
            if job.stop:
                break
            base = 100.0 * n / len(ids)
            job.set(phase="Still %d of %d" % (n + 1, len(ids)), pct=base, message="queued in Studio")
            try:
                _one_still(job, pid, sid, base, 100.0 / len(ids))
                done.append(sid)
            except studio_api.StudioError as e:
                if not job.stop:                         # a cancelled picture is not a failure
                    failed.append({"shot": sid, "error": str(e)})
    return {"done": done, "failed": failed, "total": len(ids), "cancelled": job.stop}


def _one_still(job, pid, sid, base, span):
    p = projects.load(pid)
    shot = _find(p, sid) if p else None
    if not shot:
        raise studio_api.StudioError("the shot was deleted")
    known = cast.by_id()
    prompt = video_prompt.build_still_prompt(p, shot, known)
    if safety.check(prompt):
        raise studio_api.StudioError(safety.MINOR_ERROR)
    sub = studio_api.submit_image(prompt, p["aspect"], "still: %s" % p["title"][:40], "still")
    jid, t0 = sub["id"], time.time()
    dest = store.still_path(pid, sid)
    try:
        while True:
            if job.stop:
                raise studio_api.StudioError("cancelled")
            if time.time() - t0 > config.STILL_TIMEOUT_S:
                raise studio_api.StudioError("Studio took too long - its queue may be busy")
            j = studio_api.job(jid)
            status = (j or {}).get("status")
            if status == "done":
                if not studio_api.collect(jid, dest):
                    raise studio_api.StudioError("the picture file is missing")
                break
            if status in ("queued", "running"):
                prog = j.get("progress") or {}
                waiting = "waiting in Studio's queue" + (" (#%d)" % j["position"] if j.get("position") else "")
                job.set(pct=base + span * (prog.get("pct") or 0) / 100.0,
                        message=waiting if status == "queued" else (prog.get("phase") or "rendering"))
            else:
                raise studio_api.StudioError((j or {}).get("error") or "Studio lost the picture job")
            time.sleep(2)
    finally:
        studio_api.forget(jid)                     # cancels it if still waiting, cleans up, drops the ledger entry
    with projects.edit(pid) as p2:
        s2 = _find(p2, sid)
        if s2 is None:                             # card deleted while the picture was rendering
            store.remove(dest)
        else:
            s2["still"] = {"file": "stills/%s.png" % sid, "seed": sub["seed"], "prompt": prompt,
                           "engine": "zimage", "made": projects.now()}
