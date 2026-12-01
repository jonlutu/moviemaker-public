"""cast.py — the Cast: the people who appear in your movies.

A character = name + adult age + look (face, hair, body) + usual outfit (optional; a scene's
wardrobe can replace it, see lib/wardrobe.py) + personality + how they sound + one chosen portrait
+ a voice. Portraits: 3 Z-Image candidates made by Studio, the picked one is kept as
data/cast/<id>.png. Stored in data/cast.json (a list).
"""
import os
import random
import threading
import time

import config
from lib import safety, store, studio_api, wardrobe

_lock = threading.Lock()

GENDERS = {"woman": ("woman", "her"), "man": ("man", "his"), "person": ("person", "their")}
# adults only: the youngest choice is "early twenties"
AGES = {"20s-early": ("early 20s", "in %s early twenties"),
        "20s-late": ("late 20s", "in %s late twenties"),
        "30s": ("30s", "in %s thirties"),
        "40s": ("40s", "in %s forties"),
        "50s": ("50s", "in %s fifties"),
        "60s": ("60s", "in %s sixties"),
        "70s": ("70+", "in %s seventies")}
SAMPLE_LINE = "Hi, I'm %s. It's good to finally meet you. Let's make something worth watching."

# Portrait styles: key -> (label, opening phrase, closing phrase). Photoreal animates best in video.
STYLES = {
    "photoreal": ("Photoreal",
                  "Photorealistic head-and-shoulders portrait photograph of %s, an adult",
                  " Natural skin texture with visible pores and fine detail, no airbrushing, no heavy retouching,"
                  " soft natural daylight, sharp focus on the face and eyes, looking at the camera,"
                  " plain light grey backdrop, simple uncluttered background, 85mm lens, shallow depth of field,"
                  " clean character reference photo, vertical 9:16."),
    "cinematic": ("Cinematic film still",
                  "Cinematic film still, head-and-shoulders shot of %s, an adult",
                  " Shot on 35mm film with an anamorphic lens, soft motivated key light with gentle shadows,"
                  " subtle film grain, natural skin texture, muted teal and amber colour grade, sharp focus on the"
                  " face and eyes, looking toward the camera, simple dark softly lit background, shallow depth of"
                  " field, character reference frame, vertical 9:16."),
    "editorial": ("Editorial fashion",
                  "High-end editorial fashion portrait photograph, head and shoulders, of %s, an adult",
                  " Large softbox studio light, crisp detail, polished but natural skin texture, styled hair and"
                  " wardrobe, confident pose, looking at the camera, clean seamless studio backdrop in a muted tone,"
                  " magazine editorial look, 85mm lens, sharp focus on the face and eyes, vertical 9:16."),
    "street": ("Street candid",
               "Candid street photograph, head and shoulders, of %s, an adult",
               " Natural city daylight, 35mm documentary style, natural skin texture with real detail, relaxed"
               " unposed moment, glancing near the camera, softly blurred busy street behind, sharp focus on the"
               " face and eyes, true-to-life colour, vertical 9:16."),
    "animated": ("Animated / 3D",
                 "Stylised 3D animated character portrait, head and shoulders, of %s, an adult",
                 " High-quality 3D animated feature film look, adult proportions and adult facial features,"
                 " expressive eyes, soft global illumination, gentle rim light, clean simple gradient background,"
                 " sharp focus on the face, looking at the camera, character reference render, vertical 9:16."),
}
DEFAULT_STYLE = "photoreal"


# ───────────── storage ─────────────
def _path():
    return store.data_path("cast.json")


def load():
    d = store.read_json(_path(), [])
    return [c for c in d if isinstance(c, dict) and store.valid_id(c.get("id"))] if isinstance(d, list) else []


def by_id():
    return {c["id"]: c for c in load()}


def portrait_file(cid):
    return store.data_path("cast", cid + ".png")


def public(c):
    """A character as the browser sees it (adds portrait_url and style_label)."""
    c = dict(c)
    if c.get("style") not in STYLES:
        c["style"] = DEFAULT_STYLE
    c["style_label"] = STYLES[c["style"]][0]
    v = store.mtime(portrait_file(c["id"]))
    c["portrait_url"] = "/files/cast/%s.png?v=%d" % (c["id"], v) if v else ""
    return c


