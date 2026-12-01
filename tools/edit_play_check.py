#!/usr/bin/env python3
"""edit_play_check.py — proves that the Edit screen's preview player really PLAYS: it runs through a
title card and across a cut from one clip into the next, with the music beside it.

Uses the installed Firefox (flatpak, headless) through its remote control, like tools/play_check.py
(the headless Chromium of the other check tools can not decode H.264).

    python3 tools/edit_play_check.py <base url> <project id> <screenshot.png> [phone|laptop]

The project needs at least two finished clips on its timeline. Nothing is changed. Exit code 0 = it played.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from play_check import PREFS, PROFILE, Marionette          # noqa: E402

STATE = ("const s = MM.player.state(); const v = document.querySelector('#edstage video:not(.hide)');"
         "return Object.assign(s, {seg: MM.edit.V.segments[s.piece] ? MM.edit.V.segments[s.piece].kind + ' ' + (MM.edit.V.segments[s.piece].label || '') : null,"
         " width: v ? v.videoWidth : 0, frames: v ? v.mozPaintedFrames : 0, hasAudio: v ? v.mozHasAudio : false,"
         " error: v && v.error ? v.error.message : null, time: document.querySelector('#edtime').textContent})")


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    base, pid, shot_png = sys.argv[1:4]
    w, h = (1440, 900) if (sys.argv[4:] or ["phone"])[0] == "laptop" else (412, 915)
    shutil.rmtree(PROFILE, ignore_errors=True)
    os.makedirs(PROFILE)
    with open(os.path.join(PROFILE, "user.js"), "w") as f:
        f.write(PREFS)
    fox = subprocess.Popen(["flatpak", "run", "org.mozilla.firefox", "--headless", "--marionette", "--no-remote",
                            "--profile", PROFILE, "--width", str(w), "--height", str(h)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    m, ok = Marionette(), False
    try:
        m.connect()
        m.cmd("WebDriver:NewSession", capabilities={"alwaysMatch": {"acceptInsecureCerts": True}})
        m.cmd("WebDriver:SetWindowRect", width=w, height=h)
        m.cmd("WebDriver:Navigate", url="%s/#/p/%s/edit" % (base, pid))
        for _ in range(40):
            if m.js("return !!(window.MM && MM.edit && MM.edit.V && document.querySelector('#edplay'))"):
                break
            time.sleep(0.5)
        else:
            raise SystemExit("the Edit screen did not load")
        segs = m.js("return MM.edit.V.segments.map(s => [s.kind, s.start_s, s.len_s])")
        clips = [s for s in segs if s[0] == "clip"]
        if len(clips) < 2:
            raise SystemExit("this project needs at least two finished clips on its timeline")
        cut_at = clips[1][1]                                           # where the second clip starts
        m.js("MM.edit.setTime(arguments[0]);", max(0.0, clips[0][1] - 0.6))
        time.sleep(1.0)
        m.js("document.querySelector('#edplay').click();")
        seen = []
        t0 = time.time()
        while time.time() - t0 < clips[0][2] + 9:
            time.sleep(0.5)
            s = m.js(STATE)
            seen.append(s)
            if s["t"] > cut_at + 1.2:
                break
        with open(shot_png, "wb") as f:
            f.write(base64.b64decode(m.cmd("WebDriver:TakeScreenshot", full=False)))
        last = seen[-1]
        first_clip = [s for s in seen if s["seg"] and s["seg"].startswith("clip") and s["t"] < cut_at]
        second_clip = [s for s in seen if s["t"] > cut_at + 0.3]
        print("timeline:", json.dumps(segs[:4]), "...")
        for s in seen[::3] + [last]:
            print("  t=%.2f piece=%s clipTime=%.2f frames=%s audio=%s vol=%.2f songs=%s" % (
                s["t"], s["seg"], s["clipTime"], s["frames"], s["hasAudio"], s["clipVolume"],
                [(not x["paused"], round(x["volume"], 2)) for x in s["songs"]]))
        songs_ok = not last["songs"] or any(not x["paused"] for s in seen for x in s["songs"])
        ok = bool(first_clip and second_clip and second_clip[-1]["piece"] != first_clip[0]["piece"] and last["width"] > 0
                  and last["frames"] > 5 and last["hasAudio"] and not last["error"] and last["playing"] and songs_ok)
        m.js("MM.player.pause();")
        print("RESULT:", "the preview plays across the cut, with picture and sound%s" % (" and music" if last["songs"] else "")
              if ok else "PLAYBACK PROBLEM")
    finally:
        try:
            m.cmd("Marionette:Quit", flags=["eForceQuit"])
        except BaseException:
            pass
        try:
            fox.wait(timeout=15)
        except subprocess.TimeoutExpired:
            fox.terminate()
        shutil.rmtree(PROFILE, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
