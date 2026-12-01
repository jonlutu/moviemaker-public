"""The agents' MCP tools (mcp/): tool list, forgiving inputs, small answers, the approval-code
rules and the HTTP mode's token. Everything talks to tests/fake_app.py - never to the real app."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import json
import os
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from tests import fake_app

os.environ["MOVIEMAKER_URL"] = "http://127.0.0.1:9"                     # nothing listens there: a slip can not reach the real app
os.environ["MOVIEMAKER_MCP_STATE"] = os.path.join(tests.TEST_DATA, "mcp-state.json")
os.environ["MOVIEMAKER_MCP_FILES"] = os.path.join(tests.TEST_DATA, "mcp-files")
os.environ["MOVIEMAKER_MCP_TOKEN_FILE"] = os.path.join(tests.TEST_DATA, "mcp-conf", "token")
MCP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp")
sys.path.insert(0, MCP_DIR)
import mm_api                                                          # noqa: E402
import moviemaker_mcp as server                                        # noqa: E402


def tool(name, /, **args):
    """Call a tool the way an agent does. Returns (answer dict, is_error, raw text)."""
    r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})["result"]
    return json.loads(r["content"][0]["text"]), r["isError"], r["content"][0]["text"]


class Base(unittest.TestCase):
    def setUp(self):
        self.app = fake_app.FakeApp()
        mm_api.BASE, mm_api.POLL = self.app.url, 0.01
        mm_api.STATE = os.environ["MOVIEMAKER_MCP_STATE"]
        mm_api.DATA = os.environ["MOVIEMAKER_MCP_FILES"]
        mm_api._public.clear()
        if os.path.exists(mm_api.STATE):
            os.remove(mm_api.STATE)
        self.app.add_project("pppppppp01", "Demo at Six", shots=3)

    def tearDown(self):
        self.app.close()
        mm_api.BASE = "http://127.0.0.1:9"


class Listing(Base):
    def test_never_points_at_the_real_app_or_data(self):
        self.assertNotIn(":8097", mm_api.BASE)
        self.assertTrue(mm_api.STATE.startswith(tests.TEST_DATA) and mm_api.DATA.startswith(tests.TEST_DATA))
        self.assertTrue(server.TOKEN_FILE.startswith(tests.TEST_DATA))

    def test_tool_list_is_small_and_plain(self):
        r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        names = [t["name"] for t in r]
        for want in ("movie_projects", "movie_status", "cast_list", "cast_create", "movie_create", "script_write", "storyboard",
                     "shot_edit", "wardrobe_set", "stills_make", "shots_estimate", "shots_request", "shots_confirm", "shots_status",
                     "timeline_build", "timeline_op", "movie_render", "export_share"):
            self.assertIn(want, names)
        self.assertLessEqual(len(names), 18)
        self.assertFalse([n for n in names if "delete" in n or "remove" in n])
        for t in r:
            self.assertLessEqual(len(t["description"]), 520, t["name"])
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(set(t["inputSchema"]["required"]) <= set(t["inputSchema"]["properties"]))
        self.assertLess(len(json.dumps(r)), 12000)

    def test_initialize_ping_unknown(self):
        self.assertEqual(server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"]["serverInfo"]["name"], "moviemaker")
        self.assertEqual(server.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"], {})
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(server.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})["error"]["code"], -32601)
        out, bad, _ = tool("movie_delete", project="x")
        self.assertTrue(bad and "unknown tool" in out["error"])

    def test_stdio_speaks_json_rpc(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "movie_projects", "arguments": {}}}]
        r = subprocess.run([sys.executable, "-I", os.path.join(MCP_DIR, "moviemaker_mcp.py")], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                           capture_output=True, text=True, timeout=30, env=dict(os.environ, MOVIEMAKER_URL=self.app.url))
        lines = [json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual([x["id"] for x in lines], [1, 2, 3])
        self.assertEqual(lines[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertIn("Demo at Six", lines[2]["result"]["content"][0]["text"])


class Forgiving(Base):
    def test_project_by_title_part_or_id(self):
        for ref in ("Demo at Six", "demo", "pppppppp01", "DEMO AT SIX"):
            out, bad, _ = tool("movie_status", project=ref)
            self.assertFalse(bad, ref)
            self.assertEqual(out["id"], "pppppppp01")
        out, bad, _ = tool("movie_status", project="Nothing like it")
        self.assertTrue(bad)
        self.assertIn("Demo at Six", out["error"])
        self.assertTrue(out["next"])

    def test_shot_as_number_pair_or_id(self):
        for ref, want in (("2", "1.2"), ("1.2", "1.2"), ("shot 1.3", "1.3"), ("shot0001", "1.1"), (3, "1.3"), ("#1", "1.1")):
            out, bad, _ = tool("storyboard", project="demo", shot=ref)
            self.assertFalse(bad, ref)
            self.assertEqual(out["card"]["shot"], want)
        out, bad, _ = tool("storyboard", project="demo", shot="9.9")
        self.assertTrue(bad and "1.1, 1.2, 1.3" in out["error"])

    def test_shot_edit_takes_plain_dialogue_and_names(self):
        out, bad, _ = tool("shot_edit", project="demo", shot="1.2", dialogue="Jordan: We should go.", duration_s=5, characters="jordan")
        self.assertFalse(bad)
        sent = self.app.asked("PUT", "/shots/shot0002")[0][2]
        self.assertEqual(sent, {"duration_s": 5, "dialogue": [{"speaker": "aaaaaaaa01", "line": "We should go."}], "characters": ["aaaaaaaa01"]})
        self.assertEqual(out["card"]["dialogue"], ["Jordan Lee: We should go."])
        out, bad, _ = tool("shot_edit", project="demo", shot="1.2", dialogue="Bob: Hi there.")
        self.assertTrue(bad and "Jordan Lee" in out["error"])
        out, bad, _ = tool("shot_edit", project="demo", shot="1.2", dialogue="Jordan: " + "word " * 20)
        self.assertIn("Too many words", out["warnings"][0])

    def test_shot_edit_passes_the_direction_boxes_through(self):
        out, bad, _ = tool("shot_edit", project="demo", shot="1.1", talking_to="the camera", expression="cold stare",
                           others="gulls circle", background="a foggy dock")
        self.assertFalse(bad)
        self.assertEqual(self.app.asked("PUT", "/shots/shot0001")[0][2],
                         {"talking_to": "the camera", "expression": "cold stare", "others": "gulls circle", "background": "a foggy dock"})
        self.assertEqual((out["card"]["talking_to"], out["card"]["expression"]), ("the camera", "cold stare"))

    def test_cast_create_maps_who_and_age_and_picks_first_ready(self):
        out, bad, _ = tool("cast_create", name="Sam Ito", who="a man", age=44, look="grey hair, tall", outfit="navy suit")
        self.assertFalse(bad, out)
        made = self.app.asked("POST", "/api/cast/portraits")[0][2]
        self.assertEqual((made["gender"], made["age"]), ("man", "40s"))
        saved = [c for c in self.app.asked("POST", "/api/cast") if c[1] == "/api/cast"][0][2]
        self.assertEqual((saved["job"], saved["voice"]), ("pj2", "free:low"))          # first finished; a stock voice, never "My voices"
        self.assertEqual(self.app.asked("POST", "/api/cast/discard")[0][2], {"jobs": ["pj1", "pj3"]})
        self.assertIn("portrait_url", out)
        out, bad, _ = tool("cast_create", name="Jordan Lee", who="woman", age="30s", look="x")
        self.assertTrue(out["existing"])
        for age in (15, "teen 16", ""):
            out, bad, _ = tool("cast_create", name="Someone New", who="woman", age=age, look="x")
            self.assertTrue(bad, age)
        self.assertEqual(len(self.app.asked("POST", "/api/cast/portraits")), 1)

    def test_movie_create_snaps_length_and_shape(self):
        out, bad, _ = tool("movie_create", title="Sample", story="Two people meet.", length_s=45, aspect="wide", cast=["jordan"], genre="comedy")
        self.assertFalse(bad, out)
        sent = [c for c in self.app.asked("POST", "/api/projects") if c[1] == "/api/projects"][0][2]
        self.assertEqual((sent["target_s"], sent["aspect"], sent["cast"], sent["genre"]), (30, "16:9", ["aaaaaaaa01"], "Comedy"))
        out, bad, _ = tool("movie_create", title="demo at six", story="Again.")
        self.assertTrue(bad and "already exists" in out["error"])

    def test_script_write_waits_and_will_not_replace_by_itself(self):
        out, bad, _ = tool("script_write", project="demo")
        self.assertTrue(bad and "REPLACES" in out["error"])
        self.assertFalse(self.app.asked("POST", "/script"))
        self.app.add_project("eeeeeeee05", "Empty One")
        out, bad, _ = tool("script_write", project="empty", careful=False)
        self.assertFalse(bad, out)
        self.assertEqual(self.app.asked("PUT", "/api/projects/eeeeeeee05")[0][2], {"engines": {"script": "fast"}})
        self.assertEqual(len(out["scenes"][0]["shots"]), 3)
        self.assertIn("3 shot(s)", out["summary"])

    def test_script_write_returns_early_when_it_takes_long(self):
        self.app.add_project("eeeeeeee05", "Empty One")
        out, bad, _ = tool("script_write", project="empty", wait_s=0)
        self.assertTrue(out["running"] and "movie_status" in out["next"])


class Compact(Base):
    def test_answers_are_small_and_have_summary_and_next(self):
        calls = [("movie_projects", {}), ("movie_status", {"project": "demo"}), ("cast_list", {}), ("storyboard", {"project": "demo"}),
                 ("shots_estimate", {"project": "demo"}), ("shots_status", {"project": "demo"}), ("timeline_build", {"project": "demo"}),
                 ("wardrobe_set", {"project": "demo", "scene": "all", "text": "Jordan: grey coat"}), ("stills_make", {"project": "demo", "shots": "1.1"})]
        for name, args in calls:
            out, bad, text = tool(name, **args)
            self.assertFalse(bad, (name, out))
            self.assertTrue(out["summary"] and out["next"], name)
            self.assertLess(len(text), 2500, name)
            self.assertNotIn("xxxxxxxx", text, name)                 # the long video prompts never leave
            self.assertNotIn("yyyyyyyy", text, name)

    def test_stills_counts(self):
        out, bad, _ = tool("stills_make", project="demo", shots="1.1")
        self.assertEqual((out["done"], out["failed"], out["summary"]), (1, 0, "Stills: 1 made, 0 failed."))
        self.assertEqual(self.app.asked("POST", "/stills")[0][2], {"shots": ["shot0001"]})

    def test_storyboard_cuts_long_actions(self):
        out, _, _ = tool("storyboard", project="demo")
        self.assertLessEqual(len(out["scenes"][0]["shots"][0]["action"]), 130)
        self.assertEqual(out["scenes"][0]["shots"][0]["says"], "Jordan: The demo comes back at six.")

    def test_huge_answer_is_cut(self):
        text, bad = server.run_tool("movie_projects", {})
        old = server.TOOLS["movie_projects"]
        server.TOOLS["movie_projects"] = (lambda a: {"ok": True, "summary": "s", "next": "n", "big": "z" * 50000},) + old[1:]
        try:
            text, bad = server.run_tool("movie_projects", {})
        finally:
            server.TOOLS["movie_projects"] = old
        self.assertLess(len(text), server.MAX_OUT + 200)
        self.assertEqual(json.loads(text)["summary"], "s")

    def test_app_down_is_a_plain_answer(self):
        mm_api.BASE = "http://127.0.0.1:9"
        out, bad, _ = tool("movie_projects")
        self.assertTrue(bad and "not answering" in out["error"])

    def test_nothing_is_ever_deleted(self):
        tool("cast_create", name="Sam Ito", who="man", age=44, look="grey hair")
        tool("timeline_build", project="demo")
        for op in ("remove", "music_remove", "title_remove"):
            out, bad, _ = tool("timeline_op", project="demo", op=op, clip=1)
            self.assertTrue(bad and "unknown op" in out["error"], op)
        self.assertEqual(self.app.asked("DELETE"), [])
        self.assertRaises(mm_api.Oops, mm_api.call, "DELETE", "/api/projects/pppppppp01")
        self.assertEqual(self.app.asked("DELETE"), [])


class Money(Base):
    def test_estimate_says_cost_and_code(self):
        out, bad, _ = tool("shots_estimate", project="demo", engine="h3")
        self.assertEqual((out["usd"], out["needs_code"], out["allowed"]), (0.42, True, True))
        self.assertIn("$0.42", out["summary"])
        self.assertIn("Tell the user", out["next"])
        out, _, _ = tool("shots_estimate", project="demo", engine="free", shots=["1.1", "2"])
        self.assertEqual((out["paid"], out["usd"], out["needs_code"]), (False, 0, False))
        self.assertEqual(self.app.asked("POST", "/render/estimate")[-1][2], {"shots": ["shot0001", "shot0002"], "takes": 1, "engine": "ltx-draft"})
        self.assertFalse(self.app.asked("POST", "/render/request"))

    def test_estimate_over_budget_offers_free_drafts(self):
        self.app.paid_ok = False
        out, bad, _ = tool("shots_estimate", project="demo")
        self.assertFalse(out["allowed"])
        self.assertIn("ltx-draft", out["next"])
        out, bad, _ = tool("shots_request", project="demo")
        self.assertTrue(bad and "budget" in out["error"] and "ltx-draft" in out["next"])

    def test_paid_request_needs_the_code_and_never_leaks_it(self):
        out, bad, text = tool("shots_request", project="demo")
        self.assertFalse(bad)
        self.assertTrue(out["needs_code"])
        self.assertFalse(out["started"])
        self.assertIn("ASK THE USER", out["next"])
        self.assertNotIn(fake_app.CODE, text)                         # the app's test hook answer is not handed on
        self.assertNotIn("test_code", text)
        with open(mm_api.STATE, encoding="utf-8") as f:
            self.assertNotIn(fake_app.CODE, f.read())
        self.assertEqual(self.app.batches, [])
        out, bad, text = tool("shots_request", project="demo")            # asking again does not send a second message
        self.assertEqual(len(self.app.asked("POST", "/render/request")), 1)
        self.assertIn("already sent", out["summary"])
        out, _, _ = tool("movie_status", project="demo")
        self.assertIn("ASK HIM", out["next"])

    def test_confirm_refuses_anything_but_six_digits(self):
        tool("shots_request", project="demo")
        for bad_code in ("", "12345", "1234567", "abcdef", "12 34", "code", None, "123456789012", "one two three"):
            out, bad, _ = tool("shots_confirm", project="demo", code=bad_code)
            self.assertTrue(bad, bad_code)
            self.assertIn("6-digit", out["error"])
            self.assertIn("Never guess", out["next"])
        self.assertEqual(self.app.asked("POST", "/render/confirm"), [])  # the app never even saw them: no try was used up
        self.assertEqual(self.app.batches, [])

    def test_confirm_with_user_code_starts_the_batch_once(self):
        out, bad, _ = tool("shots_confirm", project="demo", code=fake_app.CODE)
        self.assertTrue(bad and "shots_request" in out["next"])           # nothing was requested yet
        tool("shots_request", project="demo")
        out, bad, _ = tool("shots_confirm", project="demo", code="111111")
        self.assertTrue(bad and "wrong code (1 of 3" in out["error"] and "Do NOT try other numbers" in out["next"])
        out, bad, _ = tool("shots_confirm", project="demo", code="424 242")
        self.assertFalse(bad, out)
        self.assertTrue(out["started"])
        self.assertEqual(len(self.app.batches), 1)
        out, bad, _ = tool("shots_confirm", project="demo", code=fake_app.CODE)
        self.assertTrue(bad)                                              # single use
        self.assertEqual(len(self.app.batches), 1)

    def test_free_engine_starts_without_a_code(self):
        out, bad, _ = tool("shots_request", project="demo", engine="ltx")
        self.assertTrue(out["started"] and not out["needs_code"])
        self.assertEqual(len(self.app.batches), 1)

    def test_the_mcp_holds_no_way_to_read_a_code(self):
        for name in ("moviemaker_mcp.py", "mm_api.py", "mm_make.py", "mm_shots.py"):
            with open(os.path.join(MCP_DIR, name), encoding="utf-8") as f:
                src = f.read()
            for word in ("approvals.json", "MM_TEST_APPROVAL", "test_notify", "spend.jsonl", "journalctl", "telegram-alerts"):
                self.assertNotIn(word, src, (name, word))
            self.assertLess(len(src.splitlines()), 400, name)
            if name != "mm_shots.py":                                 # mm_shots only names it in its docstring: "never passed back"
                self.assertNotIn("test_code", src, name)

    def test_status_reports_failures_without_engine_handles(self):
        out, _, text = tool("shots_status", project="demo")
        self.assertEqual(out["failed"], [{"shot": "1.2", "error": "no GPU"}])
        self.assertEqual(out["batch"]["cost_usd"], 0.4)
        self.assertNotIn("secret", text)


class EditAndExport(Base):
    def test_timeline_ops_by_number_and_shot(self):
        tool("timeline_build", project="demo")
        out, bad, _ = tool("timeline_op", project="demo", op="trim", clip=2, in_s=0.5, out_s=4)
        self.assertFalse(bad, out)
        self.assertEqual(self.app.asked("POST", "/timeline")[-1][2], {"op": "clip", "in_s": 0.5, "out_s": 4, "id": "clip0002"})
        tool("timeline_op", project="demo", op="transition", clip="1.3", transition="crossfade")
        self.assertEqual(self.app.asked("POST", "/timeline")[-1][2], {"op": "clip", "id": "clip0003", "transition_out": {"type": "crossfade", "s": 0.5}})
        tool("timeline_op", project="demo", op="move", clip=3, to=1)
        self.assertEqual(self.app.asked("POST", "/timeline")[-1][2], {"op": "move", "id": "clip0003", "index": 0})
        out, _, _ = tool("timeline_op", project="demo", op="music_add")
        self.assertEqual(out["songs"], ["Rain on the dock"])
        tool("timeline_op", project="demo", op="music_add", song="rain")
        self.assertEqual(self.app.asked("POST", "/timeline")[-1][2], {"op": "music_add", "library": "audio/rain.mp3"})
        out, bad, _ = tool("timeline_op", project="demo", op="trim", clip=9)
        self.assertTrue(bad)

    def test_render_then_share(self):
        out, bad, _ = tool("movie_render", project="demo")
        self.assertTrue(bad and "timeline_build" in out["next"])
        tool("timeline_build", project="demo")
        out, bad, _ = tool("movie_render", project="demo", preset="480p")
        self.assertFalse(bad, out)
        self.assertEqual(out["export"], "20261106-120000-draft")
        self.assertTrue(out["url"].startswith("https://movie.example/files/projects/pppppppp01/exports/"))
        out, bad, _ = tool("export_share", project="demo")
        self.assertEqual(out["library_file"], "video/x.mp4")
        out, bad, _ = tool("export_share", project="demo", to="telegram")
        self.assertTrue(bad and "yes" in out["error"])
        self.assertFalse(self.app.asked("POST", "/telegram"))
        out, bad, _ = tool("export_share", project="demo", to="telegram", user_said_yes=True)
        self.assertFalse(bad, out)
        self.assertEqual(len(self.app.asked("POST", "/telegram")), 1)


class HttpMode(Base):
    def setUp(self):
        Base.setUp(self)
        if os.path.exists(server.TOKEN_FILE):
            os.remove(server.TOKEN_FILE)
        server.Handler.secret = self.secret = server.token()
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        server.Handler.log_message = lambda *a: None                      # quiet in tests
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(lambda: (self.http.shutdown(), self.http.server_close()))

    def post(self, body, auth=None, path="/mcp"):
        head = {"Content-Type": "application/json"}
        if auth is not None:
            head["Authorization"] = auth
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.http.server_address[1], path), data=json.dumps(body).encode(), headers=head)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"null")

    def test_token_file_is_private_and_random(self):
        self.assertEqual(os.stat(server.TOKEN_FILE).st_mode & 0o777, 0o600)
        self.assertGreaterEqual(len(self.secret), 40)
        self.assertEqual(server.token(), self.secret)                     # an existing file is kept

    def test_missing_or_wrong_token_is_refused(self):
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "movie_projects", "arguments": {}}}
        before = len(self.app.calls)
        for auth in (None, "", "Bearer ", "Bearer wrong", "Basic " + self.secret, self.secret, "Bearer " + self.secret[:-1], "bearer " + self.secret + "x"):
            status, out = self.post(call, auth)
            self.assertEqual(status, 401, auth)
            self.assertNotIn("result", out)
        self.assertEqual(len(self.app.calls), before)                     # nothing reached the app

    def test_right_token_gets_the_same_tools(self):
        status, out = self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "Bearer " + self.secret)
        self.assertEqual(status, 200)
        self.assertEqual(len(out["result"]["tools"]), len(server.TOOLS))
        status, out = self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "movie_projects", "arguments": {}}}, "Bearer " + self.secret)
        self.assertIn("Demo at Six", out["result"]["content"][0]["text"])
        status, out = self.post({"jsonrpc": "2.0", "method": "notifications/initialized"}, "Bearer " + self.secret)
        self.assertEqual(status, 202)
        self.assertEqual(self.post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, "Bearer " + self.secret, path="/other")[0], 404)

    def test_get_is_not_a_tool_door_and_only_loopback(self):
        url = "http://127.0.0.1:%d" % self.http.server_address[1]
        with urllib.request.urlopen(url + "/health", timeout=5) as r:
            self.assertEqual(json.load(r), {"ok": True, "app": "moviemaker-mcp"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(url + "/mcp", timeout=5)
        self.assertEqual(e.exception.code, 401)
        e.exception.close()
        self.assertRaises(SystemExit, server.http, "0.0.0.0:8098")
        self.assertRaises(SystemExit, server.http, "100.64.0.1:8098")


if __name__ == "__main__":
    unittest.main()
