"""timeline.py — the Edit step's data: ONE timeline per project.

    data/projects/<pid>/timeline.json        the timeline as it is now
    data/projects/<pid>/timeline_undo.json   the last 30 states for Undo / Redo

    timeline = {"schema": 1,
      "video":  [clip, …]      the picture track, in playing order
      "music":  [item, …]      songs under the picture
      "titles": [item, …]      opening card, end card, text overlays
      "hidden": [shot id, …]   shots the user removed from the timeline ("Build" leaves them out)
      "settings": {"burn_subtitles": false, "fcpxml_version": "1.10", "mac_folder": ""}}

    clip  = {"id", "shot": shot id, "take": take id or null (null = placeholder: the shot has no clip yet),
             "src_s": length of the source, "in_s", "out_s": the part that is used,
             "volume": 0..2, "fade_in_s", "fade_out_s": picture + sound fade from / to black,
             "transition_out": {"type": "cut" | "crossfade" | "dip", "s": 0.25..1}}   how it joins the NEXT clip
    music = {"id", "file": "<id>.mp3" in the project's music folder, "name", "source": "studio" | "upload",
             "src_s", "start_s": where it starts in the movie, "in_s", "out_s", "volume", "fade_in_s",
             "fade_out_s", "duck": true = turned down while somebody speaks}
    title = {"id", "kind": "opening" | "end" | "overlay", "text", "start_s" (overlays), "duration_s",
             "position": "top" | "center" | "lower", "size": "s" | "m" | "l"}

All times are seconds that sit exactly on a frame (1/24 s, see lib/rtime.py). Everything read from
disk or sent by the browser goes through clean(), so a broken value can never reach the renderer.
Change a timeline only like this:   with timeline.edit(pid) as tl: …change tl…
"""
import contextlib
import copy
import os
import threading

import config
from lib import media, projects, rtime, safety, store

MIN_F = rtime.frames(config.MIN_CLIP_S)
DEFAULT_SETTINGS = {"burn_subtitles": False, "fcpxml_version": "1.10", "mac_folder": ""}
_TRANSITIONS = [t for t, _label in config.TRANSITIONS]
_locks, _guard = {}, threading.Lock()


def _lock(pid):
    with _guard:
        return _locks.setdefault(pid, threading.RLock())


def _file(pid, name="timeline.json"):
    return os.path.join(store.project_dir(pid), name)


def empty():
    return {"schema": 1, "video": [], "music": [], "titles": [], "hidden": [], "settings": dict(DEFAULT_SETTINGS)}


# ───────────── cleaning: every value is checked and put on a frame ─────────────
def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v if v == v else default))


def _trim(raw, src):
    """(in, out) in frames inside a source of src frames, at least MIN_F long."""
    a = min(max(0, rtime.frames(raw.get("in_s"))), src - MIN_F)
    b = src if raw.get("out_s") is None else rtime.frames(raw.get("out_s"))
    return a, min(max(b, a + MIN_F), src)


def clean_clip(raw):
    if not isinstance(raw, dict) or not store.valid_id(raw.get("id")) or not store.valid_id(raw.get("shot")):
        return None
    src = max(MIN_F, rtime.frames(raw.get("src_s")))
    a, b = _trim(raw, src)
    tr = raw.get("transition_out") if isinstance(raw.get("transition_out"), dict) else {}
    want = _num(tr.get("s"), 0, 9, 0.5)
    return {"id": raw["id"], "shot": raw["shot"], "take": raw.get("take") if store.valid_id(raw.get("take")) else None,
            "src_s": rtime.secs(src), "in_s": rtime.secs(a), "out_s": rtime.secs(b),
            "volume": round(_num(raw.get("volume"), 0, 2, 1.0), 2),
            "fade_in_s": rtime.snap(_num(raw.get("fade_in_s"), 0, 5, 0)),
            "fade_out_s": rtime.snap(_num(raw.get("fade_out_s"), 0, 5, 0)),
            "transition_out": {"type": tr.get("type") if tr.get("type") in _TRANSITIONS else "cut",
                               "s": min(config.TRANSITION_S, key=lambda x: abs(x - want))}}


