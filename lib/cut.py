"""cut.py — the timeline worked out into exact frames: what the renderer, the subtitle file and
the editor package all read. Nothing is written here.

    plan(pid)  ->  {"pid", "title", "aspect", "fps": 24, "total_f", "burn": bool,
                    "segments": [seg…], "music": [m…], "overlays": [o…], "cues": [c…]}

    seg = one piece of the picture track, in playing order:
      {"kind": "clip" | "placeholder" | "card", "id", "start_f", "len_f",
       "join": "cut" | "crossfade" | "dip" (how it meets the NEXT piece), "join_f",
       "fade_in_f", "fade_out_f",
       clip / placeholder: "shot", "take", "label": "2.3", "file", "still", "size", "has_audio",
                           "in_f", "out_f", "src_f", "volume", "dialogue": [subtitle texts], "spoken": [lines], "action"
       card:               "text", "position", "size_key"}

How the starts are counted: pieces follow each other; a CROSSFADE of d frames makes the next piece
start d frames early (the two overlap, the movie gets d frames shorter). A DIP TO BLACK does not
overlap: the first piece fades out for d/2 and the next fades in for d/2. A cut is just a cut.
"""
import os

import config
from lib import projects, rtime, store, subtitles, timeline

CARD_FADE_F = rtime.frames(config.CARD_FADE_S)


def _card(t):
    n = rtime.frames(t["duration_s"])
    fade = min(CARD_FADE_F, n // 3)
    return {"kind": "card", "id": t["id"], "len_f": n, "text": t["text"], "position": t["position"],
            "size_key": t["size"], "fade_in_f": fade, "fade_out_f": fade, "join": "cut", "join_f": 0,
            "in_f": 0, "out_f": n, "src_f": n}


def _clip(pid, c, scene, shot):
    take = next((t for t in shot.get("takes") or [] if t.get("id") == c["take"]), None)
    path = store.clip_path(pid, shot["id"], c["take"], "mp4") if take else None
    real = bool(path and os.path.isfile(path))
    still = store.still_path(pid, shot["id"])
    a, b = rtime.frames(c["in_s"]), rtime.frames(c["out_s"])
    tr = c["transition_out"]
    return {"kind": "clip" if real else "placeholder", "id": c["id"], "shot": shot["id"], "take": c["take"] if real else None,
            "label": "%d.%d" % (scene.get("n") or 0, shot.get("n") or 0), "file": path if real else None,
            "still": still if still and os.path.isfile(still) else None,
            "size": list(take.get("size") or []) if real else [], "has_audio": bool(real and take.get("has_audio")),
            "in_f": a, "out_f": b, "len_f": b - a, "src_f": rtime.frames(c["src_s"]), "volume": c["volume"],
            "fade_in_f": rtime.frames(c["fade_in_s"]), "fade_out_f": rtime.frames(c["fade_out_s"]),
            "join": tr["type"], "join_f": rtime.frames(tr["s"]),
            "dialogue": [subtitles.shown(d) for d in shot.get("dialogue") or []],           # the subtitle texts
            "spoken": [d.get("line") or "" for d in shot.get("dialogue") or []],              # the words that are said
            "action": shot.get("action") or ""}


def layout(segs):
    """Fill in start_f for every piece and settle the joins (in place). Returns the movie length in frames."""
    for i, seg in enumerate(segs):
        nxt = segs[i + 1] if i + 1 < len(segs) else None
        d = 0
        if nxt and seg["join"] in ("crossfade", "dip"):
            d = min(seg["join_f"], min(seg["len_f"], nxt["len_f"]) // 2) // 2 * 2      # even, at most half of each piece
        if d < 2:
            seg["join"], d = "cut", 0
        seg["join_f"] = d
    for i, seg in enumerate(segs):
        if seg["join"] == "dip":
            seg["fade_out_f"] = max(seg["fade_out_f"], seg["join_f"] // 2)
            segs[i + 1]["fade_in_f"] = max(segs[i + 1]["fade_in_f"], seg["join_f"] // 2)
    at = 0
    for seg in segs:
        seg["fade_in_f"] = min(seg["fade_in_f"], seg["len_f"])
        seg["fade_out_f"] = min(seg["fade_out_f"], seg["len_f"] - seg["fade_in_f"])
        seg["start_f"] = at
        at += seg["len_f"] - (seg["join_f"] if seg["join"] == "crossfade" else 0)
    return at


def _music(pid, m, total):
    path = store.music_path(pid, m["file"])
    start, a, b = rtime.frames(m["start_s"]), rtime.frames(m["in_s"]), rtime.frames(m["out_s"])
    b = min(b, a + total - start)                                   # never play past the end of the movie
    if not path or not os.path.isfile(path) or b - a < timeline.MIN_F:
        return None
    n = b - a
    fin = min(rtime.frames(m["fade_in_s"]), n)
    return {"id": m["id"], "file": path, "name": m["name"], "start_f": start, "in_f": a, "out_f": b, "len_f": n,
            "src_f": rtime.frames(m["src_s"]), "volume": m["volume"], "fade_in_f": fin,
            "fade_out_f": min(rtime.frames(m["fade_out_s"]), n - fin), "duck": m["duck"]}


def assemble(pid, project, tl):
    """The cut for a given project dict and timeline dict (plan() loads both from disk)."""
    where = {s["id"]: (sc, s) for sc in project.get("scenes") or [] for s in sc.get("shots") or []}
    cards = {t["kind"]: t for t in tl["titles"] if t["kind"] != "overlay" and t["text"]}
    segs = [_card(cards["opening"])] if "opening" in cards else []
    segs += [_clip(pid, c, *where[c["shot"]]) for c in tl["video"] if c["shot"] in where]
    if "end" in cards:
        segs.append(_card(cards["end"]))
    total = layout(segs)
    overlays = []
    for t in tl["titles"]:
        a = rtime.frames(t["start_s"])
        if t["kind"] == "overlay" and t["text"] and a < total:
            overlays.append({"id": t["id"], "text": t["text"], "start_f": a, "position": t["position"], "size_key": t["size"],
                             "end_f": min(total, a + rtime.frames(t["duration_s"]))})
    music = [m for m in (_music(pid, x, total) for x in tl["music"]) if m]
    return {"pid": pid, "title": project.get("title") or "Movie", "aspect": project.get("aspect") or "9:16",
            "fps": config.FPS, "total_f": total, "burn": tl["settings"]["burn_subtitles"], "segments": segs,
            "music": music, "overlays": overlays, "cues": subtitles.cues(segs)}


def plan(pid):
    """The cut of a project as it is on disk, or None when the project does not exist."""
    project = projects.load(pid)
    return assemble(pid, project, timeline.load(pid)) if project else None


def at_time(segs, frame):
    """Index of the piece that plays at a movie frame (crossfades switch at their middle). -1 when outside."""
    hit = -1
    for i, seg in enumerate(segs):
        lead = segs[i - 1]["join_f"] // 2 if i and segs[i - 1]["join"] == "crossfade" else 0
        if seg["start_f"] + lead <= frame:
            hit = i
    if hit < 0 or frame >= segs[hit]["start_f"] + segs[hit]["len_f"]:
        return -1
    return hit
