"""script.py — story -> shooting script (scenes and shot cards) with a local model.

    build_messages()  the request sent to the model (cast + style guide + exact JSON shape)
    validate()        checks and repairs whatever JSON came back
    normalise_shot()  cleans ONE shot card (also used when a card is edited or rewritten)
    write()           asks the chosen model, retries once with the error list, then falls back
                      to the other model and reports who really wrote it
"""
import math
import re

import config
from lib import direction, llm, safety, speech, store, wardrobe


class ScriptError(Exception):
    pass


SYSTEM = ("You are a screenwriter and storyboard artist for short, photorealistic, AI-generated films. "
          "You plan shots that a video model can film one at a time. Every person in the film is a fictional "
          "adult. You answer with ONE JSON object only: no markdown, no commentary before or after.")

SHAPE = """{
 "title": "short film title",
 "logline": "one sentence",
 "scenes": [
  {"n": 1, "heading": "INT. KITCHEN - MORNING", "location": "small sunlit apartment kitchen with green tiles",
   "time_of_day": "early morning", "summary": "one sentence",
   "shots": [
    {"n": 1, "duration_s": 5, "shot_type": "medium", "camera_move": "static", "lighting": "soft window light",
     "characters": ["<cast id>"], "action": "who is where, doing what",
     "dialogue": [{"speaker": "<cast id or narrator>", "line": "short spoken line"}],
     "sound": "ambient sounds"}
   ]}
 ]
}"""


def plan_counts(target_s):
    """(about how many shots, about how many scenes) for a target length."""
    shots = max(4, round(target_s / (5 if target_s <= 60 else 6)))
    scenes = max(1, min(config.MAX_SCENES, round(shots / 5)))
    return shots, scenes


def needed_tokens(target_s, which, language="English"):
    """Room for the answer. Another language needs more: its own writing plus an English subtitle per line."""
    shots, _ = plan_counts(target_s)
    return max(8000, min(24000, shots * (260 if language == "English" else 380) + (5000 if which == "careful" else 1500)))


LANGUAGE_RULE = """
11. DIALOGUE LANGUAGE: %(lang)s. Every "line" is written in natural, everyday spoken %(lang)s, in that language's
   own writing (never romanised, never English) - the way a native speaker of that age and personality really talks,
   not a word-for-word translation. Every dialogue entry also has "subtitle": the natural English meaning of the
   line, short enough to read on screen. Everything else in the JSON (title, logline, heading, location, summary,
   action, sound) stays in English."""


def build_messages(project, members):
    """members: list of cast dicts chosen for this project."""
    target = int(project["target_s"])
    lang = speech.language(project)
    shape = SHAPE if lang == "English" else SHAPE.replace(
        '"line": "short spoken line"}', '"line": "short spoken line in %s", "subtitle": "its meaning in English"}' % lang)
    shots, scenes = plan_counts(target)
    lo, hi = int(target * 0.9), int(math.ceil(target * 1.1))
    if members:
        cast_txt = "\n".join('- id "%s": %s, %s. Look: %s. Personality: %s.' % (
            c["id"], c["name"], c.get("age") or "an adult", (wardrobe.join(c.get("look"), c.get("outfit")) or "not described").rstrip("."),
            (c.get("personality") or "not described").rstrip(".")) for c in members)
    else:
        cast_txt = '(no cast chosen - tell the story with scenery, hands, objects and the "narrator")'
    user = """Write the shooting script for a short film.

STORY: %s
WORKING TITLE: %s
GENRE: %s. MOOD: %s. PICTURE SHAPE: %s.
LENGTH: %d seconds. The duration_s of all shots must add up to between %d and %d.
Plan about %d shots in about %d scene(s).

CAST - use only these ids, never invent other named people:
%s

STYLE GUIDE
1. One shot = ONE continuous action in one place that can be filmed in a single take of duration_s seconds
   (whole number, %d to %d, usually %d). No cuts, no time jumps, no "then later" inside a shot.
2. "action": concrete blocking in present tense - who is where, doing what, looking at what. Use the
   characters' names. 1 or 2 sentences. Do not put camera or lighting words in "action".
3. "shot_type" is one of: %s.
4. "camera_move" is one of: %s.
5. "lighting" is one of: %s. Keep lighting consistent inside a scene.
6. "characters": the cast ids visible in the shot (empty list for scenery or detail shots).
7. "dialogue": speaker is a cast id or "narrator". At most ONE short line per 5 seconds of shot and at most
   %s per 5 seconds - never more words than can be spoken in the shot. Many shots have no dialogue: use [].
8. Continuity: every scene has ONE "location" written once, with the same exact wording used for the whole
   scene, plus "time_of_day". A new place or time means a new scene.
9. "sound": the ambient sounds and effects in a few words. Mention music only if the story needs it.
10. Everybody on screen is an adult.%s

JSON SHAPE - exactly these keys:
%s""" % (project.get("story") or "(no story given - invent a simple one that fits the genre and mood)",
         project.get("title") or "Untitled", project.get("genre"), project.get("mood"), project.get("aspect"),
         target, lo, hi, shots, scenes, cast_txt,
         config.MIN_SHOT_S, config.MAX_SHOT_S, config.DEFAULT_SHOT_S,
         ", ".join(config.SHOT_TYPES), ", ".join(config.CAMERA_MOVES), ", ".join(config.LIGHTINGS),
         speech.limit_text(lang), "" if lang == "English" else LANGUAGE_RULE % {"lang": lang}, shape)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


