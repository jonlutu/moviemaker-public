"""studio_api.py — the only place that talks to the Studio service (127.0.0.1:8899).

Studio makes the pictures (Z-Image, one job at a time, about 30 s each) and owns the voices.
This module submits picture jobs, watches them, copies finished pictures into our data
folder and tidies up after itself.

Ledger: data/studio_jobs.json remembers every Studio job this app submitted. A Studio output
file is only ever deleted when its job id is in that ledger AND the job label starts with
"Movie Maker" AND the file sits in Studio's own output/studio/ folder.
"""
import json
import os
import random
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import config
from lib import store


class StudioError(Exception):
    pass


_lock = threading.Lock()


def _call(method, path, body=None, timeout=20, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    headers = dict(config.STUDIO_HEADER)
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(config.STUDIO + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            blob = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise StudioError("Studio answered %d" % e.code) from None
    except (urllib.error.URLError, OSError) as e:
        raise StudioError("could not reach the Studio service: %s" % str(getattr(e, "reason", e))[:120]) from None
    return blob if raw else json.loads(blob)


# ───────────── ledger ─────────────
def _ledger_path():
    return store.data_path("studio_jobs.json")


def _ledger():
    d = store.read_json(_ledger_path(), {})
    return d if isinstance(d, dict) else {}


def ledger_get(jid):
    return _ledger().get(jid)


def _ledger_set(jid, entry):
    with _lock:
        d = _ledger()
        if entry is None:
            d.pop(jid, None)
        else:
            d[jid] = entry
        store.write_json(_ledger_path(), d)


# ───────────── picture jobs ─────────────
def submit_image(prompt, aspect, label, kind, seed=None):
    """Queue one Z-Image picture in Studio. Returns {"id", "seed"}."""
    seed = seed or random.randrange(1, 2 ** 31 - 1)
    full_label = "%s · %s" % (config.STUDIO_LABEL, label)
    r = _call("POST", "/api/v3/generate", {"kind": "image", "label": full_label[:80], "params": {
        "model": "zimage", "prompt": prompt, "negative": "", "aspect": aspect, "loras": [],
        "seed": seed, "machine": "fw"}})
    if not r or not r.get("ok") or not r.get("jobs"):
        raise StudioError((r or {}).get("error") or "Studio did not accept the picture job")
    jid = r["jobs"][0]["id"]
    _ledger_set(jid, {"kind": kind, "state": "submitted", "seed": seed, "prompt": prompt,
                      "created": int(time.time())})
    return {"id": jid, "seed": seed}


def job(jid):
    """Studio's view of one job (dict) or None when Studio has forgotten it."""
    if not store.STUDIO_JOB_RE.match(str(jid or "")):
        return None
    return _call("GET", "/api/v3/jobs/" + jid)


def _own_output(j):
    """Full path of a finished picture of OUR job, or None."""
    if not j or j.get("status") != "done" or not str(j.get("label") or "").startswith(config.STUDIO_LABEL):
        return None
    rel = (j.get("result") or {}).get("file") or ""
    root = os.path.realpath(os.path.join(config.STUDIO_OUT, "studio"))
    full = os.path.realpath(os.path.join(config.STUDIO_OUT, rel))
    if not full.startswith(root + os.sep) or not full.lower().endswith(".png") or not os.path.isfile(full):
        return None
    return full


def _delete_output(full):
    for p in (full, full + ".json", full[:-4] + "_input_params.json"):
        store.remove(p)


def collect(jid, dest):
    """If our job is finished, copy its picture to dest and delete Studio's copy. True when collected."""
    entry = ledger_get(jid)
    if not entry:
        return False
    full = _own_output(job(jid))
    if not full:
        return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copyfile(full, dest + ".tmp")
    os.replace(dest + ".tmp", dest)
    _delete_output(full)
    entry["state"] = "collected"
    _ledger_set(jid, entry)
    return True


def cancel(jid):
    if ledger_get(jid):
        try:
            _call("POST", "/api/v3/jobs/cancel", {"id": jid})
        except StudioError:
            pass


def forget(jid):
    """Stop / clean up one of our jobs: cancel if still waiting, delete its Studio output, drop it."""
    entry = ledger_get(jid)
    if not entry:
        return False
    try:
        j = job(jid)
        if j and j.get("status") in ("queued", "running"):
            cancel(jid)
        full = _own_output(j)
        if full:
            _delete_output(full)
    except StudioError:
        pass
    _ledger_set(jid, None)
    return True


def queue_busy():
    """True when Studio is rendering or has jobs waiting (anyone's)."""
    try:
        d = _call("GET", "/api/v3/jobs?limit=20", timeout=5) or {}
    except StudioError:
        return None
    return bool(d.get("running")) or any(j.get("status") in ("queued", "running") for j in d.get("items") or [])


# ───────────── voices (the voice library, read through Studio) ─────────────
_voices_cache = {"t": 0, "items": []}


def _is_rie(v):
    import re
    return bool(re.search(r"\brie\b", ("%s %s" % (v.get("id"), v.get("name"))).lower()))


def voices(max_age=60):
    """The Studio's saved voices + its free library."""
    if time.time() - _voices_cache["t"] < max_age and _voices_cache["items"]:
        return _voices_cache["items"]
    d = _call("GET", "/api/v3/voicelab/voices") or {}
    out = []
    for v in d.get("mine") or []:
        if v.get("source") == "private-experiment" or "private experiment" in (v.get("name") or "").lower():
            continue                                  # clones of real people stay out of movies
        out.append({"id": "mine:" + v["id"], "name": v.get("name") or v["id"], "file": v.get("file"),
                    "group": "My voices", "pitch": "", "note": v.get("how") or ""})
    for v in d.get("free") or []:
        if v.get("collection") == "emotions":
            continue
        out.append({"id": "free:" + v["id"], "name": v.get("name") or v["id"], "file": v.get("file"),
                    "group": "Free voices", "pitch": v.get("pitch") or "", "license": v.get("license") or ""})
    out = [v for v in out if v.get("file") and not _is_rie(v)]
    _voices_cache.update(t=time.time(), items=out)
    return out


def find_voice(vid):
    return next((v for v in voices() if v["id"] == vid), None)


def voice_preview(voice_id, name):
    """Speak one sample line in a voice. Studio does the cloning (Qwen3-TTS through 127.0.0.1:7870)
    and caches the result; we keep our own copy in data/previews/. Returns {"ok", "key", "text"}."""
    r = _call("POST", "/api/movies/voice/preview", {"voice": voice_id, "name": name}, timeout=900)
    if not r or not r.get("ok"):
        return {"ok": False, "error": (r or {}).get("error") or "voice preview failed"}
    key = os.path.basename(urllib.parse.urlparse(r["url"]).path)[:-4]
    if not store.KEY_RE.match(key):
        return {"ok": False, "error": "Studio sent back an unexpected preview name"}
    dest = store.data_path("previews", key + ".wav")
    if not os.path.isfile(dest):
        wav = _call("GET", "/movies/previews/%s.wav" % key, timeout=60, raw=True)
        if not wav or wav[:4] != b"RIFF":
            return {"ok": False, "error": "the voice engine sent back no audio"}
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest + ".tmp", "wb") as f:
            f.write(wav)
        os.replace(dest + ".tmp", dest)
    return {"ok": True, "key": key, "text": r.get("text") or "", "cached": bool(r.get("cached"))}
