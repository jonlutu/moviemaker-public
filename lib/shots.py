"""shots.py — the Shots screen's data: options, the exact prompt per shot, and the view the
browser draws. (Starting batches is in lib/render.py, the batch worker in lib/shot_batch.py,
clip files in lib/clips.py.)

Options are resolved in three layers, later wins:
    Settings defaults  ->  project["shot_opts"]  ->  shot["opts"] (per-shot override)
Keys: steps ("auto"|4|8), realism ("auto"|True|False), realism_strength, size ("768p"|"544p"|"480p"), writer ("rule"|"polish"),
      mode ("auto"|"reference"|"first"|"text"), seed (int or None = random), voice_ref (bool), still_ref (bool).

The prompt for a shot (prompt_info) is, in this order:
    1. the pinned text, when the user edited + pinned it for this engine and mode
    2. the saved local-model polish, when the project uses the "polish" writer and the card has not changed
    3. the rule-based text from the engine's format_prompt()
"""
import hashlib

import config
from lib import cast as cast_mod
from lib import clips, engines, h3_polish, projects, safety, settings, shot_batch
from lib.engines.base import EngineError

OPT_KEYS = ("steps", "realism", "realism_strength", "size", "writer", "mode", "seed", "voice_ref", "still_ref",
            "shift_video")


def default_opts():
    s = settings.get()
    realism = {"on": True, "off": False}.get(s["default_realism"], "auto")
    return {"steps": s["default_steps"], "realism": realism, "realism_strength": s["realism_strength"],
            "size": s["default_size"], "writer": s["default_writer"], "mode": "auto", "seed": None,
            "voice_ref": config.H3["voice_reference"], "still_ref": config.H3["still_in_reference"],
            "shift_video": None}


def clean_opts(body):
    """Keep only valid option values from a request body. Returns (dict, error or None)."""
    out = {}
    choices = {"steps": [s for s, _l in config.SHOT_STEPS], "size": [s for s, _l in config.SHOT_SIZES],
               "writer": [s for s, _l in config.SHOT_WRITERS], "mode": [s for s, _l in config.SHOT_MODES]}
    for key in OPT_KEYS:
        if key not in body:
            continue
        v = body[key]
        if v is None or v == "":
            out[key] = None                                 # None = "use the layer below"
        elif key in choices:
            if v not in choices[key]:
                return None, "pick %s from the list" % key
            out[key] = v
        elif key == "realism" and v == "auto":
            out[key] = "auto"
        elif key in ("realism", "voice_ref", "still_ref"):
            out[key] = bool(v)
        elif key == "seed":
            try:
                out[key] = int(v) % (2 ** 31)
            except (TypeError, ValueError):
                return None, "the seed must be a whole number"
        else:                                               # realism_strength, shift_video
            try:
                num = float(v)
            except (TypeError, ValueError):
                return None, "%s must be a number" % key.replace("_", " ")
            lo, hi = (0.1, 1.5) if key == "realism_strength" else (1.0, 20.0)
            if not lo <= num <= hi:
                return None, "%s must be between %s and %s" % (key.replace("_", " "), lo, hi)
            out[key] = round(num, 2)
    return out, None


def resolve_opts(project, shot):
    out = default_opts()
    for layer in (project.get("shot_opts") or {}, (shot or {}).get("opts") or {}):
        out.update({k: v for k, v in layer.items() if k in OPT_KEYS and v is not None})
    return out


def set_project_opts(pid, body):
    new, err = clean_opts(body)
    if err:
        return {"ok": False, "error": err}
    try:
        with projects.edit(pid) as p:
            merged = dict(p.get("shot_opts") or {}, **new)
            p["shot_opts"] = {k: v for k, v in merged.items() if v is not None and k not in ("mode", "seed")}
    except KeyError:
        return {"ok": False, "error": "no such project"}
    return {"ok": True}


