"""clips.py — the files of the Shots step: every take of every shot.

    data/projects/<pid>/clips/<shotid>/<takeid>.mp4    the clip (H.264 + AAC, plays on phones)
    data/projects/<pid>/clips/<shotid>/<takeid>.jpg    poster frame
    data/projects/<pid>/clips/<shotid>/<takeid>.json   provenance: exactly how the take was made

On the shot card (project.json):
    shot["takes"]   list of {"id", "n", "engine", "engine_label", "mode", "seed", "steps", "size",
                    "seconds", "fps", "cost_usd", "rendered_s", "waited_s", "made", "card", "prompt_source", …}
    shot["chosen"]  id of the take the movie uses (phase 3 reads this) - None when there is no take

add_take() is called by the batch worker; choose() / delete_take() by the Shots screen.
"""
import hashlib
import os
import shutil

from lib import projects, store, video_prompt

SUMMARY = ("engine", "engine_label", "mode", "seed", "steps", "size", "seconds", "fps", "cost_usd", "cost_measured",
           "rendered_s", "waited_s", "made", "prompt_source", "job_id")


def card_signature(project, shot, cast):
    """Changes whenever the card (or the look of its cast) changes: used for the "card changed" badge."""
    text = "%s|%s" % (shot.get("duration_s"), video_prompt.build_video_prompt(project, shot, cast))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def find_shot(project, sid):
    return next((s for s in projects.all_shots(project) if s["id"] == sid), None)


def add_take(pid, sid, tid, record, media_info, cast):
    """Save a finished take on its shot card. The first take of a shot becomes the chosen one.
    Returns the take dict, or None when the shot was deleted meanwhile (the files are removed)."""
    record = dict(record, take=tid, shot=sid, project=pid, media=media_info)
    store.write_json(store.clip_path(pid, sid, tid, "json"), record)
    with projects.edit(pid) as p:
        shot = find_shot(p, sid)
        if shot is None:
            remove_take_files(pid, sid, tid)
            return None
        takes = shot.setdefault("takes", [])
        take = {k: record.get(k) for k in SUMMARY}
        take.update(id=tid, n=max([t.get("n", 0) for t in takes] or [0]) + 1, card=card_signature(p, shot, cast),
                    seconds=round(media_info.get("seconds") or record.get("seconds") or 0, 2),
                    has_audio=bool(media_info.get("audio")))
        takes.append(take)
        if not shot.get("chosen") or not any(t["id"] == shot["chosen"] for t in takes):
            shot["chosen"] = tid
        return dict(take)


def choose(pid, sid, tid):
    try:
        with projects.edit(pid) as p:
            shot = find_shot(p, sid)
            if shot is None or not any(t["id"] == tid for t in shot.get("takes") or []):
                return {"ok": False, "error": "that take no longer exists"}
            shot["chosen"] = tid
    except KeyError:
        return {"ok": False, "error": "no such project"}
    return {"ok": True}


def delete_take(pid, sid, tid):
    """Remove one take and its files. If it was the chosen one, the newest remaining take is chosen."""
    try:
        with projects.edit(pid) as p:
            shot = find_shot(p, sid)
            takes = (shot or {}).get("takes") or []
            if shot is None or not any(t["id"] == tid for t in takes):
                return {"ok": False, "error": "that take no longer exists"}
            shot["takes"] = [t for t in takes if t["id"] != tid]
            if shot.get("chosen") == tid:
                shot["chosen"] = shot["takes"][-1]["id"] if shot["takes"] else None
            remove_take_files(pid, sid, tid)
    except KeyError:
        return {"ok": False, "error": "no such project"}
    return {"ok": True}


def remove_take_files(pid, sid, tid):
    for ext in store.CLIP_EXTS:
        store.remove(store.clip_path(pid, sid, tid, ext) or "")


def remove_shot(pid, sid):
    """Delete every clip of a shot (the card was deleted). Only ever touches data/projects/<pid>/clips/<sid>/."""
    folder = store.clip_dir(pid, sid)
    root = os.path.join(store.project_dir(pid), "clips")
    if folder and os.path.dirname(folder) == root and os.path.isdir(folder):
        shutil.rmtree(folder)


def public_take(pid, sid, take, current_card):
    """A take as the browser sees it: adds the urls and the "card changed" flag."""
    t = dict(take)
    v = store.mtime(store.clip_path(pid, sid, take["id"], "mp4"))
    base = "/files/projects/%s/clips/%s/%s" % (pid, sid, take["id"])
    t["url"] = "%s.mp4?v=%d" % (base, v) if v else ""
    t["poster"] = "%s.jpg?v=%d" % (base, v) if v else ""
    t["stale"] = bool(take.get("card") and take["card"] != current_card)
    return t
