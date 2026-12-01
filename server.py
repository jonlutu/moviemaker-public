#!/usr/bin/env python3
"""Movie Maker — web server (Python standard library only).

    python3 server.py            listens on 127.0.0.1:8097 (see config.py)

This file only does routing and static files. The work lives in lib/:
    cast.py cast_ai.py      the Cast screen          projects.py     projects + settings
    script.py script_job.py story -> script          storyboard.py   shot cards
    stills.py               preview stills           video_prompt.py prompt for the video model
    llm.py studio_api.py    the local models / the Studio service        jobs.py  background jobs
    shots.py render.py shot_batch.py clips.py   the Shots step (video clips)   engines/  one file per video engine
    budget.py approval.py runpod.py s3sig.py    spending safety + Runpod       settings.py  the Settings screen
    timeline.py timeline_ops.py cut.py music.py the Edit step (the timeline)   movie_render.py fgraph.py  the final render
    exports.py package.py fcpxml.py otio.py telegram_send.py                   the Export step
To add an API call: write the function in lib/, then add ONE line to ROUTES below.
Rules enforced here: POST/PUT/DELETE need the header X-Requested-By: moviemaker and a JSON body;
ids are checked by the route patterns; files are served only from whitelisted data folders
(cast, candidates, previews, projects/<id>/stills, projects/<id>/clips/<shot>/<take>.mp4|jpg,
projects/<id>/music/<id>.<ext>, projects/<id>/exports/<stamp>-<preset>.mp4|srt and …-package.zip).
One route takes a file instead of JSON: POST …/music/upload (size-limited, checked with ffprobe).
"""
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config                                                        # noqa: E402
from lib import (cast, cast_ai, clips, exports, jobs, movie_render, music, package, projects, render,   # noqa: E402
                 runpod, script_job, settings, settings_view, shot_batch, shots, stills, store, storyboard,
                 studio_api, telegram_send, text_ai, timeline_ops)
from lib.engines import ltx_local                                    # noqa: E402

ID = r"([a-z0-9]{6,16})"          # same rule as store.ID_RE
EXPORT = r"(\d{8}-\d{6}-(?:draft|standard|high|package\.zip))"      # a finished movie or an editor package


def status(_req):
    """Small summary for the status pill in the top bar."""
    running = jobs.running()
    return {"ok": True, "jobs": [{"kind": j["kind"], "project": j["project"], "phase": j["phase"],
                                  "pct": j["pct"]} for j in running],
            "studio_busy": studio_api.queue_busy()}


def options(_req):
    return {"project": projects.options(), "cast": cast.options(), "public_url": config.PUBLIC_URL}


def project_get(req):
    p = projects.load(req.ids[0])
    if p is None:
        return 404, {"ok": False, "error": "no such project"}
    return {"ok": True, "project": projects.public(p), "jobs": jobs.latest(p["id"])}


