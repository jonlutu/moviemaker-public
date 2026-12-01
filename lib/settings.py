"""settings.py — the few app-wide settings the owner can change on the Settings screen.

Stored in data/settings.json; anything missing falls back to config.SETTINGS_DEFAULTS.
    get()          all settings as a dict
    update(body)   change some of them (checked) -> {"ok", "settings"} or {"ok": False, "error"}
"""
import threading

import config
from lib import store

_lock = threading.Lock()
# name -> (kind, lowest, highest) for numbers, or (kind, allowed values) for choices
RULES = {
    "monthly_budget_usd": ("money", 0, 500),
    "no_code_limit_usd": ("money", 0, 20),
    "realism_strength": ("float", 0.1, 1.5),
    "queue_limit_s": ("int", 120, 1800),
    "default_steps": ("choice", [s for s, _l in config.SHOT_STEPS]),
    "default_size": ("choice", [s for s, _l in config.SHOT_SIZES]),
    "default_writer": ("choice", [s for s, _l in config.SHOT_WRITERS]),
    "default_engine": ("choice", [e["id"] for e in config.ENGINES["shots"]]),
    "default_realism": ("choice", [s for s, _l in config.SHOT_REALISM]),
}


def _path():
    return store.data_path("settings.json")


def get():
    saved = store.read_json(_path(), {})
    out = dict(config.SETTINGS_DEFAULTS)
    if isinstance(saved, dict):
        out.update({k: v for k, v in saved.items() if k in out})
    return out


def check(name, value):
    """Return (clean value, None) or (None, error message) for one setting."""
    rule = RULES.get(name)
    if not rule:
        return None, "unknown setting '%s'" % name
    kind = rule[0]
    if kind == "bool":
        return bool(value), None
    if kind == "choice":
        return (value, None) if value in rule[1] else (None, "pick %s from the list" % name.replace("_", " "))
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, "%s must be a number" % name.replace("_", " ")
    if not rule[1] <= number <= rule[2]:
        return None, "%s must be between %s and %s" % (name.replace("_", " "), rule[1], rule[2])
    if kind == "int":
        return int(number), None
    return round(number, 2), None


def update(body):
    with _lock:
        current = get()
        for name, value in (body or {}).items():
            if name not in RULES:
                continue
            clean, err = check(name, value)
            if err:
                return {"ok": False, "error": err}
            current[name] = clean
        store.write_json(_path(), current)
    return {"ok": True, "settings": current}
