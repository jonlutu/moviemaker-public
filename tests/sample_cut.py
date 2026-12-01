"""A small hand-made timeline + project used by several test files (no files on disk needed)."""
from lib import timeline

PID = "p0000001"


def project(takes=(True, True, False)):
    """One scene, three 5-second shots; shots whose flag is True have a chosen take of 124 frames."""
    shots = []
    for i, has in enumerate(takes):
        shots.append({"id": "shot000%d" % (i + 1), "n": i + 1, "duration_s": 5, "action": "Action %d." % (i + 1),
                      "dialogue": [{"speaker": "narrator", "line": "Line one of shot %d." % (i + 1)},
                                   {"speaker": "narrator", "line": "And a second, longer line for it."}] if i < 2 else [],
                      "takes": [{"id": "take000%d" % (i + 1), "n": 1, "seconds": 5.17, "size": [768, 1344], "has_audio": True}] if has else [],
                      "chosen": "take000%d" % (i + 1) if has else None})
    return {"id": PID, "title": "Demo & Co: \"Test\"", "aspect": "9:16",
            "scenes": [{"id": "scene001", "n": 1, "heading": "EXT. DOCK", "shots": shots}]}


def clip(n, **kw):
    """A cut segment the way lib/cut.py makes it (a real clip with sound)."""
    seg = {"kind": "clip", "id": "clip000%d" % n, "shot": "shot000%d" % n, "take": "take000%d" % n, "label": "1.%d" % n,
           "file": "/clips/%d.mp4" % n, "still": None, "size": [768, 1344], "has_audio": True, "in_f": 0, "out_f": 124,
           "len_f": 124, "src_f": 124, "volume": 1.0, "fade_in_f": 0, "fade_out_f": 0, "join": "cut", "join_f": 0,
           "dialogue": ["Hello there."], "action": "Action."}
    seg.update(kw)
    seg["len_f"] = seg["out_f"] - seg["in_f"]
    return seg


def timeline_of(*clips, **more):
    tl = timeline.empty()
    tl["video"] = list(clips)
    tl.update(more)
    return timeline.clean(tl)


CARD = {"kind": "card", "id": "card0001", "len_f": 48, "text": "The Demo", "position": "center", "size_key": "l",
        "fade_in_f": 12, "fade_out_f": 12, "join": "cut", "join_f": 0, "in_f": 0, "out_f": 48, "src_f": 48}
FACTS = {"/clips/1.mp4": {"frames": 124, "width": 768, "height": 1344, "has_audio": True, "audio_rate": 32000},
         "/clips/2.mp4": {"frames": 124, "width": 544, "height": 960, "has_audio": True, "audio_rate": 32000},
         "/music/a.mp3": {"frames": 2400, "has_audio": True, "audio_rate": 44100}}


def small_cut(segs=None, **more):
    """A finished cut dict: title card, clip 1 --crossfade--> clip 2 (trimmed, half volume), one song, one overlay."""
    from lib import cut, subtitles
    segs = segs or [dict(CARD), clip(1, join="crossfade", join_f=12),
                    clip(2, in_f=24, out_f=96, volume=0.5, size=[544, 960], fade_out_f=6)]
    total = cut.layout(segs)
    c = {"pid": PID, "title": "Demo & Co: \"Test\"", "aspect": "9:16", "fps": 24, "total_f": total, "burn": True, "segments": segs,
         "music": [{"id": "music001", "file": "/music/a.mp3", "name": "Song <1>", "start_f": 48, "in_f": 0, "out_f": 120,
                    "len_f": 120, "src_f": 2400, "volume": 0.5, "fade_in_f": 0, "fade_out_f": 24, "duck": True}],
         "overlays": [{"id": "title002", "text": "Sample, 6 pm", "start_f": 60, "end_f": 108, "position": "lower", "size_key": "m"}],
         "cues": subtitles.cues(segs)}
    c.update(more)
    return c