# (method, path pattern - must match the whole path, handler). Handlers get a Request and return a dict (or (status, dict)).
ROUTES = [
    ("GET", r"/health", lambda r: {"ok": True, "app": "moviemaker"}),
    ("GET", r"/api/status", status),
    ("GET", r"/api/options", options),
    # ── cast ──
    ("GET", r"/api/cast", lambda r: cast.listing()),
    ("POST", r"/api/cast", lambda r: cast.save(r.body)),
    ("DELETE", r"/api/cast/" + ID, lambda r: cast.delete(r.ids[0])),
    ("GET", r"/api/cast/voices", lambda r: cast.voices()),
    ("POST", r"/api/cast/voice-preview", lambda r: cast.voice_preview(r.body)),
    ("POST", r"/api/cast/portraits", lambda r: cast.make_portraits(r.body)),
    ("GET", r"/api/cast/portraits", lambda r: cast.portrait_status(r.query.get("jobs", "").split(","))),
    ("POST", r"/api/cast/discard", lambda r: cast.discard(r.body.get("jobs") or [])),
    ("POST", r"/api/cast/enhance", lambda r: cast_ai.enhance(r.body)),
    ("POST", r"/api/cast/surprise", lambda r: cast_ai.surprise(r.body)),
    # ── projects ──
    ("GET", r"/api/projects", lambda r: projects.listing()),
    ("POST", r"/api/projects", lambda r: projects.create(r.body)),
    ("GET", r"/api/projects/" + ID, project_get),
    ("PUT", r"/api/projects/" + ID, lambda r: projects.update(r.ids[0], r.body)),
    ("DELETE", r"/api/projects/" + ID, lambda r: projects.delete(r.ids[0])),
    ("POST", r"/api/projects/" + ID + r"/duplicate", lambda r: projects.duplicate(r.ids[0])),
    # ── story -> script ──
    ("POST", r"/api/projects/" + ID + r"/script", lambda r: script_job.start(r.ids[0])),
    ("GET", r"/api/projects/" + ID + r"/jobs", lambda r: {"jobs": jobs.latest(r.ids[0])}),
    ("POST", r"/api/jobs/" + ID + r"/cancel", lambda r: jobs.cancel(r.ids[0])),
    ("POST", r"/api/ai/text", lambda r: text_ai.assist(r.body)),
    # ── storyboard ──
    ("POST", r"/api/projects/" + ID + r"/shots", lambda r: storyboard.add_shot(r.ids[0], r.body)),
    ("PUT", r"/api/projects/" + ID + r"/shots/" + ID, lambda r: storyboard.update_shot(r.ids[0], r.ids[1], r.body)),
    ("DELETE", r"/api/projects/" + ID + r"/shots/" + ID, lambda r: storyboard.delete_shot(r.ids[0], r.ids[1])),
    ("POST", r"/api/projects/" + ID + r"/shots/" + ID + r"/duplicate",
     lambda r: storyboard.duplicate_shot(r.ids[0], r.ids[1])),
    ("POST", r"/api/projects/" + ID + r"/shots/" + ID + r"/move",
     lambda r: storyboard.move_shot(r.ids[0], r.ids[1], r.body)),
    ("POST", r"/api/projects/" + ID + r"/shots/" + ID + r"/rewrite",
     lambda r: storyboard.rewrite_shot(r.ids[0], r.ids[1], r.body)),
    ("POST", r"/api/projects/" + ID + r"/scenes", lambda r: storyboard.add_scene(r.ids[0], r.body)),
    ("PUT", r"/api/projects/" + ID + r"/scenes/" + ID,
     lambda r: storyboard.update_scene(r.ids[0], r.ids[1], r.body)),
    ("DELETE", r"/api/projects/" + ID + r"/scenes/" + ID, lambda r: storyboard.delete_scene(r.ids[0], r.ids[1])),
    ("POST", r"/api/projects/" + ID + r"/stills", lambda r: stills.start(r.ids[0], r.body)),
    # ── shots (phase 2): view, options, prompt, takes ──
    ("GET", r"/api/projects/" + ID + r"/shotsview", lambda r: shots.view(r.ids[0], r.query.get("engine"))),
    ("PUT", r"/api/projects/" + ID + r"/shotopts", lambda r: shots.set_project_opts(r.ids[0], r.body)),
    ("PUT", r"/api/projects/" + ID + r"/shots/" + ID + r"/opts", lambda r: shots.set_shot_opts(r.ids[0], r.ids[1], r.body)),
    ("PUT", r"/api/projects/" + ID + r"/shots/" + ID + r"/prompt", lambda r: shots.pin(r.ids[0], r.ids[1], r.body)),
    ("POST", r"/api/projects/" + ID + r"/shots/" + ID + r"/polish", lambda r: shots.polish_now(r.ids[0], r.ids[1], r.body)),
    ("POST", r"/api/projects/" + ID + r"/shots/" + ID + r"/takes/" + ID + r"/choose",
     lambda r: clips.choose(r.ids[0], r.ids[1], r.ids[2])),
    ("DELETE", r"/api/projects/" + ID + r"/shots/" + ID + r"/takes/" + ID,
     lambda r: clips.delete_take(r.ids[0], r.ids[1], r.ids[2])),
    # ── shots: estimate -> request (-> approval code) -> confirm ──
    ("POST", r"/api/projects/" + ID + r"/render/estimate", lambda r: render.estimate(r.ids[0], r.body)),
    ("POST", r"/api/projects/" + ID + r"/render/request", lambda r: render.request(r.ids[0], r.body)),
    ("POST", r"/api/projects/" + ID + r"/render/confirm", lambda r: render.confirm(r.ids[0], r.body)),
    # ── edit (phase 3): the timeline ──
    ("GET", r"/api/projects/" + ID + r"/timeline", lambda r: timeline_ops.view(r.ids[0])),
    ("POST", r"/api/projects/" + ID + r"/timeline", lambda r: timeline_ops.apply(r.ids[0], r.body)),
    ("GET", r"/api/music/library", lambda r: music.library()),
    # ── export (phase 3): render, exports, sharing, editor package ──
    ("POST", r"/api/projects/" + ID + r"/movie/render", lambda r: movie_render.start(r.ids[0], r.body)),
    ("GET", r"/api/projects/" + ID + r"/exports", lambda r: exports.listing(r.ids[0])),
    ("DELETE", r"/api/projects/" + ID + r"/exports/" + EXPORT, lambda r: exports.delete(r.ids[0], r.ids[1])),
    ("POST", r"/api/projects/" + ID + r"/exports/" + EXPORT + r"/studio", lambda r: exports.publish_studio(r.ids[0], r.ids[1])),
    ("POST", r"/api/projects/" + ID + r"/exports/" + EXPORT + r"/telegram", lambda r: telegram_send.start(r.ids[0], r.ids[1])),
    ("POST", r"/api/projects/" + ID + r"/package", lambda r: package.start(r.ids[0])),
    ("GET", r"/api/projects/" + ID + r"/subtitles", lambda r: {"ok": True, "srt": exports.srt_now(r.ids[0]) or ""}),
    # ── settings ──
    ("GET", r"/api/settings", lambda r: settings_view.overview()),
    ("PUT", r"/api/settings", lambda r: settings.update(r.body)),
    ("GET", r"/api/settings/runpod", lambda r: settings_view.runpod_status()),
]
ROUTES = [(m, re.compile(pat), fn) for m, pat, fn in ROUTES]

