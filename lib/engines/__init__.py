"""engines — the registry of video engines for the Shots step.

config.ENGINES["shots"] lists the engines ({"id", "label", "module"}); each module in this
folder has a class named ENGINE. To add one: write lib/engines/<name>.py (copy h3_local.py for
the smallest example) and add one entry to config.ENGINES["shots"]. Nothing else changes.

    engines.get("h3-runpod")   the engine object (KeyError when unknown)
    engines.all()              every engine object, in the order of config
    engines.public()           what the browser shows in the engine picker
"""
import importlib

# NOTE: config is imported inside the functions on purpose. Test discovery imports every package
# __init__ before tests/__init__.py has pointed the data folder at a throw-away place; importing
# config up here once made the unit tests write into the real data/ folder. Keep it this way.
_cache = {}


def _entries():
    import config
    return config.ENGINES["shots"]


def _entry(engine_id):
    for e in _entries():
        if e["id"] == engine_id:
            return e
    raise KeyError("unknown engine '%s'" % engine_id)


def get(engine_id):
    if engine_id not in _cache:
        entry = _entry(engine_id)
        module = importlib.import_module("lib.engines." + entry["module"])
        engine = module.ENGINE()
        engine.id, engine.label = entry["id"], entry["label"]
        _cache[engine_id] = engine
    return _cache[engine_id]


def all():
    return [get(e["id"]) for e in _entries()]


def public():
    return [e.info() for e in all()]


def reset():
    """Forget loaded engines (tests change config.ENGINES and call this)."""
    _cache.clear()
