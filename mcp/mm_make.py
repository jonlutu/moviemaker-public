"""mm_make.py — the first half of the tools: projects, cast, script, storyboard, stills (all free).

Every tool takes the arguments dict and returns a small dict with "summary" and "next".
Nothing here deletes; "write the script again" over an existing storyboard needs replace=true.
"""
import re
import time

import mm_api as api
from mm_api import Oops, ask, call, clip

AGES = ("20s-early", "20s-late", "30s", "40s", "50s", "60s", "70s")
AGE_WORDS = {"twent": "20s-late", "thirt": "30s", "fort": "40s", "fift": "50s", "sixt": "60s", "sevent": "70s",
             "eight": "70s", "young adult": "20s-early", "middle": "40s", "elder": "70s", "senior": "60s"}
WOMAN, MAN = ("woman", "female", "she", "her", "lady", "f"), ("man", "male", "he", "him", "guy", "m")
LENGTHS = (30, 60, 120, 180, 240, 300)
ASPECTS = {"9:16": ("9:16", "vertical", "portrait", "phone", "tall"), "16:9": ("16:9", "wide", "landscape", "horizontal"),
           "1:1": ("1:1", "square")}
SHOT_TEXT = ("action", "sound", "wardrobe", "shot_type", "camera_move", "lighting", "talking_to", "expression", "others", "background")


# ───────────── small helpers ─────────────
def wait_s(a, default):
    try:
        return max(0, min(900, int(a.get("wait_s", default))))
    except (TypeError, ValueError):
        return default


