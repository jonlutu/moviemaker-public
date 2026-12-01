"""rtime.py — time maths for the timeline. Everything is counted in WHOLE FRAMES of 1/24 second,
so two programs can never disagree by a rounding error.

    frames(1.5)      -> 36            seconds (any number) -> nearest frame
    secs(36)         -> 1.5           frames -> seconds (for JSON and for showing)
    snap(1.51)       -> 1.5           seconds moved onto the nearest frame
    samples(36)      -> 72000         frames -> audio samples at 48 kHz (2000 per frame, always exact)
    fcp(36)          -> "3600/2400s"  the rational time Final Cut Pro wants (frame = 100/2400 s)
    from_fcp("3600/2400s") -> 36      and back (used by the tests)
    srt(36)          -> "00:00:01,500"
    clock(36)        -> "0:01.12"     minutes:seconds.frames, for people
"""
import config

FPS = config.FPS
AUDIO_RATE = 48000
SAMPLES_PER_FRAME = AUDIO_RATE // FPS          # 2000
FCP_SCALE = 2400                               # Final Cut's timescale for 24 fps
FCP_FRAME = "100/2400s"


def frames(seconds):
    try:
        return int(round(float(seconds or 0) * FPS))
    except (TypeError, ValueError):
        return 0


def secs(f):
    return round(f / FPS, 4)


def snap(seconds):
    return secs(frames(seconds))


def samples(f):
    return f * SAMPLES_PER_FRAME


def fcp(f):
    return "0s" if f == 0 else "%d/%ds" % (f * (FCP_SCALE // FPS), FCP_SCALE)


def from_fcp(text):
    """'3600/2400s' or '5s' -> frames. Raises ValueError when the time is not on a frame."""
    t = str(text).strip()
    if not t.endswith("s"):
        raise ValueError("an FCPXML time ends with s: %r" % text)
    num, _, den = t[:-1].partition("/")
    n, d = int(num), int(den or 1)
    if (n * FPS) % d:
        raise ValueError("%r is not on a frame boundary" % text)
    return n * FPS // d


def srt(f):
    ms = (f * 1000 + FPS // 2) // FPS
    return "%02d:%02d:%02d,%03d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60, ms % 1000)


def clock(f):
    return "%d:%02d.%02d" % (f // FPS // 60, f // FPS % 60, f % FPS)
