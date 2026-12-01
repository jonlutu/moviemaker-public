"""budget.py — spending safety for paid engines: measured rates, the spend ledger, and the
checks that run before any paid batch.

Files (in data/):
    rates.json    what rendering really costs and how long it takes, refined after every job
    spend.jsonl   one line per paid take (measured cost) + one "adjust" line per batch that makes
                  the batch total equal to what the Runpod balance really dropped

    estimate(engine, plans)        {"usd", "seconds", "takes", "video_s"} for a list of planned takes
    preflight(engine, usd)         live balance + endpoint health + budget rules -> {"ok", "problems", …}
    month_spent()                  dollars spent this calendar month (from the ledger)
    record(...) / adjust(...)      write ledger lines            learn(...)   refine a rate

Rules enforced by preflight (paid engines only):
    * Runpod must answer and the endpoint must not be unhealthy
    * estimate <= balance - config.RESERVE_USD
    * this month's spend + estimate <= the monthly budget (Settings)
    * estimate >= the "no-code limit" (Settings) -> an approval code is needed
"""
import json
import os
import threading
import time

import config
from lib import settings, store

_lock = threading.Lock()


# ───────────── rates ─────────────
def _rates_path():
    return store.data_path("rates.json")


def rates(engine_id):
    """Measured numbers for one engine on top of config.RATE_DEFAULTS."""
    out = dict(config.RATE_DEFAULTS.get(engine_id) or {})
    saved = store.read_json(_rates_path(), {})
    if isinstance(saved, dict) and isinstance(saved.get(engine_id), dict):
        out.update(saved[engine_id])
    return out


def learn(engine_id, name, value, low=None, high=None, weight=0.5):
    """Move a rate towards a new measurement (half old, half new). Values outside [low, high] are ignored."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return
    if (low is not None and value < low) or (high is not None and value > high):
        return
    with _lock:
        saved = store.read_json(_rates_path(), {})
        saved = saved if isinstance(saved, dict) else {}
        mine = saved.setdefault(engine_id, {})
        old = mine.get(name, (config.RATE_DEFAULTS.get(engine_id) or {}).get(name))
        first = name not in mine
        mine[name] = round(value if (old is None or first) else (1 - weight) * float(old) + weight * value, 6)
        mine["samples"] = int(mine.get("samples") or 0) + 1
        mine["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        store.write_json(_rates_path(), saved)


# ───────────── ledger ─────────────
def _ledger_path():
    return store.data_path("spend.jsonl")


def _append(entry):
    entry = dict(entry, time=time.strftime("%Y-%m-%dT%H:%M:%S"))
    with _lock:
        os.makedirs(os.path.dirname(_ledger_path()), exist_ok=True)
        with open(_ledger_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def record(engine_id, project, shot, take, usd, job_id="", seconds=0, rendered_s=0, batch=""):
    """One finished (or failed-but-billed) paid take."""
    return _append({"type": "take", "engine": engine_id, "project": project, "shot": shot, "take": take,
                    "usd": round(float(usd or 0), 4), "job": job_id, "video_s": seconds,
                    "rendered_s": rendered_s, "batch": batch})


def adjust(engine_id, batch, usd, note=""):
    """Difference between the per-take sums and what the balance really dropped for a batch."""
    return _append({"type": "adjust", "engine": engine_id, "batch": batch, "usd": round(float(usd), 4), "note": note})


def ledger(limit=None):
    out = []
    try:
        with open(_ledger_path(), encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    out.append(d)
    except OSError:
        pass
    return out[-limit:] if limit else out


def month_spent(month=None):
    """Dollars spent in a month ("2026-11"; default: this month)."""
    month = month or time.strftime("%Y-%m")
    return round(sum(float(e.get("usd") or 0) for e in ledger() if str(e.get("time", "")).startswith(month)), 4)


# ───────────── estimate + checks ─────────────
def estimate(engine, plans):
    """Add up engine.estimate() over planned takes (the first one pays the cold start)."""
    usd = seconds = video = 0.0
    for i, plan in enumerate(plans):
        e = engine.estimate(plan, first=(i == 0))
        usd += e.get("usd") or 0
        seconds += e.get("seconds") or 0
        video += plan.get("seconds") or 0
    return {"usd": round(usd, 2), "seconds": int(seconds), "takes": len(plans), "video_s": round(video, 1)}


def preflight(engine, usd):
    """Everything that must be true before a batch may start.

    Returns {"ok", "problems": [{"code", "text"}], "needs_code", "balance", "month_spent",
             "month_budget", "health"}. Free engines only get their own health check.
    """
    s = settings.get()
    out = {"ok": True, "problems": [], "needs_code": False, "balance": None, "paid": engine.paid,
           "month_spent": month_spent(), "month_budget": s["monthly_budget_usd"], "health": None}

    def problem(code, text):
        out["ok"] = False
        out["problems"].append({"code": code, "text": text})

    if not engine.ready:
        problem("not_ready", engine.note or "%s is not set up yet." % engine.label)
        return out
    h = engine.health()
    out["health"] = h
    if not h.get("ok"):
        problem(h.get("code") or "unhealthy", h.get("note") or "%s is not available right now." % engine.label)
    if not engine.paid:
        return out
    out["balance"] = h.get("credit_usd")
    if out["balance"] is not None and usd > out["balance"] - config.RESERVE_USD:
        problem("balance", "Not enough Runpod credit: this would cost about $%.2f and $%.2f is left "
                           "($%.2f is always kept in reserve). Add credit at runpod.io or make free drafts."
                % (usd, out["balance"], config.RESERVE_USD))
    if out["month_spent"] + usd > s["monthly_budget_usd"]:
        problem("budget", "This would pass your monthly budget: $%.2f spent this month + about $%.2f = more than $%.2f. "
                          "Raise the budget in Settings or make free drafts."
                % (out["month_spent"], usd, s["monthly_budget_usd"]))
    out["needs_code"] = usd >= s["no_code_limit_usd"]
    return out