def clean_music(raw):
    if not isinstance(raw, dict) or not store.valid_id(raw.get("id")) or not store.MUSIC_RE.match(str(raw.get("file"))):
        return None
    src = max(MIN_F, rtime.frames(raw.get("src_s")))
    a, b = _trim(raw, src)
    return {"id": raw["id"], "file": raw["file"], "name": safety.clean(raw.get("name"), 80) or "Music",
            "source": "studio" if raw.get("source") == "studio" else "upload",
            "src_s": rtime.secs(src), "start_s": rtime.snap(_num(raw.get("start_s"), 0, 3600, 0)),
            "in_s": rtime.secs(a), "out_s": rtime.secs(b),
            "volume": round(_num(raw.get("volume"), 0, 2, 0.5), 2),
            "fade_in_s": rtime.snap(_num(raw.get("fade_in_s"), 0, 10, 0)),
            "fade_out_s": rtime.snap(_num(raw.get("fade_out_s"), 0, 10, 0)),
            "duck": raw.get("duck") is not False}


def clean_title(raw):
    if not isinstance(raw, dict) or not store.valid_id(raw.get("id")):
        return None
    kind = raw.get("kind") if raw.get("kind") in ("opening", "end", "overlay") else "overlay"
    card = kind != "overlay"
    lines = [safety.clean(x, 80) for x in str(raw.get("text") or "").replace("\r", "").split("\n")]
    pos = raw.get("position") if raw.get("position") in ("top", "center", "lower") else ("center" if card else "lower")
    return {"id": raw["id"], "kind": kind, "text": "\n".join([x for x in lines if x][:4])[:240],
            "start_s": 0.0 if card else rtime.snap(_num(raw.get("start_s"), 0, 3600, 0)),
            "duration_s": rtime.snap(_num(raw.get("duration_s"), 1 if card else 0.5, 10 if card else 60, 3)),
            "position": pos, "size": raw.get("size") if raw.get("size") in ("s", "m", "l") else ("l" if card else "m")}


def clean_settings(raw):
    raw = raw if isinstance(raw, dict) else {}
    folder = safety.clean(raw.get("mac_folder"), 300)
    return {"burn_subtitles": bool(raw.get("burn_subtitles")),
            "fcpxml_version": "1.9" if str(raw.get("fcpxml_version")) == "1.9" else "1.10",
            "mac_folder": folder if folder.startswith("/") else ""}


def _unique(items):
    seen, out = set(), []
    for x in items:
        if x and x["id"] not in seen:
            seen.add(x["id"])
            out.append(x)
    return out


def clean(tl):
    """A timeline dict with every field present and legal (unknown things are dropped)."""
    tl = tl if isinstance(tl, dict) else {}

    def items(key, fn):
        return _unique(fn(x) for x in (tl.get(key) if isinstance(tl.get(key), list) else []))
    titles, kept = [], set()
    for t in items("titles", clean_title):                      # at most one opening and one end card
        if t["kind"] == "overlay" or t["kind"] not in kept:
            kept.add(t["kind"])
            titles.append(t)
    return {"schema": 1, "video": items("video", clean_clip), "music": items("music", clean_music)[:config.MUSIC_PER_PROJECT],
            "titles": titles[:40], "hidden": [s for s in tl.get("hidden") or [] if store.valid_id(s)][:config.MAX_SHOTS],
            "settings": clean_settings(tl.get("settings"))}


# ───────────── load / save / undo ─────────────
def load(pid):
    return clean(store.read_json(_file(pid), None))


def _history(pid):
    h = store.read_json(_file(pid, "timeline_undo.json"), None)
    h = h if isinstance(h, dict) else {}
    return {"undo": [x for x in h.get("undo") or [] if isinstance(x, dict)],
            "redo": [x for x in h.get("redo") or [] if isinstance(x, dict)]}


def can(pid):
    h = _history(pid)
    return {"undo": bool(h["undo"]), "redo": bool(h["redo"])}


def _sweep_music(pid, tl, hist):
    """Delete music files that neither the timeline nor Undo / Redo still use."""
    used = {m["file"] for state in [tl] + hist["undo"] + hist["redo"] for m in state.get("music") or [] if isinstance(m, dict)}
    folder = os.path.join(store.project_dir(pid), "music")
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if name not in used and store.MUSIC_RE.match(name):
            store.remove(os.path.join(folder, name))


