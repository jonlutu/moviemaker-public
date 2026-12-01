#!/usr/bin/env python3
"""Movie Maker tools for the user's agents (agents) — MCP server, Python standard library only.

    moviemaker_mcp.py                        stdio (agent starts it: mcp_servers.moviemaker)
    moviemaker_mcp.py --http 127.0.0.1:8098  the same tools as JSON-RPC over HTTP POST /mcp ("streamable HTTP"),
                                             bearer token in ~/.config/moviemaker/moviemaker-mcp.token (made if missing)

The tools only talk to the Movie Maker app's HTTP API on 127.0.0.1:8097 (mm_api.py), so the app's
budget rules and approval codes stay in charge. Free steps run at once. A paid batch needs the
6-digit code the user gets from the notification bot and types to the agent. Nothing is deleted.
Tool code: mm_make.py (projects, cast, script, storyboard, stills) and mm_shots.py (clips, timeline, render, share).
"""
import hmac
import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mm_api                                                          # noqa: E402
import mm_make as mk                                                   # noqa: E402
import mm_shots as sh                                                  # noqa: E402

TOKEN_FILE = os.environ.get("MOVIEMAKER_MCP_TOKEN_FILE") or os.path.expanduser("~/.config/moviemaker/moviemaker-mcp.token")
MAX_OUT, MAX_IN = 9000, 200000
P = {"type": "string", "description": "Project title or id."}
WAIT = {"type": "integer", "description": "Seconds to wait for the result (optional)."}
SHOTS = {"description": "'missing' (default), 'all', one shot like '2.1', or a list like ['1.1','1.2']."}
ENGINE = {"type": "string", "description": "'h3-runpod' (paid, best) or 'ltx-draft' (free). Default: the project's engine."}
SIZE = {"type": "string", "description": "Optional: '768p' (full) or '544p' (cheaper). Changes the project's setting."}
TAKES = {"type": "integer", "description": "Takes per shot, 1-4. Default 1."}


def S(text):
    return {"type": "string", "description": text}


def tool(fn, description, required=(), **props):
    return fn, description, {"type": "object", "properties": props, "required": list(required)}


