"""projects.py — movie projects: list / create / settings / duplicate / delete.

One project = one folder data/projects/<id>/ holding project.json and stills/<shotid>.png.
Every change goes through   with edit(pid) as p:   which locks the project, loads it,
lets you change the dict and saves it (video prompts are rebuilt on every save).

Project shape (project.json) - see docs/ARCHITECTURE.md for the full description:
    id, title, story, target_s, aspect, genre, mood, language (spoken), cast[ids], engines{step: engine id},
    script{model, fallback, ...} (who wrote it), scenes[ {id, heading, location, time_of_day,
    summary, shots[ {id, duration_s, shot_type, camera_move, lighting, characters[], action,
    dialogue[{speaker, line, subtitle?}], sound, wardrobe, talking_to, expression, others, background,
    video_prompt, still{...}|null} ]} ], created, updated
"""
import contextlib
import copy
import os
import shutil
import threading
import time

import config
from lib import cast, safety, speech, store, video_prompt

SCHEMA = 1
_locks = {}
_locks_guard = threading.Lock()


def _lock(pid):
    with _locks_guard:
        return _locks.setdefault(pid, threading.RLock())


def _file(pid):
    return os.path.join(store.project_dir(pid), "project.json")


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ───────────── load / save ─────────────
def all_shots(p):
    return [s for sc in p.get("scenes") or [] for s in sc.get("shots") or []]


def refresh(p, cast_by_id=None):
    """Renumber scenes and shots and rebuild every shot's video_prompt (in memory)."""
    cast_by_id = cast.by_id() if cast_by_id is None else cast_by_id
    for i, sc in enumerate(p.get("scenes") or []):
        sc["n"] = i + 1
        for k, s in enumerate(sc.get("shots") or []):
            s["n"] = k + 1
            s["video_prompt"] = video_prompt.build_video_prompt(p, s, cast_by_id)
    return p


def load(pid):
    """The project dict with fresh video prompts, or None."""
    if not store.valid_id(pid):
        return None
    p = store.read_json(_file(pid), None)
    if not isinstance(p, dict) or p.get("id") != pid:
        return None
    return refresh(p)


def save(p):
    p["updated"] = now()
    store.write_json(_file(p["id"]), refresh(p))


@contextlib.contextmanager
def edit(pid):
    """Lock, load, change, save. Raises KeyError when the project does not exist."""
    with _lock(pid):
        p = load(pid)
        if p is None:
            raise KeyError("no such project")
        yield p
        save(p)


# ───────────── settings ─────────────
def _engine_ids(step):
    return [e["id"] for e in config.ENGINES[step]]


def apply_settings(p, body):
    """Copy the allowed settings from a request body into project p. Returns an error message or None."""
    if "title" in body:
        p["title"] = safety.clean(body["title"], 80) or "Untitled movie"
    if "story" in body:
        p["story"] = safety.clean_multiline(body["story"], 6000)
    if "target_s" in body:
        if body["target_s"] not in [t for t, _l in config.TARGETS]:
            return "pick a length from the list"
        p["target_s"] = body["target_s"]
    if "aspect" in body:
        if body["aspect"] not in [a for a, _l in config.ASPECTS]:
            return "pick a picture shape from the list"
        p["aspect"] = body["aspect"]
    if "language" in body:                       # the language the characters speak (subtitles are separate)
        if body["language"] not in config.LANGUAGES:
            return "pick a language from the list"
        p["language"] = body["language"]
    for key, options in (("genre", config.GENRES), ("mood", config.MOODS)):
        if key in body:
            if body[key] not in options:
                return "pick a %s from the list" % key
            p[key] = body[key]
    if "cast" in body:
        known = cast.by_id()
        ids = [c for c in body["cast"] if isinstance(c, str) and c in known] if isinstance(body["cast"], list) else []
        p["cast"] = list(dict.fromkeys(ids))[:12]
    if isinstance(body.get("engines"), dict):
        for step, eid in body["engines"].items():
            if step not in config.ENGINES or eid not in _engine_ids(step):
                return "unknown engine choice"
            p["engines"][step] = eid
    return safety.check(p.get("title"), p.get("story"))


def create(body):
    pid = store.new_id(10)
    p = {"schema": SCHEMA, "id": pid, "title": "Untitled movie", "story": "", "target_s": 30,
         "aspect": "9:16", "genre": config.GENRES[0], "mood": config.MOODS[0],
         "language": config.DEFAULT_LANGUAGE, "cast": [],
         "engines": dict(config.ENGINE_DEFAULTS), "script": None, "scenes": [],
         "created": now(), "updated": now()}
    err = apply_settings(p, body or {})
    if err:
        return {"ok": False, "error": err}
    with _lock(pid):
        save(p)
    return {"ok": True, "project": public(p)}