@contextlib.contextmanager
def edit(pid):
    """Lock, load, change, save. The state before the change goes on the Undo pile.
    Raises KeyError when the project does not exist. Nothing is written when nothing changed."""
    with _lock(pid):
        if not store.valid_id(pid) or not os.path.isfile(os.path.join(store.project_dir(pid), "project.json")):
            raise KeyError("no such project")
        tl = load(pid)
        before = copy.deepcopy(tl)
        yield tl
        new = clean(tl)
        if new != before:
            hist = _history(pid)
            hist = {"undo": (hist["undo"] + [before])[-config.UNDO_STEPS:], "redo": []}
            store.write_json(_file(pid, "timeline_undo.json"), hist)
            store.write_json(_file(pid), new)
            _sweep_music(pid, new, hist)


def step(pid, back=True):
    """Undo (back=True) or Redo. Returns an error message or None."""
    with _lock(pid):
        hist = _history(pid)
        src, dst = ("undo", "redo") if back else ("redo", "undo")
        if not hist[src]:
            return "nothing to %s" % ("undo" if back else "redo")
        hist[dst] = (hist[dst] + [load(pid)])[-config.UNDO_STEPS:]
        state = clean(hist[src].pop())
        store.write_json(_file(pid, "timeline_undo.json"), hist)
        store.write_json(_file(pid), state)
    return None


# ───────────── build from the storyboard ─────────────
def chosen_take(shot):
    """The id of the take the movie uses, or None when the shot has no clip yet."""
    tid = shot.get("chosen")
    return tid if any(t.get("id") == tid for t in shot.get("takes") or []) else None


def source_frames(pid, shot, tid):
    """How many frames the source of a clip has: counted in the file, else from the take's seconds,
    else (placeholder) the length written on the shot card."""
    if tid:
        n = media.frame_count(store.clip_path(pid, shot["id"], tid, "mp4"))
        if not n:
            take = next((t for t in shot.get("takes") or [] if t.get("id") == tid), {})
            n = rtime.frames(take.get("seconds"))
        if n:
            return n
    return max(MIN_F, int(shot.get("duration_s") or config.DEFAULT_SHOT_S) * config.FPS)


def _new_clip(shot, tid, frames):
    return clean_clip({"id": store.new_id(8), "shot": shot["id"], "take": tid, "src_s": rtime.secs(frames)})


def build(tl, project, reset=False):
    """Create or refresh the video track from the storyboard (in place).

    Clips already on the timeline keep their place and their trims. A shot whose chosen take changed
    gets the new take (trims are kept, cut down if the new clip is shorter). Shots that are not on the
    timeline yet are put after the shot before them in the story; shots without a clip become
    placeholders. Clips of deleted shots go away. reset=True starts again from nothing."""
    pid = project["id"]
    shots = projects.all_shots(project)
    by_id = {s["id"]: s for s in shots}
    if reset:
        tl["video"], tl["hidden"] = [], []
    video = [c for c in tl["video"] if c["shot"] in by_id]
    for c in video:
        shot = by_id[c["shot"]]
        tid = chosen_take(shot)
        n = source_frames(pid, shot, tid)
        if tid != c["take"] or rtime.frames(c["src_s"]) != n:
            swapped = c["take"] is None or tid is None             # placeholder <-> real clip
            full_end = rtime.frames(c["out_s"]) >= rtime.frames(c["src_s"])
            c.update(take=tid, src_s=rtime.secs(n))
            if swapped:
                c.update(in_s=0, out_s=rtime.secs(n))              # use the whole new source
            elif full_end:
                c["out_s"] = rtime.secs(n)                         # the end was not trimmed: follow the new length
    order = [s["id"] for s in shots]
    for i, shot in enumerate(shots):
        if shot["id"] in tl["hidden"] or any(c["shot"] == shot["id"] for c in video):
            continue
        tid = chosen_take(shot)
        at = 0
        for prev in reversed(order[:i]):
            found = [k for k, c in enumerate(video) if c["shot"] == prev]
            if found:
                at = found[-1] + 1
                break
        video.insert(at, _new_clip(shot, tid, source_frames(pid, shot, tid)))
    tl["video"] = [clean_clip(c) for c in video]
    tl["hidden"] = [s for s in tl["hidden"] if s in by_id]
    return tl
