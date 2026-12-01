#!/usr/bin/env python3
"""ltx_runner.py — makes ONE free LTX-2.5 draft clip on the local machine, safely.

    python3 -I ltx_runner.py --job /path/job.json        (started by lib/engines/ltx_local.py)
    python3 -I ltx_runner.py --job /path/job.json --dry-run     checks only, starts nothing

job.json: {"name", "prompt", "width", "height", "frames", "seed", "image" (path or null),
           "out" (where the mp4 goes), "status" (where progress is written), "wait_quiet_s"}

What it does, in this order (a separate ComfyUI "test copy" on its own port):
  1. takes the lock work/lock        -> only one draft at a time, on the whole machine
  2. waits until the machine is QUIET -> at least 62 GB free memory, the careful model (podman
     container named by LTX_LLM_CONTAINER) not loaded, Studio's image engine (port 8188) not running, port 8198 free
  3. stage 1: starts the ComfyUI TEST copy on port 8198, samples, saves latents, stops it
  4. stage 2: starts it again, decodes the latents to an MP4 with sound, stops it
A watchdog stops our ComfyUI the moment free memory falls under 15 GB.
It NEVER touches production ComfyUI (8188), llama-swap, the LLM gateway or the LLM container: it only waits for them.
It only ever stops the ComfyUI process it started itself (found by its own output folder).
Note: never name an environment variable TEMP.
"""
import fcntl
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ltx_graph                                             # noqa: E402

PORT = 8198
URL = "http://127.0.0.1:%d" % PORT
COMFY = os.path.expanduser(os.environ.get("LTX_COMFY_DIR", "~/ComfyUI"))
WORK = os.path.join(HERE, "work")
IN_DIR, OUT_DIR = os.path.join(WORK, "in"), os.path.join(WORK, "out")
# Measured on the bench (run2.log): a clip uses up to 44 GB while it samples. The bench script asked for
# 50 GB free; a run that starts with exactly 50 ends at 6 GB and is stopped by the watchdog (this happened in the first app test). So: 44 GB for the clip + the 15 GB that must stay free + a little margin.
QUIET_FREE_GB, WATCHDOG_GB = 62, 15
STAGE_TIMEOUT_S = 1800
FLAGS = "--fp32-vae --disable-smart-memory --bf16-text-enc --disable-comfy-compiler --disable-async-offload"


