"""mm_shots.py — the second half of the tools: video clips (the only step that can cost money),
the timeline, the render and sharing.

Money rule, kept exactly as the app has it: a paid batch starts only after the app's own budget
checks AND the 6-digit approval code the user gets from the notification bot (or under the
"no-code limit" he set in Settings). shots_confirm only passes on a code the agent was given in
chat: it never looks one up, and the app's test hook answer ("test_code") is never passed back.
"""
import re
import time

import mm_api as api
from mm_api import Oops, ask, call, clip
from mm_make import wait_s

ENGINES = {"h3-runpod": ("h3-runpod", "h3", "runpod", "paid", "best"), "ltx-draft": ("ltx-draft", "ltx", "free", "draft", "local"),
           "h3-fw": ("h3-fw",)}
PRESETS = {"draft": ("draft", "480", "480p", "fast"), "standard": ("standard", "768", "768p", "normal"),
           "high": ("high", "1080", "1080p", "hd"), "proxy": ("proxy", "preview", "360", "quick")}
OPS = {"build", "clip", "move", "split", "music_add", "music", "title_add", "title", "settings", "undo", "redo"}
OP_ALIAS = {"trim": "clip", "transition": "clip", "volume": "clip", "reorder": "move", "add_music": "music_add",
            "add_title": "title_add", "subtitles": "settings"}
PASS = ("in_s", "out_s", "volume", "fade_in_s", "fade_out_s", "start_s", "duck", "text", "duration_s", "position", "size",
        "kind", "at_s", "t", "burn_subtitles")
FREE_HINT = "Offer the user free drafts instead: shots_request(project, engine='ltx-draft')."


def _engine(value):
    low = str(value or "").strip().lower()
    if low in ("", "default", "auto"):
        return None
    for eid, words in ENGINES.items():
        if low in words:
            return eid
    raise Oops("unknown engine '%s'. Use 'h3-runpod' (paid, best) or 'ltx-draft' (free)" % value)


def _batch_body(a, p):
    body = {"shots": api.shot_ids(p, a.get("shots")), "takes": a.get("takes") or 1}
    if _engine(a.get("engine")):
        body["engine"] = _engine(a.get("engine"))
    size = str(a.get("size") or "").lower()
    if size:
        if size not in ("768p", "544p", "480p"):
            raise Oops("size is '768p' (full quality), '544p' (cheaper) or '480p'")
        ask("PUT", "/api/projects/%s/shotopts" % p["id"], {"size": size})
    return body


