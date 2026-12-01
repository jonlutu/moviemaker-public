"""mm_api.py — the Movie Maker MCP's only door to the app.

Everything goes through the app's own HTTP API on 127.0.0.1:8097, so every rule of the app
(budget, approval codes, adults-only check, file whitelist) stays in force. This file holds:
the HTTP call, "title or id" lookups for projects / shots / scenes / cast, waiting for a job,
and the small note of which approval request is waiting for a code (the id only, never a code).

Never done here: DELETE requests, reading or writing anything inside the app's data/ folder
(file paths are only handed to the agent so it can show a picture or a movie).
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

BASE = os.environ.get("MOVIEMAKER_URL", "http://127.0.0.1:8097").rstrip("/")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("MOVIEMAKER_MCP_FILES") or os.path.join(ROOT, "data")     # only for the paths in answers
STATE = os.environ.get("MOVIEMAKER_MCP_STATE") or os.path.expanduser("~/.local/state/moviemaker/moviemaker-mcp.json")
POLL = float(os.environ.get("MOVIEMAKER_MCP_POLL") or 2)                        # seconds between job checks
HEAD = {"X-Requested-By": "moviemaker", "Content-Type": "application/json"}
_lock = threading.Lock()
_public = []                                                                    # cache of the app's public address


class Oops(Exception):
    """A problem in plain words for the agent, with a hint what to do next."""

    def __init__(self, text, nxt=""):
        Exception.__init__(self, text)
        self.next = nxt


# ───────────── HTTP ─────────────
def call(method, path, body=None, timeout=30):
    """One request to the app. Returns the JSON answer (a dict, always with "ok")."""
    if method not in ("GET", "POST", "PUT"):
        raise Oops("the Movie Maker tools never delete anything - the user does that in the app")
    data = None if method == "GET" else json.dumps(body or {}).encode()
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=HEAD)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            out = json.loads(e.read() or b"{}")
        except ValueError:
            out = {}
        out = dict(out if isinstance(out, dict) else {}, ok=False)
        out.setdefault("error", "the Movie Maker app answered with error %d" % e.code)
    except (OSError, ValueError):
        raise Oops("the Movie Maker app is not answering", "Tell the user. He can check it with: systemctl --user status moviemaker")
    out = out if isinstance(out, dict) else {}
    out.setdefault("ok", "error" not in out)
    return out


def ask(method, path, body=None, timeout=30, nxt=""):
    """call(), but a refusal of the app becomes an Oops."""
    out = call(method, path, body, timeout)
    if not out["ok"]:
        raise Oops(out.get("error") or "the app refused", nxt)
    return out


def clip(text, n=120):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def names(items, n=12):
    return ", ".join(items[:n]) + (" …" if len(items) > n else "")


# ───────────── files the agent may show ─────────────
def local(rel):
    """Full path of a file the app made ("" when it is not there)."""
    path = os.path.join(DATA, rel)
    return path if os.path.isfile(path) else ""


def link(rel):
    """Tailnet address of the same file (for an agent on another machine)."""
    if not _public:
        _public.append(str(call("GET", "/api/options").get("public_url") or "").rstrip("/"))
    return "%s/files/%s" % (_public[0], rel) if _public[0] else ""


# ───────────── cast ─────────────
def cast():
    return call("GET", "/api/cast").get("items") or []


def cast_ids(refs, people=None):
    """Names or ids -> cast ids. A comma-separated string works too."""
    people = cast() if people is None else people
    if isinstance(refs, str):
        refs = [x for x in re.split(r"[,;\n]", refs) if x.strip()]
    out = []
    for ref in refs or []:
        low = str(ref).strip().lower()
        hit = [c for c in people if c["id"] == low or c["name"].lower() == low] or \
              [c for c in people if low and (c["name"].lower().split()[0] == low or low in c["name"].lower())]
        if len(hit) != 1:
            raise Oops("no character called '%s'. Characters: %s" % (ref, names([c["name"] for c in people]) or "none yet"),
                       "Use cast_list, or make the character with cast_create.")
        if hit[0]["id"] not in out:
            out.append(hit[0]["id"])
    return out


# ───────────── projects, scenes, shots ─────────────
def projects():
    return call("GET", "/api/projects").get("items") or []


def project_id(ref):
    """A project id, its title, or a part of the title -> the id."""
    items = projects()
    ref = str(ref or "").strip()
    low = ref.lower()
    hit = [p for p in items if p["id"] == low] or [p for p in items if p["title"].lower() == low] or \
          [p for p in items if low and low in p["title"].lower()]
    if not ref and len(items) == 1:
        hit = items
    titles = names(["%s (%s)" % (p["title"], p["id"]) for p in items]) or "none yet"
    if len(hit) > 1:
        raise Oops("more than one project matches '%s': %s" % (ref, names(["%s (%s)" % (p["title"], p["id"]) for p in hit])),
                   "Use the id in brackets.")
    if not hit:
        raise Oops("no project called '%s'. Projects: %s" % (ref, titles), "Use movie_projects to see them.")
    return hit[0]["id"]


def project(ref):
    """(project, newest job of each kind) for a title or id."""
    d = ask("GET", "/api/projects/" + project_id(ref))
    return d["project"], d.get("jobs") or {}


def pairs(p):
    return [(sc, s) for sc in p.get("scenes") or [] for s in sc.get("shots") or []]


def label(sc, s):
    return "%d.%d" % (sc["n"], s["n"])


def find_shot(p, ref):
    """A shot as "2.1" (scene.shot), "3" (third shot of the movie) or its id -> (scene, shot)."""
    ps = pairs(p)
    low = re.sub(r"^(shot|#)\s*", "", str(ref or "").strip().lower())
    m = re.fullmatch(r"(\d+)\s*[.:/-]\s*(\d+)", low)
    for i, (sc, s) in enumerate(ps):
        if s["id"] == low or (m and (sc["n"], s["n"]) == (int(m.group(1)), int(m.group(2)))) or (low.isdigit() and int(low) == i + 1):
            return sc, s
    raise Oops("no shot '%s'. This movie has: %s" % (ref, names([label(sc, s) for sc, s in ps], 40) or "no shots yet"),
               "Name a shot like 2.1 (scene 2, shot 1).")


def shot_ids(p, want):
    """"missing" / "all" stay as they are; "2.1", "1.1, 1.2" or a list become shot ids."""
    if want in (None, "", "missing", "all"):
        return want or "missing"
    if isinstance(want, (str, int, float)):
        want = [x for x in re.split(r"[,;\s]+", str(want)) if x]
    return [find_shot(p, w)[1]["id"] for w in want]


def find_scenes(p, ref):
    """A scene as "2", its id, a word of its heading, or "all" -> list of scenes."""
    scenes = p.get("scenes") or []
    low = re.sub(r"^scene\s*", "", str(ref or "").strip().lower())
    if low in ("all", "*", "every"):
        hit = scenes
    else:
        hit = [sc for sc in scenes if sc["id"] == low or (low.isdigit() and sc["n"] == int(low))] or \
              [sc for sc in scenes if low and low in sc.get("heading", "").lower()]
    if not hit or (len(hit) > 1 and low not in ("all", "*", "every")):
        raise Oops("no single scene '%s'. Scenes: %s" % (ref, names(["%d %s" % (sc["n"], sc["heading"]) for sc in scenes]) or "none yet"))
    return hit


# ───────────── jobs ─────────────
def brief(job):
    if not job:
        return None
    out = {"job": job.get("kind"), "status": job.get("status"), "pct": job.get("pct"), "phase": clip(job.get("phase"), 80)}
    if job.get("error"):
        out["error"] = clip(job["error"], 200)
    return out


def wait_job(pid, kind, wait_s):
    """Watch the newest job of a kind until it stops or wait_s is over. Returns the job as it is then."""
    end = time.time() + max(0, min(900, float(wait_s or 0)))
    while True:
        job = (call("GET", "/api/projects/%s/jobs" % pid).get("jobs") or {}).get(kind)
        if not job or job.get("status") != "running" or time.time() >= end:
            return job
        time.sleep(POLL)


def still_running(job, what):
    """The standard answer for a job that needs more time."""
    return {"ok": True, "running": True, "progress": brief(job),
            "summary": "%s is still working (%s%%, %s)." % (what, job.get("pct"), clip(job.get("phase"), 60)),
            "next": "Wait a minute, then call movie_status to see when it is done. Do not start it again."}


# ───────────── the approval request that waits for the user's code (its id only) ─────────────
def waiting(pid, put=None, drop=False):
    """Remember / read / forget which approval request a project is waiting on. Never holds a code."""
    with _lock:
        try:
            with open(STATE, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = {k: v for k, v in d.items() if isinstance(v, dict) and v.get("until", 0) > time.time()} if isinstance(d, dict) else {}
        if put is None and not drop:
            return d.get(pid)
        d.pop(pid, None)
        if put:
            d[pid] = put
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(STATE + ".tmp", STATE)
        return put
