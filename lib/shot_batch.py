"""shot_batch.py — the background worker that renders a batch of takes, one after the other.

start(pid, payload) is called by lib/render.py AFTER the budget check and the approval code.
payload = {"engine": id, "items": [{"shot": id, "seed": int}, …], "estimate": {...}}

State lives in data/projects/<pid>/batch.json so the screen survives reloads and restarts:
    {"id", "engine", "status": running|done|cancelled|failed|interrupted, "items": [
        {"shot", "seed", "state": waiting|rendering|done|failed|cancelled|skipped, "pct", "message",
         "error", "code", "take", "cost_usd", "handle"}], "problem": {"code", "text"}, "fallback": bool,
     "estimate", "measured_usd" (takes + worker overhead), "started", "ended"}

Rules:
  * takes run strictly one at a time (one worker); one batch per engine at a time
  * engine.batch_begin() before the first take, engine.batch_end() ALWAYS afterwards (try/finally) -
    for Runpod that is where the idle timeout is raised and put back
  * the engine's handle is written to batch.json BEFORE polling starts
  * a take still "queued" after engine.queue_limit_s() is cancelled and the batch stops with a
    fallback offer; one automatic retry for infrastructure errors only
  * never switches engine by itself: "fallback" is only a flag the screen turns into a button
"""
import os
import threading
import time

import config
from lib import budget, cast as cast_mod, clips, engines, jobs, media, projects, safety, store
from lib.engines.base import EngineError, provenance

POLL_S = 5                         # tests set this to 0
_locks = {}                        # engine id -> Lock (one batch per engine at a time)
_guard = threading.Lock()


class Cancelled(Exception):
    pass


def _path(pid):
    return os.path.join(store.project_dir(pid), "batch.json")


def _save(pid, batch):
    store.write_json(_path(pid), batch)


def state(pid):
    """The running / last batch of a project for the browser (engine handles are left out)."""
    b = store.read_json(_path(pid), None)
    if not isinstance(b, dict):
        return None
    b = dict(b, items=[{k: v for k, v in i.items() if k != "handle"} for i in b.get("items") or []])
    return b


def start(pid, payload):
    project = projects.load(pid)
    if project is None:
        return {"ok": False, "error": "no such project"}
    job = jobs.start("shots", pid, lambda j: _work(j, pid, payload), title=project["title"])
    if job.get("already"):
        return {"ok": False, "error": "this project is already making shots - wait for it or tap Cancel", "job": job}
    return {"ok": True, "job": job, "started": True}


def _work(job, pid, payload):
    engine = engines.get(payload["engine"])
    batch = {"id": store.new_id(10), "job": job.id, "engine": engine.id, "engine_label": engine.label,
             "paid": engine.paid, "status": "running", "started": time.time(), "ended": None,
             "estimate": payload.get("estimate"), "problem": None, "fallback": False, "measured_usd": None,
             "items": [{"shot": i["shot"], "seed": i["seed"], "state": "waiting", "pct": 0, "message": "",
                        "error": None, "code": "", "take": None, "cost_usd": None} for i in payload["items"]]}
    _save(pid, batch)
    with _guard:
        lock = _locks.setdefault(engine.id, threading.Lock())
    job.set(phase="Waiting for another batch to finish…", pct=0)
    with lock:
        begun = False
        try:
            if not job.stop:
                job.set(phase="Getting %s ready" % engine.label)
                engine.batch_begin(batch["id"])
                begun = True
                for n, item in enumerate(batch["items"]):
                    if job.stop or not _item(job, engine, pid, batch, n):
                        break
        except EngineError as e:
            batch["problem"] = {"code": e.code or "failed", "text": str(e)}
        finally:
            for item in batch["items"]:
                if item["state"] in ("waiting", "rendering"):
                    item.update(state="cancelled" if job.stop else "skipped", message="")
            _save(pid, batch)
            job.set(phase="Finishing: switching the engine off and checking the real cost", message="")
            end = {}
            if begun or engine.paid:
                try:
                    end = engine.batch_end(batch["id"]) or {}
                except Exception as e:                      # the batch result must be saved whatever happens here
                    end = {"error": str(e)[:200]}
            _close(pid, engine, batch, end, job)
    done = [i for i in batch["items"] if i["state"] == "done"]
    return {"batch": batch["id"], "done": len(done), "total": len(batch["items"]), "status": batch["status"],
            "problem": batch["problem"], "fallback": batch["fallback"]}


