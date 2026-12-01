"""timeline_ops.py — every change the Edit screen (or a tool) can make to a timeline, and the
view the screen draws from.

    apply(pid, {"op": "<name>", …})  ->  view(pid)   or   {"ok": False, "error": "plain words"}
    view(pid)                        ->  {"ok": True, "timeline", "segments", "total_s", "cues", "can", …}

Ops (one op = one Undo step):
    build         {"reset": false}                    make / refresh the video track from the storyboard
    clip          {"id", in_s?, out_s?, volume?, fade_in_s?, fade_out_s?, transition_out?: {"type", "s"}}
    move          {"id", "index"}                     put a clip at a new place in the order
    split         {"id", "at_s"} or {"t"}             cut a clip in two: at_s = inside the source clip, t = movie time
    remove        {"id"}                              take a clip off the timeline (the take itself is kept)
    music_add     {"library": "<file in Studio's library>"}       (uploads: POST …/music/upload, lib/music.py)
    music         {"id", start_s?, in_s?, out_s?, volume?, fade_in_s?, fade_out_s?, duck?}
    music_remove  {"id"}
    title_add     {"kind": "opening" | "end" | "overlay", "text", start_s?, duration_s?, position?, size?}
    title         {"id", text?, start_s?, duration_s?, position?, size?}
    title_remove  {"id"}
    settings      {burn_subtitles?, fcpxml_version?, mac_folder?}
    undo / redo   {}
To add an op: write `def _name(pid, tl, body)` (change tl in place, return an error text or None)
and add it to OPS at the bottom.
"""
import copy

import config
from lib import cut, music, projects, rtime, store, timeline

CLIP_FIELDS = ("in_s", "out_s", "volume", "fade_in_s", "fade_out_s", "transition_out")
MUSIC_FIELDS = ("start_s", "in_s", "out_s", "volume", "fade_in_s", "fade_out_s", "duck")
TITLE_FIELDS = ("text", "start_s", "duration_s", "position", "size")


def _find(items, iid):
    return next((x for x in items if x["id"] == iid), None)


def _build(pid, tl, body):
    project = projects.load(pid)
    if not projects.all_shots(project):
        return "there are no shots yet - write the script first"
    timeline.build(tl, project, reset=bool(body.get("reset")))


def _clip(pid, tl, body):
    c = _find(tl["video"], body.get("id"))
    if not c:
        return "that clip is no longer on the timeline"
    c.update({k: body[k] for k in CLIP_FIELDS if k in body})


def _move(pid, tl, body):
    c = _find(tl["video"], body.get("id"))
    if not c:
        return "that clip is no longer on the timeline"
    try:
        index = max(0, min(len(tl["video"]) - 1, int(body.get("index"))))
    except (TypeError, ValueError):
        return "say where to put the clip"
    tl["video"].remove(c)
    tl["video"].insert(index, c)


def _split(pid, tl, body):
    c = _find(tl["video"], body.get("id")) if body.get("id") else None
    at = rtime.frames(body.get("at_s")) if body.get("at_s") is not None else None
    if body.get("t") is not None:                                # movie time: find the clip under the playhead
        segs = cut.assemble(pid, projects.load(pid), timeline.clean(tl))["segments"]
        i = cut.at_time(segs, rtime.frames(body["t"]))
        if i < 0 or segs[i]["kind"] == "card":
            return "the playhead is not on a clip"
        c, at = _find(tl["video"], segs[i]["id"]), segs[i]["in_f"] + rtime.frames(body["t"]) - segs[i]["start_f"]
    if not c or at is None:
        return "that clip is no longer on the timeline"
    a, b = rtime.frames(c["in_s"]), rtime.frames(c["out_s"])
    if at - a < timeline.MIN_F or b - at < timeline.MIN_F:
        return "too close to the edge of the clip to split there"
    right = copy.deepcopy(c)
    right.update(id=store.new_id(8), in_s=rtime.secs(at), fade_in_s=0)
    c.update(out_s=rtime.secs(at), fade_out_s=0, transition_out={"type": "cut", "s": 0.5})
    tl["video"].insert(tl["video"].index(c) + 1, right)


def _remove(pid, tl, body):
    c = _find(tl["video"], body.get("id"))
    if not c:
        return "that clip is no longer on the timeline"
    tl["video"].remove(c)
    if not any(x["shot"] == c["shot"] for x in tl["video"]) and c["shot"] not in tl["hidden"]:
        tl["hidden"].append(c["shot"])           # "Build from storyboard" will not bring it back by itself


def _music_add(pid, tl, body):
    if len(tl["music"]) >= config.MUSIC_PER_PROJECT:
        return "a movie can have at most %d music items - remove one first" % config.MUSIC_PER_PROJECT
    item, err = music.add_from_studio(pid, body.get("library"))
    if err:
        return err
    tl["music"].append(item)


def _music(pid, tl, body):
    m = _find(tl["music"], body.get("id"))
    if not m:
        return "that music is no longer on the timeline"
    m.update({k: body[k] for k in MUSIC_FIELDS if k in body})


