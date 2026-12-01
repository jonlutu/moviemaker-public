"""store.py — ids, safe paths and atomic JSON files. Everything on disk goes through here.

Layout under config.DATA (git-ignored):
    cast.json                     list of characters
    cast/<castid>.png             chosen portraits
    candidates/<studiojob>.png    portrait candidates waiting to be picked
    previews/<key>.wav            cached voice previews
    projects/<pid>/project.json   one movie project
    projects/<pid>/stills/<shotid>.png
    projects/<pid>/clips/<shotid>/<takeid>.mp4 (+ .jpg poster, .json how it was made)
    projects/<pid>/batch.json     the running / last Shots batch of the project
    projects/<pid>/timeline.json (+ timeline_undo.json)   the Edit step (lib/timeline.py)
    projects/<pid>/music/<id>.<ext>       music copied into the project (lib/music.py)
    projects/<pid>/exports/<stamp>-<preset>.mp4 (+ .json, .srt), <stamp>-package.zip, preview.mp4   (lib/exports.py)
    settings.json, rates.json, spend.jsonl, approvals.json, runpod_idle.json   (phase 2, see lib/budget.py)
    studio_jobs.json              ledger of Studio jobs this app submitted
    jobs.json                     background job history (script writing, stills)
"""
import json
import os
import re
import sys
import threading

import config

ID_RE = re.compile(r"\A[a-z0-9]{6,16}\Z")          # cast, project, scene and shot ids
STUDIO_JOB_RE = re.compile(r"\A[0-9a-f]{12}\Z")    # Studio's own job ids
KEY_RE = re.compile(r"\A[a-f0-9]{20}\Z")           # voice preview cache keys

# The only folders files are ever served from: url kind -> (sub-folder, extension, content type)
FILE_KINDS = {
    "cast": ("cast", "png", "image/png"),
    "candidates": ("candidates", "png", "image/png"),
    "previews": ("previews", "wav", "audio/wav"),
}

_write_lock = threading.Lock()


def new_id(n=10):
    """Random id, n lowercase hex characters (6..16)."""
    return os.urandom(8).hex()[:max(6, min(16, n))]


def valid_id(s):
    return isinstance(s, str) and bool(ID_RE.match(s))


REAL_DATA = os.path.realpath(os.path.join(config.ROOT, "data"))


def data_path(*parts):
    """Absolute path inside the data folder. Raises ValueError when it would escape it.

    Tripwire: while the unit-test runner is loaded, the REAL data folder is off limits. A test run wrote into the real folder (config was imported before the tests could
    redirect it) and wiped the Cast list; this check makes that impossible, whatever the import order.
    """
    base = os.path.realpath(config.DATA)
    if base == REAL_DATA and "unittest" in sys.modules:
        raise RuntimeError("refusing to touch the real data folder while unit tests are loaded - "
                           "tests must use the throw-away folder set in tests/__init__.py")
    full = os.path.realpath(os.path.join(base, *parts))
    if full != base and not full.startswith(base + os.sep):
        raise ValueError("path escapes the data folder")
    return full


def project_dir(pid):
    if not valid_id(pid):
        raise ValueError("bad project id")
    return data_path("projects", pid)


def file_path(kind, name):
    """Path of a servable file: kind in FILE_KINDS, name = '<id>.<ext>'. None when not allowed."""
    spec = FILE_KINDS.get(kind)
    if not spec:
        return None
    sub, ext, _ctype = spec
    stem, dot, got_ext = str(name).rpartition(".")
    if not dot or got_ext != ext:
        return None
    if not (valid_id(stem) or STUDIO_JOB_RE.match(stem) or KEY_RE.match(stem)):
        return None
    return data_path(sub, stem + "." + ext)


def still_path(pid, shot_id):
    """Path of a storyboard still. None when either id is not valid."""
    if not (valid_id(pid) and valid_id(shot_id)):
        return None
    return data_path("projects", pid, "stills", shot_id + ".png")


CLIP_EXTS = {"mp4": "video/mp4", "jpg": "image/jpeg", "json": "application/json"}


def clip_dir(pid, shot_id):
    """Folder holding every take of one shot. None when either id is not valid."""
    if not (valid_id(pid) and valid_id(shot_id)):
        return None
    return data_path("projects", pid, "clips", shot_id)


def clip_path(pid, shot_id, take_id, ext="mp4"):
    """Path of one take's file (mp4, jpg poster or json record). None when an id or the ext is not allowed."""
    if not (valid_id(pid) and valid_id(shot_id) and valid_id(take_id)) or ext not in CLIP_EXTS:
        return None
    return data_path("projects", pid, "clips", shot_id, "%s.%s" % (take_id, ext))


MUSIC_EXTS = {"mp3": "audio/mpeg", "wav": "audio/wav", "flac": "audio/flac", "ogg": "audio/ogg", "m4a": "audio/mp4"}
MUSIC_RE = re.compile(r"\A([a-z0-9]{6,16})\.(mp3|wav|flac|ogg|m4a)\Z")
EXPORT_EXTS = {"mp4": "video/mp4", "json": "application/json", "srt": "text/plain; charset=utf-8", "zip": "application/zip"}
EXPORT_RE = re.compile(r"\A(\d{8}-\d{6}-(?:draft|standard|high|package)|preview)\.(mp4|json|srt|zip)\Z")


def music_path(pid, name):
    """Path of a music file of a project ('<id>.<ext>'). None when the id or the name is not allowed."""
    if not valid_id(pid) or not MUSIC_RE.match(str(name)):
        return None
    return data_path("projects", pid, "music", name)


def export_path(pid, name):
    """Path of an export file ('20261106-101500-draft.mp4', '…-package.zip', 'preview.mp4'). None when not allowed."""
    if not valid_id(pid) or not EXPORT_RE.match(str(name)):
        return None
    return data_path("projects", pid, "exports", name)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    """Atomic write: a crash never leaves a half-written file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, threading.get_ident())
    with _write_lock:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1, ensure_ascii=False)
        os.replace(tmp, path)


def remove(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def mtime(path):
    try:
        return int(os.path.getmtime(path))
    except OSError:
        return 0
