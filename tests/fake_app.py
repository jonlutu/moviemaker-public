"""fake_app.py — a tiny stand-in for the Movie Maker app, for tests/test_mcp.py.

It answers the HTTP calls the MCP tools make, from memory only (no files, no network), and
records every request in `calls` so a test can prove what was (and was not) asked.
The right approval code is CODE; like the real app in test mode it also puts the code into
its answer as "test_code" - the MCP must never hand that on.
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

CODE = "424242"


class FakeApp:
    def __init__(self):
        self.calls = []                       # (method, path, body)
        self.cast = [{"id": "aaaaaaaa01", "name": "Jordan Lee", "age": "a woman in her thirties", "look": "short dark hair",
                      "outfit": "blue raincoat", "voice": {"name": "Voice A"}}]
        self.projects = {}
        self.jobs = {}                        # pid -> {kind: job}
        self.polls = 0
        self.paid_ok, self.tries, self.approval, self.batches = True, 0, None, []
        self.timeline = {"video": [], "music": [], "titles": [], "hidden": [], "settings": {"burn_subtitles": False}}
        self.exports = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def asked(self, method=None, part=""):
        return [c for c in self.calls if (method is None or c[0] == method) and part in c[1]]

    # ── data ──
    def add_project(self, pid, title, shots=0):
        scenes = []
        if shots:
            scenes = [{"id": "scene001", "n": 1, "heading": "EXT. DOCK - DAWN", "wardrobe": "", "shots": [
                {"id": "shot%04d" % (i + 1), "n": i + 1, "duration_s": 5, "shot_type": "medium", "camera_move": "static",
                 "lighting": "dawn", "characters": ["aaaaaaaa01"], "action": "Jordan looks at the sea. " * 12,
                 "dialogue": [{"speaker": "aaaaaaaa01", "line": "The demo comes back at six."}], "sound": "waves", "wardrobe": "",
                 "still": None, "takes": [], "words": 6, "max_words": 12, "still_stale": False, "video_prompt": "x" * 900}
                for i in range(shots)]}]
        self.projects[pid] = {"id": pid, "title": title, "story": "A story.", "target_s": 30, "aspect": "9:16", "cast": ["aaaaaaaa01"],
                              "script": {"by": "fast", "logline": "A woman and the sea."} if shots else None, "scenes": scenes,
                              "engines": {"script": "careful", "shots": "h3-runpod"}}
        return self.projects[pid]

    def public(self, p):
        shots = [s for sc in p["scenes"] for s in sc["shots"]]
        return dict(p, totals={"scenes": len(p["scenes"]), "shots": len(shots), "seconds": sum(s["duration_s"] for s in shots),
                               "stills": sum(1 for s in shots if s["still"])})

    def job(self, pid, kind, result=None, after=1):
        self.jobs.setdefault(pid, {})[kind] = {"id": "job%s" % kind, "kind": kind, "status": "running", "pct": 10, "phase": "working",
                                               "result": result, "error": None, "_left": after}
        return {k: v for k, v in self.jobs[pid][kind].items() if k != "_left"}

    # ── routes ──
    def route(self, method, path, query, body):
        m = re.fullmatch(r"/api/projects/([a-z0-9]+)(/.*)?", path)
        pid, rest = (m.group(1), m.group(2) or "") if m else (None, "")
        if path == "/api/options":
            return {"project": {"genres": ["Drama", "Comedy"], "moods": ["Warm", "Tense"]}, "public_url": "https://movie.example/"}
        if path == "/api/cast" and method == "GET":
            return {"items": self.cast}
        if path == "/api/cast/voices":
            return {"voices": [{"id": "mine:real", "group": "My voices", "pitch": ""}, {"id": "free:high", "group": "Free voices", "pitch": "higher"},
                               {"id": "free:low", "group": "Free voices", "pitch": "lower"}]}
        if path == "/api/cast/portraits" and method == "POST":
            if "child" in json.dumps(body).lower():
                return {"ok": False, "error": "all characters must be adults"}
            return {"ok": True, "prompt": "p", "jobs": [{"id": "pj1"}, {"id": "pj2"}, {"id": "pj3"}]}
        if path == "/api/cast/portraits":
            self.polls += 1
            done = {"pj2": 2, "pj1": 3, "pj3": 99}
            return {"jobs": [{"id": j, "status": "done" if self.polls >= done[j] else "queued"} for j in query["jobs"][0].split(",")]}
        if path == "/api/cast/discard":
            return {"ok": True, "removed": body.get("jobs")}
        if path == "/api/cast" and method == "POST":
            item = dict(body, id="bbbbbbbb02", age="a man in his forties", voice={"name": body.get("voice")})
            self.cast.append(item)
            return {"ok": True, "item": item}
        if path == "/api/projects" and method == "GET":
            return {"items": [{"id": p["id"], "title": p["title"], "seconds": 30, "updated": "2026-11-06T10:00:00"} for p in self.projects.values()]}
        if path == "/api/projects" and method == "POST":
            p = self.add_project("cccccccc03", body["title"])
            p.update({k: body[k] for k in ("target_s", "aspect", "cast", "story") if k in body})
            return {"ok": True, "project": self.public(p)}
        if path == "/api/music/library":
            return {"ok": True, "items": [{"file": "audio/rain.mp3", "title": "Rain on the dock", "seconds": 90}]}
        p = self.projects.get(pid)
        if p is None:
            return 404, {"ok": False, "error": "no such project"}
        jobs = self.jobs.setdefault(pid, {})
        if rest == "" and method == "GET":
            return {"ok": True, "project": self.public(p), "jobs": {k: {a: b for a, b in j.items() if a != "_left"} for k, j in jobs.items()}}
        if rest == "" and method == "PUT":
            p["engines"].update(body.get("engines") or {})
            return {"ok": True, "project": self.public(p)}
        if rest == "/jobs":
            for j in jobs.values():
                if j["status"] == "running":
                    j["_left"] -= 1
                    if j["_left"] <= 0:
                        j.update(status="done", pct=100)
            return {"jobs": {k: {a: b for a, b in j.items() if a != "_left"} for k, j in jobs.items()}}
        if rest == "/script":
            p["scenes"] = self.add_project("tmp", "tmp", 3)["scenes"]
            self.projects.pop("tmp")
            p["script"] = {"by": "fast", "logline": "x"}
            return {"ok": True, "job": self.job(pid, "script", {"by": "fast", "by_label": "Fast", "fallback": False, "notes": [], "shots": 3, "total_s": 15},
                                                 after=body.get("_after", 2))}
        m = re.fullmatch(r"/shots/([a-z0-9]+)", rest)
        if m and method == "PUT":
            shot = next(s for sc in p["scenes"] for s in sc["shots"] if s["id"] == m.group(1))
            shot.update(body)
            shot["words"] = sum(len(d["line"].split()) for d in shot["dialogue"])
            return {"ok": True, "project": self.public(p)}
        m = re.fullmatch(r"/scenes/([a-z0-9]+)", rest)
        if m and method == "PUT":
            next(sc for sc in p["scenes"] if sc["id"] == m.group(1)).update(body)
            return {"ok": True, "project": self.public(p)}
        if rest == "/stills":
            return {"ok": True, "job": self.job(pid, "stills", {"done": ["shot0001"], "failed": [], "total": 1, "cancelled": False})}
        if rest == "/shotopts":
            return {"ok": True}
        if rest == "/render/estimate":
            paid = (body.get("engine") or "h3-runpod") == "h3-runpod"
            ok = self.paid_ok or not paid
            return {"ok": True, "engine": body.get("engine") or "h3-runpod", "paid": paid, "shots": 3, "takes_per_shot": 1,
                    "estimate": {"usd": 0.42 if paid else 0, "seconds": 400, "takes": 3, "video_s": 15.5},
                    "check": {"ok": ok, "paid": paid, "needs_code": paid, "balance": 12.5, "month_spent": 2.13, "month_budget": 25.0,
                              "problems": [] if ok else [{"code": "budget", "text": "This would pass your monthly budget."}]},
                    "fallback": None if ok else "ltx-draft"}
        if rest == "/render/request":
            est = {"usd": 0.42, "seconds": 400, "takes": 3, "video_s": 15.5}
            if (body.get("engine") or "h3-runpod") != "h3-runpod":
                self.batches.append(body)
                return {"ok": True, "started": True, "needs_code": False, "job": self.job(pid, "shots"), "estimate": dict(est, usd=0)}
            if not self.paid_ok:
                return {"ok": False, "error": "This would pass your monthly budget.", "fallback": "ltx-draft"}
            self.approval, self.tries = "ab12cd34", 0
            return {"ok": True, "id": self.approval, "valid_s": 900, "needs_code": True, "approval": self.approval, "estimate": est,
                    "check": {"paid": True, "month_spent": 2.13, "month_budget": 25.0}, "test_code": CODE, "message": "sent"}
        if rest == "/render/confirm":
            if body.get("approval") != self.approval or not self.approval:
                return {"ok": False, "error": "that approval request has expired or was already used - ask for a new code"}
            if body.get("code") != CODE:
                self.tries += 1
                return {"ok": False, "error": "wrong code (%d of 3 tries used)" % self.tries}
            self.approval = None
            self.batches.append(body)
            return {"ok": True, "started": True, "needs_code": False, "job": self.job(pid, "shots"), "estimate": {"usd": 0.42, "seconds": 400, "takes": 3, "video_s": 15.5}}
        if rest == "/shotsview":
            return {"ok": True, "batch": {"engine": "h3-runpod", "status": "done", "problem": None, "measured_usd": 0.4,
                                          "items": [{"shot": "shot0001", "state": "done", "handle": "secret"}, {"shot": "shot0002", "state": "failed", "error": "no GPU"}]},
                    "shots": [{"id": s["id"], "scene": 1, "n": s["n"], "takes": [{"id": "take0001"}] if s["n"] == 1 else [], "chosen": "take0001" if s["n"] == 1 else None,
                               "live": None, "prompt": {"text": "y" * 2000}} for sc in p["scenes"] for s in sc["shots"]]}
        if rest == "/timeline":
            if method == "POST":
                if body.get("op") == "build":
                    self.timeline["video"] = [{"id": "clip%04d" % s["n"], "shot": s["id"], "take": None, "in_s": 0.0, "out_s": 5.0,
                                               "transition_out": {"type": "cut", "s": 0.5}} for sc in p["scenes"] for s in sc["shots"]]
                elif body.get("op") == "clip":
                    next(c for c in self.timeline["video"] if c["id"] == body["id"]).update({k: v for k, v in body.items() if k not in ("op", "id")})
                elif body.get("op") not in ("move", "undo", "music_add", "title_add", "settings"):
                    return {"ok": False, "error": "unknown timeline operation"}
            return {"ok": True, "timeline": self.timeline, "total_s": 5.0 * len(self.timeline["video"]),
                    "segments": [{"id": c["id"], "kind": "placeholder", "label": "Shot 1.%s" % c["id"][-1]} for c in self.timeline["video"]],
                    "story": {"shots": 3, "with_clip": 0, "new": 0 if self.timeline["video"] else 3, "hidden": 0}}
        if rest == "/movie/render":
            if not self.timeline["video"]:
                return {"ok": False, "error": "the timeline is empty - open Edit and tap Build from storyboard first"}
            self.exports.insert(0, {"name": "20261106-120000-" + body["preset"], "made": "2026-11-06T12:00:00"})
            return {"ok": True, "job": self.job(pid, "render", {"name": self.exports[0]["name"], "label": "Draft 480p", "seconds": 15.0,
                                                                 "width": 480, "height": 854, "bytes": 2200000})}
        if rest == "/exports":
            return {"ok": True, "items": self.exports, "timeline": {}, "jobs": {}}
        if rest.endswith("/studio"):
            return {"ok": True, "file": "video/x.mp4"}
        if rest.endswith("/telegram"):
            return {"ok": True, "job": self.job(pid, "send", {"sent": "x"})}
        return 404, {"ok": False, "error": "not found"}

    def _handler(app):                                                # noqa: N805 - "app" is the FakeApp
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _do(self):
                u = urlsplit(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                app.calls.append((self.command, self.path, body))
                if self.command != "GET" and self.headers.get("X-Requested-By") != "moviemaker":
                    out = (403, {"ok": False, "error": "missing header"})
                else:
                    out = app.route(self.command, u.path, parse_qs(u.query), body)
                status, out = out if isinstance(out, tuple) else (200, out)
                data = json.dumps(out).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = _do
        return H
