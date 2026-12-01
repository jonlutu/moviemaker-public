"""movie_render.py — renders the timeline into one finished MP4 (a background job).

    start(pid, {"preset": "draft" | "standard" | "high" | "proxy"})   -> the job (kind "render")

What one render does (lib/fgraph.py writes the ffmpeg graph, lib/cut.py the exact frames):
  1. waits while the machine has less than 15 GB of free memory (config.RENDER_MIN_FREE_GB)
  2. pass 1 (not for the quick preview): the sound only, to MEASURE the loudness
  3. pass 2: picture + sound, with the loudness corrected to about -14 LUFS, H.264 + AAC, index first
  4. checks the result with ffprobe, measures its real loudness, writes the files:
        exports/<stamp>-<preset>.mp4    the movie            exports/<stamp>-<preset>.srt   subtitles
        exports/<stamp>-<preset>.json   how it was made (settings, length, size, loudness, source takes)
     the quick preview is always exports/preview.mp4 (overwritten each time, not listed)
ffmpeg is started with an argument list (no shell), at lower priority (nice), inside a work folder
that is removed afterwards. Only ONE render runs at a time in the whole app; Cancel stops ffmpeg.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time

import config
from lib import cut as cut_mod, fgraph, jobs, media, rtime, store, subtitles

_slot = threading.Lock()                 # one render at a time, whatever the project
_LOUD_KEYS = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")


class RenderError(Exception):
    pass


def free_gb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1048576
    except (OSError, ValueError):
        pass
    return 999.0


def _wait_memory(job):
    t0 = time.time()
    while free_gb() < config.RENDER_MIN_FREE_GB:
        if job.stop:
            return
        if time.time() - t0 > config.RENDER_WAIT_S:
            raise RenderError("the machine is too busy to render (less than %d GB of memory free) - try again later"
                              % config.RENDER_MIN_FREE_GB)
        job.set(phase="waiting for free memory", message="%.0f GB free, %d GB needed" % (free_gb(), config.RENDER_MIN_FREE_GB))
        time.sleep(5)


def run_ffmpeg(job, cmd, cwd, total_s, base, span, phase):
    """Run one ffmpeg command, moving the job's progress from base to base+span. Returns ffmpeg's messages.
    Raises RenderError when ffmpeg fails; returns None when the job was cancelled."""
    log_path = os.path.join(cwd, "ffmpeg.log")
    with open(log_path, "w") as log:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=log, text=True)
        try:
            for line in proc.stdout:
                if job.stop:
                    proc.terminate()
                    break
                key, _, val = line.strip().partition("=")
                if key == "out_time_us" and val.isdigit() and total_s > 0:
                    done = min(1.0, int(val) / 1e6 / total_s)
                    job.set(phase=phase, pct=base + span * done, message="%s of %s" % (
                        rtime.clock(rtime.frames(done * total_s)), rtime.clock(rtime.frames(total_s))))
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
    with open(log_path, errors="replace") as f:
        text = f.read()
    if job.stop:
        return None
    if proc.returncode != 0:
        raise RenderError("ffmpeg stopped with an error: %s" % (text.strip()[-300:] or "no message"))
    return text


def parse_loudnorm(text):
    """The measured values loudnorm prints as JSON at the end of pass 1. None when the sound is silent / unreadable."""
    blocks = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", text or "")
    try:
        d = json.loads(blocks[-1])
        out = {k: "%.2f" % float(d[k]) for k in _LOUD_KEYS}
    except (IndexError, KeyError, ValueError):
        return None
    return None if "inf" in "".join(out.values()) or float(out["input_i"]) < -60 else out


def measure(path):
    """Integrated loudness (LUFS) and true peak (dBTP) of a finished file, or (None, None)."""
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    tail = r.stderr[r.stderr.rfind("Summary:"):]
    i, p = re.search(r"I:\s*(-?[\d.]+) LUFS", tail), re.search(r"Peak:\s*(-?[\d.]+) dBFS", tail)
    return (float(i.group(1)) if i else None), (float(p.group(1)) if p else None)


def _write_work(work, built):
    with open(os.path.join(work, "graph.txt"), "w", encoding="utf-8") as f:
        f.write(built["graph"])
    for name, text in built["files"].items():
        with open(os.path.join(work, name), "w", encoding="utf-8") as f:
            f.write(text)


def render(job, pid, preset_id):
    """The work of one render job. Returns the job result (a small dict)."""
    cut = cut_mod.plan(pid)
    if cut is None or not cut["segments"]:
        raise RenderError("the timeline is empty - open Edit and tap Build from storyboard first")
    preset, total_f = config.RENDER_PRESETS[preset_id], cut["total_f"]
    total_s = total_f / config.FPS
    folder = os.path.join(store.project_dir(pid), "exports")
    work = os.path.join(folder, ".work-" + job.id)
    stamp = "preview" if preset_id == "proxy" else "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), preset_id)
    t0 = time.time()
    _wait_memory(job)
    os.makedirs(work, exist_ok=True)
    try:
        loud, split = "single", 0
        if preset["two_pass"]:
            built = fgraph.build(cut, preset_id, loud="measure", audio_only=True)
            _write_work(work, built)
            text = run_ffmpeg(job, fgraph.command(built, preset_id, total_f, "", audio_only=True), work, total_s, 0, 12,
                              "listening to the sound")
            if text is None:
                return None
            loud, split = parse_loudnorm(text), 12                 # None = silent movie: leave the level alone
        built = fgraph.build(cut, preset_id, loud=loud)
        _write_work(work, built)
        tmp = os.path.join(work, "out.mp4")
        if run_ffmpeg(job, fgraph.command(built, preset_id, total_f, "out.mp4"), work, total_s, split, 97 - split,
                      "rendering the movie") is None:
            return None
        job.set(phase="checking the file", pct=98)
        info = media.probe(tmp)
        if info["video"] != "h264" or abs(info["seconds"] - total_s) > 0.2:
            raise RenderError("the rendered file is not right (%s, %.2f s instead of %.2f s)" % (info["video"], info["seconds"], total_s))
        lufs, peak = measure(tmp)
        final = store.export_path(pid, stamp + ".mp4")
        os.replace(tmp, final)
        record = {"name": stamp, "preset": preset_id, "label": preset["label"], "made": time.strftime("%Y-%m-%dT%H:%M:%S"),
                  "project": pid, "title": cut["title"], "seconds": round(info["seconds"], 3), "frames": total_f,
                  "width": info["width"], "height": info["height"], "bytes": os.path.getsize(final),
                  "loudness_lufs": lufs, "true_peak_db": peak, "loudness_target": config.LOUDNESS["I"],
                  "loudness_mode": "two-pass" if isinstance(loud, dict) else ("none (silent)" if loud is None else "single pass"),
                  "burn_subtitles": cut["burn"], "render_s": round(time.time() - t0, 1),
                  "segments": [{"kind": s["kind"], "label": s.get("label") or s.get("text", "")[:40], "shot": s.get("shot"),
                                "take": s.get("take"), "in_s": rtime.secs(s["in_f"]), "out_s": rtime.secs(s["out_f"]),
                                "join": s["join"]} for s in cut["segments"]],
                  "music": [{"name": m["name"], "start_s": rtime.secs(m["start_f"]), "duck": m["duck"]} for m in cut["music"]]}
        if preset_id != "proxy":
            store.write_json(store.export_path(pid, stamp + ".json"), record)
            with open(store.export_path(pid, stamp + ".srt"), "w", encoding="utf-8") as f:
                f.write(subtitles.srt_text(cut["cues"]))
        return record
    finally:
        shutil.rmtree(work, ignore_errors=True)


def start(pid, body):
    preset_id = body.get("preset")
    if preset_id not in config.RENDER_PRESETS:
        return {"ok": False, "error": "pick a render size"}
    cut = cut_mod.plan(pid)
    if cut is None:
        return {"ok": False, "error": "no such project"}
    if not cut["segments"]:
        return {"ok": False, "error": "the timeline is empty - open Edit and tap Build from storyboard first"}
    if not _slot.acquire(False):
        mine = jobs.latest(pid).get("render")
        if mine and mine["status"] == "running":
            return {"ok": True, "job": dict(mine, already=True)}
        return {"ok": False, "error": "another movie is being rendered right now - try again when it is done"}

    def work(job):
        try:
            return render(job, pid, preset_id)
        finally:
            _slot.release()
    try:
        job = jobs.start("render", pid, work, title="%s · %s" % (cut["title"], config.RENDER_PRESETS[preset_id]["label"]))
    except Exception:
        _slot.release()
        raise
    if job.get("already"):
        _slot.release()
    return {"ok": True, "job": job}