class Stop(Exception):
    """The job cannot continue. code: busy | cancelled | watchdog | failed."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


# ───────────── looking at the machine (read-only) ─────────────
def free_gb():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable"):
                return int(line.split()[1]) // 1048576
    return 0


def port_open(port):
    out = subprocess.run(["ss", "-ltn"], capture_output=True, text=True).stdout
    return any((":%d " % port) in line for line in out.splitlines())


def careful_model_loaded():
    return subprocess.run(["podman", "container", "exists", os.environ.get("LTX_LLM_CONTAINER", "llm-server")], capture_output=True).returncode == 0


def our_server_pids(proc="/proc"):
    """PIDs of the ComfyUI we started: python … main.py … --port 8198 … --output-directory <our folder>."""
    pids = []
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            with open(os.path.join(proc, name, "cmdline"), "rb") as f:
                args = f.read().decode("utf-8", "replace").split("\0")
        except OSError:
            continue
        if is_our_server(args):
            pids.append(int(name))
    return pids


def is_our_server(args):
    def after(flag):
        return args[args.index(flag) + 1] if flag in args[:-1] else None
    return "main.py" in args and after("--port") == str(PORT) and after("--output-directory") == OUT_DIR


def quiet(free=None, careful=None, studio=None, port_busy=None):
    """(True, "") when a draft may start, else (False, plain reason). Arguments are for the unit tests."""
    careful = careful_model_loaded() if careful is None else careful
    studio = port_open(8188) if studio is None else studio
    port_busy = port_open(PORT) if port_busy is None else port_busy
    free = free_gb() if free is None else free
    if studio:
        return False, "waiting for Studio's image engine to unload"
    if careful:
        return False, "waiting for the careful model to unload (it leaves by itself after 15 idle minutes)"
    if port_busy:
        return False, "waiting for another LTX test on port %d to finish" % PORT
    if free < QUIET_FREE_GB:
        return False, "waiting for memory (%d GB free, %d GB needed)" % (free, QUIET_FREE_GB)
    return True, ""


# ───────────── the job ─────────────
class Runner:
    def __init__(self, job):
        self.job = job
        self.name = job["name"]
        self.cancelled = False
        self.watchdog_hit = False
        self.status = {"state": "queued", "phase": "waiting", "message": "", "progress": 0, "error": None,
                       "code": "", "pid": os.getpid(), "waited_s": 0, "sample_s": 0, "decode_s": 0}

    def say(self, **kw):
        self.status.update(kw)
        tmp = self.job["status"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.status, f)
        os.replace(tmp, self.job["status"])

    def check(self):
        if self.cancelled:
            raise Stop("cancelled", "cancelled")
        if self.watchdog_hit:
            raise Stop("stopped to protect the machine: free memory fell under %d GB" % WATCHDOG_GB, "watchdog")

    def wait_quiet(self, limit_s, phase):
        t0, reason = time.time(), ""
        while True:
            self.check()
            ok, reason = quiet()
            if ok:
                return time.time() - t0
            if time.time() - t0 > limit_s:
                raise Stop("the machine stayed busy for %d minutes: %s" % (limit_s // 60, reason.replace("waiting for ", "")),
                           "busy")
            self.say(state="queued", phase=phase, message=reason)
            time.sleep(10)

    # ── our ComfyUI test copy ──
    def start_server(self):
        inner = ("ulimit -c 0; cd %s/ComfyUI; . %s/venv/bin/activate; export HSA_ENABLE_SDMA=0 "
                 "PYTORCH_HIP_ALLOC_CONF=backend:native,expandable_segments:True,garbage_collection_threshold:0.9,"
                 "max_split_size_mb:512; exec python main.py --listen 127.0.0.1 --port %d "
                 "--extra-model-paths-config %s --output-directory %s --input-directory %s %s"
                 % (COMFY, COMFY, PORT, os.path.join(HERE, "paths.yaml"), OUT_DIR, IN_DIR, FLAGS))
        log = open(os.path.join(WORK, "server.log"), "ab")
        subprocess.Popen(shlex.split(os.environ.get("LTX_COMFY_WRAPPER", "")) + ["bash", "-lc", inner], stdout=log, stderr=log,
                         stdin=subprocess.DEVNULL, start_new_session=True)
        for _ in range(80):
            self.check()
            try:
                urllib.request.urlopen(URL + "/system_stats", timeout=3).read()
                return
            except OSError:
                time.sleep(3)
        raise Stop("the LTX test ComfyUI did not start (see engines_local/ltx25/work/server.log)")

    def stop_server(self):
        stop_our_server()

    def watchdog(self, alive):
        while alive.is_set():
            if free_gb() < WATCHDOG_GB:
                self.watchdog_hit = True
                stop_our_server()
                return
            time.sleep(2)

    def run_graph(self, graph, phase, lo, hi, expect_s):
        req = urllib.request.Request(URL + "/prompt", data=json.dumps({"prompt": graph}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            pid = json.load(urllib.request.urlopen(req, timeout=60))["prompt_id"]
        except urllib.error.HTTPError as e:
            raise Stop("ComfyUI refused the %s workflow: %s" % (phase, e.read().decode("utf-8", "replace")[:300])) from None
        except OSError as e:
            raise Stop("ComfyUI went away before %s: %s" % (phase, e)) from None
        t0 = time.time()
        while time.time() - t0 < STAGE_TIMEOUT_S:
            self.check()
            time.sleep(3)
            self.say(state="running", phase=phase, message=phase,
                     progress=int(lo + (hi - lo) * min(0.97, (time.time() - t0) / expect_s)))
            try:
                hist = json.load(urllib.request.urlopen(URL + "/history/" + pid, timeout=20))
            except OSError:
                self.check()
                raise Stop("ComfyUI stopped during %s (see work/server.log)" % phase) from None
            if pid in hist:
                st = hist[pid].get("status") or {}
                if st.get("status_str") != "success":
                    raise Stop("%s failed inside ComfyUI: %s" % (phase, json.dumps(st.get("messages"))[-300:]))
                return time.time() - t0
        raise Stop("%s took longer than %d minutes" % (phase, STAGE_TIMEOUT_S // 60))

    def stage(self, graph, phase, lo, hi, expect_s):
        alive = threading.Event()
        alive.set()
        try:
            self.say(state="running", phase=phase, message="starting the LTX engine", progress=lo)
            self.start_server()
            threading.Thread(target=self.watchdog, args=(alive,), daemon=True).start()
            return self.run_graph(graph, phase, lo, hi, expect_s)
        finally:
            alive.clear()
            self.stop_server()                              # ALWAYS: never leave port 8198 running

    def run(self):
        job = self.job
        for d in (IN_DIR, os.path.join(OUT_DIR, "latents")):
            os.makedirs(d, exist_ok=True)
        waited = self.wait_quiet(int(job.get("wait_quiet_s") or 1200), "waiting")
        image = None
        if job.get("image") and os.path.isfile(job["image"]):
            image = self.name + os.path.splitext(job["image"])[1].lower()
            shutil.copyfile(job["image"], os.path.join(IN_DIR, image))
        sample_s = self.stage(ltx_graph.sample_graph(job["prompt"], job["width"], job["height"], job["frames"],
                                                     job["seed"], self.name, image), "sampling", 5, 50, 100)
        for kind in "va":                                   # hand the latents to stage 2 through the input folder
            made = sorted(f for f in os.listdir(os.path.join(OUT_DIR, "latents")) if f.startswith("%s-%s_" % (self.name, kind)))
            if not made:
                raise Stop("sampling finished without a latent file")
            shutil.copyfile(os.path.join(OUT_DIR, "latents", made[-1]), os.path.join(IN_DIR, "%s-%s.latent" % (self.name, kind)))
        waited += self.wait_quiet(300, "waiting to decode")
        decode_s = self.stage(ltx_graph.decode_graph(self.name), "decoding", 50, 97, 130)
        clips = sorted(f for f in os.listdir(OUT_DIR) if f.startswith(self.name + "_") and f.endswith(".mp4"))
        if not clips:
            raise Stop("decoding finished without a video file")
        os.makedirs(os.path.dirname(job["out"]), exist_ok=True)
        shutil.move(os.path.join(OUT_DIR, clips[-1]), job["out"])
        self.say(state="done", phase="done", message="", progress=100, waited_s=round(waited, 1),
                 sample_s=round(sample_s, 1), decode_s=round(decode_s, 1))

    def tidy(self):
        for folder in (IN_DIR, OUT_DIR, os.path.join(OUT_DIR, "latents")):
            for f in os.listdir(folder) if os.path.isdir(folder) else []:
                if f.startswith(self.name + "-") or f.startswith(self.name + "_") or f.startswith(self.name + "."):
                    try:
                        os.remove(os.path.join(folder, f))
                    except OSError:
                        pass


def stop_our_server(wait_s=40):
    """Stop the ComfyUI this runner started (and only that one). True when none is left."""
    pids = our_server_pids()
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    t0 = time.time()
    while our_server_pids() and time.time() - t0 < wait_s:
        time.sleep(1)
    for pid in our_server_pids():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    if pids:
        time.sleep(4)                                       # let the GPU memory come back
    return not our_server_pids()


def stop_stale():
    """For the web app's start-up: if no runner is working, make sure none of our servers is left over."""
    os.makedirs(WORK, exist_ok=True)
    with open(os.path.join(WORK, "lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False                                    # a runner is busy: leave it alone
        return stop_our_server() if our_server_pids() else True


def main():
    args = sys.argv[1:]
    if "--job" not in args:
        print(__doc__)
        return 2
    with open(args[args.index("--job") + 1], encoding="utf-8") as f:
        job = json.load(f)
    if "--dry-run" in args:
        ok, reason = quiet()
        graph = ltx_graph.sample_graph(job["prompt"], job["width"], job["height"], job["frames"], job["seed"], job["name"])
        print(json.dumps({"quiet": ok, "reason": reason, "free_gb": free_gb(), "sample_nodes": len(graph),
                          "decode_nodes": len(ltx_graph.decode_graph(job["name"])), "our_servers": our_server_pids()}))
        return 0
    os.makedirs(WORK, exist_ok=True)
    runner = Runner(job)

    def on_term(_sig, _frame):
        runner.cancelled = True
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    lock = open(os.path.join(WORK, "lock"), "w")
    try:
        runner.say(state="queued", phase="waiting", message="waiting for another draft to finish")
        while True:
            runner.check()
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(3)
        runner.run()
        return 0
    except Stop as e:
        runner.say(state="cancelled" if e.code == "cancelled" else "failed", error=str(e), code=e.code)
        return 1
    except Exception as e:                                  # anything unexpected: report it, still clean up below
        runner.say(state="failed", error="unexpected error: %r" % e, code="failed")
        return 1
    finally:
        stop_our_server()
        runner.tidy()
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
