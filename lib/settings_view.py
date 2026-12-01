"""settings_view.py — what the Settings screen shows: the settings, where the keys live (never
their values), and the live Runpod status (balance, endpoint health, this month's spend, last jobs).
"""
import os

import config
from lib import budget, engines, runpod, settings

KEY_FILES = [("Runpod API key", config.RUNPOD["key_file"]),
             ("Runpod volume (S3) keys", config.RUNPOD["s3_env_file"]),
             ("notification bot token (approval codes)", config.NOTIFY_TOKEN_FILE)]


def overview():
    """Fast part (no network): settings, choices, key file locations, ledger."""
    takes = measured_takes(budget.ledger())
    return {"ok": True, "settings": settings.get(), "defaults": config.SETTINGS_DEFAULTS,
            "choices": {"engines": [{"id": e.id, "label": e.label} for e in engines.all() if e.ready],
                        "steps": [{"id": a, "label": b} for a, b in config.SHOT_STEPS],
                        "realism": [{"id": a, "label": b} for a, b in config.SHOT_REALISM],
                        "sizes": [{"id": a, "label": b} for a, b in config.SHOT_SIZES],
                        "writers": [{"id": a, "label": b} for a, b in config.SHOT_WRITERS]},
            "keys": [{"name": name, "file": path, "present": os.path.isfile(os.path.expanduser(path))}
                     for name, path in KEY_FILES],
            "month_spent": budget.month_spent(), "reserve_usd": config.RESERVE_USD,
            "last_jobs": takes[-10:][::-1], "rates": {e.id: budget.rates(e.id) for e in engines.all() if e.ready},
            "endpoint": config.RUNPOD["endpoint"], "idle_normal_s": config.RUNPOD["idle_normal_s"]}


def measured_takes(ledger):
    """The ledger's take lines with their cost corrected by the batch's "adjust" line (so each batch
    adds up to what the Runpod balance really dropped)."""
    takes = [dict(e) for e in ledger if e.get("type") == "take"]
    for adj in (e for e in ledger if e.get("type") == "adjust"):
        mine = [t for t in takes if t.get("batch") == adj.get("batch")]
        guessed = sum(t["usd"] for t in mine)
        if mine and guessed > 0:
            scale = max(0.0, guessed + adj["usd"]) / guessed
            for t in mine:
                t["usd"] = round(t["usd"] * scale, 4)
    return takes


def runpod_status():
    """Slow part (asks Runpod): balance, workers, idle timeout. Never raises."""
    out = {"ok": True, "reachable": True}
    try:
        bal = runpod.balance()
        health = runpod.health()
        out.update(balance=round(bal["balance"], 2), spend_per_hr=bal["spend_per_hr"],
                   workers=health.get("workers") or {}, jobs=health.get("jobs") or {},
                   workers_busy=runpod.workers_busy(health), idle_timeout_s=runpod.get_idle_timeout(),
                   idle_guard=runpod.idle_guard(), month_spent=budget.month_spent(),
                   month_budget=settings.get()["monthly_budget_usd"])
    except runpod.RunpodError as e:
        out.update(reachable=False, error="Runpod cannot be reached right now: %s" % e)
    return out