def set_shot_opts(pid, sid, body):
    new, err = clean_opts(body)
    if err:
        return {"ok": False, "error": err}
    try:
        with projects.edit(pid) as p:
            shot = clips.find_shot(p, sid)
            if shot is None:
                return {"ok": False, "error": "that shot no longer exists"}
            merged = dict(shot.get("opts") or {}, **new)
            shot["opts"] = {k: v for k, v in merged.items() if v is not None}
    except KeyError:
        return {"ok": False, "error": "no such project"}
    return {"ok": True}


# ───────────── the prompt ─────────────
def _hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def prompt_info(engine, project, shot, cast, opts=None, plan=None):
    """{"text", "source": pinned|polish|rule, "key", "plan", "problems": [...], "note"} - no model call."""
    opts = opts or resolve_opts(project, shot)
    plan = plan or engine.plan(project, shot, opts, cast)
    key = engine.prompt_key(plan)
    rule = engine.format_prompt(project, shot, cast, plan)
    pinned = (shot.get("pins") or {}).get(key)
    polished = (shot.get("polished") or {}).get(key) or {}
    note = ""
    if pinned:
        text, source = pinned, "pinned"
    elif opts["writer"] == "polish" and engine.prompt_style == "h3_structured":
        if polished.get("base") == _hash(rule) and polished.get("text"):
            text, source = polished["text"], "polish"
        else:
            text, source = rule, "rule"
            note = polished.get("note") if polished.get("base") == _hash(rule) else \
                "The local model will polish this wording when the shot is made (or tap ✨ Polish now)."
    else:
        text, source = rule, "rule"
    problems = engine.check_prompt(text, plan, pinned=(source == "pinned"))
    if safety.check(text):
        problems.append(safety.MINOR_ERROR)
    return {"text": text, "source": source, "key": key, "plan": plan, "problems": problems, "note": note or ""}


def final_prompt(engine, pid, sid, cast, allow_model=True):
    """The prompt that is really sent. Runs the local-model polish when it is wanted and not saved yet."""
    project = projects.load(pid)
    shot = clips.find_shot(project, sid) if project else None
    if shot is None:
        return None
    opts = resolve_opts(project, shot)
    info = prompt_info(engine, project, shot, cast, opts)
    wants_polish = (opts["writer"] == "polish" and engine.prompt_style == "h3_structured" and info["source"] == "rule"
                    and not (shot.get("polished") or {}).get(info["key"], {}).get("base") == _hash(info["text"]))
    if wants_polish and allow_model:
        text, note = h3_polish.polish(project, shot, info["text"], info["plan"])
        with projects.edit(pid) as p:
            s = clips.find_shot(p, sid)
            if s is not None:
                s.setdefault("polished", {})[info["key"]] = {"base": _hash(info["text"]), "note": note,
                                                             "text": "" if note else text}
        if not note:
            info.update(text=text, source="polish", problems=engine.check_prompt(text, info["plan"]))
        info["note"] = note
    info.update(project=project, shot=shot, opts=opts)
    return info


def pin(pid, sid, body):
    """Save (or with empty text: remove) the user's own prompt for this shot, engine and mode."""
    try:
        engine = engines.get(body.get("engine"))
    except KeyError:
        return {"ok": False, "error": "unknown engine"}
    text = safety.clean_multiline(body.get("text"), 7000)
    if safety.check(text):
        return {"ok": False, "error": safety.MINOR_ERROR}
    try:
        with projects.edit(pid) as p:
            shot = clips.find_shot(p, sid)
            if shot is None:
                return {"ok": False, "error": "that shot no longer exists"}
            plan = engine.plan(p, shot, resolve_opts(p, shot), cast_mod.by_id())
            key = engine.prompt_key(plan)
            if text:
                problems = engine.check_prompt(text, plan, pinned=True)
                if problems:
                    return {"ok": False, "error": "This prompt cannot be pinned: %s." % problems[0], "problems": problems}
                shot.setdefault("pins", {})[key] = text
            else:
                (shot.get("pins") or {}).pop(key, None)
    except KeyError:
        return {"ok": False, "error": "no such project"}
    except EngineError as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}


