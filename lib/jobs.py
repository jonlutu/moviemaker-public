"""jobs.py — small background jobs with progress that survive a page reload.

Pattern (phase 2 uses the same one for rendering shots):

    def work(job):                      # runs in its own thread
        job.set(phase="doing step 1", pct=10)
        if job.stop: return             # check now and then so Cancel works
        return {"anything": "json"}     # stored as job result

    j = jobs.start("script", project_id, work)      # returns the public job dict
    jobs.latest(project_id)                          # {kind: job dict} for the browser to poll
    jobs.cancel(job_id)

One job of each kind per project at a time: starting a second returns the running one.
State is kept in memory and written to data/jobs.json when a job starts or ends; jobs that
were running when the service stopped are marked "interrupted" at start-up.
"""
import threading
import time

from lib import store

KEEP = 60
_lock = threading.Lock()
_jobs = {}            # id -> Job
_loaded = False


class Job:
    def __init__(self, kind, project, title=""):
        self.id = store.new_id(12)
        self.kind, self.project, self.title = kind, project, title
        self.status = "running"          # running | done | error | cancelled | interrupted
        self.phase, self.pct, self.message = "starting", 0, ""
        self.created = time.time()
        self.finished = None
        self.result, self.error = None, None
        self.stop = False                # set by cancel(); the worker checks it

    def set(self, phase=None, pct=None, message=None):
        if phase is not None:
            self.phase = str(phase)[:120]
        if pct is not None:
            self.pct = max(0, min(100, int(pct)))
        if message is not None:
            self.message = str(message)[:300]

    def public(self):
        return {"id": self.id, "kind": self.kind, "project": self.project, "title": self.title,
                "status": self.status, "phase": self.phase, "pct": self.pct, "message": self.message,
                "created": self.created, "finished": self.finished, "result": self.result,
                "error": self.error, "elapsed": round((self.finished or time.time()) - self.created, 1)}


def _path():
    return store.data_path("jobs.json")


def _persist():
    items = sorted(_jobs.values(), key=lambda j: j.created)[-KEEP:]
    for old in set(_jobs) - {j.id for j in items}:
        _jobs.pop(old, None)
    store.write_json(_path(), [j.public() for j in items])


def _load():
    """Read past jobs once; anything still 'running' died with the old process."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    for d in store.read_json(_path(), []) or []:
        if not isinstance(d, dict) or not store.valid_id(d.get("id")):
            continue
        j = Job(d.get("kind"), d.get("project"), d.get("title") or "")
        j.id, j.status, j.phase, j.pct = d["id"], d.get("status"), d.get("phase") or "", d.get("pct") or 0
        j.message, j.created, j.finished = d.get("message") or "", d.get("created") or 0, d.get("finished")
        j.result, j.error = d.get("result"), d.get("error")
        if j.status == "running":
            j.status, j.error, j.finished = "interrupted", "the app restarted while this was running", time.time()
        _jobs[j.id] = j


def start(kind, project, work, title=""):
    """Run work(job) in a thread. Returns the job's public dict (the running one if there already is one)."""
    with _lock:
        _load()
        for j in _jobs.values():
            if j.kind == kind and j.project == project and j.status == "running":
                return dict(j.public(), already=True)
        job = Job(kind, project, title)
        _jobs[job.id] = job
        _persist()

    def run():
        try:
            job.result = work(job)
            job.status = "cancelled" if job.stop and job.status == "running" else "done"
        except Exception as e:                       # a job must never take the server down
            job.status = "cancelled" if job.stop else "error"
            job.error = str(e)[:500]
        job.finished = time.time()
        if job.status == "done":
            job.pct = 100
        with _lock:
            _persist()

    threading.Thread(target=run, name="job-%s-%s" % (kind, job.id), daemon=True).start()
    return job.public()


def get(jid):
    with _lock:
        _load()
        j = _jobs.get(jid)
        return j.public() if j else None


def latest(project):
    """The newest job of each kind for a project: {kind: job dict}."""
    with _lock:
        _load()
        out = {}
        for j in sorted(_jobs.values(), key=lambda x: x.created):
            if j.project == project:
                out[j.kind] = j.public()
        return out


def cancel(jid):
    with _lock:
        _load()
        j = _jobs.get(jid)
        if not j or j.status != "running":
            return {"ok": False, "error": "that job is not running"}
        j.stop = True
        j.set(phase="stopping…")
        return {"ok": True}


def running():
    """All running jobs (for the status pill)."""
    with _lock:
        _load()
        return [j.public() for j in _jobs.values() if j.status == "running"]
