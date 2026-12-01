"""Spending safety: approval codes (wrong x3, expiry, reuse), the budget checks, the ledger, the
Runpod idle-timeout guard. Everything that would talk to the network is mocked."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import os
import time
import unittest
from unittest import mock

import config
from lib import approval, budget, runpod, settings, store
from tests import fake_engine


def wipe(*names):
    for n in names:
        store.remove(store.data_path(n))


class Approval(unittest.TestCase):
    def setUp(self):
        wipe("approvals.json")
        self.sent = []
        patcher = mock.patch.object(approval, "notify", side_effect=lambda text: self.sent.append(text) or True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def new(self, payload=None):
        r = approval.create("2 takes, about $0.50", payload or {"pid": "p1", "items": [1, 2]})
        self.assertTrue(r["ok"], r)
        code = self.sent[-1].split("Approval code: ")[1][:6]
        self.assertRegex(code, r"^\d{6}$")
        return r["id"], code

    def test_right_code_works_once(self):
        aid, code = self.new({"pid": "p1", "n": 7})
        self.assertIn("2 takes, about $0.50", self.sent[-1])
        self.assertNotIn("test_code", approval.create("x", {}))            # the test hook is off by default
        self.assertEqual(approval.verify(aid, code), ({"pid": "p1", "n": 7}, None))
        payload, err = approval.verify(aid, code)                          # reuse
        self.assertIsNone(payload)
        self.assertIn("expired or was already used", err)

    def test_code_is_stored_hashed(self):
        aid, code = self.new()
        with open(store.data_path("approvals.json"), encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn(code, raw)
        self.assertIn('"hash"', raw)

    def test_three_wrong_codes_void_it(self):
        aid, code = self.new()
        wrong = "%06d" % ((int(code) + 1) % 1000000)
        self.assertEqual(approval.verify(aid, wrong), (None, "wrong code (1 of 3 tries used)"))
        self.assertEqual(approval.verify(aid, "12"), (None, "wrong code (2 of 3 tries used)"))
        payload, err = approval.verify(aid, wrong)
        self.assertIsNone(payload)
        self.assertIn("cancelled", err)
        self.assertIn("cancelled after 3 wrong", self.sent[-1])            # the user is told
        self.assertEqual(approval.verify(aid, code)[0], None)              # even the right code is dead now

    def test_expired_code(self):
        aid, code = self.new()
        with mock.patch.object(time, "time", return_value=time.time() + config.APPROVAL_TTL_S + 1):
            payload, err = approval.verify(aid, code)
        self.assertIsNone(payload)
        self.assertIn("expired", err)

    def test_code_for_another_request_does_not_work(self):
        a, code_a = self.new()
        b, code_b = self.new()
        if code_a != code_b:
            self.assertIsNone(approval.verify(a, code_b)[0])
        self.assertIsNotNone(approval.verify(b, code_b)[0])

    def test_no_code_when_the_message_cannot_be_sent(self):
        with mock.patch.object(approval, "notify", return_value=False):
            r = approval.create("x", {"pid": "p"})
        self.assertFalse(r["ok"])
        self.assertIn("nothing was spent", r["error"])
        self.assertEqual(store.read_json(store.data_path("approvals.json"), {}), {})

    def test_test_hook_needs_the_env_variable(self):
        with mock.patch.dict(os.environ, {"MM_TEST_APPROVAL": "1"}):
            r = approval.create("x", {})
        self.assertRegex(r["test_code"], r"^\d{6}$")


class Budget(unittest.TestCase):
    def setUp(self):
        wipe("spend.jsonl", "rates.json", "settings.json")
        self.e = fake_engine.install(balance=10.0)
        self.addCleanup(fake_engine.uninstall)

    def codes(self, usd):
        pre = budget.preflight(self.e, usd)
        return pre, [p["code"] for p in pre["problems"]]

    def test_ok_and_needs_code_by_default(self):
        pre, codes = self.codes(0.5)
        self.assertEqual((pre["ok"], codes, pre["needs_code"], pre["balance"]), (True, [], True, 10.0))
        self.assertTrue(self.codes(0.0)[0]["needs_code"])                  # limit 0.00 = always ask

    def test_no_code_limit(self):
        settings.update({"no_code_limit_usd": 0.5})
        self.assertFalse(self.codes(0.49)[0]["needs_code"])
        self.assertTrue(self.codes(0.5)[0]["needs_code"])

    def test_balance_too_low_keeps_a_reserve(self):
        self.assertEqual(self.codes(9.0)[1], [])
        pre, codes = self.codes(9.01)                                      # 10.00 - 1.00 reserve = 9.00
        self.assertEqual(codes, ["balance"])
        self.assertIn("Not enough Runpod credit", pre["problems"][0]["text"])

    def test_monthly_budget(self):
        settings.update({"monthly_budget_usd": 2.0})
        budget.record("fake", "p", "s", "t1", 1.2, "job1", 5, 70, "b1")
        budget.adjust("fake", "b1", 0.3, "tail")
        self.assertEqual(budget.month_spent(), 1.5)
        self.assertEqual(self.codes(0.5)[1], [])
        pre, codes = self.codes(0.51)
        self.assertEqual(codes, ["budget"])
        self.assertIn("monthly budget", pre["problems"][0]["text"])
        self.assertEqual(budget.month_spent("1999-01"), 0)                 # other months do not count

    def test_unhealthy_or_unreachable(self):
        fake_engine.ENGINE.healthy = False
        pre, codes = self.codes(0.1)
        self.assertEqual((pre["ok"], codes), (False, ["unhealthy"]))
        with mock.patch.object(runpod, "balance", side_effect=runpod.RunpodError("timeout")):
            from lib import engines
            pre = budget.preflight(engines.get("h3-runpod"), 0.1)
        self.assertEqual([p["code"] for p in pre["problems"]], ["unreachable"])
        self.assertIn("cannot be reached", pre["problems"][0]["text"])

    def test_free_engines_skip_money_checks(self):
        self.e = fake_engine.install(paid=False, balance=0.0)
        settings.update({"monthly_budget_usd": 0})
        pre, codes = self.codes(0.0)
        self.assertEqual((pre["ok"], pre["needs_code"], codes), (True, False, []))

    def test_settings_show_measured_costs(self):
        from lib import settings_view
        budget.record("fake", "p", "s1", "t1", 0.20, "j1", 5, 170, "b1")
        budget.record("fake", "p", "s2", "t2", 0.10, "j2", 5, 70, "b1")
        budget.adjust("fake", "b1", 0.06, "worker time besides the takes")
        budget.record("fake", "p", "s3", "t3", 0.10, "j3", 5, 70, "b2")                 # a batch without an adjust line yet
        self.assertEqual([t["usd"] for t in settings_view.measured_takes(budget.ledger())], [0.24, 0.12, 0.10])   # overhead shared out
        self.assertEqual(budget.month_spent(), 0.46)

    def test_rates_are_refined(self):
        self.assertEqual(budget.rates("h3-runpod")["usd_per_gpu_s"], config.RATE_DEFAULTS["h3-runpod"]["usd_per_gpu_s"])
        budget.learn("h3-runpod", "usd_per_gpu_s", 0.002, 0.0003, 0.004)
        self.assertEqual(budget.rates("h3-runpod")["usd_per_gpu_s"], 0.002)        # first measurement replaces the guess
        budget.learn("h3-runpod", "usd_per_gpu_s", 0.001, 0.0003, 0.004)
        self.assertEqual(budget.rates("h3-runpod")["usd_per_gpu_s"], 0.0015)       # then half old, half new
        budget.learn("h3-runpod", "usd_per_gpu_s", 9.0, 0.0003, 0.004)             # nonsense is ignored
        self.assertEqual(budget.rates("h3-runpod")["usd_per_gpu_s"], 0.0015)


class IdleGuard(unittest.TestCase):
    """The endpoint's idle timeout is raised for a batch and must ALWAYS come back."""

    def setUp(self):
        wipe("runpod_idle.json")
        self.value = 5
        self.fail_patch = False

        def fake_curl(method, url, body=None, timeout=60):
            if method == "PATCH":
                if self.fail_patch:
                    raise runpod.RunpodError("network down")
                self.value = body["idleTimeout"]
            return 200, {"idleTimeout": self.value}
        patcher = mock.patch.object(runpod, "_curl", side_effect=fake_curl)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(wipe, "runpod_idle.json")

    def test_raise_then_restore(self):
        runpod.raise_idle("b1")
        self.assertEqual(self.value, config.RUNPOD["idle_batch_s"])
        self.assertEqual(runpod.idle_guard()["original"], 5)
        self.assertTrue(runpod.restore_idle())
        self.assertEqual(self.value, 5)
        self.assertIsNone(runpod.idle_guard())

    def test_startup_restores_after_a_crash(self):
        runpod.raise_idle("b1")                       # ... and the app dies here: the guard file stays
        self.assertTrue(os.path.isfile(store.data_path("runpod_idle.json")))
        self.assertTrue(runpod.startup_restore())
        self.assertEqual(self.value, 5)
        self.assertTrue(runpod.startup_restore())     # nothing to do the second time

    def test_second_raise_keeps_the_true_original(self):
        runpod.raise_idle("b1")
        runpod.raise_idle("b2")                       # must not record 90 as "original"
        runpod.restore_idle()
        self.assertEqual(self.value, 5)

    def test_guard_survives_a_failed_restore(self):
        runpod.raise_idle("b1")
        self.fail_patch = True
        with mock.patch.object(time, "sleep"):
            self.assertFalse(runpod.restore_idle(tries=2))
        self.assertIsNotNone(runpod.idle_guard())     # still there, so the next start tries again
        self.fail_patch = False
        self.assertTrue(runpod.startup_restore())
        self.assertEqual(self.value, 5)

    def test_key_never_appears_in_the_command_line(self):
        captured = {}

        def fake_run(cmd, **kw):
            captured.update(cmd=cmd, stdin=kw.get("input"))
            return mock.Mock(returncode=0, stdout='{"ok": true}\n200')
        with mock.patch.object(runpod, "_key", return_value="rpa_SECRETSECRET"), \
                mock.patch("subprocess.run", side_effect=fake_run):
            self.assertEqual(self.real_curl("GET", "https://example.invalid/x"), (200, {"ok": True}))
        self.assertNotIn("rpa_SECRETSECRET", " ".join(captured["cmd"]))
        self.assertIn("rpa_SECRETSECRET", captured["stdin"])

    real_curl = staticmethod(runpod._curl)          # the real function, taken before setUp replaces it
