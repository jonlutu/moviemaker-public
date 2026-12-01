"""exports.py — the Export screen's files: finished movies, editor packages, the quick preview.

    listing(pid)                 everything the Export screen shows
    delete(pid, name)            remove one export ("20261106-101500-draft") or package ("…-package.zip")
    publish_studio(pid, name)    "Add to the Studio library": copy the MP4 into Studio's video folder
                                 with the small .mp4.json note Studio's library reads
    srt_now(pid)                 the subtitles of the timeline as it is now (text of a .srt file)
Files live in data/projects/<pid>/exports/ and only names that match store.EXPORT_RE are ever touched.
The Studio copy is the ONLY thing this app writes outside its own folder (config.STUDIO_VIDEO_DIR).
"""
import json
import os
import re
import shutil
import time

import config
from lib import cut as cut_mod, jobs, projects, store, subtitles, timeline

MOVIE_RE = re.compile(r"\A\d{8}-\d{6}-(?:draft|standard|high)\Z")
PACKAGE_RE = re.compile(r"\A\d{8}-\d{6}-package\.zip\Z")


def _folder(pid):
    return os.path.join(store.project_dir(pid), "exports")


def _url(pid, name):
    return "/files/projects/%s/exports/%s?v=%d" % (pid, name, store.mtime(store.export_path(pid, name)))


def listing(pid):
    if projects.load(pid) is None:
        return {"ok": False, "error": "no such project"}
    folder = _folder(pid)
    names = sorted(os.listdir(folder), reverse=True) if os.path.isdir(folder) else []
    items, packages = [], []
    for name in names:
        stem, _, ext = name.rpartition(".")
        if ext == "json" and MOVIE_RE.match(stem) and os.path.isfile(os.path.join(folder, stem + ".mp4")):
            rec = store.read_json(os.path.join(folder, name), {})
            if isinstance(rec, dict):
                items.append(dict(rec, name=stem, url=_url(pid, stem + ".mp4"), srt_url=_url(pid, stem + ".srt")))
        elif PACKAGE_RE.match(name):
            packages.append({"name": name, "bytes": os.path.getsize(os.path.join(folder, name)), "url": _url(pid, name),
                             "made": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(store.mtime(os.path.join(folder, name))))})
    cut = cut_mod.plan(pid)
    latest = jobs.latest(pid)
    return {"ok": True, "items": items, "packages": packages, "fcpxml_version": timeline.load(pid)["settings"]["fcpxml_version"],
            "preview": _url(pid, "preview.mp4") if "preview.mp4" in names else "",
            "presets": [{"id": k, "label": config.RENDER_PRESETS[k]["label"],
                         "size": list(config.RENDER_PRESETS[k]["sizes"][cut["aspect"]])} for k in config.EXPORT_PRESETS],
            "timeline": {"seconds": round(cut["total_f"] / config.FPS, 2), "pieces": len(cut["segments"]),
                         "placeholders": sum(1 for s in cut["segments"] if s["kind"] == "placeholder"),
                         "clips": sum(1 for s in cut["segments"] if s["kind"] == "clip"), "cues": len(cut["cues"]),
                         "burn": cut["burn"]},
            "jobs": {k: latest[k] for k in ("render", "package", "send") if k in latest}}


def delete(pid, name):
    name = str(name or "")
    if MOVIE_RE.match(name):
        gone = [store.remove(store.export_path(pid, "%s.%s" % (name, ext))) for ext in ("mp4", "json", "srt")]
    elif PACKAGE_RE.match(name):
        gone = [store.remove(store.export_path(pid, name))]
    else:
        return {"ok": False, "error": "no such export"}
    return {"ok": True} if any(gone) else {"ok": False, "error": "that export is already gone"}


def record(pid, name):
    """(sidecar dict, path of the mp4) of a finished movie, or (None, None)."""
    if not MOVIE_RE.match(str(name or "")):
        return None, None
    path = store.export_path(pid, name + ".mp4")
    rec = store.read_json(store.export_path(pid, name + ".json"), None)
    return (rec, path) if isinstance(rec, dict) and path and os.path.isfile(path) else (None, None)


def publish_studio(pid, name):
    rec, path = record(pid, name)
    project = projects.load(pid)
    if not rec or not project:
        return {"ok": False, "error": "that export no longer exists"}
    out = config.STUDIO_VIDEO_DIR
    if not os.path.isdir(os.path.dirname(out)):
        return {"ok": False, "error": "the Studio library folder was not found"}
    os.makedirs(out, exist_ok=True)
    base = "moviemaker_%s_%s" % (re.sub(r"[^a-z0-9]+", "-", project["title"].lower()).strip("-")[:40] or "movie", name)
    dest, n = os.path.join(out, base + ".mp4"), 1
    while os.path.exists(dest):
        n += 1
        dest = os.path.join(out, "%s_%d.mp4" % (base, n))
    shutil.copyfile(path, dest)
    w, h = rec.get("width") or 0, rec.get("height") or 0
    logline = ((project.get("script") or {}).get("logline") or project.get("story") or "")[:300]
    meta = {"kind": "video", "model": "moviemaker", "model_label": "Movie Maker", "host": "fw",
            "prompt": "%s - %s" % (project["title"], logline) if logline else project["title"], "image": None, "seed": None,
            "size": None, "aspect": "9:16" if h > w else ("16:9" if w > h else "1:1"), "w": w, "h": h,
            "frames": rec.get("frames"), "fps": float(config.FPS), "duration": round(rec.get("seconds") or 0, 2),
            "seconds": rec.get("render_s"), "when": time.time(), "explore_id": None}
    with open(dest + ".json", "w", encoding="utf-8") as f:           # same fields as Studio's tools/publish_video.py
        json.dump(meta, f)
    return {"ok": True, "file": "video/" + os.path.basename(dest)}


def srt_now(pid):
    cut = cut_mod.plan(pid)
    return None if cut is None else subtitles.srt_text(cut["cues"])
