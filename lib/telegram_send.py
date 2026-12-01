"""telegram_send.py — "Send to Telegram": the Telegram bot sends a finished movie to the user.

    start(pid, name)   -> a background job (kind "send")

Telegram bots may upload at most 50 MB, so a bigger movie is first re-encoded to a smaller copy
(about 45 MB, at most 720 px on the short side) - the export itself is never changed.
The request is a plain HTTPS form upload built by hand (no pip package): sendVideo with
supports_streaming so it plays while it loads.
The bot token is read from config.TELEGRAM_SHARE["token_file"]; it is never logged, never put in
an error message (errors only quote what Telegram answered), and never sent anywhere but Telegram.
"""
import json
import os
import re
import subprocess
import urllib.error
import urllib.request

import config
from lib import exports, jobs, store

TOKEN_RE = re.compile(r"\A\d{5,}:[A-Za-z0-9_-]{20,}\Z")
urlopen = urllib.request.urlopen          # the tests replace this


class SendError(Exception):
    pass


def read_token():
    try:
        with open(os.path.expanduser(config.TELEGRAM_SHARE["token_file"])) as f:
            token = f.read().strip()
    except OSError:
        raise SendError("the Telegram bot token file is missing") from None
    if not TOKEN_RE.match(token):
        raise SendError("the Telegram bot token file does not look right")
    return token


def shrink_command(src, dest, seconds, width, height):
    """ffmpeg arguments for a copy that fits under Telegram's limit."""
    kbit = max(300, int(45 * 8 * 1024 / max(1.0, seconds)) - 128)          # 45 MB spread over the length
    scale = "scale=-2:720" if width >= height else "scale=720:-2"
    cmd = ["nice", "-n", str(config.RENDER_NICE), "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", src]
    if min(width, height) > 720:
        cmd += ["-vf", scale]
    return cmd + ["-c:v", "libx264", "-preset", "medium", "-b:v", "%dk" % kbit, "-maxrate", "%dk" % kbit,
                  "-bufsize", "%dk" % (2 * kbit), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                  "-movflags", "+faststart", dest]


def build_request(token, chat, path, caption, width, height, seconds):
    """The sendVideo upload as a urllib Request (multipart/form-data)."""
    boundary = "----moviemaker" + os.urandom(12).hex()
    fields = {"chat_id": chat, "caption": caption[:1000], "supports_streaming": "true",
              "width": str(width), "height": str(height), "duration": str(int(round(seconds)))}
    body = b""
    for k, v in fields.items():
        body += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode()
    with open(path, "rb") as f:
        data = f.read()
    body += ("--%s\r\nContent-Disposition: form-data; name=\"video\"; filename=\"movie.mp4\"\r\n"
             "Content-Type: video/mp4\r\n\r\n" % boundary).encode() + data + ("\r\n--%s--\r\n" % boundary).encode()
    return urllib.request.Request("%s/bot%s/sendVideo" % (config.TELEGRAM_SHARE["api"], token), data=body, method="POST",
                                  headers={"Content-Type": "multipart/form-data; boundary=" + boundary,
                                           "Content-Length": str(len(body))})


def deliver(req):
    """Send the request. Raises SendError with Telegram's own words (never the address, which holds the token)."""
    try:
        with urlopen(req, timeout=600) as r:
            answer = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            said = json.load(e).get("description")
        except (ValueError, OSError):
            said = None
        e.close()
        raise SendError("Telegram refused the video: %s" % (said or "error %s" % e.code)) from None
    except (OSError, ValueError) as e:
        raise SendError("could not reach Telegram (%s)" % type(e).__name__) from None
    if not answer.get("ok"):
        raise SendError("Telegram refused the video: %s" % answer.get("description"))
    return answer


def send(job, pid, name):
    rec, path = exports.record(pid, name)
    if not rec:
        raise SendError("that export no longer exists")
    token = read_token()
    small = None
    try:
        if os.path.getsize(path) > config.TELEGRAM_SHARE["max_bytes"]:
            job.set(phase="making a smaller copy for Telegram", pct=10)
            small = store.export_path(pid, name + ".mp4") + ".telegram.mp4"
            r = subprocess.run(shrink_command(path, small, rec["seconds"], rec["width"], rec["height"]), capture_output=True)
            if r.returncode != 0 or os.path.getsize(small) > config.TELEGRAM_SHARE["max_bytes"]:
                raise SendError("could not make a copy small enough for Telegram (50 MB limit)")
            path = small
        if job.stop:
            return None
        job.set(phase="sending to Telegram", pct=60)
        caption = "%s - made with Movie Maker (AI-generated)" % rec.get("title", "Movie")
        deliver(build_request(token, config.TELEGRAM_SHARE["chat"], path, caption, rec["width"], rec["height"], rec["seconds"]))
    finally:
        if small:
            store.remove(small)
    return {"sent": name, "smaller_copy": bool(small)}


def start(pid, name):
    rec, _path = exports.record(pid, name)
    if not rec:
        return {"ok": False, "error": "that export no longer exists"}
    return {"ok": True, "job": jobs.start("send", pid, lambda job: send(job, pid, name), title="send to Telegram")}
