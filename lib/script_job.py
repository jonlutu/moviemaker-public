"""script_job.py — the "Write script" button: a background job that writes the script
with the chosen model and puts the scenes into the project.

Job result (shown on the Story screen): {"by", "model", "fallback", "seconds", "notes", "log",
"shots", "total_s"}.
"""
import config
from lib import cast, jobs, llm, projects, script, store


def start(pid):
    p = projects.load(pid)
    if p is None:
        return {"ok": False, "error": "no such project"}
    return {"ok": True, "job": jobs.start("script", pid, lambda job: _work(job, pid), title=p["title"])}


def _work(job, pid):
    p = projects.load(pid)
    known = cast.by_id()
    members = [known[c] for c in p.get("cast") or [] if c in known]
    which = (p.get("engines") or {}).get("script") or config.ENGINE_DEFAULTS["script"]
    expected = script.plan_counts(p["target_s"])[0] * 480 + 400       # rough characters of JSON to expect

    def progress(key, attempt, phase, chars):
        name = config.LLM[key]["label"].split(" (")[0]
        note = "" if key == which else " (the %s model was busy or failed)" % which
        if attempt > 1:
            note += " · second try"
        if phase == "loading":
            job.set(phase="Waking up %s…%s" % (name, note), pct=3)
        elif phase == "thinking":
            job.set(phase="%s is thinking about your story…%s" % (name, note),
                    pct=min(40, 5 + chars // 400), message="%d characters of notes so far" % chars)
        else:
            job.set(phase="%s is writing the shots…%s" % (name, note),
                    pct=min(95, 40 + int(55 * chars / expected)),
                    message="%d characters written" % chars)

    try:
        r = script.write(p, members, which, on_progress=progress, should_stop=lambda: job.stop)
    except llm.Cancelled:
        return {"cancelled": True}
    job.set(phase="Saving the storyboard…", pct=97)
    with projects.edit(pid) as p:
        for s in projects.all_shots(p):                  # the old cards go, and so do their stills
            store.remove(store.still_path(pid, s["id"]) or "")
        p["scenes"] = r["script"]["scenes"]
        if r["script"]["title"] and p["title"] in ("", "Untitled movie"):
            p["title"] = r["script"]["title"]
        p["script"] = {"title": r["script"]["title"], "logline": r["script"]["logline"], "by": r["by"],
                       "model": r["model"], "asked": which, "fallback": r["fallback"],
                       "seconds": r["seconds"], "notes": r["notes"], "written": projects.now()}
        shots = projects.all_shots(p)
    return {"by": r["by"], "by_label": config.LLM[r["by"]]["label"], "model": r["model"],
            "fallback": r["fallback"], "seconds": r["seconds"], "notes": r["notes"], "log": r["log"],
            "shots": len(shots), "total_s": sum(s["duration_s"] for s in shots)}