def update(pid, body):
    try:
        with edit(pid) as p:
            before = copy.deepcopy(p)
            err = apply_settings(p, body)
            if err:
                p.clear()
                p.update(before)            # refuse: keep the project exactly as it was
                return {"ok": False, "error": err}
            out = public(p)
    except KeyError:
        return {"ok": False, "error": "no such project"}
    return {"ok": True, "project": out}


def duplicate(pid):
    with _lock(pid):
        p = load(pid)
        if p is None:
            return {"ok": False, "error": "no such project"}
        new = store.new_id(10)
        shutil.copytree(store.project_dir(pid), store.project_dir(new))
        p.update(id=new, title=(p["title"] + " (copy)")[:80], created=now())
    with _lock(new):
        save(p)
    return {"ok": True, "project": public(p)}


def delete(pid):
    """Remove one project folder (and nothing else)."""
    if not store.valid_id(pid):
        return {"ok": False, "error": "bad id"}
    with _lock(pid):
        folder = store.project_dir(pid)
        root = store.data_path("projects")
        if os.path.dirname(folder) != root or not os.path.isfile(os.path.join(folder, "project.json")):
            return {"ok": False, "error": "no such project"}
        shutil.rmtree(folder)
    return {"ok": True}


# ───────────── what the browser sees ─────────────
def totals(p):
    shots = all_shots(p)
    total = sum(int(s.get("duration_s") or 0) for s in shots)
    est = {}
    for eid, e in config.SHOT_ESTIMATES.items():
        est[eid] = {"usd": round(total * e["usd_per_s"], 2),
                    "render_s": int(total * e["render_s_per_s"]) if e["render_s_per_s"] else None}
    return {"scenes": len(p.get("scenes") or []), "shots": len(shots), "seconds": total,
            "stills": sum(1 for s in shots if s.get("still")), "estimates": est}


def talk(shot):
    """(how much is said, how much fits, "words" | "characters") - see lib/speech.py."""
    count, unit, rate = speech.measure([d.get("line") for d in shot.get("dialogue") or []])
    return count, speech.room(int(shot.get("duration_s") or 0), rate), unit


def public(p):
    """Project for the browser: adds still urls, dialogue-fit flags and totals."""
    p = copy.deepcopy(p)
    known = cast.by_id()
    for s in all_shots(p):
        still = s.get("still")
        path = store.still_path(p["id"], s["id"])
        v = store.mtime(path) if still else 0
        s["still_url"] = "/files/projects/%s/stills/%s.png?v=%d" % (p["id"], s["id"], v) if v else ""
        s["still_stale"] = bool(v and still.get("prompt") != video_prompt.build_still_prompt(p, s, known))
        s["words"], s["max_words"], s["words_unit"] = talk(s)
    p["language"] = speech.language(p)            # projects made before the setting existed speak English
    p["totals"] = totals(p)
    return p


def listing():
    out = []
    root = store.data_path("projects")
    for pid in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        p = load(pid)
        if not p:
            continue
        t = totals(p)
        first = next((s for s in all_shots(p) if s.get("still")), None)
        v = store.mtime(store.still_path(pid, first["id"])) if first else 0
        out.append({"id": pid, "title": p["title"], "story": p.get("story", "")[:200], "target_s": p["target_s"],
                    "aspect": p["aspect"], "genre": p.get("genre"), "mood": p.get("mood"), "language": speech.language(p),
                    "cast": p.get("cast") or [], "shots": t["shots"], "seconds": t["seconds"],
                    "updated": p.get("updated"),
                    "thumb_url": "/files/projects/%s/stills/%s.png?v=%d" % (pid, first["id"], v) if v else ""})
    out.sort(key=lambda x: x["updated"] or "", reverse=True)
    return {"items": out}


def options():
    """Everything the Project / Storyboard screens offer in dropdowns."""
    return {"targets": [{"id": t, "label": l} for t, l in config.TARGETS],
            "aspects": [{"id": a, "label": l} for a, l in config.ASPECTS],
            "genres": config.GENRES, "moods": config.MOODS, "languages": config.LANGUAGES, "engines": config.ENGINES,
            "engine_defaults": config.ENGINE_DEFAULTS, "estimates": config.SHOT_ESTIMATES,
            "shot_types": config.SHOT_TYPES, "camera_moves": config.CAMERA_MOVES, "lightings": config.LIGHTINGS,
            "talking_to": config.TALKING_TO, "expressions": config.EXPRESSIONS,
            "shot_seconds": [config.MIN_SHOT_S, config.MAX_SHOT_S, config.DEFAULT_SHOT_S],
            "words_per_second": config.WORDS_PER_SECOND, "chars_per_second": config.CHARS_PER_SECOND}