# ───────────── cleaning ─────────────
def closest(value, options, default):
    """Map free text to one of the fixed options when it clearly matches; else keep the text."""
    v = safety.clean(value, 40)
    if not v:
        return default
    squash = re.sub(r"[^a-z]", "", v.lower())
    if not squash:
        return default
    for o in options:
        if re.sub(r"[^a-z]", "", o.lower()) == squash:
            return o
    for o in sorted(options, key=len, reverse=True):          # "slow dolly in" -> "dolly-in"
        short = re.sub(r"[^a-z]", "", o.lower())
        if short in squash or (len(squash) >= 4 and squash in short):
            return o
    return v


def _lookup(members):
    """name / first name / id (lower-case) -> cast id."""
    table = {}
    for c in members:
        table[c["id"]] = c["id"]
        name = (c.get("name") or "").lower().strip()
        if name:
            table.setdefault(name, c["id"])
            table.setdefault(name.split()[0], c["id"])
    return table


def _spoken(lines):
    return [d["line"] for d in lines]


SHOTS_STEP_FIELDS = ("takes", "chosen", "opts", "pins", "polished")     # written by lib/shots.py + lib/clips.py


def normalise_shot(raw, members, repair=True, notes=None, where="", fresh=False):
    """Clean one shot card dict. With repair=True the duration grows (or late lines are dropped)
    so the dialogue always fits. Appends human-readable notes to `notes`."""
    notes = notes if notes is not None else []
    raw = raw if isinstance(raw, dict) else {}
    table = _lookup(members)
    try:
        dur = int(round(float(raw.get("duration_s") or config.DEFAULT_SHOT_S)))
    except (TypeError, ValueError):
        dur = config.DEFAULT_SHOT_S
    dur = max(config.MIN_SHOT_S, min(config.MAX_SHOT_S, dur))
    chars = []
    for c in raw.get("characters") if isinstance(raw.get("characters"), list) else []:
        cid = table.get(str(c).lower().strip())
        if cid and cid not in chars:
            chars.append(cid)
    lines = []
    for d in raw.get("dialogue") if isinstance(raw.get("dialogue"), list) else []:
        if not isinstance(d, dict):
            continue
        line = safety.clean(d.get("line"), 300).strip('"“”')
        who = str(d.get("speaker") or "").lower().strip()
        if not line:
            continue
        if who in ("narrator", "narration", "voiceover", "voice-over", "vo", "v.o."):
            who = "narrator"
        elif who in table:
            who = table[who]
        else:
            notes.append("%sdropped a line by unknown speaker '%s'" % (where, safety.clean(d.get("speaker"), 30)))
            continue
        entry = {"speaker": who, "line": line}
        subtitle = safety.clean(d.get("subtitle"), 300).strip('"“”')
        if subtitle:                        # what the screen shows for this line (its English meaning); optional
            entry["subtitle"] = subtitle
        lines.append(entry)
    if repair and lines:                    # words - or characters for Japanese / Chinese / Korean text (lib/speech.py)
        need = speech.seconds_needed(_spoken(lines))
        if need > dur:
            dur = min(config.MAX_SHOT_S, need)
        while len(lines) > 1 and not speech.fits(_spoken(lines), dur):
            lines.pop()
            notes.append("%sdropped a line that did not fit the shot" % where)
    shot = {"id": raw.get("id") if store.valid_id(raw.get("id")) and not fresh else store.new_id(8),
            "duration_s": dur,
            "shot_type": closest(raw.get("shot_type"), config.SHOT_TYPES, "medium"),
            "camera_move": closest(raw.get("camera_move"), config.CAMERA_MOVES, "static"),
            "lighting": closest(raw.get("lighting"), config.LIGHTINGS, config.LIGHTINGS[0]),
            "characters": chars,
            "action": safety.clean(raw.get("action"), 600),
            "dialogue": lines[:6],
            "sound": safety.clean(raw.get("sound"), 200),
            "wardrobe": "" if fresh else wardrobe.clean(raw.get("wardrobe")),   # only people set this, never the model
            **direction.clean(raw),             # talking_to, expression, others, background (all optional)
            "still": raw.get("still") if isinstance(raw.get("still"), dict) and not fresh else None}
    if not fresh:                           # what the Shots step stores on a card survives card edits
        shot.update({k: raw[k] for k in SHOTS_STEP_FIELDS if k in raw})
    return shot