STATIC_RE = re.compile(r"/static/([a-z0-9_-]+\.(css|js|svg|png|json))")
FILE_RE = re.compile(r"/files/(cast|candidates|previews)/([a-z0-9]+\.(png|wav))")
STILL_RE = re.compile(r"/files/projects/" + ID + r"/stills/" + ID + r"\.png")
CLIP_RE = re.compile(r"/files/projects/" + ID + r"/clips/" + ID + r"/" + ID + r"\.(mp4|jpg)")
MUSIC_RE = re.compile(r"/files/projects/" + ID + r"/music/([a-z0-9]{6,16}\.(?:mp3|wav|flac|ogg|m4a))")
EXPORT_RE = re.compile(r"/files/projects/" + ID + r"/exports/((?:\d{8}-\d{6}-(?:draft|standard|high|package)|preview)\.(?:mp4|srt|zip))")
UPLOAD_RE = re.compile(r"/api/projects/" + ID + r"/music/upload")
RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)\Z")
CTYPES = {"css": "text/css; charset=utf-8", "js": "application/javascript; charset=utf-8",
          "svg": "image/svg+xml", "png": "image/png", "json": "application/json", "wav": "audio/wav",
          "html": "text/html; charset=utf-8", "mp4": "video/mp4", "jpg": "image/jpeg"}
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")


class Request:
    def __init__(self, ids, query, body):
        self.ids, self.query, self.body = ids, query, body


