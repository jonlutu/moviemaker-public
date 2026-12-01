"""music.py — music for the timeline: a song from the Studio library, or an uploaded file.

Either way the file is COPIED into the project (data/projects/<pid>/music/<id>.<ext>), so the movie
still renders when the original is moved or deleted, and the editor package can include it.

    library()                         the songs Studio lists (GET /api/v3/library?kind=audio)
    add_from_studio(pid, "music/x.mp3")   -> (music item, None) or (None, "plain words")
    save_upload(pid, name, temp_path)     -> {"ok": True, …the Edit view…} — the server streams the upload into
                                             temp_path first (size-limited); here ffprobe decides if it is audio
Checks: the Studio path must stay inside Studio's output folder; an upload is accepted by what
ffprobe finds in it (mp3 / wav / flac / ogg / m4a, sound only, 1 s – 20 min), never by its name.
"""
import json
import os
import shutil
import urllib.request

import config
from lib import media, rtime, safety, store, timeline


def library(limit=200):
    """Studio's audio library, newest first: [{"file", "title", "seconds", "kind"}]."""
    req = urllib.request.Request("%s/api/v3/library?kind=audio&limit=%d" % (config.STUDIO, limit), headers=config.STUDIO_HEADER)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.load(r)
    except (OSError, ValueError):
        return {"ok": False, "items": [], "error": "the Studio service is not answering - upload a file instead"}
    out = []
    for it in data.get("items") or []:
        meta = it.get("meta") or {}
        name = str(it.get("file") or "")
        if name.rsplit(".", 1)[-1].lower() in store.MUSIC_EXTS and studio_file(name):
            out.append({"file": name, "title": safety.clean(meta.get("title") or os.path.basename(name), 80),
                        "seconds": meta.get("seconds") or meta.get("duration") or 0, "kind": meta.get("kind") or "audio"})
    return {"ok": True, "items": out}


def studio_file(rel):
    """Absolute path of a file in Studio's library, or None when it is outside it or missing."""
    root = os.path.realpath(config.STUDIO_MUSIC_ROOT)
    full = os.path.realpath(os.path.join(root, str(rel or "")))
    return full if full.startswith(root + os.sep) and os.path.isfile(full) else None


def _item(pid, path, name, source):
    """Check an audio file with ffprobe and move / copy it into the project. (item, None) or (None, error)."""
    info = media.audio_info(path)
    ext = config.MUSIC_FORMATS.get((info or {}).get("format"))
    if not info or not ext:
        return None, "that is not a music file this app can use (mp3, wav, flac, ogg or m4a)"
    if not 1 <= info["seconds"] <= config.MUSIC_MAX_S:
        return None, "music must be between 1 second and %d minutes long" % (config.MUSIC_MAX_S // 60)
    if os.path.getsize(path) > config.MUSIC_MAX_BYTES:
        return None, "that file is too big (limit %d MB)" % (config.MUSIC_MAX_BYTES // 1024 // 1024)
    mid = store.new_id(10)
    dest = store.music_path(pid, "%s.%s" % (mid, ext))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if source == "upload":
        os.replace(path, dest)
    else:
        shutil.copyfile(path, dest)
    return timeline.clean_music({"id": mid, "file": os.path.basename(dest), "name": name, "source": source,
                                 "src_s": rtime.secs(max(timeline.MIN_F, int(info["seconds"] * config.FPS)))}), None


def add_from_studio(pid, rel):
    path = studio_file(rel)
    if not path or str(rel).rsplit(".", 1)[-1].lower() not in store.MUSIC_EXTS:
        return None, "that song is not in Studio's library any more"
    title = os.path.splitext(os.path.basename(path))[0]
    side = store.read_json(path + ".json", {})
    if isinstance(side, dict) and side.get("title"):
        title = side["title"]
    return _item(pid, path, title, "studio")


def save_upload(pid, name, temp_path):
    """Called by the server after it wrote the upload to temp_path. The temp file is always removed or moved."""
    from lib import timeline_ops
    try:
        name = os.path.splitext(safety.clean(os.path.basename(str(name or "").replace("\\", "/")), 80))[0] or "Uploaded music"
        with timeline.edit(pid) as tl:
            if len(tl["music"]) >= config.MUSIC_PER_PROJECT:
                return {"ok": False, "error": "a movie can have at most %d music items - remove one first" % config.MUSIC_PER_PROJECT}
            item, err = _item(pid, temp_path, name, "upload")
            if err:
                return {"ok": False, "error": err}
            tl["music"].append(item)
    except KeyError:
        return {"ok": False, "error": "no such project"}
    finally:
        store.remove(temp_path)
    return timeline_ops.view(pid)