TOOLS = {
    "movie_projects": tool(mk.movie_projects, "List the user's Movie Maker projects: shots made, length, last export."),
    "movie_status": tool(mk.movie_status, "Progress of one movie step by step, running jobs, and what to do next. Call it when unsure.",
                         ["project"], project=P),
    "cast_list": tool(mk.cast_list, "List the characters (cast) with their portrait file."),
    "cast_create": tool(mk.cast_create, "Make a new fictional ADULT character with a portrait (free, 1-3 min). Never a real person.",
                        ["name", "who", "age", "look"], name=S("Invented full name."), who=S("'woman', 'man' or 'person'."),
                        age=S("Adult age: 34, '30s', 'late 20s'."), look=S("Face, hair, body. No clothes here."),
                        outfit=S("Usual clothes."), personality=S("A sentence."), voice_desc=S("e.g. 'warm, low, unhurried'."),
                        pick={"type": "integer", "description": "Optional: which of the 3 portraits to keep (1-3). Default: the first one ready."}),
    "movie_create": tool(mk.movie_create, "Start a new movie project from a story. Free. Next step: script_write.",
                         ["title", "story"], title=S("Movie title."), story=S("The story in plain sentences."),
                         length_s={"type": "integer", "description": "30, 60, 120, 180, 240 or 300. Default 30."},
                         language=S("Optional: the language the characters speak, e.g. Japanese (subtitles stay English). Default English."),
                         aspect=S("'9:16' vertical (default), '16:9' wide, '1:1' square."),
                         cast={"type": "array", "items": {"type": "string"}, "description": "Character names from cast_list."},
                         genre=S("Optional, e.g. Drama, Comedy."), mood=S("Optional, e.g. Warm, Tense.")),
    "script_write": tool(mk.script_write, "Let the local model write the script and storyboard of a project (free, 1-5 min). "
                         "Returns the scene/shot outline. On a project that already has shots it needs replace=true (ask the user first).",
                         ["project"], project=P, careful={"type": "boolean", "description": "true = better model (default), false = fast."},
                         replace={"type": "boolean", "description": "true only after the user agreed to replace the storyboard."}, wait_s=WAIT),
    "storyboard": tool(mk.storyboard, "Show the storyboard as a short outline, or one shot card in full with shot='2.1'.",
                       ["project"], project=P, shot=S("Optional: '2.1' (scene 2 shot 1), '3' (third shot) or id."), scene=S("Optional scene number.")),
    "shot_edit": tool(mk.shot_edit, "Change one shot card. One continuous action per shot; talking shots 5-8 s; at most 2 words per second. "
                      "Example: shot_edit(project='Demo', shot='1.2', dialogue='Jordan: We should go.', duration_s=5).",
                      ["project", "shot"], project=P, shot=S("'2.1', '3' or id."), action=S("What we see, one action."),
                      dialogue={"description": "'Name: words' (one line per speaker) or '' for none."},
                      duration_s={"type": "integer", "description": "4-15."}, shot_type=S("e.g. close-up, medium, wide."),
                      camera_move=S("e.g. static, slow push in."), lighting=S("e.g. foggy dawn."), sound=S("Sounds, no music unless wanted."),
                      wardrobe=S("Clothes for this shot only."), characters={"description": "Names of who is in the picture."},
                      talking_to=S("Who the speaker talks to: 'the camera' (looks into the lens), 'the person on the phone', 'her mother'…"),
                      expression=S("The face, e.g. 'cold stare', 'tight smile'."), others=S("What the other people / the background are doing."),
                      background=S("The place for this shot only (replaces the scene's location)."),
                      rewrite=S("Instead of fields: an instruction for the local model, e.g. 'make it a close-up at night'.")),
    "wardrobe_set": tool(mk.wardrobe_set, "Set what the cast wears in a scene. Example: text='Alex: grey jacket; Sam: navy suit'.",
                         ["project", "scene", "text"], project=P, scene=S("Scene number, or 'all'."), text=S("The clothes. '' clears it.")),
    "stills_make": tool(mk.stills_make, "Make the preview pictures (stills) of the storyboard. Free.",
                        ["project"], project=P, shots=SHOTS, wait_s=WAIT),
    "shots_estimate": tool(sh.shots_estimate, "Look only: what making video clips would cost and how long it takes, and whether the user's "
                           "approval code will be needed. Always call this and tell the user the cost before shots_request.",
                           ["project"], project=P, shots=SHOTS, takes=TAKES, engine=ENGINE, size=SIZE),
    "shots_request": tool(sh.shots_request, "Ask the app to make video clips. Free engine: starts now. Paid engine: the app sends the user a 6-digit "
                          "code (notification bot) and this returns needs_code=true - then ASK THE USER FOR THE CODE in chat. Only call after he agreed to the cost.",
                          ["project"], project=P, shots=SHOTS, takes=TAKES, engine=ENGINE, size=SIZE,
                          again={"type": "boolean", "description": "true = send a NEW code although one is waiting (only if the user asks)."}),
    "shots_confirm": tool(sh.shots_confirm, "Start the paid batch with the 6-digit code THE USER TYPED to you in this chat. Never guess, invent or look up a code.",
                          ["project", "code"], project=P, code=S("The 6 digits the user gave you.")),
    "shots_status": tool(sh.shots_status, "Progress of the clips: running batch, clips per shot, failures, cost.", ["project"], project=P),
    "timeline_build": tool(sh.timeline_build, "Put all shots on the timeline in story order (keeps earlier trims). Free. Do it after new clips.",
                           ["project"], project=P),
    "timeline_op": tool(sh.timeline_op, "One change to the cut. Examples: op='trim', clip=2, in_s=0.5, out_s=4 · op='move', clip=3, to=1 · "
                        "op='transition', clip=1, transition='crossfade' · op='split', clip=2, at_s=2.5 · op='music_add', song='rain' · "
                        "op='music', music=1, volume=0.4 · op='title_add', kind='opening', text='Demo' · op='subtitles', burn_subtitles=true · "
                        "op='undo' · op='show'. clip = its number on the timeline or a shot like '2.1'.",
                        ["project", "op"], project=P, op=S("show, trim, move, transition, split, music_add, music, title_add, title, subtitles, undo, redo, build."),
                        clip={"description": "Clip number or shot '2.1'."}, to={"type": "integer", "description": "New position (1 = first)."},
                        in_s={"type": "number"}, out_s={"type": "number"}, at_s={"type": "number"}, volume={"type": "number"},
                        transition=S("cut, crossfade or dip."), song=S("Part of a song title from Studio."), music={"type": "integer"},
                        title={"type": "integer"}, kind=S("opening, end or overlay."), text=S("Title text."),
                        start_s={"type": "number"}, duration_s={"type": "number"}, burn_subtitles={"type": "boolean"}),
    "movie_render": tool(sh.movie_render, "Render the movie file from the timeline (free, local). Returns the MP4 path.",
                         ["project"], project=P, preset=S("'draft' 480p (default), 'standard' 768p, 'high' 1080p, 'preview' 360p."), wait_s=WAIT),
    "export_share": tool(sh.export_share, "Share the newest rendered movie: to='studio' (the Studio service library), to='telegram' (only after the user "
                         "said yes), to='package' (zip for Final Cut Pro / Resolve).",
                         ["project"], project=P, to=S("studio, telegram or package."),
                         user_said_yes={"type": "boolean", "description": "For telegram: true only if the user said yes in chat."}),
}