def static_version():
    """Changes whenever a static file changes, so browsers fetch the new one."""
    return str(max(int(os.path.getmtime(os.path.join(config.STATIC, f))) for f in os.listdir(config.STATIC)))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MovieMaker"

    def log_message(self, *a):
        pass

    # ── replies ──
    def send_bytes(self, code, data, ctype, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, code, obj):
        self.send_bytes(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def send_file(self, path, cache):
        if not path or not os.path.isfile(path):
            return self.send_json(404, {"ok": False, "error": "not found"})
        with open(path, "rb") as f:
            self.send_bytes(200, f.read(), CTYPES[path.rsplit(".", 1)[-1]], cache)

    def send_video(self, path, cache, ctype=CTYPES["mp4"], download=None):
        """Like send_file, but answers "Range: bytes=a-b" requests - phones need that to play and seek video.
        Also used for music, exports and packages (never loads the whole file into memory)."""
        if not path or not os.path.isfile(path):
            return self.send_json(404, {"ok": False, "error": "not found"})
        size = os.path.getsize(path)
        m = RANGE_RE.match(self.headers.get("Range") or "")
        start, end = 0, size - 1
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                return self.end_headers()
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", ctype)
        if download:
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % download)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if m:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 18, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except OSError:                                  # the browser stopped listening (normal when seeking)
                    return
                left -= len(chunk)

    # ── GET: pages, static files, data files, read-only API ──
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            with open(os.path.join(config.STATIC, "index.html"), encoding="utf-8") as f:
                page = f.read().replace("__V__", static_version())
            return self.send_bytes(200, page.encode(), CTYPES["html"])
        m = STATIC_RE.fullmatch(path)
        if m:
            return self.send_file(os.path.join(config.STATIC, m.group(1)), "no-cache")
        m = FILE_RE.fullmatch(path)
        if m:
            return self.send_file(store.file_path(m.group(1), m.group(2)), "private, max-age=3600")
        m = STILL_RE.fullmatch(path)
        if m:
            return self.send_file(store.still_path(m.group(1), m.group(2)), "private, max-age=3600")
        m = CLIP_RE.fullmatch(path)
        if m:
            clip = store.clip_path(m.group(1), m.group(2), m.group(3), m.group(4))
            send = self.send_video if m.group(4) == "mp4" else self.send_file
            return send(clip, "private, max-age=3600")
        if path == "/api/music/listen":                           # hear a song of Studio's library before adding it
            rel = parse_qs(urlsplit(self.path).query).get("file", [""])[0]
            ext = rel.rsplit(".", 1)[-1].lower()
            song = music.studio_file(rel) if ext in store.MUSIC_EXTS else None
            return self.send_video(song, "private, max-age=600", store.MUSIC_EXTS.get(ext, ""))
        m = MUSIC_RE.fullmatch(path)
        if m:
            return self.send_video(store.music_path(m.group(1), m.group(2)), "private, max-age=3600",
                                   store.MUSIC_EXTS[m.group(2).rsplit(".", 1)[-1]])
        m = EXPORT_RE.fullmatch(path)
        if m:
            name = m.group(2)
            download = name if "dl=1" in urlsplit(self.path).query or name.endswith(".zip") else None
            return self.send_video(store.export_path(m.group(1), name), "private, no-cache",
                                   store.EXPORT_EXTS[name.rsplit(".", 1)[-1]], download)
        self.route("GET", path, {})

    do_HEAD = do_GET

    def upload(self, pid, length):
        """POST …/music/upload?name=song.mp3 with the file as the body: stream it to disk, then let lib/music.py judge it."""
        if self.headers.get(config.CSRF_HEADER) != config.CSRF_VALUE or not 0 < length <= config.MUSIC_MAX_BYTES \
                or projects.load(pid) is None:
            self.close_connection = True                         # the body is not read: drop the connection
            if self.headers.get(config.CSRF_HEADER) != config.CSRF_VALUE:
                return self.send_json(403, {"ok": False, "error": "missing X-Requested-By header"})
            return self.send_json(413 if length else 400, {"ok": False, "error": "choose an audio file of at most %d MB"
                                                           % (config.MUSIC_MAX_BYTES // 1048576)})
        tmp = os.path.join(store.project_dir(pid), "music", store.new_id(12) + ".upload")
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        left = length
        with open(tmp, "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(1 << 18, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            store.remove(tmp)
            return self.send_json(400, {"ok": False, "error": "the upload was cut off - try again"})
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        self.send_json(200, music.save_upload(pid, query.get("name"), tmp))

    # ── POST / PUT / DELETE: need the X-Requested-By header and a JSON body ──
    def do_POST(self):
        self.mutate("POST")

    def do_PUT(self):
        self.mutate("PUT")

    def do_DELETE(self):
        self.mutate("DELETE")

    def mutate(self, method):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        m = UPLOAD_RE.fullmatch(urlsplit(self.path).path) if method == "POST" else None
        if m:
            return self.upload(m.group(1), length)
        if length < 0 or length > config.MAX_BODY:
            self.close_connection = True
            return self.send_json(413, {"ok": False, "error": "request too large"})
        raw = self.rfile.read(length) if length else b""
        if self.headers.get(config.CSRF_HEADER) != config.CSRF_VALUE:
            return self.send_json(403, {"ok": False, "error": "missing X-Requested-By header"})
        body = {}
        if raw or method != "DELETE":
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self.send_json(415, {"ok": False, "error": "send JSON (Content-Type: application/json)"})
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = None
            if not isinstance(body, dict):
                return self.send_json(400, {"ok": False, "error": "the body must be a JSON object"})
        self.route(method, urlsplit(self.path).path, body)

    def route(self, method, path, body):
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        known_path = False
        for m, pattern, fn in ROUTES:
            match = pattern.fullmatch(path)
            if not match:
                continue
            known_path = True
            if m != method:
                continue
            try:
                out = fn(Request(match.groups(), query, body))
            except Exception as e:                               # never leak a traceback to the browser
                sys.stderr.write("error in %s %s: %r\n" % (method, path, e))
                return self.send_json(500, {"ok": False, "error": "something went wrong: %s" % str(e)[:200]})
            code, obj = out if isinstance(out, tuple) else (200, out)
            return self.send_json(code, obj)
        self.send_json(405 if known_path else 404, {"ok": False, "error": "not found"})


def startup_checks():
    """Clean up after a run that died mid-batch. Runs in the background so the server starts at once."""
    shot_batch.recover()                    # batches that were running are marked interrupted (paid jobs cancelled)
    if not runpod.startup_restore():        # a leftover guard file = the idle timeout is still raised: put it back
        sys.stderr.write("WARNING: could not restore the Runpod idle timeout - check the Settings screen\n")
    ltx_local.startup_cleanup()             # never leave our LTX test ComfyUI (port 8198) running


def main():
    for sub in ("cast", "candidates", "previews", "projects"):
        os.makedirs(store.data_path(sub), exist_ok=True)
    threading.Thread(target=startup_checks, name="startup-checks", daemon=True).start()
    srv = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    srv.daemon_threads = True
    print("Movie Maker on http://%s:%d" % (config.HOST, config.PORT), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
