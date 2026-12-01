"""fcpxml.py — writes the timeline as a Final Cut Pro project description (.fcpxml).

    build(cut, names, facts, version="1.10", mac_folder="")  ->  the XML text

    cut    from lib/cut.py          names  {file path: "media/<name>"} from lib/nle.py
    facts  {file path: {"frames", "width", "height", "has_audio", "audio_rate"}} (ffprobe, see lib/package.py)

What is written (format versions 1.9 and 1.10 use the same elements for all of this):
  resources   one <format> for the movie (24 fps = frameDuration 100/2400s), one per clip size,
              one <asset> + <media-rep src> per file, the built-in Cross Dissolve / Basic Title effects
  spine       the clips in order as <asset-clip> (offset = where in the movie, start = where in the
              source, duration; audioRole "dialogue"), <gap> for title cards and shots not made yet,
              <transition> for crossfades
  connected   music as <asset-clip lane="-1" audioRole="music">, titles as <title lane="1">,
              markers for things FCP has no simple match for (dip to black, placeholders)
Times are rational seconds on whole frames ("3600/2400s"). A connected item's offset is written in
its parent's own time (parent start + distance from the parent's beginning), as FCP expects.

Media paths: by default RELATIVE to the .fcpxml ("./media/shot-1-1-ab12cd34.mp4") - Apple documents
this ("a relative URL based on the location of the FCPXML document itself"), so the unzipped folder
works anywhere. With mac_folder set they are absolute file:// URLs under that folder instead.
NOT TESTED in a real Final Cut Pro; it is checked against Apple's DTD (see docs/ARCHITECTURE.md).
"""
import hashlib
import math
import xml.etree.ElementTree as ET
from urllib.parse import quote

import config
from lib import nle, rtime

GAP_START_F = 3600 * config.FPS          # Final Cut starts gaps and titles at one hour of their own time
CROSS_DISSOLVE = "FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265"
AUDIO_CROSSFADE = "FFAudioTransition"
BASIC_TITLE = ".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti"
TITLE_POINTS = {"s": 48, "m": 72, "l": 110}


def _db(volume):
    return "-96dB" if volume <= 0.001 else "%.1fdB" % (20 * math.log10(volume))


def _src(name, mac_folder):
    if mac_folder:
        return "file://" + quote("%s/%s" % (mac_folder.rstrip("/"), name))
    return "./" + quote(name)


def _local(item, frame):
    """A movie frame as a time inside a spine item (what a connected clip's offset must be)."""
    start = item["src_in_f"] if item["kind"] == "clip" else GAP_START_F
    return rtime.fcp(start + frame - item["offset_f"])