def listing():
    return {"items": [public(c) for c in load()]}


def options():
    """Choices for the Cast form."""
    return {"genders": [{"id": k, "label": k.capitalize()} for k in GENDERS],
            "ages": [{"id": k, "label": v[0]} for k, v in AGES.items()],
            "styles": [{"id": k, "label": v[0]} for k, v in STYLES.items()]}


# ───────────── checks ─────────────
def age_text(gender, age):
    """'a woman in her thirties' - or None when gender/age are not valid adult choices."""
    if gender not in GENDERS or age not in AGES:
        return None
    noun, pron = GENDERS[gender]
    return "a %s %s" % (noun, AGES[age][1] % pron)


def check_fields(body):
    """Validate the Cast form. Returns (fields, None) or (None, error message)."""
    name = safety.clean(body.get("name"), 60)
    look = safety.clean(body.get("look"), 600)
    pers = safety.clean(body.get("personality"), 400)
    vdesc = safety.clean(body.get("voice_desc"), 120)
    outfit = wardrobe.clean(body.get("outfit"))
    gender, age = body.get("gender") or "", body.get("age") or ""
    if not name:
        return None, "give the character a name"
    text = age_text(gender, age)
    if not text:
        return None, "pick who they are and an adult age range"
    err = safety.check(name, look, pers, vdesc, outfit)
    if err:
        return None, err
    style = body.get("style") if body.get("style") in STYLES else DEFAULT_STYLE
    return {"name": name, "gender": gender, "age_key": age, "age": text, "look": look, "outfit": outfit,
            "personality": pers, "voice_desc": vdesc, "style": style}, None


def portrait_prompt(f):
    look = wardrobe.join(f["look"].rstrip(". "), f.get("outfit"))        # the portrait shows the usual outfit
    pers = f["personality"].rstrip(". ")
    _label, head, tail = STYLES.get(f.get("style"), STYLES[DEFAULT_STYLE])
    p = head % f["age"]
    if look:
        p += ", " + look
    p += "."
    if pers:
        p += " Expression and body language hint at the personality: %s." % pers
    return p + tail


# ───────────── portraits ─────────────
def make_portraits(body):
    """Queue 3 portrait candidates in Studio."""
    f, err = check_fields(body)
    if err:
        return {"ok": False, "error": err}
    prompt = portrait_prompt(f)
    jobs = []
    try:
        for seed in random.sample(range(1, 2 ** 31 - 1), 3):
            jobs.append(studio_api.submit_image(prompt, "9:16", "portrait: " + f["name"], "portrait", seed))
    except studio_api.StudioError as e:
        for j in jobs:
            studio_api.forget(j["id"])
        return {"ok": False, "error": str(e)}
    return {"ok": True, "prompt": prompt, "jobs": jobs}


def candidate_file(jid):
    return store.data_path("candidates", jid + ".png")


def portrait_status(job_ids):
    """Progress of portrait candidates. Finished ones are copied into data/candidates/."""
    out = []
    for jid in [j for j in job_ids if store.STUDIO_JOB_RE.match(str(j))][:6]:
        entry = studio_api.ledger_get(jid)
        if not entry or entry.get("kind") != "portrait":
            out.append({"id": jid, "status": "gone"})
            continue
        if entry.get("state") == "collected" and os.path.isfile(candidate_file(jid)):
            out.append({"id": jid, "status": "done", "url": "/files/candidates/%s.png" % jid})
            continue
        try:
            j = studio_api.job(jid)
        except studio_api.StudioError as e:
            out.append({"id": jid, "status": "waiting", "phase": str(e)})
            continue
        if not j:
            out.append({"id": jid, "status": "gone"})
        elif j.get("status") == "done":
            ok = studio_api.collect(jid, candidate_file(jid))
            out.append({"id": jid, "status": "done", "url": "/files/candidates/%s.png" % jid} if ok
                       else {"id": jid, "status": "error", "error": "the picture file is missing"})
        elif j.get("status") in ("queued", "running"):
            prog = j.get("progress") or {}
            out.append({"id": jid, "status": j["status"], "pct": prog.get("pct") or 0,
                        "phase": prog.get("phase") or "", "position": j.get("position")})
        else:
            out.append({"id": jid, "status": "error", "error": j.get("error") or j.get("status")})
    return {"jobs": out}