def polish_now(pid, sid, body):
    try:
        engine = engines.get(body.get("engine"))
    except KeyError:
        return {"ok": False, "error": "unknown engine"}
    if engine.prompt_style != "h3_structured":
        return {"ok": False, "error": "%s uses the plain prose prompt; there is nothing to polish" % engine.label}
    project = projects.load(pid)
    shot = clips.find_shot(project, sid) if project else None
    if shot is None:
        return {"ok": False, "error": "that shot no longer exists"}
    opts = dict(resolve_opts(project, shot), writer="rule")
    info = prompt_info(engine, project, shot, cast_mod.by_id(), opts)
    text, note = h3_polish.polish(project, shot, info["text"], info["plan"])
    with projects.edit(pid) as p:
        s = clips.find_shot(p, sid)
        if s is not None:
            s.setdefault("polished", {})[info["key"]] = {"base": _hash(info["text"]), "note": note,
                                                         "text": "" if note else text}
    return {"ok": not note, "text": text, "error": note or None}


# ───────────── what the Shots screen draws ─────────────
def view(pid, engine_id=None):
    """Everything the Shots screen needs in one call (also polled while a batch runs)."""
    project = projects.load(pid)
    if project is None:
        return 404, {"ok": False, "error": "no such project"}
    ids = [e["id"] for e in config.ENGINES["shots"]]
    engine_id = engine_id if engine_id in ids else project["engines"].get("shots")
    engine = engines.get(engine_id if engine_id in ids else ids[0])
    cast = cast_mod.by_id()
    public = projects.public(project)
    batch = shot_batch.state(pid)
    live = {}
    for item in (batch or {}).get("items") or []:
        if item["state"] in ("waiting", "rendering") and batch.get("status") == "running":
            live.setdefault(item["shot"], item)
    out = []
    for scene in public["scenes"]:
        for shot in scene["shots"]:
            card = clips.card_signature(project, shot, cast)
            takes = [clips.public_take(pid, shot["id"], t, card) for t in shot.get("takes") or []]
            entry = {"id": shot["id"], "scene": scene["n"], "n": shot["n"], "heading": scene["heading"],
                     "duration_s": shot["duration_s"], "action": shot["action"], "still_url": shot["still_url"],
                     "takes": takes, "chosen": shot.get("chosen"), "opts": shot.get("opts") or {},
                     "live": live.get(shot["id"])}
            if engine.ready:
                try:
                    info = prompt_info(engine, project, shot, cast)
                    plan = info["plan"]
                    entry["prompt"] = {k: info[k] for k in ("text", "source", "key", "problems", "note")}
                    entry["plan"] = {"mode": plan["mode"], "size": [plan["width"], plan["height"]], "steps": plan["steps"],
                                     "seconds": plan["seconds"], "refs": [s["name"] for s in plan["slots"]]}
                except EngineError as e:
                    entry["prompt"] = {"text": "", "source": "rule", "key": "", "problems": [str(e)], "note": ""}
            out.append(entry)
    return {"ok": True, "engine": engine.info(), "engines": engines.public(), "shots": out, "batch": batch,
            "opts": resolve_opts(project, None), "project_opts": project.get("shot_opts") or {},
            "choices": {"steps": [{"id": a, "label": b} for a, b in config.SHOT_STEPS],
                        "realism": [{"id": a, "label": b} for a, b in config.SHOT_REALISM],
                        "sizes": [{"id": a, "label": b} for a, b in config.SHOT_SIZES],
                        "writers": [{"id": a, "label": b} for a, b in config.SHOT_WRITERS],
                        "modes": [{"id": a, "label": b} for a, b in config.SHOT_MODES],
                        "max_takes": config.MAX_TAKES_PER_REQUEST},
            "aspect": project["aspect"], "title": project["title"]}