def _music_remove(pid, tl, body):
    m = _find(tl["music"], body.get("id"))
    if not m:
        return "that music is no longer on the timeline"
    tl["music"].remove(m)                        # the file is deleted once Undo no longer needs it


def _title_add(pid, tl, body):
    kind = body.get("kind")
    if kind not in ("opening", "end", "overlay"):
        return "unknown kind of title"
    if kind != "overlay" and any(t["kind"] == kind for t in tl["titles"]):
        return "there is already %s card - change that one" % ("an opening" if kind == "opening" else "an end")
    t = timeline.clean_title(dict({k: body[k] for k in TITLE_FIELDS if k in body}, id=store.new_id(8), kind=kind))
    if not t["text"]:
        return "write the text first"
    tl["titles"].append(t)


def _title(pid, tl, body):
    t = _find(tl["titles"], body.get("id"))
    if not t:
        return "that title is no longer on the timeline"
    t.update({k: body[k] for k in TITLE_FIELDS if k in body})
    if not timeline.clean_title(t)["text"]:
        return "a title needs some text (delete it instead)"


def _title_remove(pid, tl, body):
    t = _find(tl["titles"], body.get("id"))
    if not t:
        return "that title is no longer on the timeline"
    tl["titles"].remove(t)


def _settings(pid, tl, body):
    tl["settings"].update({k: body[k] for k in timeline.DEFAULT_SETTINGS if k in body})


OPS = {"build": _build, "clip": _clip, "move": _move, "split": _split, "remove": _remove,
       "music_add": _music_add, "music": _music, "music_remove": _music_remove,
       "title_add": _title_add, "title": _title, "title_remove": _title_remove, "settings": _settings}


def apply(pid, body):
    op = body.get("op")
    try:
        if op in ("undo", "redo"):
            err = timeline.step(pid, back=op == "undo")
        elif op in OPS:
            with timeline.edit(pid) as tl:
                before = copy.deepcopy(tl)
                err = OPS[op](pid, tl, body)
                if err:                                   # leave everything as it was
                    tl.clear()
                    tl.update(before)
        else:
            err = "unknown timeline operation"
    except KeyError:
        return {"ok": False, "error": "no such project"}
    return {"ok": False, "error": err} if err else view(pid)


def _public_segment(pid, seg):
    """One piece as the browser needs it: seconds instead of frames, urls instead of paths."""
    out = {"id": seg["id"], "kind": seg["kind"], "start_s": rtime.secs(seg["start_f"]), "len_s": rtime.secs(seg["len_f"]),
           "join": seg["join"], "join_s": rtime.secs(seg["join_f"])}
    if seg["kind"] == "card":
        return dict(out, text=seg["text"], position=seg["position"], size=seg["size_key"])
    base = "/files/projects/%s/clips/%s/%s" % (pid, seg["shot"], seg["take"])
    v = store.mtime(seg["file"]) if seg["file"] else 0
    sv = store.mtime(seg["still"]) if seg["still"] else 0
    return dict(out, shot=seg["shot"], label=seg["label"], action=seg["action"][:160], has_audio=seg["has_audio"],
                talk=bool(seg["dialogue"]), in_s=rtime.secs(seg["in_f"]),
                url="%s.mp4?v=%d" % (base, v) if v else "", poster="%s.jpg?v=%d" % (base, v) if v else "",
                still="/files/projects/%s/stills/%s.png?v=%d" % (pid, seg["shot"], sv) if sv else "")


def view(pid):
    """Everything the Edit screen draws."""
    project = projects.load(pid)
    if project is None:
        return {"ok": False, "error": "no such project"}
    tl = timeline.load(pid)
    c = cut.assemble(pid, project, tl)
    shots = projects.all_shots(project)
    on_track = {x["shot"] for x in tl["video"]}
    return {"ok": True, "timeline": tl, "fps": config.FPS, "aspect": c["aspect"], "total_s": rtime.secs(c["total_f"]),
            "segments": [_public_segment(pid, s) for s in c["segments"]],
            "cues": [{"start_s": rtime.secs(x["start_f"]), "end_s": rtime.secs(x["end_f"]), "text": x["text"]} for x in c["cues"]],
            "music_urls": {m["id"]: "/files/projects/%s/music/%s" % (pid, m["file"]) for m in tl["music"]},
            "can": timeline.can(pid),
            "story": {"shots": len(shots), "with_clip": sum(1 for s in shots if timeline.chosen_take(s)),
                      "new": sum(1 for s in shots if s["id"] not in on_track and s["id"] not in tl["hidden"]),
                      "hidden": len(tl["hidden"])},
            "choices": {"transitions": [{"id": a, "label": b} for a, b in config.TRANSITIONS], "transition_s": config.TRANSITION_S,
                        "positions": [{"id": a, "label": b} for a, b in config.TITLE_POSITIONS],
                        "sizes": [{"id": a, "label": b} for a, b in config.TITLE_SIZES], "min_clip_s": config.MIN_CLIP_S}}
