#!/usr/bin/env python3
"""package_check.py — strict self-check of an "editor package" zip made on the Export screen.

    python3 -I tools/package_check.py <package.zip> [folder with Apple's FCPXMLv1_10.dtd / FCPXMLv1_9.dtd]

It unzips into a temporary folder and checks, without any pip package:
  FCPXML  well-formed XML · every ref points to a resource · every time is a whole number of
          1/24 s frames · spine items follow each other without holes and add up to the sequence
          duration · every media-rep file exists in the package · (with the DTD folder and
          xmllint) valid against Apple's DTD for its version
  OTIO    parses as JSON · schema names · every track is as long as the FCPXML sequence · every
          target_url exists in the package
  SRT     numbered cues, times rising, inside the movie
Prints one line per check and exits 0 only when all pass. It can NOT tell whether Final Cut Pro
accepts the file - only a real import can.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote

FPS = 24
problems = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        problems.append(what)


def frames(text):
    num, _, den = str(text)[:-1].partition("/")
    n, d = int(num), int(den or 1)
    if not str(text).endswith("s") or (n * FPS) % d:
        raise ValueError(text)
    return n * FPS // d


def fcpxml(path, folder, dtd_dir):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    root = ET.fromstring(text.split("<!DOCTYPE fcpxml>", 1)[-1] if "<!DOCTYPE" in text else text)
    version = root.get("version")
    check(root.tag == "fcpxml" and version in ("1.9", "1.10"), "FCPXML is well-formed, version %s" % version)
    ids = {e.get("id") for e in root.find("resources")}
    refs = [e.get("ref") for e in root.iter() if e.get("ref") and e.tag != "text-style"]
    check(all(r in ids for r in refs), "all %d references point to a resource" % len(refs))
    bad = []
    for e in root.iter():
        for key in ("offset", "start", "duration"):
            if e.get(key):
                try:
                    frames(e.get(key))
                except ValueError:
                    bad.append("%s %s=%s" % (e.tag, key, e.get(key)))
    check(not bad, "every time sits on a 1/24 s frame" + (": " + ", ".join(bad[:3]) if bad else ""))
    seq = root.find("library/event/project/sequence")
    total, at, clips = frames(seq.get("duration")), 0, 0
    order_ok = True
    for e in seq.find("spine"):
        if e.tag == "transition":
            continue
        order_ok = order_ok and frames(e.get("offset")) == at
        at += frames(e.get("duration"))
        clips += e.tag == "asset-clip"
    check(order_ok and at == total, "spine: %d clips, no holes, adds up to the sequence (%d frames = %.3f s)" % (clips, total, total / FPS))
    missing = []
    for rep in root.iter("media-rep"):
        src = rep.get("src")
        local = os.path.join(folder, unquote(src[2:])) if src.startswith("./") else None
        if not local or not os.path.isfile(local):
            missing.append(src)
    n = len(list(root.iter("media-rep")))
    check(not missing, "all %d media files named in the FCPXML are in the package" % n + (": missing " + ", ".join(missing[:3]) if missing else ""))
    for asset in root.iter("asset"):
        clip_ends = [frames(c.get("start") or "0s") + frames(c.get("duration")) for c in root.iter("asset-clip") if c.get("ref") == asset.get("id")]
        if clip_ends and max(clip_ends) > frames(asset.get("duration")):
            check(False, "clip %s uses more than its file holds" % asset.get("name"))
    dtd = os.path.join(dtd_dir or "", "FCPXMLv%s.dtd" % version.replace(".", "_"))
    if dtd_dir and os.path.isfile(dtd) and shutil.which("xmllint"):
        r = subprocess.run(["xmllint", "--noout", "--dtdvalid", dtd, path], capture_output=True, text=True)
        check(r.returncode == 0, "valid against Apple's DTD %s" % os.path.basename(dtd) + ("" if r.returncode == 0 else ": " + r.stderr[:300]))
    else:
        print("skip  DTD validation (give the DTD folder as 2nd argument; needs xmllint)")
    return total


def otio(path, folder, total):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    tracks = d["tracks"]["children"]
    check(d["OTIO_SCHEMA"] == "Timeline.1" and d["tracks"]["OTIO_SCHEMA"] == "Stack.1" and all(t["OTIO_SCHEMA"] == "Track.1" for t in tracks),
          "OTIO parses: Timeline.1 > Stack.1 > %d tracks (%s)" % (len(tracks), ", ".join(t["name"] for t in tracks)))
    for t in tracks[:2]:
        n = sum(c["source_range"]["duration"]["value"] for c in t["children"] if c["OTIO_SCHEMA"] != "Transition.1")
        check(n == total, "OTIO track %s is %d frames long (FCPXML: %d)" % (t["name"], n, total))
    urls = [c["media_reference"]["target_url"] for t in tracks for c in t["children"] if c["OTIO_SCHEMA"].startswith("Clip.")]
    check(all(os.path.isfile(os.path.join(folder, u)) for u in urls), "all %d OTIO clip files are in the package" % len(urls))
    rates = {c["source_range"]["duration"]["rate"] for t in tracks for c in t["children"] if "source_range" in c}
    check(rates <= {24.0}, "OTIO times are all at 24 fps")


def srt(path, total):
    with open(path, encoding="utf-8") as f:
        blocks = [b for b in f.read().strip().split("\n\n") if b.strip()]
    last, ok = -1.0, True
    for i, b in enumerate(blocks):
        lines = b.split("\n")
        m = re.match(r"(\d+):(\d+):(\d+),(\d+) --> (\d+):(\d+):(\d+),(\d+)$", lines[1] if len(lines) > 2 else "")
        if lines[0] != str(i + 1) or not m:
            ok = False
            continue
        g = [int(x) for x in m.groups()]
        a, z = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000, g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        ok = ok and last <= a < z <= total / FPS + 0.01
        last = z
    check(ok, "SRT: %d cues, numbered, in order, inside the movie" % len(blocks))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    tmp = tempfile.mkdtemp(prefix="mm_package_check_")
    try:
        with zipfile.ZipFile(sys.argv[1]) as z:
            names = z.namelist()
            check(not any(n.startswith("/") or ".." in n for n in names), "zip: %d entries, all inside one folder" % len(names))
            z.extractall(tmp)
        top = os.path.join(tmp, os.listdir(tmp)[0])
        files = os.listdir(top)
        x = [f for f in files if f.endswith(".fcpxml")]
        o = [f for f in files if f.endswith(".otio")]
        s = [f for f in files if f.endswith(".srt")]
        check(len(x) == 1 and len(o) == 1 and len(s) == 1 and "README.txt" in files and os.path.isdir(os.path.join(top, "media")),
              "package holds one .fcpxml, one .otio, one .srt, README.txt and media/ (%d files)" % len(os.listdir(os.path.join(top, "media"))))
        total = fcpxml(os.path.join(top, x[0]), top, sys.argv[2] if len(sys.argv) > 2 else "")
        otio(os.path.join(top, o[0]), top, total)
        srt(os.path.join(top, s[0]), total)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("RESULT:", "package is consistent" if not problems else "%d PROBLEM(S)" % len(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