def _money(est, check):
    line = "%d take(s), %.0f s of video: about $%.2f, about %d min." % (est.get("takes", 0), est.get("video_s", 0), est.get("usd", 0),
                                                                       max(1, int(est.get("seconds", 0)) // 60))
    if check and check.get("paid"):
        line += " This month: $%.2f of $%.2f spent." % (check.get("month_spent") or 0, check.get("month_budget") or 0)
    return line


# ───────────── shots: estimate -> request -> (code) -> confirm ─────────────
def shots_estimate(a):
    p, _ = api.project(a.get("project"))
    r = ask("POST", "/api/projects/%s/render/estimate" % p["id"], _batch_body(a, p), timeout=60)
    est, check = r["estimate"], r.get("check") or {}
    problems = [x["text"] for x in check.get("problems") or []]
    paid = bool(r.get("paid"))
    out = {"ok": True, "engine": r["engine"], "paid": paid, "shots": r["shots"], "takes": est["takes"], "video_s": est["video_s"],
           "usd": est["usd"] if paid else 0, "minutes": max(1, est["seconds"] // 60), "allowed": bool(check.get("ok")),
           "needs_code": bool(paid and check.get("needs_code")), "problems": problems}
    if paid:
        out.update(balance_usd=round(check.get("balance") or 0, 2), month_spent_usd=round(check.get("month_spent") or 0, 2),
                   month_budget_usd=check.get("month_budget"))
    out["summary"] = ("FREE: " if not paid else "") + _money(est, check) + (" NOT possible now: " + problems[0] if problems else "")
    if problems:
        out["next"] = "Tell the user why. " + (FREE_HINT if paid else "Try again later.")
    elif paid:
        out["next"] = ("Tell the user this cost and ask if he wants it. If yes: shots_request with the same arguments%s."
                       % (" (he will get an approval code to give you)" if out["needs_code"] else ""))
    else:
        out["next"] = "It is free: shots_request with the same arguments. Drafts wait until the machine is quiet."
    return out


def shots_request(a):
    p, _ = api.project(a.get("project"))
    pid = p["id"]
    pend = api.waiting(pid)
    if pend and not a.get("again"):
        return {"ok": True, "needs_code": True, "approval": pend["approval"], "usd": pend.get("usd"),
                "summary": "A code was already sent to the user %d min ago for this project. No new message was sent."
                           % ((time.time() - pend.get("sent", time.time())) // 60),
                "next": "ASK THE USER for the 6-digit code, then shots_confirm(project, code). Only if he asks for a new code: shots_request(..., again=true)."}
    r = call("POST", "/api/projects/%s/render/request" % pid, _batch_body(a, p), timeout=90)
    if not r["ok"]:
        raise Oops(r.get("error") or "the app refused", FREE_HINT if r.get("fallback") else "Tell the user what the app said.")
    est = r.get("estimate") or {}
    if r.get("needs_code"):
        api.waiting(pid, put={"approval": r["approval"], "until": time.time() + int(r.get("valid_s") or 900), "sent": time.time(),
                              "usd": est.get("usd")})
        return {"ok": True, "needs_code": True, "started": False, "approval": r["approval"], "usd": est.get("usd"),
                "valid_minutes": int(r.get("valid_s") or 900) // 60,
                "summary": "NOT started yet. " + _money(est, r.get("check")) + " The notification bot sent the user a 6-digit approval code.",
                "next": "ASK THE USER FOR THE CODE in chat. When he types it: shots_confirm(project, code). Never guess a code."}
    api.waiting(pid, drop=True)
    return {"ok": True, "needs_code": False, "started": True, "progress": api.brief(r.get("job")),
            "summary": "Started. " + _money(est, None), "next": "shots_status(project) every minute or two until it is done."}


def shots_confirm(a):
    code = re.sub(r"[\s-]", "", str(a.get("code") or ""))
    if not re.fullmatch(r"\d{6}", code):
        raise Oops("that is not a 6-digit code", "Ask the user for the code the notification bot sent him. Never guess or invent a code.")
    p, _ = api.project(a.get("project"))
    pid = p["id"]
    pend = api.waiting(pid) or {}
    approval = str(a.get("approval") or pend.get("approval") or "")
    if not approval:
        raise Oops("no approval request is waiting for this project (it expired or was used)",
                   "Call shots_request again - the user then gets a new code.")
    r = call("POST", "/api/projects/%s/render/confirm" % pid, {"approval": approval, "code": code}, timeout=90)
    if not r["ok"]:
        err = r.get("error") or "the app refused"
        if not err.startswith("wrong code ("):                   # expired, used, cancelled, or a budget rule: the request is over
            api.waiting(pid, drop=True)
            raise Oops(err, FREE_HINT if r.get("fallback") else "Tell the user. A new shots_request sends a new code.")
        raise Oops(err, "Ask the user to read the code again. Do NOT try other numbers: 3 wrong tries cancel the request.")
    api.waiting(pid, drop=True)
    return {"ok": True, "started": True, "progress": api.brief(r.get("job")),
            "summary": "Code accepted - the batch started. " + _money(r.get("estimate") or {}, None),
            "next": "shots_status(project) every minute or two until it is done."}


def shots_status(a):
    p, jobs = api.project(a.get("project"))
    pid = p["id"]
    v = ask("GET", "/api/projects/%s/shotsview" % pid, timeout=60)
    batch, job = v.get("batch") or {}, jobs.get("shots") or {}
    rows, files = [], []
    for s in v.get("shots") or []:
        live = s.get("live") or {}
        row = {"shot": "%s.%s" % (s["scene"], s["n"]), "takes": len(s.get("takes") or [])}
        if live:
            row["now"] = "%s %s%%" % (live.get("state"), live.get("pct"))
        rows.append(row)
        if s.get("chosen"):
            files.append(api.local("projects/%s/clips/%s/%s.mp4" % (pid, s["id"], s["chosen"])))
    bad = [{"shot": next((r["shot"] for r, s in zip(rows, v["shots"]) if s["id"] == i["shot"]), "?"), "error": clip(i.get("error"), 160)}
           for i in batch.get("items") or [] if i.get("state") == "failed"]
    made, running = sum(1 for r in rows if r["takes"]), job.get("status") == "running"
    out = {"ok": True, "running": running, "progress": api.brief(job) if running else None, "clips": "%d of %d shots have a clip" % (made, len(rows)),
           "shots": rows, "failed": bad, "newest_files": [f for f in files if f][-4:]}
    if batch:
        done = sum(1 for i in batch.get("items") or [] if i.get("state") == "done")
        out["batch"] = {"engine": batch.get("engine"), "status": batch.get("status"), "done": "%d of %d takes" % (done, len(batch.get("items") or [])),
                        "problem": clip(batch.get("problem"), 200) or None, "cost_usd": batch.get("measured_usd")}
    if api.waiting(pid):
        out["waiting_for_code"] = True
    out["summary"] = "%s. %s" % (out["clips"], ("Batch %s, %s." % (batch.get("status"), out["batch"]["done"])) if batch else "No batch yet.")
    out["next"] = ("Still working: call shots_status again in a minute or two." if running else
                   "ASK THE USER for the approval code, then shots_confirm." if out.get("waiting_for_code") else
                   "Tell the user what failed. " + FREE_HINT if bad or batch.get("problem") else
                   "timeline_build(project) puts the clips in order." if made else "shots_estimate(project) first.")
    return out


# ───────────── timeline ─────────────
def _view(v, said):
    tl = v.get("timeline") or {}
    label = {s["id"]: s.get("label") for s in v.get("segments") or [] if s.get("kind") != "card"}
    clips = [{"n": i + 1, "what": label.get(c["id"]) or c["shot"], "made": bool(c.get("take")), "in_s": c["in_s"], "out_s": c["out_s"],
              "join": (c.get("transition_out") or {}).get("type", "cut")} for i, c in enumerate(tl.get("video") or [])]
    story = v.get("story") or {}
    return {"ok": True, "total_s": v.get("total_s"), "clips": clips,
            "music": [{"n": i + 1, "name": clip(m.get("name"), 40), "start_s": m.get("start_s"), "volume": m.get("volume")} for i, m in enumerate(tl.get("music") or [])],
            "titles": [{"n": i + 1, "kind": t.get("kind"), "text": clip(t.get("text"), 50)} for i, t in enumerate(tl.get("titles") or [])],
            "not_made_yet": sum(1 for c in clips if not c["made"]), "burn_subtitles": (tl.get("settings") or {}).get("burn_subtitles"),
            "summary": "%s Timeline: %d piece(s), %.1f s, %d still without a clip (shown as stills)."
                       % (said, len(clips), v.get("total_s") or 0, sum(1 for c in clips if not c["made"])) +
                       (" %d new shot(s) are not on it: timeline_build." % story["new"] if story.get("new") else ""),
            "next": "movie_render(project) makes the movie file (free). timeline_op changes the cut."}


def timeline_build(a):
    p, _ = api.project(a.get("project"))
    return _view(ask("POST", "/api/projects/%s/timeline" % p["id"], {"op": "build"}, nxt="script_write(project) comes first."), "Built.")


def _nth(items, ref, what):
    low = str(ref or "").strip().lower()
    for i, it in enumerate(items):
        if it["id"] == low or low == str(i + 1):
            return it
    raise Oops("no %s '%s' on the timeline (there are %d; use its number)" % (what, ref, len(items)), "timeline_build(project) lists them.")


def timeline_op(a):
    p, _ = api.project(a.get("project"))
    path = "/api/projects/%s/timeline" % p["id"]
    op = str(a.get("op") or "").strip().lower()
    op = OP_ALIAS.get(op, op)
    if op in ("show", "view", "list", ""):
        return _view(ask("GET", path), "")
    if op not in OPS:
        raise Oops("unknown op '%s'. Use: %s. (Removing things is done by the user in the app; 'undo' takes back the last change.)"
                   % (a.get("op"), ", ".join(sorted(OPS))))
    tl = ask("GET", path)["timeline"]
    body = {"op": op}
    body.update({k: a[k] for k in PASS if a.get(k) is not None})
    if op in ("clip", "move", "split") and not (op == "split" and a.get("t") is not None):
        ref = str(a.get("clip") or "").strip().lower()
        m = re.fullmatch(r"(\d+)\s*[.:/-]\s*(\d+)", ref)
        sid = api.find_shot(p, ref)[1]["id"] if m else None
        hit = next((c for c in tl["video"] if c["shot"] == sid), None) if m else _nth(tl["video"], ref, "clip")
        if not hit:
            raise Oops("shot %s is not on the timeline" % ref, "timeline_build(project) first.")
        body["id"] = hit["id"]
    if op == "clip" and a.get("transition"):
        kind = str(a["transition"]).lower()
        body["transition_out"] = {"type": "dip" if "dip" in kind else "crossfade" if "cross" in kind or "fade" in kind else "cut",
                                  "s": float(a.get("transition_s") or 0.5)}
    if op == "move":
        body["index"] = int(a.get("to") or 1) - 1
    if op == "music_add":
        songs = call("GET", "/api/music/library").get("items") or []
        low = str(a.get("song") or "").strip().lower()
        hit = [s for s in songs if low and (low in s["title"].lower() or low == s["file"].lower())]
        if not hit:
            return {"ok": True, "songs": [clip(s["title"], 50) for s in songs[:15]], "summary": "Pick one of Studio's songs by title.",
                    "next": "timeline_op(project, op='music_add', song='<part of a title>')."}
        body["library"] = hit[0]["file"]
    if op == "music":
        body["id"] = _nth(tl["music"], a.get("music") or 1, "music")["id"]
    if op == "title":
        body["id"] = _nth(tl["titles"], a.get("title") or 1, "title")["id"]
    return _view(ask("POST", path, body), "Done (%s)." % op)


# ───────────── render + share ─────────────
def movie_render(a):
    p, _ = api.project(a.get("project"))
    pid = p["id"]
    low = str(a.get("preset") or "draft").strip().lower()
    preset = next((k for k, words in PRESETS.items() if low in words), None)
    if not preset:
        raise Oops("preset is 'draft' (480p), 'standard' (768p), 'high' (1080p) or 'preview' (360p)")
    r = ask("POST", "/api/projects/%s/movie/render" % pid, {"preset": preset}, nxt="timeline_build(project) first, or wait for the other render.")
    job = api.wait_job(pid, "render", wait_s(a, 240))
    if job and job.get("status") == "running":
        return api.still_running(job, "The render")
    rec = (job or {}).get("result") or {}
    if not job or job.get("status") != "done" or not rec.get("name") and preset != "proxy":
        raise Oops("the render failed: %s" % clip((job or r.get("job") or {}).get("error") or "unknown", 200), "Tell the user.")
    name = "preview" if preset == "proxy" else rec["name"]
    rel = "projects/%s/exports/%s.mp4" % (pid, name)
    return {"ok": True, "export": name, "file": api.local(rel), "url": api.link(rel), "seconds": rec.get("seconds"),
            "size": "%sx%s" % (rec.get("width"), rec.get("height")), "mb": round((rec.get("bytes") or 0) / 1e6, 1),
            "summary": "Rendered '%s' (%s, %.0f s, %.1f MB)." % (p["title"], rec.get("label") or preset, rec.get("seconds") or 0, (rec.get("bytes") or 0) / 1e6),
            "next": "Show the user the file. export_share(project, to='studio') adds it to the Studio service. Say it is AI-made when shared publicly."}


def export_share(a):
    p, _ = api.project(a.get("project"))
    pid = p["id"]
    to = str(a.get("to") or "studio").strip().lower()
    if to == "package":
        ask("POST", "/api/projects/%s/package" % pid)
        job = api.wait_job(pid, "package", wait_s(a, 180))
        if job and job.get("status") == "running":
            return api.still_running(job, "The editor package")
        name = ((job or {}).get("result") or {}).get("name")
        if not name:
            raise Oops("the editor package failed: %s" % clip((job or {}).get("error"), 200))
        return {"ok": True, "file": api.local("projects/%s/exports/%s" % (pid, name)), "summary": "Editor package made (Final Cut Pro / Resolve): %s" % name,
                "next": "Tell the user where the zip is."}
    items = call("GET", "/api/projects/%s/exports" % pid).get("items") or []
    want = str(a.get("export") or "").strip()
    hit = [x for x in items if x["name"] == want] if want else items[:1]
    if not hit:
        raise Oops("there is no finished movie%s" % (" called '%s'" % want if want else " yet"), "movie_render(project) first.")
    name = hit[0]["name"]
    if to == "studio":
        r = ask("POST", "/api/projects/%s/exports/%s/studio" % (pid, name))
        return {"ok": True, "export": name, "library_file": r.get("file"), "summary": "Added '%s' to the Studio service's video library." % p["title"],
                "next": "Tell the user it is in Studio's library."}
    if to != "telegram":
        raise Oops("to is 'studio', 'telegram' or 'package'")
    if a.get("user_said_yes") is not True:
        raise Oops("sending to Telegram needs the user's yes", "Ask the user 'send it to your Telegram?'. If they say yes: export_share(project, to='telegram', user_said_yes=true).")
    ask("POST", "/api/projects/%s/exports/%s/telegram" % (pid, name))
    job = api.wait_job(pid, "send", wait_s(a, 180))
    if job and job.get("status") == "running":
        return api.still_running(job, "Sending")
    if not job or job.get("status") != "done":
        raise Oops("sending failed: %s" % clip((job or {}).get("error"), 200), "Tell the user.")
    return {"ok": True, "export": name, "summary": "Sent '%s' to the user's Telegram (Telegram bot)." % p["title"], "next": "Done."}
