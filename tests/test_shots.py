"""The Shots step end to end over HTTP with a pretend engine (tests/fake_engine.py): approval-code
path, takes, clip serving, card-changed flag, and every failure / fallback decision. No network."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import http.client
import os
import shutil
import time
import unittest
from unittest import mock

from lib import approval, budget, clips, engines, projects, render, settings, shot_batch, store
from tests import fake_engine
from tests.test_server import ServerCase

# Shots are checked with ffprobe (lib/media.py); without ffmpeg on the machine these tests are skipped, not failed.
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

DONE = ["queued", "running", "done"]


class ShotsCase(ServerCase):
    def setUp(self):
        tests.assert_safe()
        for name in ("spend.jsonl", "rates.json", "settings.json", "approvals.json"):
            store.remove(store.data_path(name))
        shot_batch.POLL_S = 0.01
        self.codes = []
        patcher = mock.patch.object(approval, "notify", side_effect=lambda t: self.codes.append(t) or True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(fake_engine.uninstall)
        self.e = fake_engine.install()
        p = self.new_project(title="Shots test")
        self.pid = p["id"]
        self.base = "/api/projects/" + self.pid
        for _ in range(2):
            self.call("POST", self.base + "/scenes", {})
        self.sids = [s["id"] for s in projects.all_shots(projects.load(self.pid))]
        for n, sid in enumerate(self.sids):
            self.call("PUT", "%s/shots/%s" % (self.base, sid), {"action": "A red kite climbs over the dunes, take %d" % n})

    def code(self):
        return self.codes[-1].split("Approval code: ")[1][:6]

    def wait(self):
        for _ in range(600):
            job = self.call("GET", self.base + "/jobs", headers={})[1]["jobs"].get("shots")
            if job and job["status"] != "running":
                return job
            time.sleep(0.02)
        self.fail("the shots job did not finish")

    def view(self):
        return self.call("GET", self.base + "/shotsview?engine=fake", headers={})[1]

    def make(self, shots="missing", takes=1):
        """request -> code -> confirm -> wait. Returns the finished job."""
        r = self.call("POST", self.base + "/render/request", {"engine": "fake", "shots": shots, "takes": takes})[1]
        self.assertTrue(r["ok"] and r["needs_code"], r)
        c = self.call("POST", self.base + "/render/confirm", {"approval": r["approval"], "code": self.code()})[1]
        self.assertTrue(c["ok"], c)
        return self.wait()


class PaidPath(ShotsCase):
    def test_nothing_is_spent_without_the_code(self):
        est = self.call("POST", self.base + "/render/estimate", {"engine": "fake"})[1]
        self.assertEqual((est["ok"], est["shots"], est["estimate"]["usd"], est["check"]["needs_code"]), (True, 2, 0.5, True))
        self.assertEqual(self.codes, [])                                   # an estimate never sends a code
        r = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]
        self.assertTrue(r["needs_code"])
        self.assertNotIn("test_code", r)
        self.assertIn("about $0.50", self.codes[-1])
        self.assertIn("Shots test", self.codes[-1])
        self.assertEqual(fake_engine.LOG, [])                              # nothing submitted yet
        wrong = "%06d" % ((int(self.code()) + 1) % 1000000)
        c = self.call("POST", self.base + "/render/confirm", {"approval": r["approval"], "code": wrong})[1]
        self.assertEqual((c["ok"], c["error"]), (False, "wrong code (1 of 3 tries used)"))
        self.assertEqual(fake_engine.LOG, [])
        self.assertIsNone(self.call("GET", self.base + "/jobs", headers={})[1]["jobs"].get("shots"))
        other = self.new_project(title="Other")                            # a code is bound to its own project
        c = self.call("POST", "/api/projects/%s/render/confirm" % other["id"], {"approval": r["approval"], "code": self.code()})[1]
        self.assertFalse(c["ok"])
        self.assertEqual(fake_engine.LOG, [])

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg/ffprobe to check generated clips")

    def test_full_batch_with_code(self):
        job = self.make()
        self.assertEqual((job["status"], job["error"]), ("done", None), job)
        self.assertEqual((job["result"]["done"], job["result"]["total"]), (2, 2))
        kinds = [x[0] for x in fake_engine.LOG]
        self.assertEqual(kinds, ["begin", "submit", "fetch", "cleanup", "submit", "fetch", "cleanup", "end"])   # one at a time; cleanup after download
        v = self.view()
        self.assertEqual(v["batch"]["status"], "done")
        self.assertEqual((v["batch"]["measured_usd"], v["batch"]["overhead_usd"]), (0.55, 0.05))    # 2 takes + worker time besides them
        for shot in v["shots"]:
            self.assertEqual(len(shot["takes"]), 1)
            take = shot["takes"][0]
            self.assertEqual((shot["chosen"], take["n"], take["engine"], take["stale"], take["has_audio"]),
                             (take["id"], 1, "fake", False, True))
            self.assertEqual(take["cost_usd"], 0.25)
            for ext in ("mp4", "jpg", "json"):
                self.assertTrue(os.path.isfile(store.clip_path(self.pid, shot["id"], take["id"], ext)), ext)
            rec = store.read_json(store.clip_path(self.pid, shot["id"], take["id"], "json"), {})
            self.assertEqual((rec["engine"], rec["job_id"], rec["media"]["video"], rec["media"]["audio"]), ("fake", "fake-job", "h264", "aac"))
            self.assertIn("A red kite climbs", rec["prompt"])
        ledger = budget.ledger()
        self.assertEqual([e["type"] for e in ledger], ["take", "take", "adjust"])
        self.assertEqual(budget.month_spent(), 0.55)                       # ledger total = takes + worker overhead
        self.assertNotIn("handle", str(v["batch"]))

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg/ffprobe to check generated clips")

    def test_clip_is_served_with_ranges_and_only_from_the_whitelist(self):
        self.make(shots=[self.sids[0]])
        take = self.view()["shots"][0]["takes"][0]
        url = take["url"].split("?")[0]
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", url, headers={"Range": "bytes=0-99"})
        r = c.getresponse()
        blob = r.read()
        self.assertEqual((r.status, len(blob), r.getheader("Content-Type"), r.getheader("Accept-Ranges")), (206, 100, "video/mp4", "bytes"))
        self.assertTrue(r.getheader("Content-Range").startswith("bytes 0-99/"))
        self.assertIn(b"ftyp", blob[:16])
        c.request("GET", url)
        r = c.getresponse()
        self.assertEqual((r.status, len(r.read())), (200, os.path.getsize(store.clip_path(self.pid, self.sids[0], take["id"]))))
        c.request("GET", url, headers={"Range": "bytes=99999999-"})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 416)
        c.close()
        self.assertEqual(self.call("GET", take["poster"].split("?")[0], headers={})[0], 200)
        base = "/files/projects/%s/clips/%s/" % (self.pid, self.sids[0])
        for bad in (base + take["id"] + ".json", base + "../project.json", base + take["id"] + ".mp4/..", base + "../../project.json",
                    "/files/projects/%s/clips/%s.mp4" % (self.pid, take["id"]), base + "abcdef12.mp4", "/files/projects/%s/batch.json" % self.pid):
            self.assertEqual(self.call("GET", bad, headers={})[0], 404, bad)

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg/ffprobe to check generated clips")

    def test_takes_choose_delete_and_card_changed(self):
        sid = self.sids[0]
        self.make(shots=[sid], takes=2)
        shot = self.view()["shots"][0]
        first, second = shot["takes"]
        self.assertEqual((first["n"], second["n"], shot["chosen"]), (1, 2, first["id"]))
        self.assertEqual(second["seed"], (first["seed"] + 1) % 2 ** 31)                   # different seeds
        self.assertTrue(self.call("POST", "%s/shots/%s/takes/%s/choose" % (self.base, sid, second["id"]), {})[1]["ok"])
        self.assertEqual(self.view()["shots"][0]["chosen"], second["id"])
        r = self.call("PUT", "%s/shots/%s" % (self.base, sid), {"action": "A blue kite dives"})[1]       # edit the card
        self.assertTrue(r["ok"])
        shot = self.view()["shots"][0]
        self.assertEqual([t["stale"] for t in shot["takes"]], [True, True])              # "card changed", clips kept
        self.assertTrue(os.path.isfile(store.clip_path(self.pid, sid, second["id"])))
        self.assertTrue(self.call("DELETE", "%s/shots/%s/takes/%s" % (self.base, sid, second["id"]))[1]["ok"])
        shot = self.view()["shots"][0]
        self.assertEqual(([t["id"] for t in shot["takes"]], shot["chosen"]), ([first["id"]], first["id"]))
        self.assertFalse(os.path.exists(store.clip_path(self.pid, sid, second["id"])))
        dup = self.call("POST", "%s/shots/%s/duplicate" % (self.base, sid), {})[1]["project"]
        copy = dup["scenes"][0]["shots"][1]
        self.assertNotIn("takes", copy)
        self.assertTrue(self.call("DELETE", "%s/shots/%s" % (self.base, sid))[1]["ok"])
        self.assertFalse(os.path.exists(store.clip_dir(self.pid, sid)))

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg/ffprobe to check generated clips")

    def test_pinned_prompt_is_sent_exactly_and_options_override(self):
        sid = self.sids[0]
        r = self.call("PUT", "%s/shots/%s/prompt" % (self.base, sid), {"engine": "fake", "text": "My own words for this shot."})[1]
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.view()["shots"][0]["prompt"]["source"], "pinned")
        bad = self.call("PUT", "%s/shots/%s/prompt" % (self.base, sid), {"engine": "fake", "text": "a teenager runs"})[1]
        self.assertFalse(bad["ok"])
        self.assertTrue(self.call("PUT", "%s/shots/%s/opts" % (self.base, sid), {"seed": 1234, "steps": 8})[1]["ok"])
        self.assertFalse(self.call("PUT", "%s/shots/%s/opts" % (self.base, sid), {"steps": 5})[1]["ok"])
        self.assertEqual(self.view()["opts"]["steps"], "auto")                                    # the default
        self.assertEqual(self.view()["opts"]["realism"], "auto")
        self.assertTrue(self.call("PUT", self.base + "/shotopts", {"realism": True, "size": "480p"})[1]["ok"])
        v = self.view()
        self.assertEqual((v["opts"]["realism"], v["opts"]["size"], v["shots"][0]["opts"]), (True, "480p", {"seed": 1234, "steps": 8}))
        self.make(shots=[sid])
        submit = [x for x in fake_engine.LOG if x[0] == "submit"][0]
        self.assertEqual(submit[1:], (sid, 1234, "My own words for this shot."))
        take = self.view()["shots"][0]["takes"][0]
        self.assertEqual((take["seed"], take["steps"], take["prompt_source"]), (1234, 8, "pinned"))
        self.call("PUT", "%s/shots/%s/prompt" % (self.base, sid), {"engine": "fake", "text": ""})          # unpin
        self.assertEqual(self.view()["shots"][0]["prompt"]["source"], "rule")


class FreePath(ShotsCase):
    @unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg/ffprobe to check generated clips")
    def test_free_engine_starts_without_a_code_and_costs_nothing(self):
        self.e = fake_engine.install(paid=False)
        r = self.call("POST", self.base + "/render/request", {"engine": "fake", "shots": [self.sids[0]]})[1]
        self.assertEqual((r["ok"], r["needs_code"], r.get("started")), (True, False, True))
        self.assertEqual(self.wait()["status"], "done")
        self.assertEqual(self.codes, [])
        self.assertEqual(budget.ledger(), [])
        self.assertEqual(self.view()["shots"][0]["takes"][0]["cost_usd"], 0)

    def test_no_code_limit_lets_small_paid_batches_through(self):
        settings.update({"no_code_limit_usd": 1.0})
        r = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]
        self.assertEqual((r["ok"], r["needs_code"]), (True, False))
        self.wait()
        self.assertEqual(self.codes, [])


class Failures(ShotsCase):
    def refused(self, code):
        r = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]
        self.assertFalse(r["ok"])
        self.assertEqual([p["code"] for p in r["problems"]], [code])
        self.assertEqual(r["fallback"], "ltx-draft")                       # the one-tap free fallback is offered
        self.assertEqual((self.codes, fake_engine.LOG), ([], []))          # no code sent, nothing rendered
        return r

    def test_endpoint_unhealthy(self):
        fake_engine.ENGINE.healthy = False
        self.assertIn("unhealthy", self.refused("unhealthy")["error"])

    def test_balance_too_low(self):
        fake_engine.ENGINE.balance = 1.2                                   # $0.50 needed, $1.00 reserve
        self.assertIn("Not enough Runpod credit", self.refused("balance")["error"])

    def test_monthly_budget_exceeded(self):
        settings.update({"monthly_budget_usd": 1.0})
        budget.record("fake", "p", "s", "t", 0.8)
        self.assertIn("monthly budget", self.refused("budget")["error"])

    def test_budget_is_checked_again_when_the_code_is_typed(self):
        r = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]
        fake_engine.ENGINE.balance = 0.5                                   # the money went elsewhere meanwhile
        c = self.call("POST", self.base + "/render/confirm", {"approval": r["approval"], "code": self.code()})[1]
        self.assertFalse(c["ok"])
        self.assertEqual(c["fallback"], "ltx-draft")
        self.assertEqual(fake_engine.LOG, [])

    def test_fallback_is_free_and_never_automatic(self):
        self.assertFalse(engines.get(render.FREE_FALLBACK).paid)
        self.e = fake_engine.install(paid=False, healthy=False)            # a FREE engine that fails ...
        r = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]
        self.assertFalse(r["ok"])
        self.assertIsNone(r["fallback"])                                   # ... is never redirected to a paid one
        self.assertEqual(self.codes, [])

    def test_stuck_in_queue_is_cancelled_and_offers_fallback(self):
        self.e = fake_engine.install(script=["queued"], queue_limit=0.05)
        job = self.make()
        kinds = [x[0] for x in fake_engine.LOG]
        self.assertEqual(kinds, ["begin", "submit", "cancel", "end"])       # second shot never submitted; batch_end still ran
        b = self.view()["batch"]
        self.assertEqual((job["status"], b["status"], b["fallback"], b["problem"]["code"]), ("done", "failed", True, "no_gpu"))
        self.assertEqual([(i["state"], i["code"]) for i in b["items"]], [("failed", "no_gpu"), ("skipped", "")])
        self.assertIn("No GPU became available", b["items"][0]["error"])
        self.assertEqual(self.view()["shots"][0]["takes"], [])

    def test_cancel_mid_batch_always_ends_the_batch(self):
        self.e = fake_engine.install(script=["running"])
        r = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]
        c = self.call("POST", self.base + "/render/confirm", {"approval": r["approval"], "code": self.code()})[1]
        for _ in range(200):
            if any(x[0] == "submit" for x in fake_engine.LOG):
                break
            time.sleep(0.01)
        again = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]     # one batch per project at a time
        self.assertFalse(again["ok"])
        self.assertTrue(self.call("POST", "/api/jobs/%s/cancel" % c["job"]["id"], {})[1]["ok"])
        job = self.wait()
        self.assertEqual(job["status"], "cancelled")
        kinds = [x[0] for x in fake_engine.LOG]
        self.assertEqual(kinds, ["begin", "submit", "cancel", "end"])       # "end" = idle timeout restored for Runpod
        b = self.view()["batch"]
        self.assertEqual((b["status"], [i["state"] for i in b["items"]]), ("cancelled", ["cancelled", "cancelled"]))

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg/ffprobe to check generated clips")

    def test_one_retry_for_infrastructure_errors_only(self):
        crash = {"state": "failed", "error": "worker exited", "infra": True}
        self.e = fake_engine.install(script=[[crash], DONE, DONE])
        self.make()
        self.assertEqual([x[0] for x in fake_engine.LOG].count("submit"), 3)               # shot 1 twice, shot 2 once
        self.assertEqual([len(s["takes"]) for s in self.view()["shots"]], [1, 1])
        broken = {"state": "failed", "error": "workflow validation failed", "infra": False}
        self.e = fake_engine.install(script=[[broken], DONE])
        self.make(shots=self.sids)
        self.assertEqual([x[0] for x in fake_engine.LOG].count("submit"), 2)               # no retry; the batch goes on
        b = self.view()["batch"]
        self.assertEqual(([i["state"] for i in b["items"]], b["fallback"]), (["failed", "done"], True))

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg/ffprobe to check generated clips")

    def test_two_crashes_fail_the_shot(self):
        crash = {"state": "timed_out", "error": "timed out", "infra": True}
        self.e = fake_engine.install(script=[[crash], [crash], DONE])
        self.make()
        b = self.view()["batch"]
        self.assertEqual([i["state"] for i in b["items"]], ["failed", "done"])
        self.assertEqual([x[0] for x in fake_engine.LOG].count("submit"), 3)

    def test_restart_marks_a_running_batch_interrupted(self):
        store.write_json(os.path.join(store.project_dir(self.pid), "batch.json"),
                         {"id": "b1", "engine": "fake", "status": "running", "started": time.time(),
                          "items": [{"shot": self.sids[0], "state": "rendering", "handle": {"n": 0, "submits": 1}},
                                    {"shot": self.sids[1], "state": "waiting"}]})
        shot_batch.recover()
        b = shot_batch.state(self.pid)
        self.assertEqual((b["status"], [i["state"] for i in b["items"]], b["problem"]["code"]), ("interrupted", ["skipped", "skipped"], "restart"))
        self.assertEqual(fake_engine.LOG, [("cancel",)])                   # the unattended paid job was cancelled

    def test_unsafe_text_never_reaches_an_engine(self):
        with projects.edit(self.pid) as p:                                 # bypass the form checks on purpose
            clips.find_shot(p, self.sids[0])["action"] = "a schoolgirl runs"
        r = self.call("POST", self.base + "/render/request", {"engine": "fake"})[1]
        self.assertFalse(r["ok"])
        self.assertIn("adults", r["error"])
        self.assertEqual(fake_engine.LOG, [])


class RealEnginesOffline(ShotsCase):
    def test_views_need_no_network(self):
        for eid in ("h3-runpod", "ltx-draft", "h3-fw"):
            code, v = self.call("GET", self.base + "/shotsview?engine=" + eid, headers={})
            self.assertEqual((code, v["ok"], v["engine"]["id"], len(v["shots"])), (200, True, eid, 2))
        h3 = self.call("GET", self.base + "/shotsview?engine=h3-runpod", headers={})[1]
        self.assertTrue(h3["shots"][0]["prompt"]["text"].startswith("integrated_multimodal_description: [Shot 1]"))
        self.assertEqual(h3["shots"][0]["plan"]["mode"], "text")
        r = self.call("POST", self.base + "/render/request", {"engine": "h3-fw"})[1]
        self.assertEqual((r["ok"], r["code"]), (False, "not_ready"))
        self.assertEqual(self.call("GET", "/api/settings", headers={})[1]["settings"]["monthly_budget_usd"], 25.0)
        self.assertFalse(self.call("PUT", "/api/settings", {"monthly_budget_usd": -1})[1]["ok"])
        self.assertTrue(self.call("PUT", "/api/settings", {"monthly_budget_usd": 12.5, "no_code_limit_usd": 0})[1]["ok"])
        keys = self.call("GET", "/api/settings", headers={})[1]["keys"]
        self.assertEqual(sorted(keys[0]), ["file", "name", "present"])     # locations only, never values