def _item(job, engine, pid, batch, n):
    """Render one take (with one retry for infrastructure errors). False = stop the whole batch."""
    item = batch["items"][n]
    total = len(batch["items"])
    for attempt in range(1 + config.SHOT_RETRIES):
        item.update(state="rendering", pct=0, message="preparing", error=None, attempts=attempt + 1)
        _save(pid, batch)
        try:
            _render(job, engine, pid, batch, item, n, total)
            item.update(state="done", pct=100, message="")
            item.pop("handle", None)
            _save(pid, batch)
            return True
        except Cancelled:
            item.update(state="cancelled", message="")
            return False
        except Exception as e:                              # includes EngineError; anything else is a bug - report, go on
            if not isinstance(e, EngineError):
                e = EngineError("unexpected error: %s" % str(e)[:200], code="bug")
            if e.infra and attempt < config.SHOT_RETRIES and not job.stop and not e.stop_batch:
                item["message"] = "trying once more after a hiccup (%s)" % str(e)[:80]
                continue
            item.update(state="failed", error=str(e), code=e.code, message="")
            _save(pid, batch)
            if e.stop_batch:
                batch["problem"] = {"code": e.code or "failed", "text": str(e)}
                return False
            return True
    return True


def _render(job, engine, pid, batch, item, n, total):
    from lib import shots                                   # here, not at the top: shots.py imports this module
    cast = cast_mod.by_id()
    info = shots.final_prompt(engine, pid, item["shot"], cast)
    if info is None:
        raise EngineError("the shot card was deleted", code="gone")
    if safety.check(info["text"]):
        raise EngineError(safety.MINOR_ERROR, code="unsafe")
    if info["problems"]:
        raise EngineError("the prompt does not fit what is sent: %s" % info["problems"][0], code="prompt")
    plan, shot = info["plan"], info["shot"]
    first = not any(i.get("take") or i.get("rendered_s") for i in batch["items"])     # nothing rendered yet: cold worker
    handle = engine.submit({"project": info["project"], "shot": shot, "plan": plan, "prompt": info["text"],
                            "seed": item["seed"], "opts": info["opts"], "first": first, "batch": batch["id"]})
    item["handle"] = handle
    _save(pid, batch)                                       # on disk before polling: a restart can still find the job
    t0, limit = time.time(), engine.queue_limit_s()
    label = "Shot %d of %d" % (n + 1, total)
    while True:
        if job.stop:
            engine.cancel(handle)
            raise Cancelled()
        st = engine.poll(handle)
        if st["state"] == "done":
            break
        if st["state"] in ("failed", "cancelled", "timed_out"):
            raise EngineError(st.get("error") or "the engine reported: %s" % st["state"], infra=bool(st.get("infra")),
                              stop_batch=bool(st.get("stop_batch")), code=st.get("code") or st["state"])
        waited = time.time() - t0
        if st["state"] == "queued" and limit and waited > limit:
            engine.cancel(handle)
            raise EngineError("No GPU became available on Runpod within %d minutes. The job was cancelled before "
                              "rendering started, so it cost nothing." % (limit // 60), stop_batch=True, code="no_gpu")
        if waited > config.SHOT_TIMEOUT_S:
            engine.cancel(handle)
            raise EngineError("this shot took longer than %d minutes and was stopped" % (config.SHOT_TIMEOUT_S // 60),
                              infra=True, code="timeout")
        item.update(pct=int(st.get("progress") or 0), message=st.get("message") or "", phase=st["state"])
        job.set(phase=label, pct=100.0 * (n + (st.get("progress") or 0) / 100.0) / total, message=item["message"])
        _save(pid, batch)
        time.sleep(POLL_S)
    item.update(pct=97, message="downloading and checking the clip")
    job.set(message=item["message"])
    tid = store.new_id(8)
    dest = store.clip_path(pid, item["shot"], tid, "mp4")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    meta = engine.fetch(handle, dest)
    try:
        facts = media.make_playable(dest)
        media.poster(dest, store.clip_path(pid, item["shot"], tid, "jpg"))
    except media.MediaError as e:
        clips.remove_take_files(pid, item["shot"], tid)
        raise EngineError("the clip could not be read: %s" % e) from None
    engine.cleanup(handle)                                  # only now: the download is verified
    record = provenance(engine, plan, info["text"], info["source"], item["seed"], meta)
    take = clips.add_take(pid, item["shot"], tid, record, facts, cast)
    if engine.paid:
        budget.record(engine.id, pid, item["shot"], tid, meta.get("cost_usd"), meta.get("job_id"),
                      plan["seconds"], meta.get("rendered_s"), batch["id"])
    _learn(engine, plan, meta)
    item.update(take=tid if take else None, cost_usd=meta.get("cost_usd"), rendered_s=meta.get("rendered_s"),
                waited_s=meta.get("waited_s"))


def _learn(engine, plan, meta):
    """Refine the time estimates from what this take really needed."""
    rendered, seconds = meta.get("rendered_s") or 0, plan.get("seconds") or 0
    if not rendered or not seconds:
        return
    if not engine.paid:
        return budget.learn(engine.id, "exec_s_per_video_s", rendered / seconds, 5, 400)
    key = "exec:%s:%s:%d" % (plan["mode"], plan["size"], plan["steps"])
    if meta.get("cold"):
        warm = budget.rates(engine.id).get(key, budget.rates(engine.id)["exec_s_per_video_s"]) * seconds
        return budget.learn(engine.id, "cold_extra_s", rendered - warm, 20, 900)
    budget.learn(engine.id, key, rendered / seconds, 2, 200)


def _close(pid, engine, batch, end, job):
    """Write the final state: status, measured cost, fallback offer."""
    items = batch["items"]
    done = [i for i in items if i["state"] == "done"]
    if job.stop:
        batch["status"] = "cancelled"
    elif batch["problem"] or (items and not done):
        batch["status"] = "failed"
    else:
        batch["status"] = "done"
    batch["ended"] = time.time()
    batch["fallback"] = bool(engine.paid and (batch["problem"] or any(i["state"] in ("failed", "skipped") for i in items)))
    if end.get("idle_restored") is False:
        batch["problem"] = batch["problem"] or {"code": "idle", "text": "The Runpod idle timeout could not be put back. "
                                                "Movie Maker will try again when it restarts - check Settings."}
    _save(pid, batch)                                       # the result is on disk before the money maths below
    try:
        _settle(pid, engine, batch, end, done)
    except Exception as e:                                  # a maths problem must never hide a finished batch
        batch["cost_note"] = "the real cost could not be worked out: %s" % str(e)[:120]
    _save(pid, batch)


def _settle(pid, engine, batch, end, done):
    """Close the books of a paid batch: the takes' own costs + what the worker cost besides them
    (time between shots, failed or cancelled tries, switching off) as one "adjust" line in the ledger."""
    if not engine.paid:
        return
    overhead = float(end.get("overhead_usd") or 0)
    if overhead:
        budget.adjust(engine.id, batch["id"], overhead, "worker time besides the takes: %s s" % end.get("overhead_s", "?"))
    batch["measured_usd"] = round(sum(i.get("cost_usd") or 0 for i in done) + overhead, 4)
    batch["overhead_usd"] = overhead


def recover():
    """Server start: batches that were running when the app stopped are marked interrupted. A paid take
    that was already rendering is cancelled on Runpod so no worker keeps running unattended."""
    root = store.data_path("projects")
    for pid in os.listdir(root) if os.path.isdir(root) else []:
        if not store.valid_id(pid):
            continue
        b = store.read_json(_path(pid), None)
        if not isinstance(b, dict) or b.get("status") != "running":
            continue
        for item in b.get("items") or []:
            if item.get("state") == "rendering" and item.get("handle"):
                try:
                    engines.get(b["engine"]).cancel(item["handle"])
                except Exception:
                    pass
            if item.get("state") in ("waiting", "rendering"):
                item.update(state="skipped", message="", error="the app restarted while this batch was running")
            item.pop("handle", None)
        b.update(status="interrupted", ended=time.time(),
                 problem={"code": "restart", "text": "Movie Maker restarted while this batch was running. "
                                                     "Finished clips are kept; make the missing shots again."})
        _save(pid, b)