def age_key(value):
    low = str(value or "").strip().lower()
    if low in AGES:
        return low
    m = re.search(r"\d+", low)
    if m:
        n = int(m.group())
        if n < 18:
            raise Oops("characters must be fictional adults (18 or older)")
        if n < 30:
            return "20s-late" if ("late" in low or 25 <= n) else "20s-early"
        return AGES[min(6, n // 10 - 1)]
    for word, key in AGE_WORDS.items():
        if word in low:
            return key
    raise Oops("give an adult age like 34, '30s' or 'late 20s'")


def who_key(value):
    low = str(value or "").strip().lower()
    words = re.findall(r"[a-z]+", low)
    return "woman" if any(w in WOMAN for w in words) else "man" if any(w in MAN for w in words) else "person"


def person(c):
    return {"id": c["id"], "name": c["name"], "age": c.get("age"), "look": clip(c.get("look"), 100),
            "outfit": clip(c.get("outfit"), 60), "voice": (c.get("voice") or {}).get("name") or "",
            "portrait": api.local("cast/%s.png" % c["id"]), "portrait_url": api.link("cast/%s.png" % c["id"])}


def outline(p, only_scene=None):
    """The storyboard in a few lines per shot."""
    name = {c["id"]: c["name"].split()[0] for c in api.cast()}
    many = len(api.pairs(p)) > 20
    scenes = []
    for sc in p.get("scenes") or []:
        if only_scene and sc["id"] != only_scene:
            continue
        shots = []
        for s in sc.get("shots") or []:
            row = {"shot": api.label(sc, s), "s": s["duration_s"], "type": s.get("shot_type"),
                   "action": clip(s.get("action"), 70 if many else 130)}
            if s.get("dialogue"):
                row["says"] = clip(" / ".join("%s: %s" % (name.get(d["speaker"], d["speaker"]), d["line"]) for d in s["dialogue"]),
                                   70 if many else 130)
            row["still"], row["clip"] = bool(s.get("still")), bool(s.get("takes"))
            shots.append(row)
        scenes.append({"scene": sc["n"], "heading": sc.get("heading"), "wardrobe": sc.get("wardrobe") or "", "shots": shots})
    return scenes


def card(p, sc, s):
    """One shot card in full (small anyway)."""
    name = {c["id"]: c["name"] for c in api.cast()}
    out = {"shot": api.label(sc, s), "id": s["id"], "duration_s": s["duration_s"], "shot_type": s.get("shot_type"),
           "camera_move": s.get("camera_move"), "lighting": s.get("lighting"), "action": s.get("action"),
           "characters": [name.get(c, c) for c in s.get("characters") or []],
           "dialogue": ["%s: %s" % (name.get(d["speaker"], d["speaker"]), d["line"]) for d in s.get("dialogue") or []],
           "sound": s.get("sound"), "wardrobe": s.get("wardrobe") or sc.get("wardrobe") or "",
           **{k: s[k] for k in ("talking_to", "expression", "others", "background") if s.get(k)},
           "words": "%s of max %s" % (s.get("words"), s.get("max_words")), "takes": len(s.get("takes") or []),
           "still": api.local("projects/%s/stills/%s.png" % (p["id"], s["id"])) if s.get("still") else ""}
    return out


# ───────────── projects ─────────────
def movie_projects(a):
    rows = []
    for it in api.projects()[:15]:
        p = call("GET", "/api/projects/" + it["id"]).get("project") or {}
        ex = call("GET", "/api/projects/%s/exports" % it["id"]).get("items") or []
        shots = [s for _sc, s in api.pairs(p)]
        rows.append({"id": it["id"], "title": it["title"], "shots": "%d of %d made" % (sum(1 for s in shots if s.get("takes")), len(shots)),
                     "minutes": round(it.get("seconds", 0) / 60.0, 1), "last_export": ex[0]["made"] if ex else "none",
                     "updated": it.get("updated")})
    return {"ok": True, "projects": rows, "summary": "%d project(s)." % len(rows),
            "next": "movie_status(project) shows what one needs next. movie_create starts a new one."}


def movie_status(a):
    p, jobs = api.project(a.get("project"))
    pid = p["id"]
    shots = [s for _sc, s in api.pairs(p)]
    n, stills, made = len(shots), sum(1 for s in shots if s.get("still")), sum(1 for s in shots if s.get("takes"))
    tl = call("GET", "/api/projects/%s/timeline" % pid)
    ex = call("GET", "/api/projects/%s/exports" % pid)
    running = [api.brief(j) for j in jobs.values() if j.get("status") == "running"]
    failed = [api.brief(j) for j in jobs.values() if j.get("status") == "error"]
    pend = api.waiting(pid)
    pieces = len((tl.get("timeline") or {}).get("video") or [])
    new = (tl.get("story") or {}).get("new", 0)
    steps = {"cast": "%d character(s)" % len(p.get("cast") or []),
             "script": ("written by the %s model" % p["script"].get("by")) if p.get("script") else ("not written" if not n else "hand-made"),
             "storyboard": "%d scene(s), %d shot(s), %d s (target %d s)" % (len(p.get("scenes") or []), n, p["totals"]["seconds"], p["target_s"]),
             "stills": "%d of %d" % (stills, n), "clips": "%d of %d shots have a clip" % (made, n),
             "timeline": "%d piece(s), %.1f s%s" % (pieces, tl.get("total_s") or 0, ", %d new shot(s) not on it" % new if pieces and new else ""),
             "exports": "%d movie(s)%s" % (len(ex.get("items") or []), ", newest " + ex["items"][0]["name"] if ex.get("items") else "")}
    if running:
        nxt = "A %s job is running (%s%%). Call movie_status again in a minute." % (running[0]["job"], running[0]["pct"])
    elif pend:
        nxt = "An approval code was sent to the user. ASK HIM for the 6 digits, then shots_confirm(project, code)."
    elif not n:
        nxt = "script_write(project) writes the script and storyboard." if p.get("story") else "The story is empty: ask the user for the story."
    elif stills < n:
        nxt = "Show the user the storyboard (storyboard tool), then stills_make(project) - free."
    elif made < n:
        nxt = "shots_estimate(project), tell the user the cost, then shots_request(project)."
    elif not pieces or new:
        nxt = "timeline_build(project)."
    elif not ex.get("items"):
        nxt = "movie_render(project)."
    else:
        nxt = "The movie is rendered. export_share(project, to='studio') or show the user the file."
    return {"ok": True, "id": pid, "title": p["title"], "aspect": p["aspect"], "steps": steps, "running": running,
            "problems": failed, "summary": "%s: %d shots, %d stills, %d clips, %d export(s)." % (p["title"], n, stills, made, len(ex.get("items") or [])),
            "next": nxt}


def movie_create(a):
    title = clip(a.get("title"), 80)
    if not title or not str(a.get("story") or "").strip():
        raise Oops("a movie needs a title and a story (a few sentences are enough)")
    if any(p["title"].lower() == title.lower() for p in api.projects()):
        raise Oops("a project called '%s' already exists" % title, "Use it (movie_status) or pick another title.")
    opts = call("GET", "/api/options").get("project") or {}
    body = {"title": title, "story": str(a["story"]), "cast": api.cast_ids(a.get("cast") or [])}
    try:
        want = float(re.sub(r"[^\d.]", "", str(a.get("length_s") or 30)) or 30)
    except ValueError:
        want = 30
    body["target_s"] = min(LENGTHS, key=lambda t: abs(t - want))
    low = str(a.get("aspect") or "9:16").strip().lower()
    body["aspect"] = next((k for k, words in ASPECTS.items() if low in words), "9:16")
    for key, choices in (("genre", opts.get("genres") or []), ("mood", opts.get("moods") or []), ("language", opts.get("languages") or [])):
        hit = [c for c in choices if c.lower() == str(a.get(key) or "").strip().lower()]
        if hit:
            body[key] = hit[0]
    p = ask("POST", "/api/projects", body)["project"]
    return {"ok": True, "id": p["id"], "title": p["title"], "length_s": p["target_s"], "aspect": p["aspect"],
            "cast": len(p["cast"]), "summary": "Made the project '%s' (%d s, %s, %d character(s)). No script yet."
            % (p["title"], p["target_s"], p["aspect"], len(p["cast"])),
            "next": "script_write(project='%s'). It is free and takes 1-5 minutes." % p["title"]}


# ───────────── cast ─────────────
def cast_list(a):
    people = [person(c) for c in api.cast()]
    return {"ok": True, "cast": people, "summary": "%d character(s): %s" % (len(people), api.names([c["name"] for c in people]) or "none"),
            "next": "cast_create makes a new one. Use the names in movie_create(cast=[...])."}


def _free_voice(gender, name):
    """A stock voice that fits (never one of the user's own cloned voices)."""
    free = [v for v in call("GET", "/api/cast/voices").get("voices") or [] if v.get("group") == "Free voices"]
    want = {"woman": "higher", "man": "lower"}.get(gender)
    pool = [v for v in free if not want or v.get("pitch") == want] or free
    return pool[sum(name.encode()) % len(pool)]["id"] if pool else ""


def cast_create(a):
    name = clip(a.get("name"), 60)
    if not name:
        raise Oops("give the character a name")
    old = [c for c in api.cast() if c["name"].lower() == name.lower()]
    if old:
        return dict(person(old[0]), ok=True, existing=True, summary="%s already exists - nothing new was made." % old[0]["name"],
                    next="Use this character, or pick another name.")
    f = {"name": name, "gender": who_key(a.get("who")), "age": age_key(a.get("age")), "look": str(a.get("look") or ""),
         "outfit": str(a.get("outfit") or ""), "personality": str(a.get("personality") or ""),
         "voice_desc": str(a.get("voice_desc") or ""), "style": str(a.get("style") or "photoreal").lower()}
    if not f["look"].strip():
        raise Oops("describe the look (face, hair, body) in a sentence")
    jobs = [j["id"] for j in ask("POST", "/api/cast/portraits", f, nxt="Fix the text and try again.")["jobs"]]
    try:
        pick = int(a.get("pick") or 0)
    except (TypeError, ValueError):
        pick = 0
    end, chosen, state = time.time() + wait_s(a, 420), None, {}
    while not chosen and time.time() < end:
        state = {j["id"]: j for j in call("GET", "/api/cast/portraits?jobs=" + ",".join(jobs)).get("jobs") or []}
        order = [jobs[pick - 1]] if 1 <= pick <= len(jobs) else jobs
        chosen = next((j for j in order if (state.get(j) or {}).get("status") == "done"), None)
        if not chosen and all((state.get(j) or {}).get("status") in ("error", "gone") for j in order):
            break
        if not chosen:
            time.sleep(api.POLL)
    if not chosen:
        call("POST", "/api/cast/discard", {"jobs": jobs})         # the app's own "cancel": unpicked candidates go
        raise Oops("the portraits were not ready in time (the Studio service is busy or its picture engine is off)",
                   "Tell the user, or try cast_create again later.")
    saved = call("POST", "/api/cast", dict(f, job=chosen, voice=_free_voice(f["gender"], name)))
    call("POST", "/api/cast/discard", {"jobs": [j for j in jobs if j != chosen]})
    if not saved["ok"]:
        raise Oops(saved.get("error") or "the character could not be saved")
    out = person(saved["item"])
    return dict(out, ok=True, summary="Made %s (%s). Portrait: %s" % (out["name"], out["age"], out["portrait"] or out["portrait_url"]),
                next="Show the user the portrait. Then movie_create(..., cast=['%s'])." % out["name"])


# ───────────── script + storyboard ─────────────
def script_write(a):
    p, jobs = api.project(a.get("project"))
    pid, shots = p["id"], api.pairs(p)
    if (jobs.get("script") or {}).get("status") == "running":
        return api.still_running(jobs["script"], "The script")
    if shots and not a.get("replace"):
        raise Oops("this project already has a storyboard (%d shots, %d stills, %d with clips). Writing the script again REPLACES it."
                   % (len(shots), sum(1 for _c, s in shots if s.get("still")), sum(1 for _c, s in shots if s.get("takes"))),
                   "Ask the user first. Only then call script_write(project, replace=true). To change one shot use shot_edit.")
    if not p.get("story"):
        raise Oops("the story is empty", "Ask the user for the story.")
    careful = a.get("careful", True) not in (False, "false", "no", 0, "fast")
    ask("PUT", "/api/projects/" + pid, {"engines": {"script": "careful" if careful else "fast"}})
    ask("POST", "/api/projects/%s/script" % pid)
    job = api.wait_job(pid, "script", wait_s(a, 300))
    if job and job.get("status") == "running":
        return api.still_running(job, "The script")
    if not job or job.get("status") != "done" or (job.get("result") or {}).get("cancelled"):
        raise Oops("the script was not written: %s" % clip((job or {}).get("error") or (job or {}).get("status") or "unknown", 200),
                   "Try script_write(project, careful=false), or tell the user.")
    p, _ = api.project(pid)
    r = job.get("result") or {}
    return {"ok": True, "title": p["title"], "written_by": r.get("by_label"), "fallback": bool(r.get("fallback")),
            "notes": [clip(x, 100) for x in (r.get("notes") or [])[:4]], "scenes": outline(p),
            "summary": "Script written: %d scene(s), %d shot(s), %d s (target %d s)." % (len(p["scenes"]), r.get("shots") or 0,
                                                                                    r.get("total_s") or 0, p["target_s"]),
            "next": "Show the user this outline and ask what to change (shot_edit, wardrobe_set). Then stills_make(project)."}


def storyboard(a):
    p, _ = api.project(a.get("project"))
    if a.get("shot"):
        sc, s = api.find_shot(p, a["shot"])
        return {"ok": True, "card": card(p, sc, s), "summary": "Shot %s of '%s'." % (api.label(sc, s), p["title"]),
                "next": "shot_edit(project, shot, ...) changes it."}
    only = api.find_scenes(p, a["scene"])[0]["id"] if a.get("scene") and str(a["scene"]).lower() != "all" else None
    return {"ok": True, "title": p["title"], "logline": clip((p.get("script") or {}).get("logline"), 200), "scenes": outline(p, only),
            "summary": "%d scene(s), %d shot(s), %d s." % (p["totals"]["scenes"], p["totals"]["shots"], p["totals"]["seconds"]),
            "next": "storyboard(project, shot='1.2') shows one card in full. shot_edit changes a card."}


def _dialogue(value, p):
    """"Alex: Hello." (one line per speaker) or a list -> the app's [{"speaker", "line"}]."""
    if isinstance(value, str):
        value = [x for x in re.split(r"\n|\s\|\s", value) if x.strip()]
    people = [c for c in api.cast() if c["id"] in (p.get("cast") or [])]
    out = []
    for item in value or []:
        who, _, line = (str(item.get("speaker") or ""), ":", str(item.get("line") or "")) if isinstance(item, dict) else str(item).partition(":")
        if not line.strip():
            raise Oops("write dialogue as 'Name: the words'", "Speakers: %s, or narrator." % api.names([c["name"] for c in people]))
        low = who.strip().lower()
        out.append({"speaker": "narrator" if low in ("narrator", "voiceover", "vo") else api.cast_ids([who], people)[0],
                    "line": line.strip().strip('"')})
    return out


def shot_edit(a):
    p, _ = api.project(a.get("project"))
    sc, s = api.find_shot(p, a.get("shot"))
    path = "/api/projects/%s/shots/%s" % (p["id"], s["id"])
    if a.get("rewrite"):
        new = ask("POST", path + "/rewrite", {"instruction": str(a["rewrite"])}, timeout=240)["project"]
    else:
        body = {k: a[k] for k in SHOT_TEXT if a.get(k) is not None}
        if a.get("duration_s") is not None:
            body["duration_s"] = a["duration_s"]
        if a.get("dialogue") is not None:
            body["dialogue"] = _dialogue(a["dialogue"], p)
        if a.get("characters") is not None:
            body["characters"] = api.cast_ids(a["characters"], [c for c in api.cast() if c["id"] in (p.get("cast") or [])])
        if not body:
            raise Oops("say what to change: action, dialogue, duration_s, shot_type, camera_move, lighting, sound, wardrobe, characters, or rewrite")
        new = ask("PUT", path, body)["project"]
    sc2, s2 = api.find_shot(new, s["id"])
    warn = []
    if s2.get("words", 0) > s2.get("max_words", 99):
        warn.append("Too many words: %d for %d s (max %d). Shorten the line or make the shot longer." % (s2["words"], s2["duration_s"], s2["max_words"]))
    if s2.get("still_stale"):
        warn.append("The still shows the old card: stills_make(project, shots='%s')." % api.label(sc2, s2))
    return {"ok": True, "card": card(new, sc2, s2), "warnings": warn, "summary": "Shot %s changed." % api.label(sc2, s2),
            "next": warn[0] if warn else "Change more cards, or stills_make(project)."}


def wardrobe_set(a):
    p, _ = api.project(a.get("project"))
    scenes = api.find_scenes(p, a.get("scene") or "all")
    text = str(a.get("text") or "")
    for sc in scenes:
        ask("PUT", "/api/projects/%s/scenes/%s" % (p["id"], sc["id"]), {"wardrobe": text})
    return {"ok": True, "scenes": [sc["n"] for sc in scenes], "wardrobe": clip(text, 200),
            "summary": "Wardrobe %s for scene %s." % ("set" if text else "cleared", ", ".join(str(sc["n"]) for sc in scenes)),
            "next": "Stills made before this show the old clothes: stills_make(project, shots='all') redoes them."}


def stills_make(a):
    p, jobs = api.project(a.get("project"))
    pid = p["id"]
    if (jobs.get("stills") or {}).get("status") == "running":
        return api.still_running(jobs["stills"], "Stills")
    want = api.shot_ids(p, a.get("shots"))
    if want == "all":
        want = [s["id"] for _sc, s in api.pairs(p)]
    ask("POST", "/api/projects/%s/stills" % pid, {"shots": want}, nxt="shots_estimate(project) is the next step.")
    job = api.wait_job(pid, "stills", wait_s(a, 180))
    if job and job.get("status") == "running":
        return api.still_running(job, "Stills")
    r = (job or {}).get("result") or {}
    p, _ = api.project(pid)
    ids = want if isinstance(want, list) else [s["id"] for _sc, s in api.pairs(p)]
    files = [f for f in (api.local("projects/%s/stills/%s.png" % (pid, i)) for i in ids) if f][:6]
    done, failed = [len(v) if isinstance(v, list) else int(v or 0) for v in (r.get("done"), r.get("failed"))]
    return {"ok": (job or {}).get("status") == "done", "done": done, "failed": failed, "files": files,
            "error": clip((job or {}).get("error"), 200) or None, "summary": "Stills: %d made, %d failed." % (done, failed),
            "next": "Show the user some stills. Then shots_estimate(project) to see what the video clips cost."}
