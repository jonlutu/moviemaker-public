"""storyboard.py — editing the storyboard: scenes and shot cards.

Every function takes the project id, changes the project inside projects.edit() and returns
{"ok": True, "project": <public project>} or {"ok": False, "error": "..."}.
Text is cleaned and checked (adults only) on the way in.
"""
import copy
import json

import config
from lib import cast, clips, direction, llm, projects, safety, script, speech, store

SHOT_FIELDS = ("duration_s", "shot_type", "camera_move", "lighting", "characters", "action", "dialogue", "sound", "wardrobe",
               "talking_to", "expression", "others", "background")
SCENE_FIELDS = ("heading", "location", "time_of_day", "summary", "wardrobe")


def _members(p):
    known = cast.by_id()
    return [known[c] for c in p.get("cast") or [] if c in known]


def _find_shot(p, sid):
    for sc in p["scenes"]:
        for i, s in enumerate(sc["shots"]):
            if s["id"] == sid:
                return sc, i
    return None, -1


def _find_scene(p, scid):
    return next((sc for sc in p["scenes"] if sc["id"] == scid), None)


def _run(pid, change):
    """Apply change(p) -> error message or None, inside the project lock."""
    try:
        with projects.edit(pid) as p:
            before = copy.deepcopy(p)
            err = change(p)
            if err:
                p.clear()
                p.update(before)
                return {"ok": False, "error": err}
            out = projects.public(projects.refresh(p))
    except KeyError:
        return {"ok": False, "error": "no such project"}
    return {"ok": True, "project": out}


def _shot_text_error(shot):
    return safety.check(shot["action"], shot["sound"], shot["wardrobe"], *direction.texts(shot),
                        *[d.get(k) for d in shot["dialogue"] for k in ("line", "subtitle")])


# ───────────── shots ─────────────
def update_shot(pid, sid, body):
    def change(p):
        sc, i = _find_shot(p, sid)
        if not sc:
            return "that shot no longer exists"
        raw = dict(sc["shots"][i])
        raw.update({k: body[k] for k in SHOT_FIELDS if k in body})
        new = script.normalise_shot(raw, _members(p), repair=False)
        err = _shot_text_error(new)
        if err:
            return err
        sc["shots"][i] = new
    return _run(pid, change)


def add_shot(pid, body):
    """New empty card in scene body["scene"], after shot body["after"] (or at the end)."""
    def change(p):
        if len(projects.all_shots(p)) >= config.MAX_SHOTS:
            return "a project can have at most %d shots" % config.MAX_SHOTS
        sc = _find_scene(p, body.get("scene")) or (p["scenes"][-1] if p["scenes"] else None)
        if sc is None:
            sc = script.normalise_scene({"heading": "Scene 1"}, [])
            p["scenes"].append(sc)
        _sc, i = _find_shot(p, body.get("after")) if body.get("after") else (None, -1)
        prev = sc["shots"][i] if _sc is sc else (sc["shots"][-1] if sc["shots"] else {})
        new = script.normalise_shot({"lighting": prev.get("lighting"), "characters": prev.get("characters")},
                                    _members(p))
        sc["shots"].insert(i + 1 if _sc is sc else len(sc["shots"]), new)
    return _run(pid, change)


def duplicate_shot(pid, sid):
    def change(p):
        sc, i = _find_shot(p, sid)
        if not sc:
            return "that shot no longer exists"
        if len(projects.all_shots(p)) >= config.MAX_SHOTS:
            return "a project can have at most %d shots" % config.MAX_SHOTS
        new = copy.deepcopy(sc["shots"][i])
        new.update(id=store.new_id(8), still=None)
        for key in script.SHOTS_STEP_FIELDS:                # the copy starts without clips
            new.pop(key, None)
        sc["shots"].insert(i + 1, new)
    return _run(pid, change)


def delete_shot(pid, sid):
    def change(p):
        sc, i = _find_shot(p, sid)
        if not sc:
            return "that shot no longer exists"
        sc["shots"].pop(i)
        store.remove(store.still_path(pid, sid) or "")
        clips.remove_shot(pid, sid)
    return _run(pid, change)


def move_shot(pid, sid, body):
    """body: {"dir": "up"|"down"}  or  {"scene": scene id, "index": position} (drag and drop)."""
    def change(p):
        sc, i = _find_shot(p, sid)
        if not sc:
            return "that shot no longer exists"
        scenes = p["scenes"]
        if body.get("dir") in ("up", "down"):
            step = -1 if body["dir"] == "up" else 1
            k = scenes.index(sc)
            if 0 <= i + step < len(sc["shots"]):
                sc["shots"].insert(i + step, sc["shots"].pop(i))
            elif 0 <= k + step < len(scenes):               # hop into the neighbouring scene
                shot = sc["shots"].pop(i)
                dest = scenes[k + step]["shots"]
                dest.insert(len(dest) if step < 0 else 0, shot)
            return None
        dest = _find_scene(p, body.get("scene"))
        if dest is None or not isinstance(body.get("index"), int):
            return "bad move"
        shot = sc["shots"].pop(i)
        dest["shots"].insert(max(0, min(len(dest["shots"]), body["index"])), shot)
    return _run(pid, change)