def discard(job_ids):
    """Throw away portrait candidates that were not picked."""
    removed = []
    for jid in [j for j in job_ids if store.STUDIO_JOB_RE.match(str(j))][:12]:
        entry = studio_api.ledger_get(jid)
        if entry and entry.get("kind") == "portrait":
            studio_api.forget(jid)
            store.remove(candidate_file(jid))
            removed.append(jid)
    return {"ok": True, "removed": removed}


# ───────────── save / delete ─────────────
def save(body):
    f, err = check_fields(body)
    if err:
        return {"ok": False, "error": err}
    voice = None
    vid = body.get("voice")
    vid = vid.get("id") if isinstance(vid, dict) else vid
    if vid:
        try:
            v = studio_api.find_voice(vid)
        except studio_api.StudioError as e:
            return {"ok": False, "error": str(e)}
        if not v:
            return {"ok": False, "error": "that voice is not available any more"}
        voice = {"id": v["id"], "name": v["name"], "file": v["file"], "pitch": v.get("pitch") or ""}
    cid = str(body.get("id") or "")
    jid = str(body.get("job") or "")
    with _lock:
        items = load()
        old = next((c for c in items if c["id"] == cid), None) if cid else None
        if cid and not old:
            return {"ok": False, "error": "that character no longer exists"}
        entry = None
        if jid:
            entry = studio_api.ledger_get(jid) if store.STUDIO_JOB_RE.match(jid) else None
            if not entry or entry.get("kind") != "portrait" or not os.path.isfile(candidate_file(jid)):
                return {"ok": False, "error": "that portrait is not ready (or is gone) - make portraits again"}
        elif not old or not store.mtime(portrait_file(old["id"])):
            return {"ok": False, "error": "make portraits and pick one first"}
        if not old:
            cid = store.new_id(10)
        if entry:
            os.makedirs(os.path.dirname(portrait_file(cid)), exist_ok=True)
            os.replace(candidate_file(jid), portrait_file(cid))
            studio_api.forget(jid)
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        item = dict(f, id=cid, voice=voice, portrait="cast/%s.png" % cid,
                    seed=entry["seed"] if entry else (old or {}).get("seed"),
                    prompt=(entry["prompt"] if entry else (old or {}).get("prompt")) or "",
                    created=(old or {}).get("created") or now, updated=now)
        if old:
            items[items.index(old)] = item
        else:
            items.append(item)
        store.write_json(_path(), items)
    return {"ok": True, "item": public(item)}


def delete(cid):
    if not store.valid_id(cid):
        return {"ok": False, "error": "bad id"}
    with _lock:
        items = load()
        keep = [c for c in items if c["id"] != cid]
        if len(keep) == len(items):
            return {"ok": False, "error": "no such character"}
        store.write_json(_path(), keep)
        store.remove(portrait_file(cid))
    return {"ok": True}


# ───────────── voices ─────────────
def voices():
    try:
        return {"voices": studio_api.voices()}
    except studio_api.StudioError as e:
        return {"voices": [], "error": str(e)}


def pick_voice(gender):
    """A fitting free voice id for a random character ('' when none)."""
    try:
        vs = studio_api.voices()
    except studio_api.StudioError:
        return ""
    want = {"woman": "higher", "man": "lower"}.get(gender)
    free = [v for v in vs if v.get("group") == "Free voices"]
    pool = [v for v in free if not want or v.get("pitch") == want] or free or vs
    return random.choice(pool)["id"] if pool else ""


def voice_preview(body):
    name = safety.clean(body.get("name"), 40) or "your new character"
    if safety.check(name):
        return {"ok": False, "error": safety.MINOR_ERROR}
    vid = str(body.get("voice") or "")
    try:
        if not studio_api.find_voice(vid):
            return {"ok": False, "error": "pick a voice"}
        r = studio_api.voice_preview(vid, name)
    except studio_api.StudioError as e:
        return {"ok": False, "error": str(e)}
    if r.get("ok"):
        r["url"] = "/files/previews/%s.wav" % r["key"]
    return r