def build(cut, names, facts, version="1.10", mac_folder=""):
    W, H = config.RENDER_PRESETS["standard"]["sizes"][cut["aspect"]]
    root = ET.Element("fcpxml", version=version)
    res = ET.SubElement(root, "resources")
    ids = iter("r%d" % i for i in range(1, 10000))
    seq_format = next(ids)
    ET.SubElement(res, "format", id=seq_format, frameDuration=rtime.FCP_FRAME, width=str(W), height=str(H),
                  colorSpace="1-1-1 (Rec. 709)")
    formats, assets = {(W, H): seq_format}, {}
    for path, name in sorted(names.items(), key=lambda kv: kv[1]):
        f = facts[path]
        attrs = {"id": next(ids), "name": name.split("/")[-1].rsplit(".", 1)[0],
                 "uid": hashlib.md5(name.encode()).hexdigest().upper(), "start": "0s", "duration": rtime.fcp(f["frames"])}
        if f.get("width"):
            size = (f["width"], f["height"])
            if size not in formats:
                formats[size] = next(ids)
                ET.SubElement(res, "format", id=formats[size], frameDuration=rtime.FCP_FRAME, width=str(size[0]),
                              height=str(size[1]), colorSpace="1-1-1 (Rec. 709)")
            attrs.update(hasVideo="1", format=formats[size], videoSources="1")
        if f.get("has_audio"):
            attrs.update(hasAudio="1", audioSources="1", audioChannels="2", audioRate=str(f.get("audio_rate") or 48000))
        asset = ET.SubElement(res, "asset", attrs)
        ET.SubElement(asset, "media-rep", kind="original-media", src=_src(name, mac_folder))
        assets[path] = attrs["id"]
    items = nle.spine(cut)
    effects = {}

    def effect(name, uid):
        if name not in effects:
            effects[name] = next(ids)
            ET.SubElement(res, "effect", id=effects[name], name=name, uid=uid)
        return effects[name]

    event = ET.SubElement(ET.SubElement(root, "library"), "event", name="%s (Movie Maker)" % cut["title"])
    project = ET.SubElement(event, "project", name=cut["title"])
    seq = ET.SubElement(project, "sequence", format=seq_format, duration=rtime.fcp(cut["total_f"]), tcStart="0s",
                        tcFormat="NDF", audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(seq, "spine")
    anchors, markers = {}, {}

    def title(parent, text, start_f, len_f, size_key, n):
        t = ET.Element("title", ref=effect("Basic Title", BASIC_TITLE), lane="1", offset=_local(parent, start_f),
                       name=text.split("\n")[0][:60], start=rtime.fcp(GAP_START_F), duration=rtime.fcp(len_f))
        ET.SubElement(ET.SubElement(t, "text"), "text-style", ref="ts%d" % n).text = text
        ET.SubElement(ET.SubElement(t, "text-style-def", id="ts%d" % n), "text-style", font="Helvetica",
                      fontSize=str(TITLE_POINTS[size_key]), fontFace="Regular", fontColor="1 1 1 1", alignment="center")
        anchors.setdefault(id(parent), []).append(t)

    def marker(parent, frame, value):
        markers.setdefault(id(parent), []).append(
            ET.Element("marker", start=_local(parent, frame), duration=rtime.FCP_FRAME, value=value))

    n_titles = 0
    for i, it in enumerate(items):
        seg = it["seg"]
        if it["kind"] == "gap" and seg["kind"] == "card":
            n_titles += 1
            title(it, seg["text"], it["offset_f"], it["len_f"], seg["size_key"], n_titles)
        elif it["kind"] == "gap":
            marker(it, it["offset_f"], "Shot %s - not made yet" % seg["label"])
        if it["kind"] != "transition" and seg["join"] == "dip" and i + 1 < len(items):
            marker(items[i + 1], items[i + 1]["offset_f"], "Dip to black here (%.2f s)" % (seg["join_f"] / config.FPS))
    for m in cut["music"]:
        parent = nle.under(items, m["start_f"])
        clip = ET.Element("asset-clip", ref=assets[m["file"]], lane="-1", offset=_local(parent, m["start_f"]), name=m["name"],
                          start=rtime.fcp(m["in_f"]), duration=rtime.fcp(m["len_f"]), audioRole="music")
        if m["volume"] != 1:
            ET.SubElement(clip, "adjust-volume", amount=_db(m["volume"]))
        anchors.setdefault(id(parent), []).append(clip)
    for o in cut["overlays"]:
        n_titles += 1
        title(nle.under(items, o["start_f"]), o["text"], o["start_f"], o["end_f"] - o["start_f"], o["size_key"], n_titles)
    for it in items:
        seg, common = it["seg"], {"offset": rtime.fcp(it["offset_f"]), "duration": rtime.fcp(it["len_f"])}
        if it["kind"] == "transition":
            tr = ET.SubElement(spine, "transition", name="Cross Dissolve", **common)
            ET.SubElement(tr, "filter-video", ref=effect("Cross Dissolve", CROSS_DISSOLVE), name="Cross Dissolve")
            ET.SubElement(tr, "filter-audio", ref=effect("Audio Crossfade", AUDIO_CROSSFADE), name="Audio Crossfade")
            continue
        if it["kind"] == "clip":
            el = ET.SubElement(spine, "asset-clip", ref=assets[seg["file"]], name="Shot %s" % seg["label"],
                               start=rtime.fcp(it["src_in_f"]), tcFormat="NDF", audioRole="dialogue", **common)
            if seg["volume"] != 1:
                ET.SubElement(el, "adjust-volume", amount=_db(seg["volume"]))
        else:
            el = ET.SubElement(spine, "gap", name="Title card" if seg["kind"] == "card" else "Shot %s (not made yet)" % seg["label"],
                               start=rtime.fcp(GAP_START_F), **common)
        el.extend(anchors.get(id(it), []) + markers.get(id(it), []))
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode") + "\n"
