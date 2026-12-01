#!/usr/bin/env python3
"""play_check.py — proves that a clip really PLAYS (picture + sound) in a real browser.

The headless Chromium used by tools/browser_check.js has no H.264 decoder, so it cannot play the
MP4 clips. This script drives the installed Firefox (flatpak) in headless mode through its
built-in remote control ("Marionette", plain JSON over a local socket - nothing is installed),
opens the Shots screen at phone size, presses play and reports what happened.

    python3 tools/play_check.py <base url> <project id> <screenshot.png>
    e.g. python3 tools/play_check.py http://127.0.0.1:8097 6ade20d752 /tmp/playing.png

It uses a throw-away Firefox profile and removes it afterwards. Exit code 0 = the clip played.
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import time

PORT = 2828
PROFILE = os.path.expanduser("~/.var/app/org.mozilla.firefox/moviemaker-play-check")
PREFS = ('user_pref("media.autoplay.default", 0);\nuser_pref("media.autoplay.blocking_policy", 0);\n'
         'user_pref("marionette.port", %d);\nuser_pref("browser.shell.checkDefaultBrowser", false);\n'
         'user_pref("datareporting.policy.dataSubmissionEnabled", false);\n' % PORT)


class Marionette:
    def __init__(self):
        self.sock, self.n, self.buf = None, 0, b""

    def connect(self, wait_s=60):
        t0 = time.time()
        while time.time() - t0 < wait_s:
            try:
                self.sock = socket.create_connection(("127.0.0.1", PORT), timeout=60)
                self._read()                                   # the hello message
                return
            except OSError:
                time.sleep(1)
        raise SystemExit("Firefox did not open its remote-control port")

    def _read(self):
        while b":" not in self.buf:
            self.buf += self.sock.recv(65536)
        size, _, rest = self.buf.partition(b":")
        while len(rest) < int(size):
            rest += self.sock.recv(1 << 20)
        self.buf = rest[int(size):]
        return json.loads(rest[:int(size)])

    def cmd(self, name, **params):
        self.n += 1
        msg = json.dumps([0, self.n, name, params])
        self.sock.sendall(("%d:%s" % (len(msg), msg)).encode())
        _type, _id, error, result = self._read()
        if error:
            raise SystemExit("%s failed: %s" % (name, error.get("message")))
        return result.get("value") if isinstance(result, dict) and "value" in result else result

    def js(self, script, *args):
        return self.cmd("WebDriver:ExecuteScript", script=script, args=list(args))


def main():
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    base, pid, shot_png = sys.argv[1:]
    shutil.rmtree(PROFILE, ignore_errors=True)
    os.makedirs(PROFILE)
    with open(os.path.join(PROFILE, "user.js"), "w") as f:
        f.write(PREFS)
    fox = subprocess.Popen(["flatpak", "run", "org.mozilla.firefox", "--headless", "--marionette", "--no-remote",
                            "--profile", PROFILE, "--width", "412", "--height", "915"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    m = Marionette()
    ok = False
    try:
        m.connect()
        m.cmd("WebDriver:NewSession", capabilities={"alwaysMatch": {"acceptInsecureCerts": True}})
        m.cmd("WebDriver:SetWindowRect", width=412, height=915)
        m.cmd("WebDriver:Navigate", url="%s/#/p/%s/shots" % (base, pid))
        for _ in range(40):
            if m.js("return !!document.querySelector('.clipcard video')"):
                break
            time.sleep(0.5)
        else:
            raise SystemExit("no clip found on the Shots screen")
        m.js("const v = document.querySelector('.clipcard video'); v.scrollIntoView({block: 'center'}); v.muted = false;"
             " window.__play = 'starting'; v.play().then(() => window.__play = 'playing', e => window.__play = 'refused: ' + e.message);")
        time.sleep(2.5)
        r = m.js("const v = document.querySelector('.clipcard video'); const a = v.mozHasAudio;"
                 "return {play: window.__play, time: v.currentTime, paused: v.paused, width: v.videoWidth, height: v.videoHeight,"
                 " duration: v.duration, hasAudio: a, error: v.error ? v.error.message : null, frames: v.mozPaintedFrames,"
                 " src: v.currentSrc.split('/').pop()}")
        print(json.dumps(r))
        with open(shot_png, "wb") as f:
            f.write(base64.b64decode(m.cmd("WebDriver:TakeScreenshot", full=False)))
        takes = m.js("return Array.from(document.querySelectorAll('.clipcard')).map(c => c.querySelectorAll('.take').length)")
        if any(n > 1 for n in takes):                       # switch to another take and play that one too
            m.js("const c = Array.from(document.querySelectorAll('.clipcard')).find(c => c.querySelectorAll('.take').length > 1);"
                 " window.__before = c.querySelector('video').currentSrc; c.querySelector('.take:not(.on)').click();")
            time.sleep(2.5)
            sw = m.js("const c = Array.from(document.querySelectorAll('.clipcard')).find(c => c.querySelectorAll('.take').length > 1);"
                      " const v = c.querySelector('video'); return {changed: v.currentSrc !== window.__before, time: v.currentTime,"
                      " selected: c.querySelectorAll('.take.on').length}")
            print("take switch:", json.dumps(sw))
            m.js("const c = Array.from(document.querySelectorAll('.clipcard')).find(c => c.querySelectorAll('.take').length > 1);"
                 " c.querySelector('.take:not(.on)').click();")          # put the choice back
            time.sleep(0.8)
            ok = bool(sw["changed"] and sw["selected"] == 1)
        else:
            ok = True
        ok = ok and r["play"] == "playing" and r["time"] > 0.5 and r["width"] > 0 and not r["error"] and bool(r["hasAudio"])
        print("RESULT:", "the clip plays with picture and sound" if ok else "PLAYBACK PROBLEM")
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
