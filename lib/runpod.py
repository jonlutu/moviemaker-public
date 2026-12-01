"""runpod.py — the only place that talks to Runpod's web API (the paid H3 engine).

Every call goes through `curl` (one helper, `_curl`): Runpod's settings API refuses Python's own
HTTP client, and curl works for all three hosts. The API key is read from the key file each
time and handed to curl on standard input, so it never shows up in a command line or a log.

    run(workflow, files)   start one job           status(job_id)   IN_QUEUE / IN_PROGRESS / COMPLETED / …
    cancel(job_id)         stop one job            health()         workers + jobs of the endpoint
    balance()              dollars left            get/set_idle_timeout()   the one setting we change

Idle timeout guard: raise_idle() writes data/runpod_idle.json BEFORE raising the timeout and
restore_idle() removes it AFTER putting it back. If the app dies in between, the file is still
there and startup_restore() (called when the server starts) puts the timeout back.
"""
import json
import os
import subprocess
import tempfile
import threading
import time

import config
from lib import store

TERMINAL = ("COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT")
_guard_lock = threading.Lock()


class RunpodError(Exception):
    """Runpod could not be reached or answered with an error. infra=True: worth one retry."""

    def __init__(self, message, infra=True):
        super().__init__(message)
        self.infra = infra


def _key():
    try:
        with open(os.path.expanduser(config.RUNPOD["key_file"]), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        raise RunpodError("the Runpod key file is missing (%s)" % config.RUNPOD["key_file"], infra=False) from None


def _curl(method, url, body=None, timeout=60):
    """One HTTP call with curl. Returns (status code, parsed JSON or {}). Raises RunpodError."""
    conf = 'header = "Authorization: Bearer %s"\nheader = "Content-Type: application/json"\n' % _key()
    cmd = ["curl", "-sS", "-m", str(timeout), "-X", method, url, "-K", "-", "-w", "\n%{http_code}"]
    tmp = None
    try:
        if body is not None:
            tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
            json.dump(body, tmp)
            tmp.close()
            cmd += ["--data-binary", "@" + tmp.name]
        try:
            r = subprocess.run(cmd, input=conf, capture_output=True, text=True, timeout=timeout + 15)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise RunpodError("could not reach Runpod (%s)" % type(e).__name__) from None
    finally:
        if tmp:
            store.remove(tmp.name)
    if r.returncode != 0:
        raise RunpodError("could not reach Runpod (curl error %d)" % r.returncode)
    text, _, code = r.stdout.rpartition("\n")
    try:
        code = int(code)
    except ValueError:
        raise RunpodError("Runpod sent an answer that could not be read") from None
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError:
        data = {"raw": text[:300]}
    return code, data


def _api(method, path, body=None, timeout=60):
    code, data = _curl(method, "%s/%s/%s" % (config.RUNPOD["api"], config.RUNPOD["endpoint"], path), body, timeout)
    if code == 401:
        raise RunpodError("Runpod refused the key (401)", infra=False)
    if code >= 400:
        raise RunpodError("Runpod answered %d: %s" % (code, json.dumps(data)[:200]), infra=code >= 500 or code == 429)
    return data


# ───────────── jobs ─────────────
def run(workflow, files):
    """Start one job. files = [{"name": "first.jpg", "image": <base64>}, …]. Returns the Runpod job id."""
    d = _api("POST", "run", {"input": {"workflow": workflow, "images": files}}, timeout=120)
    if not d.get("id"):
        raise RunpodError("Runpod did not accept the job: %s" % json.dumps(d)[:200])
    return d["id"]


def status(job_id):
    """{"status", "delayTime" (ms waited), "executionTime" (ms rendered), "output", "error"}."""
    return _api("GET", "status/" + job_id)


def cancel(job_id):
    try:
        _api("POST", "cancel/" + job_id)
        return True
    except RunpodError:
        return False


def health():
    """{"jobs": {...}, "workers": {"idle", "initializing", "ready", "running", "throttled", "unhealthy"}}."""
    return _api("GET", "health", timeout=30)


def workers_busy(h=None):
    """How many workers are rendering or starting up right now (those cost money). Runpod also lists
    "idle" / "ready" workers: those are parked with the image cached and cost nothing."""
    w = (h or health()).get("workers") or {}
    return sum(int(w.get(k) or 0) for k in ("initializing", "running"))


def workers_available(h=None):
    """Workers that exist in any usable state (parked, starting or rendering)."""
    w = (h or health()).get("workers") or {}
    return sum(int(w.get(k) or 0) for k in ("idle", "initializing", "ready", "running"))


def balance():
    """{"balance": dollars left, "spend_per_hr": what the account burns right now}."""
    code, d = _curl("POST", config.RUNPOD["graphql"], {"query": "query{myself{clientBalance currentSpendPerHr}}"}, 30)
    me = ((d.get("data") or {}).get("myself")) if isinstance(d, dict) else None
    if code != 200 or not me or me.get("clientBalance") is None:
        raise RunpodError("could not read the Runpod balance (answer %d)" % code)
    return {"balance": float(me["clientBalance"]), "spend_per_hr": float(me.get("currentSpendPerHr") or 0)}


# ───────────── the endpoint's idle timeout ─────────────
def _endpoint_url():
    return "%s/endpoints/%s" % (config.RUNPOD["rest"], config.RUNPOD["endpoint"])


def get_idle_timeout():
    code, d = _curl("GET", _endpoint_url(), timeout=30)
    if code != 200 or "idleTimeout" not in d:
        raise RunpodError("could not read the endpoint settings (answer %d)" % code)
    return int(d["idleTimeout"])


def set_idle_timeout(seconds):
    code, d = _curl("PATCH", _endpoint_url(), {"idleTimeout": int(seconds)}, timeout=30)
    if code != 200 or int(d.get("idleTimeout", -1)) != int(seconds):
        raise RunpodError("could not change the endpoint's idle timeout (answer %d)" % code)
    return True


def _guard_path():
    return store.data_path("runpod_idle.json")


def raise_idle(batch_id=""):
    """Keep one worker warm between shots. Remembers the original value on disk first."""
    with _guard_lock:
        guard = store.read_json(_guard_path(), None)
        if not guard:                                   # do not overwrite the true original if a guard is already there
            original = get_idle_timeout()
            store.write_json(_guard_path(), {"original": original, "raised_to": config.RUNPOD["idle_batch_s"],
                                             "batch": batch_id, "time": int(time.time())})
        set_idle_timeout(config.RUNPOD["idle_batch_s"])


def restore_idle(tries=4):
    """Put the idle timeout back (always called when a batch ends). True when it is back for sure."""
    with _guard_lock:
        guard = store.read_json(_guard_path(), None)
        if not guard:
            return True
        want = int(guard.get("original") or config.RUNPOD["idle_normal_s"])
        want = min(want, config.RUNPOD["idle_normal_s"])       # never restore to something longer than normal
        for n in range(tries):
            try:
                set_idle_timeout(want)
                store.remove(_guard_path())
                return True
            except RunpodError:
                time.sleep(3 * (n + 1))
        return False


def startup_restore():
    """Called when the server starts: a guard file means an earlier run died during a batch."""
    if os.path.isfile(_guard_path()):
        return restore_idle()
    return True


def idle_guard():
    """The guard file's content, or None (shown on the Settings screen when a restore failed)."""
    return store.read_json(_guard_path(), None)
