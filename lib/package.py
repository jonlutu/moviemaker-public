"""package.py — the "Editor package for Final Cut Pro / DaVinci Resolve": one zip to take to the Mac.

    start(pid)  -> a background job (kind "package") that writes exports/<stamp>-package.zip

Inside the zip (one folder, so it unpacks tidily):
    <Title>/<Title>.fcpxml     the timeline for Final Cut Pro (version from the Edit settings: 1.10 or 1.9)
    <Title>/<Title>.otio       the same cut as OpenTimelineIO (DaVinci Resolve)
    <Title>/<Title>.srt        subtitles
    <Title>/README.txt         how to open it, what carries over and what does not
    <Title>/media/…            the chosen takes (the original files, untouched) and the music
Media is stored without compression (video does not shrink) and the zip is written to a temporary
name first, so a half-made package never shows up in the list.
"""
import json
import os
import re
import time
import zipfile

import config
from lib import cut as cut_mod, fcpxml, jobs, media, nle, otio, rtime, store, subtitles, timeline

README = """{title} - editor package from Movie Maker
Made {made}. Length {length} (24 frames per second, {width} x {height}).

WHAT IS IN THIS FOLDER
  {slug}.fcpxml   the timeline for Final Cut Pro (FCPXML version {version})
  {slug}.otio     the same timeline for DaVinci Resolve (OpenTimelineIO)
  {slug}.srt      subtitles
  media/          {clips} video clip(s) and {songs} music file(s) - the original files

FINAL CUT PRO (Mac)
  1. Unzip. Keep the .fcpxml and the media folder TOGETHER in the same folder.
  2. In Final Cut Pro: File > Import > XML... and choose {slug}.fcpxml.
  3. A new event "{title} (Movie Maker)" appears with a project of the same name. Open it.
  4. If clips show "Missing File" (red): select them, File > Relink Files > Original Media...,
     click Locate All, choose the media folder from this package, then Relink Files.
  5. Subtitles: File > Import > Captions... and choose {slug}.srt.
  If the import is refused: go back to Movie Maker > Edit > settings, switch "FCPXML version" to
  {other}, make the package again.

DAVINCI RESOLVE
  1. Unzip. Media page: add the media folder to the Media Pool first.
  2. File > Import > Timeline... and choose {slug}.otio (or the .fcpxml).
  3. If clips are offline: right-click them in the Media Pool > Relink Selected Clips... > the media folder.
  4. Subtitles: File > Import > Subtitle... and choose {slug}.srt.

WHAT CARRIES OVER
  clips in order with their trims - clip volume - crossfades (as Cross Dissolve) - music on its own
  lane below the picture with its start, trim and volume - title cards and text overlays (as Basic
  Title in Final Cut Pro, as markers in the .otio) - shots that are not made yet (as gaps with a marker).
WHAT DOES NOT (redo these by hand, markers show where)
  fades to/from black, dip-to-black transitions, the automatic "music quieter under speech" (ducking),
  title position and size, burned-in subtitles, the final loudness correction.

This package was checked against Apple's FCPXML rules by a program, but it has NOT been opened in a
real Final Cut Pro or Resolve by the people who built it. Tell Movie Maker's maintainer what happens.
{notes}"""


def slug(title):
    return re.sub(r"[^A-Za-z0-9]+", "-", str(title or "")).strip("-")[:50] or "Movie"


def gather_facts(cut):
    """What ffprobe says about every file that goes into the package."""
    facts = {}
    for seg in cut["segments"]:
        if seg["kind"] == "clip" and seg["file"] not in facts:
            info = media.probe(seg["file"])
            facts[seg["file"]] = {"frames": media.frame_count(seg["file"]) or seg["src_f"], "width": info["width"],
                                  "height": info["height"], "has_audio": bool(info["audio"]), "audio_rate": info["audio_rate"]}
    for m in cut["music"]:
        facts.setdefault(m["file"], {"frames": m["src_f"], "has_audio": True, "audio_rate": 44100})
    return facts


def texts(cut, names, facts, settings, made=None):
    """The four text files of a package: {"x.fcpxml": …, "x.otio": …, "x.srt": …, "README.txt": …}."""
    name, version = slug(cut["title"]), settings["fcpxml_version"]
    W, H = config.RENDER_PRESETS["standard"]["sizes"][cut["aspect"]]
    missing = sum(1 for s in cut["segments"] if s["kind"] == "placeholder")
    notes = ("\nNOTE: %d shot(s) had no clip yet; they are empty gaps in the timeline.\n" % missing) if missing else ""
    if settings["mac_folder"]:
        notes += "\nNOTE: the media paths in the .fcpxml point to %s/media - put the folder exactly there.\n" % settings["mac_folder"].rstrip("/")
    return {
        name + ".fcpxml": fcpxml.build(cut, names, facts, version, settings["mac_folder"]),
        name + ".otio": json.dumps(otio.build(cut, names, facts), indent=1, ensure_ascii=False) + "\n",
        name + ".srt": subtitles.srt_text(cut["cues"]),
        "README.txt": README.format(title=cut["title"], slug=name, made=made or time.strftime("%Y-%m-%d %H:%M"),
                                    length=rtime.clock(cut["total_f"]), width=W, height=H, version=version,
                                    other="1.9" if version == "1.10" else "1.10",
                                    clips=sum(1 for n in names.values() if n.endswith(".mp4")),
                                    songs=sum(1 for n in names.values() if not n.endswith(".mp4")), notes=notes)}


def make(job, pid):
    cut = cut_mod.plan(pid)
    if cut is None or not any(s["kind"] == "clip" for s in cut["segments"]):
        raise ValueError("there are no finished clips on the timeline yet - nothing to hand to an editor")
    settings = timeline.load(pid)["settings"]
    names, order = nle.media_names(cut)
    job.set(phase="reading the clips", pct=3)
    facts = gather_facts(cut)
    top = slug(cut["title"])
    final = store.export_path(pid, time.strftime("%Y%m%d-%H%M%S") + "-package.zip")
    os.makedirs(os.path.dirname(final), exist_ok=True)
    tmp = final + ".part"
    total, done = sum(os.path.getsize(p) for p, _n in order) or 1, 0
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for fname, text in texts(cut, names, facts, settings).items():
                z.writestr("%s/%s" % (top, fname), text, zipfile.ZIP_DEFLATED)
            for path, name in order:
                if job.stop:
                    return None
                job.set(phase="packing " + name.split("/")[-1], pct=5 + 93 * done / total)
                z.write(path, "%s/%s" % (top, name))
                done += os.path.getsize(path)
        os.replace(tmp, final)
    finally:
        store.remove(tmp)
    return {"name": os.path.basename(final), "bytes": os.path.getsize(final), "files": len(order) + 4,
            "fcpxml_version": settings["fcpxml_version"]}


def start(pid):
    if cut_mod.plan(pid) is None:
        return {"ok": False, "error": "no such project"}
    return {"ok": True, "job": jobs.start("package", pid, lambda job: make(job, pid), title="editor package")}