def rewrite_shot(pid, sid, body):
    """✨ Rewrite this shot: the fast model rewrites one card from a short instruction."""
    instruction = safety.clean(body.get("instruction"), 400)
    if not instruction:
        return {"ok": False, "error": "say what should change, e.g. 'make it a close-up at night'"}
    err = safety.check(instruction)
    if err:
        return {"ok": False, "error": err}
    p = projects.load(pid)
    if p is None:
        return {"ok": False, "error": "no such project"}
    sc, i = _find_shot(p, sid)
    if not sc:
        return {"ok": False, "error": "that shot no longer exists"}
    members = _members(p)
    shot = sc["shots"][i]
    lang = speech.language(p)
    card = {k: shot[k] for k in SHOT_FIELDS}
    user = ("Rewrite ONE shot card of a short film.\n\nFILM: %s (%s, %s mood)\nSCENE: %s - location: %s, %s. %s\n"
            "CAST (use only these ids):\n%s\n\nCURRENT CARD:\n%s\n\nINSTRUCTION: %s\n\n"
            "Rules: one continuous action in the same location; concrete blocking in \"action\" using character "
            "names; duration_s a whole number %d-%d; at most %s spoken per 5 seconds%s; shot_type one of: %s; "
            "camera_move one of: %s; lighting one of: %s; speaker is a cast id or \"narrator\"; everybody is an "
            "adult. Change only what the instruction asks for. Answer with the rewritten card as ONE JSON object "
            "with exactly the same keys." % (
                p["title"], p.get("genre"), p.get("mood"), sc["heading"], sc["location"], sc["time_of_day"],
                sc["summary"],
                "\n".join('- id "%s": %s, %s' % (c["id"], c["name"], c.get("age")) for c in members) or "(none)",
                json.dumps(card, ensure_ascii=False), instruction, config.MIN_SHOT_S, config.MAX_SHOT_S,
                speech.limit_text(lang), "" if lang == "English" else
                " (every dialogue \"line\" in natural spoken %s in its own writing, with \"subtitle\" = its English meaning)" % lang,
                ", ".join(config.SHOT_TYPES), ", ".join(config.CAMERA_MOVES), ", ".join(config.LIGHTINGS)))
    try:
        data, perr = llm.extract_json(llm.quick(script.SYSTEM, user, temperature=0.6, max_tokens=1200))
    except llm.LLMError as e:
        return {"ok": False, "error": "local model unavailable: %s" % e}
    if not data or not safety.clean(data.get("action"), 600):
        return {"ok": False, "error": "the model's answer could not be used (%s) - try again" % (perr or "no action")}
    keep = {k: shot[k] for k in script.SHOTS_STEP_FIELDS if k in shot}
    new = script.normalise_shot(dict(data, id=sid, still=shot.get("still"), **keep), members, repair=True)
    err = _shot_text_error(new)
    if err:
        return {"ok": False, "error": "the rewrite described a minor, so it was dropped - try again"}

    def change(p2):
        sc2, k = _find_shot(p2, sid)
        if not sc2:
            return "that shot no longer exists"
        sc2["shots"][k] = new
    return _run(pid, change)


# ───────────── scenes ─────────────
def update_scene(pid, scid, body):
    def change(p):
        sc = _find_scene(p, scid)
        if not sc:
            return "that scene no longer exists"
        raw = dict(sc)
        raw.update({k: body[k] for k in SCENE_FIELDS if k in body})
        new = script.normalise_scene(raw, _members(p), repair=False)
        err = safety.check(new["heading"], new["location"], new["time_of_day"], new["summary"], new["wardrobe"])
        if err:
            return err
        sc.update({k: new[k] for k in SCENE_FIELDS})
    return _run(pid, change)


def add_scene(pid, body):
    def change(p):
        if len(p["scenes"]) >= config.MAX_SCENES:
            return "a project can have at most %d scenes" % config.MAX_SCENES
        sc = script.normalise_scene({"heading": "Scene %d" % (len(p["scenes"]) + 1)}, [])
        sc["shots"].append(script.normalise_shot({}, _members(p)))
        p["scenes"].append(sc)
    return _run(pid, change)


def delete_scene(pid, scid):
    def change(p):
        sc = _find_scene(p, scid)
        if not sc:
            return "that scene no longer exists"
        for s in sc["shots"]:
            store.remove(store.still_path(pid, s["id"]) or "")
            clips.remove_shot(pid, s["id"])
        p["scenes"].remove(sc)
    return _run(pid, change)
