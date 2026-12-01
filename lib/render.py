"""render.py — the gate in front of every batch of shots: what would be made, what it would cost,
whether it is allowed, and the approval code.

    estimate(pid, body)   look only: the list of takes, cost + time estimate, budget checks. Sends nothing.
    request(pid, body)    the user tapped "Make …": checks again, then
                            free engine, or a paid batch under the no-code limit -> starts at once
                            paid engine -> sends an approval code (notification bot) and waits for confirm()
    confirm(pid, body)    {"approval": id, "code": "123456"} -> checks the code and the budget once more, starts

body for estimate / request: {"engine": id, "shots": "missing" | "all" | [shot ids], "takes": 1..4}
    "missing" = every shot that has no take yet.

Promises kept here:  never spend without a valid code (unless the user set a no-code limit),
never start a paid batch that does not fit the balance (minus the reserve) or the monthly budget,
never fall back from a free engine to a paid one - a fallback is only ever offered, paid -> free.
"""
import random

import config
from lib import approval, budget, cast as cast_mod, engines, jobs, projects, safety, shot_batch, shots
from lib.engines.base import EngineError

FREE_FALLBACK = "ltx-draft"            # the one-tap "make free drafts on the local machine instead"


def _plan(pid, body):
    """Work out the takes a request asks for. Returns (dict, None) or (None, error dict)."""
    project = projects.load(pid)
    if project is None:
        return None, {"ok": False, "error": "no such project"}
    try:
        engine = engines.get(body.get("engine") or project["engines"].get("shots"))
    except KeyError:
        return None, {"ok": False, "error": "unknown engine"}
    if not engine.ready:
        return None, {"ok": False, "error": engine.note or "%s is not set up yet" % engine.label, "code": "not_ready"}
    try:
        takes = max(1, min(config.MAX_TAKES_PER_REQUEST, int(body.get("takes") or 1)))
    except (TypeError, ValueError):
        takes = 1
    want = body.get("shots") or "missing"
    all_shots = projects.all_shots(project)
    if want == "missing":
        chosen = [s for s in all_shots if not s.get("takes")]
    elif want == "all":
        chosen = all_shots
    else:
        chosen = [s for s in all_shots if isinstance(want, list) and s["id"] in want]
    if not chosen:
        return None, {"ok": False, "error": "every shot already has a clip" if want == "missing" else "no such shot"}
    cast = cast_mod.by_id()
    items, plans = [], []
    for shot in chosen:
        if len(shot.get("takes") or []) + takes > config.MAX_TAKES_PER_SHOT:
            return None, {"ok": False, "error": "a shot can keep %d takes - delete some takes of shot %s first"
                                                % (config.MAX_TAKES_PER_SHOT, shot.get("n"))}
        opts = shots.resolve_opts(project, shot)
        try:
            info = shots.prompt_info(engine, project, shot, cast, opts)
        except EngineError as e:
            return None, {"ok": False, "error": str(e), "code": e.code}
        if info["problems"]:
            return None, {"ok": False, "error": "Shot %s: %s." % (shot.get("n"), info["problems"][0]), "shot": shot["id"]}
        if safety.check(info["text"]):
            return None, {"ok": False, "error": safety.MINOR_ERROR, "shot": shot["id"]}
        first = opts["seed"] if opts.get("seed") is not None else random.randrange(1, 2 ** 31 - 1)
        for k in range(takes):
            items.append({"shot": shot["id"], "seed": (first + k) % (2 ** 31)})
            plans.append(info["plan"])
    return {"project": project, "engine": engine, "items": items, "plans": plans, "shots": len(chosen),
            "takes": takes}, None


def _summary(plan, check=True):
    engine = plan["engine"]
    est = budget.estimate(engine, plan["plans"])
    pre = budget.preflight(engine, est["usd"]) if check else None
    return est, pre


def estimate(pid, body):
    plan, err = _plan(pid, body)
    if err:
        return err
    est, pre = _summary(plan)
    return {"ok": True, "engine": plan["engine"].id, "paid": plan["engine"].paid, "shots": plan["shots"],
            "takes_per_shot": plan["takes"], "estimate": est, "check": pre,
            "fallback": FREE_FALLBACK if (plan["engine"].paid and not pre["ok"]) else None}


def _busy(pid):
    job = jobs.latest(pid).get("shots")
    if job and job["status"] == "running":
        return {"ok": False, "error": "this project is already making shots - wait for it or tap Cancel"}
    return None


def request(pid, body):
    plan, err = _plan(pid, body)
    err = err or _busy(pid)
    if err:
        return err
    engine, project = plan["engine"], plan["project"]
    est, pre = _summary(plan)
    if not pre["ok"]:
        return {"ok": False, "error": pre["problems"][0]["text"], "problems": pre["problems"], "check": pre,
                "fallback": FREE_FALLBACK if engine.paid else None}
    payload = {"pid": pid, "engine": engine.id, "items": plan["items"], "estimate": est}
    if not (engine.paid and pre["needs_code"]):
        return dict(shot_batch.start(pid, payload), needs_code=False, estimate=est)
    what = ("Project: %s\n%d take(s) for %d shot(s), %.0f s of video with %s\nEstimate: about $%.2f, about %d min\n"
            "Balance $%.2f · this month $%.2f of $%.2f" % (
                project["title"], len(plan["items"]), plan["shots"], est["video_s"], engine.label, est["usd"],
                max(1, est["seconds"] // 60), pre["balance"] or 0, pre["month_spent"], pre["month_budget"]))
    sent = approval.create(what, payload)
    if not sent["ok"]:
        return sent
    return dict(sent, needs_code=True, approval=sent["id"], estimate=est, check=pre,
                message="A 6-digit code was sent to you by the notification bot on Telegram.")


def confirm(pid, body):
    if _busy(pid):
        return _busy(pid)
    payload, err = approval.verify(body.get("approval"), body.get("code"))
    if err:
        return {"ok": False, "error": err}
    if payload.get("pid") != pid:
        return {"ok": False, "error": "that code belongs to a different project"}
    engine = engines.get(payload["engine"])
    pre = budget.preflight(engine, payload["estimate"]["usd"])        # things may have changed since the code was sent
    if not pre["ok"]:
        return {"ok": False, "error": pre["problems"][0]["text"], "problems": pre["problems"],
                "fallback": FREE_FALLBACK if engine.paid else None}
    return dict(shot_batch.start(pid, payload), needs_code=False, estimate=payload["estimate"])
