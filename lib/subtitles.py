"""subtitles.py — subtitles made from the dialogue on the shot cards.

What is shown: a line's "subtitle" (its English meaning, written on the card) when it has one, else the
line itself - shown(). There is no speech recognition here: a clip's lines are spread over the clip in
the order they are written, each line getting time in proportion to how long it takes to SAY (words,
or characters for Japanese / Chinese / Korean - lib/speech.py); the first line starts a quarter second
in, the last one ends a quarter second before the clip ends. When a clip is trimmed or split, only the
part of each line that is still inside the used range is shown.

    shown(dialogue entry) -> the text the screen shows for one line
    cues(segments)   -> [{"start_f", "end_f", "text"}]  in movie frames (segments come from lib/cut.py)
    srt_text(cues)   -> the text of a .srt file
    wrap(text, n)    -> lines of at most n characters (used when text is drawn into the picture);
                        Japanese / Chinese / Korean characters are twice as wide and may break anywhere
"""
import textwrap
import unicodedata

import config
from lib import rtime, speech

LEAD_F = 6          # frames before the first line / after the last line
MIN_CUE_F = 8       # a cue shorter than this (1/3 s) is dropped


def shown(entry):
    """The subtitle of one dialogue entry: its "subtitle" when written, else the spoken line."""
    return str(entry.get("subtitle") or "").strip() or str(entry.get("line") or "").strip()


def source_cues(lines, src_f, spoken=None):
    """[(start, end, text)] in frames of the SOURCE clip. spoken: the words that are said, one per line
    (they decide how long each subtitle stays; without them the shown text does)."""
    pairs = list(zip(lines, spoken if spoken and len(spoken) == len(lines) else lines))
    pairs = [(str(x).strip(), str(y or x).strip()) for x, y in pairs if str(x).strip()]
    lines = [x for x, _y in pairs]
    if not lines:
        return []
    lead = LEAD_F if src_f > 4 * LEAD_F else 0
    usable = max(1, src_f - 2 * lead)
    words = [max(1, _weight(y)) for _x, y in pairs]
    out, done = [], 0
    for text, w in zip(lines, words):
        a = lead + usable * done // sum(words)
        done += w
        out.append((a, lead + usable * done // sum(words), text))
    return out


def cues(segments):
    out = []
    for seg in segments:
        if seg["kind"] == "card":
            continue
        for a, b, text in source_cues(seg.get("dialogue") or [], seg["src_f"], seg.get("spoken")):
            a, b = max(a, seg["in_f"]), min(b, seg["out_f"])
            start, end = seg["start_f"] + a - seg["in_f"], seg["start_f"] + b - seg["in_f"]
            if out and start < out[-1]["end_f"]:
                start = out[-1]["end_f"]                      # crossfades overlap: never two cues at once
            if end - start >= MIN_CUE_F:
                out.append({"start_f": start, "end_f": end, "text": text})
    return out


def srt_text(cue_list):
    return "".join("%d\n%s --> %s\n%s\n\n" % (i + 1, rtime.srt(c["start_f"]), rtime.srt(c["end_f"]), c["text"])
                   for i, c in enumerate(cue_list))


def _weight(text):
    """Time share of a line: its words - or, for text without spaces, its characters as words."""
    count, unit, rate = speech.measure([text])
    return count if unit == "words" else int(round(count / rate * config.WORDS_PER_SECOND))


_NO_START = "、。，．！？」』）〕】・ー…,.!?)"          # a line never starts with one of these


def _wide(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _wrap_cjk(line, width):
    out, cur, used = [], "", 0
    for ch in line:
        w = _wide(ch)
        if cur and used + w > width and ch not in _NO_START:
            out.append(cur.strip())
            cur, used = "", 0
        cur, used = cur + ch, used + w
    return [x for x in out + [cur.strip()] if x]


def wrap(text, width):
    out = []
    for line in str(text or "").split("\n"):
        out += (_wrap_cjk(line, max(4, width)) if speech.has_cjk(line) else textwrap.wrap(line, max(4, width))) or []
    return out
