"""otio.py — writes the timeline as OpenTimelineIO JSON (.otio), by hand (no pip package).
DaVinci Resolve opens .otio files directly (File > Import > Timeline).

    build(cut, names, facts)  ->  a dict; json.dumps() of it is the .otio file

Shape (schema names as in the OTIO documentation):
    Timeline.1 → tracks: Stack.1 → children:
        Track.1 "Video"     kind Video   Clip.1 / Gap.1 / Transition.1 in playing order (+ Marker.2 for titles)
        Track.1 "Dialogue"  kind Audio   the same clips again, for their sound
        Track.1 "Music n"   kind Audio   Gap.1 up to the start, then the song
    Clip.1 = {"source_range": TimeRange.1, "media_reference": ExternalReference.1 {"target_url": "media/…",
              "available_range": TimeRange.1}}
    times: RationalTime.1 {"rate": 24.0, "value": frames}
Clip.1 (not Clip.2) on purpose: every OTIO version reads it (newer ones upgrade it while loading).
Crossfades follow the editing-program layout of lib/nle.py: clips end to end, a Transition.1
between them with in_offset = out_offset = half the fade.
"""
import config
from lib import nle

RATE = float(config.FPS)


def rt(frames):
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": RATE, "value": float(frames)}


def tr(start, length):
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": rt(start), "duration": rt(length)}


def _base(schema, name, **more):
    d = {"OTIO_SCHEMA": schema, "name": name, "metadata": {}}
    d.update(more)
    return d


def _gap(name, length):
    return _base("Gap.1", name, source_range=tr(0, length), effects=[], markers=[])


def _clip(name, url, start, length, available, volume=None):
    c = _base("Clip.1", name, source_range=tr(start, length), effects=[], markers=[],
              media_reference=_base("ExternalReference.1", "", available_range=tr(0, available), target_url=url))
    if volume is not None and volume != 1:
        c["metadata"] = {"moviemaker": {"volume": volume}}
    return c


def _track(name, kind, children, markers=None):
    return _base("Track.1", name, kind=kind, source_range=None, effects=[], markers=markers or [], children=children)


def build(cut, names, facts):
    video, sound, marks = [], [], []
    for it in nle.spine(cut):
        seg = it["seg"]
        if it["kind"] == "transition":
            for track in (video, sound):
                track.append(_base("Transition.1", "Cross Dissolve", transition_type="SMPTE_Dissolve",
                                   in_offset=rt(it["len_f"] // 2), out_offset=rt(it["len_f"] // 2)))
        elif it["kind"] == "clip":
            name, url, src = "Shot %s" % seg["label"], names[seg["file"]], facts[seg["file"]]["frames"]
            video.append(_clip(name, url, it["src_in_f"], it["len_f"], src))
            sound.append(_clip(name, url, it["src_in_f"], it["len_f"], src, seg["volume"]) if seg["has_audio"]
                         else _gap(name + " (silent)", it["len_f"]))
        else:
            name = "Title card: " + seg["text"].split("\n")[0] if seg["kind"] == "card" else "Shot %s (not made yet)" % seg["label"]
            video.append(_gap(name, it["len_f"]))
            sound.append(_gap(name, it["len_f"]))
            marks.append(_base("Marker.2", name, color="PURPLE" if seg["kind"] == "card" else "RED",
                               marked_range=tr(it["offset_f"], it["len_f"])))
    for o in cut["overlays"]:
        marks.append(_base("Marker.2", "Title: " + o["text"].replace("\n", " / "), color="YELLOW",
                           marked_range=tr(o["start_f"], o["end_f"] - o["start_f"])))
    tracks = [_track("Video", "Video", video, marks), _track("Dialogue", "Audio", sound)]
    for i, m in enumerate(cut["music"]):
        kids = ([_gap("", m["start_f"])] if m["start_f"] else []) + [
            _clip(m["name"], names[m["file"]], m["in_f"], m["len_f"], facts[m["file"]]["frames"], m["volume"])]
        tracks.append(_track("Music %d" % (i + 1), "Audio", kids))
    return _base("Timeline.1", cut["title"], global_start_time=rt(0),
                 tracks=_base("Stack.1", "tracks", source_range=None, effects=[], markers=[], children=tracks))
