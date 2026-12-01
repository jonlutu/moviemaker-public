"""media.py — small ffmpeg / ffprobe helpers (the two tools are part of the machine, not pip packages).

    image_jpeg(path, w, h)      a picture scaled + centre-cropped to w x h, as JPEG bytes (for upload)
    image_fit_jpeg(path, edge)  a picture scaled down so its long side is at most `edge`
    voice_wav(path, seconds)    the first seconds of a voice sample as small mono WAV bytes
    probe(path)                 {"video", "audio", "pix_fmt", "width", "height", "fps", "seconds", "audio_rate"}
    make_playable(path)         make sure a clip is H.264 + AAC MP4 that phones play (re-mux / re-encode only if needed)
    poster(path, dest)          first frame as a small JPEG
    frame_count(path)           how many video frames a clip has (0 when it can not be read)
    audio_info(path)            {"format", "codec", "seconds"} of an audio file, or None when it is not audio
"""
import json
import os
import subprocess


class MediaError(Exception):
    pass


def _run(cmd, timeout=180, binary=False):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise MediaError("%s failed (%s)" % (cmd[0], type(e).__name__)) from None
    if r.returncode != 0:
        raise MediaError("%s failed: %s" % (cmd[0], r.stderr.decode("utf-8", "replace").strip()[-200:]))
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


def image_jpeg(path, width, height):
    vf = "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d" % (width, height, width, height)
    return _run(["ffmpeg", "-v", "error", "-i", path, "-vf", vf, "-frames:v", "1", "-q:v", "2",
                 "-f", "image2pipe", "-vcodec", "mjpeg", "-"], binary=True)


def image_fit_jpeg(path, edge=1344):
    vf = "scale='min(%d,iw)':'min(%d,ih)':force_original_aspect_ratio=decrease" % (edge, edge)
    return _run(["ffmpeg", "-v", "error", "-i", path, "-vf", vf, "-frames:v", "1", "-q:v", "2",
                 "-f", "image2pipe", "-vcodec", "mjpeg", "-"], binary=True)


def voice_wav(path, seconds=8):
    return _run(["ffmpeg", "-v", "error", "-i", path, "-t", str(seconds), "-ac", "1", "-ar", "32000",
                 "-c:a", "pcm_s16le", "-f", "wav", "-"], binary=True)


def probe(path):
    out = _run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path], timeout=60)
    try:
        d = json.loads(out)
    except ValueError:
        raise MediaError("ffprobe could not read the clip") from None
    info = {"video": "", "audio": "", "pix_fmt": "", "width": 0, "height": 0, "fps": 0.0, "audio_rate": 0,
            "seconds": float((d.get("format") or {}).get("duration") or 0)}
    for s in d.get("streams") or []:
        if s.get("codec_type") == "video" and not info["video"]:
            num, _, den = str(s.get("avg_frame_rate") or "0/1").partition("/")
            info.update(video=s.get("codec_name") or "", pix_fmt=s.get("pix_fmt") or "", width=int(s.get("width") or 0),
                        height=int(s.get("height") or 0), fps=round(float(num or 0) / float(den or 1), 3) if float(den or 1) else 0)
        elif s.get("codec_type") == "audio" and not info["audio"]:
            info.update(audio=s.get("codec_name") or "", audio_rate=int(s.get("sample_rate") or 0))
    return info


def _moov_first(path):
    """True when the MP4 index ('moov') sits before the data ('mdat'), so playback can start at once."""
    try:
        with open(path, "rb") as f:
            head = f.read(1 << 16)
    except OSError:
        return False
    a, b = head.find(b"moov"), head.find(b"mdat")
    return a >= 0 and (b < 0 or a < b)


def make_playable(path):
    """Make path an MP4 with H.264 (yuv420p) video and AAC audio, index first. Returns probe() of the result.

    Already fine -> untouched. Right codecs but index at the end -> re-mux (no quality loss).
    Anything else -> re-encode. Raises MediaError when the file has no video at all.
    """
    info = probe(path)
    if not info["video"] or info["seconds"] <= 0:
        raise MediaError("the engine sent back a file without video")
    video_ok = info["video"] == "h264" and info["pix_fmt"] in ("yuv420p", "yuvj420p")
    audio_ok = info["audio"] in ("aac", "")
    if video_ok and audio_ok and _moov_first(path):
        return info
    tmp = path + ".fix.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", path]
    cmd += ["-c:v", "copy"] if video_ok else ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p"]
    cmd += ["-c:a", "copy"] if audio_ok else ["-c:a", "aac", "-b:a", "192k"]
    _run(cmd + ["-movflags", "+faststart", tmp], timeout=600)
    os.replace(tmp, path)
    return probe(path)


def poster(path, dest, width=480):
    _run(["ffmpeg", "-v", "error", "-y", "-i", path, "-frames:v", "1", "-vf", "scale=%d:-2" % width, "-q:v", "4", dest])
    return dest


def frame_count(path):
    """Number of video frames written in the file's index. 0 when the file is missing or unreadable."""
    if not path or not os.path.isfile(path):
        return 0
    try:
        out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames",
                    "-of", "csv=p=0", path], timeout=30)
        return int(out.strip().split(",")[0] or 0)
    except (MediaError, ValueError):
        return 0


def audio_info(path):
    """What ffprobe says about an audio file: {"format", "codec", "seconds"}. None when there is no
    audio in it, or when it holds moving pictures (a cover picture inside an MP3 is fine)."""
    try:
        d = json.loads(_run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path], timeout=60))
    except (MediaError, ValueError):
        return None
    streams = d.get("streams") or []
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    film = [s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")]
    if not audio or film:
        return None
    fmt = d.get("format") or {}
    try:
        seconds = float(fmt.get("duration") or audio[0].get("duration") or 0)
    except ValueError:
        seconds = 0.0
    return {"format": fmt.get("format_name") or "", "codec": audio[0].get("codec_name") or "", "seconds": seconds}