# ───────────── JSON-RPC (shared by stdio and HTTP) ─────────────
def run_tool(name, args):
    """(text, is_error) of one tool call. Problems come back as plain words, never a traceback."""
    if name not in TOOLS:
        return json.dumps({"ok": False, "error": "unknown tool '%s'" % name, "next": "Tools: " + ", ".join(TOOLS)}), True
    try:
        out = TOOLS[name][0](args if isinstance(args, dict) else {})
    except mm_api.Oops as e:
        out = {"ok": False, "error": str(e), "next": e.next or "Fix the input, or tell the user what the app said."}
    except Exception as e:                                             # a bug or an odd answer: say so, do not crash the server
        out = {"ok": False, "error": "tool problem: %s" % mm_api.clip("%s: %s" % (type(e).__name__, e), 200), "next": "Tell the user."}
    text = json.dumps(out, ensure_ascii=False)
    if len(text) > MAX_OUT:
        text = json.dumps({"ok": out.get("ok"), "summary": out.get("summary"), "next": out.get("next"),
                           "cut_short": text[:MAX_OUT - 600]}, ensure_ascii=False)
    return text, not out.get("ok", True)


def handle(msg):
    """One JSON-RPC message -> the answer dict, or None for a notification."""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    meth, i, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if i is None:
        return None
    if meth == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2024-11-05"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "moviemaker", "version": "1.0"}}
    elif meth == "tools/list":
        result = {"tools": [{"name": n, "description": d, "inputSchema": s} for n, (_f, d, s) in TOOLS.items()]}
    elif meth == "tools/call":
        text, bad = run_tool(params.get("name"), params.get("arguments") or {})
        result = {"content": [{"type": "text", "text": text}], "isError": bad}
    elif meth == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": i, "error": {"code": -32601, "message": "method not found"}}
    return {"jsonrpc": "2.0", "id": i, "result": result}


def stdio():
    for line in sys.stdin:
        try:
            out = handle(json.loads(line))
        except ValueError:
            continue
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


# ───────────── HTTP mode (for an agent on another machine) ─────────────
def token():
    """The bearer token. Made with a random value and owner-only permissions when the file is missing. Never printed."""
    if not os.path.isfile(TOKEN_FILE):
        os.makedirs(os.path.dirname(TOKEN_FILE), mode=0o700, exist_ok=True)
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
    with open(TOKEN_FILE, encoding="utf-8") as f:
        value = f.read().strip()
    if len(value) < 24:
        raise SystemExit("the token in %s is too short - delete the file and start again" % TOKEN_FILE)
    return value


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MovieMakerMCP"
    secret = ""

    def log_message(self, fmt, *args):                                 # one short line; never headers or bodies (codes!)
        sys.stderr.write("%s %s\n" % (self.command or "-", args[1] if len(args) > 1 else ""))

    def answer(self, status, body=None, extra=()):
        data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def allowed(self):
        given = self.headers.get("Authorization") or ""
        return given.startswith("Bearer ") and hmac.compare_digest(given[7:].strip().encode(), self.secret.encode())

    def do_GET(self):
        self.close_connection = True                                   # a body that came with it is not read
        if self.path == "/health":
            return self.answer(200, {"ok": True, "app": "moviemaker-mcp"})
        if not self.allowed():
            return self.answer(401, {"error": "bearer token missing or wrong"}, [("WWW-Authenticate", "Bearer")])
        self.answer(405, {"error": "POST JSON-RPC to /mcp"}, [("Allow", "POST")])

    do_HEAD = do_DELETE = do_PUT = do_GET

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 <= size <= MAX_IN:
            self.close_connection = True
            return self.answer(413, {"error": "request too large"})
        raw = self.rfile.read(size)
        if not self.allowed():
            return self.answer(401, {"error": "bearer token missing or wrong"}, [("WWW-Authenticate", "Bearer")])
        if self.path.split("?")[0] != "/mcp":
            return self.answer(404, {"error": "POST JSON-RPC to /mcp"})
        try:
            msg = json.loads(raw)
        except ValueError:
            return self.answer(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        if isinstance(msg, list):
            out = [r for r in (handle(m) for m in msg[:20]) if r is not None]
        else:
            out = handle(msg)
        if not out:
            return self.answer(202)                                    # notifications only
        self.answer(200, out)


def http(where):
    host, _, port = where.rpartition(":")
    if host not in ("127.0.0.1", "localhost"):
        raise SystemExit("HTTP mode only listens on 127.0.0.1 - publish it through a VPN or reverse proxy (see mcp/README.md)")
    Handler.secret = token()
    server = ThreadingHTTPServer((host, int(port)), Handler)
    server.daemon_threads = True
    sys.stderr.write("moviemaker MCP on http://%s:%s/mcp (bearer token from %s)\n" % (host, port, TOKEN_FILE))
    server.serve_forever()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--http":
        http(sys.argv[2])
    elif len(sys.argv) == 1:
        stdio()
    else:
        raise SystemExit(__doc__)
