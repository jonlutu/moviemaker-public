"""nle.py — the cut laid out the way editing programs (Final Cut Pro, DaVinci Resolve) think.

In the app a crossfade makes two clips OVERLAP. Editing programs instead put the two clips end to
end and lay a "transition" centred on the cut, which borrows a few extra frames ("handles") from
each clip. spine(cut) converts one into the other: every piece gives up half of each crossfade it
takes part in, so the pieces touch without overlapping and still add up to the movie's length.

    spine(cut)        -> [{"kind": "clip" | "gap" | "transition", "offset_f", "len_f", "src_in_f", "seg"}]
    media_names(cut)  -> ({clip or music file path: "media/<name>"}, [(path, name), …]) for the package
    under(items, f)   -> the clip / gap that plays at movie frame f (to hang titles and music on)
"""
import os
import re


def spine(cut):
    out, segs = [], cut["segments"]
    for i, seg in enumerate(segs):
        lead = segs[i - 1]["join_f"] // 2 if i and segs[i - 1]["join"] == "crossfade" else 0
        tail = seg["join_f"] // 2 if seg["join"] == "crossfade" else 0
        item = {"kind": "clip" if seg["kind"] == "clip" else "gap", "offset_f": seg["start_f"] + lead,
                "len_f": seg["len_f"] - lead - tail, "src_in_f": seg["in_f"] + lead, "seg": seg}
        out.append(item)
        if tail:
            out.append({"kind": "transition", "offset_f": item["offset_f"] + item["len_f"] - tail,
                        "len_f": seg["join_f"], "src_in_f": 0, "seg": seg})
    return out


def under(items, frame):
    solid = [x for x in items if x["kind"] != "transition"]
    for x in solid:
        if x["offset_f"] <= frame < x["offset_f"] + x["len_f"]:
            return x
    return solid[-1] if solid else None


def _slug(text, n=40):
    return re.sub(r"[^A-Za-z0-9]+", "-", str(text or "")).strip("-")[:n] or "x"


def media_names(cut):
    """Names for the files inside the package's media/ folder (one per source file, stable order)."""
    names, order = {}, []
    for seg in cut["segments"]:
        if seg["kind"] == "clip" and seg["file"] not in names:
            names[seg["file"]] = "media/shot-%s-%s.mp4" % (seg["label"].replace(".", "-"), seg["take"])
            order.append((seg["file"], names[seg["file"]]))
    for i, m in enumerate(cut["music"]):
        if m["file"] not in names:
            names[m["file"]] = "media/music-%d-%s%s" % (i + 1, _slug(m["name"]), os.path.splitext(m["file"])[1])
            order.append((m["file"], names[m["file"]]))
    return names, order