def normalise_scene(raw, members, repair=True, notes=None, fresh=False):
    """Clean one scene dict. fresh=True (model output) always gives new ids and no stills."""
    raw = raw if isinstance(raw, dict) else {}
    shots = [normalise_shot(s, members, repair, notes, fresh=fresh)
             for s in (raw.get("shots") if isinstance(raw.get("shots"), list) else []) if isinstance(s, dict)]
    return {"id": raw.get("id") if store.valid_id(raw.get("id")) and not fresh else store.new_id(8),
            "heading": safety.clean(raw.get("heading"), 80),
            "location": safety.clean(raw.get("location"), 200),
            "time_of_day": safety.clean(raw.get("time_of_day"), 40),
            "summary": safety.clean(raw.get("summary"), 300),
            "wardrobe": "" if fresh else wardrobe.clean(raw.get("wardrobe")),   # what the cast wears in this scene (optional)
            "shots": shots}


def validate(data, project, members, strict=True):
    """Check + repair a model answer. Returns (script dict or None, errors, notes).

    errors: problems the model must fix (triggers a retry). notes: small repairs, shown to the user.
    strict=False accepts a total length that is off target (with a note)."""
    errors, notes = [], []
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list) or not data["scenes"]:
        return None, ['the JSON must have a non-empty "scenes" list'], notes
    scenes = [normalise_scene(sc, members, True, notes, fresh=True) for sc in data["scenes"][:config.MAX_SCENES]]
    scenes = [sc for sc in scenes if sc["shots"]]
    if not scenes:
        return None, ['every scene needs a non-empty "shots" list'], notes
    shots = [s for sc in scenes for s in sc["shots"]]
    if len(shots) > config.MAX_SHOTS:
        errors.append("too many shots (%d) - use at most %d" % (len(shots), config.MAX_SHOTS))
    for i, s in enumerate(shots):
        if not s["action"]:
            errors.append('shot %d has no "action"' % (i + 1))
    for sc in scenes:
        if not sc["location"]:
            sc["location"] = sc["heading"] or "unspecified place"
            notes.append("scene '%s' had no location" % sc["heading"])
    bad = safety.find_minor(*safety.walk_strings(
        [[sc["heading"], sc["location"], sc["summary"]] + [[s["action"], s["sound"], s["dialogue"]]
                                                           for s in sc["shots"]] for sc in scenes]))
    if bad:
        errors.append('everybody must be an adult - remove "%s" and anything else describing a minor' % bad)
    total, target = sum(s["duration_s"] for s in shots), int(project["target_s"])
    if abs(total - target) > max(5, target * 0.25):
        msg = "the shots add up to %d seconds but the film must be about %d seconds" % (total, target)
        if strict:
            errors.append(msg + " - add or remove shots")
        else:
            notes.append(msg)
    if errors:
        return None, errors[:8], notes
    return {"title": safety.clean(data.get("title"), 80), "logline": safety.clean(data.get("logline"), 300),
            "scenes": scenes}, [], notes[:12]


# ───────────── writing (with retry and fallback) ─────────────
def write(project, members, which, on_progress=None, should_stop=None):
    """Write the script. Returns {"script", "by", "model", "fallback", "seconds", "notes", "log"}.

    which: "careful" or "fast" (the project's choice). Tries it up to twice (second time with the
    list of problems); when it is busy, down or still wrong, does the same with the other model.
    Raises ScriptError when neither model produced a usable script, llm.Cancelled when stopped."""
    log, total_s = [], 0.0
    safe = safety.check(project.get("story"), project.get("title"))
    if safe:
        raise ScriptError(safe)
    for key in (which, config.OTHER_LLM[which]):
        label = config.LLM[key]["label"]
        messages = build_messages(project, members)
        for attempt in (1, 2):
            def prog(phase, chars, _k=key, _a=attempt):
                if on_progress:
                    on_progress(_k, _a, phase, chars)
            try:
                r = llm.chat(key, messages, max_tokens=needed_tokens(project["target_s"], key, speech.language(project)),
                             on_progress=prog, should_stop=should_stop)
            except llm.Cancelled:
                raise
            except llm.Busy as e:
                log.append("%s: busy (%s)" % (label, e))
                break
            except llm.LLMError as e:
                log.append("%s: %s" % (label, e))
                break
            total_s += r["seconds"]
            data, err = llm.extract_json(r["text"])
            script, errors, notes = (None, [err], []) if data is None else validate(
                data, project, members, strict=(attempt == 1))
            if script:
                log.append("%s: wrote it in %.0f s (try %d)" % (label, r["seconds"], attempt))
                return {"script": script, "by": key, "model": r["model"], "fallback": key != which,
                        "seconds": round(total_s, 1), "notes": notes, "log": log}
            log.append("%s: try %d had problems: %s" % (label, attempt, "; ".join(errors)))
            messages = build_messages(project, members) + [
                {"role": "assistant", "content": r["text"][:12000]},
                {"role": "user", "content": "That answer cannot be used. Problems:\n- " + "\n- ".join(errors) +
                 "\nSend the complete corrected JSON object again. JSON only."}]
    raise ScriptError("no model could write the script. " + " | ".join(log))
