"""The HTTP layer: header + JSON rules, id checks, path safety, and project / storyboard calls.
Runs the real server on a spare port with a throw-away data folder (no Studio, no models)."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer

import config
import server
from lib import store

GOOD = {"Content-Type": "application/json", "X-Requested-By": "moviemaker"}


class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        c.request(method, path, body=data, headers=GOOD if headers is None else headers)
        r = c.getresponse()
        blob = r.read()
        c.close()
        try:
            return r.status, json.loads(blob)
        except ValueError:
            return r.status, blob

    def new_project(self, **kw):
        code, r = self.call("POST", "/api/projects", kw)
        self.assertEqual((code, r["ok"]), (200, True), r)
        return r["project"]


class Rules(ServerCase):
    def test_health_and_pages(self):
        self.assertEqual(self.call("GET", "/health", headers={}), (200, {"ok": True, "app": "moviemaker"}))
        code, page = self.call("GET", "/", headers={})
        self.assertEqual(code, 200)
        self.assertIn(b"Private tool", page)
        self.assertIn(b"fictional adult characters only", page)
        self.assertEqual(self.call("GET", "/static/app.css", headers={})[0], 200)

    def test_changes_need_the_header(self):
        for headers in ({"Content-Type": "application/json"}, {"Content-Type": "application/json", "X-Requested-By": "studio"}):
            code, r = self.call("POST", "/api/projects", {}, headers=headers)
            self.assertEqual(code, 403)
        self.assertEqual(self.call("DELETE", "/api/projects/abc123", headers={})[0], 403)
        self.assertEqual(self.call("PUT", "/api/projects/abc123", {}, headers={"Content-Type": "application/json"})[0], 403)

    def test_changes_need_json(self):
        self.assertEqual(self.call("POST", "/api/projects", raw=b"title=x",
                                   headers={"Content-Type": "application/x-www-form-urlencoded", "X-Requested-By": "moviemaker"})[0], 415)
        self.assertEqual(self.call("POST", "/api/projects", raw=b"{broken")[0], 400)
        self.assertEqual(self.call("POST", "/api/projects", raw=b"[1,2]")[0], 400)

    def test_too_large(self):
        # only announce a huge body (the server answers 413 without reading it)
        headers = dict(GOOD, **{"Content-Length": str(config.MAX_BODY + 1)})
        self.assertEqual(self.call("POST", "/api/projects", raw=b"{}", headers=headers)[0], 413)

    def test_bad_ids_and_unknown_paths(self):
        for path in ("/api/projects/ABCDEF", "/api/projects/abc", "/api/projects/abc-123", "/api/projects/..%2f..",
                     "/api/projects/" + "a" * 17, "/api/nothing", "/etc/passwd", "/api/projects/abc123/shots/x"):
            self.assertEqual(self.call("GET", path, headers={})[0], 404, path)
        self.assertEqual(self.call("GET", "/api/projects/abc123", headers={})[0], 404)       # valid id, no project
        self.assertEqual(self.call("POST", "/health", {})[0], 405)

    def test_no_path_traversal(self):
        secret = store.data_path("cast.json")
        store.write_json(secret, [])
        for path in ("/static/../server.py", "/static/..%2fserver.py", "/static/%2e%2e/config.py", "/static/index.html/../../x",
                     "/files/cast/../cast.json", "/files/cast/..%2fcast.json", "/files/cast/cast.json", "/files/jobs.json",
                     "/files/projects/../cast.json", "/files/projects/abc123/stills/../project.json",
                     "/files/projects/abc123/project.json", "/files/previews/abc123.png", "/files/secret/abc123.png",
                     "//etc/passwd", "/files/cast/abc123.png%00.json"):
            code, _ = self.call("GET", path, headers={})
            self.assertEqual(code, 404, path)

    def test_files_only_from_whitelisted_folders(self):
        os.makedirs(store.data_path("cast"), exist_ok=True)
        with open(store.data_path("cast", "abc123.png"), "wb") as f:
            f.write(b"\x89PNG fake")
        code, blob = self.call("GET", "/files/cast/abc123.png", headers={})
        self.assertEqual((code, blob), (200, b"\x89PNG fake"))
        self.assertEqual(self.call("GET", "/files/cast/zzz999.png", headers={})[0], 404)


class Projects(ServerCase):
    def test_create_update_validate(self):
        p = self.new_project(title="  My   first movie ", target_s=60, aspect="16:9")
        self.assertRegex(p["id"], r"^[a-z0-9]{6,16}$")
        self.assertEqual((p["title"], p["target_s"], p["aspect"]), ("My first movie", 60, "16:9"))
        self.assertEqual(p["engines"], config.ENGINE_DEFAULTS)
        url = "/api/projects/" + p["id"]
        code, r = self.call("PUT", url, {"story": "Two friends meet.", "genre": "Noir", "engines": {"shots": "ltx-draft", "script": "fast"}})
        self.assertTrue(r["ok"])
        self.assertEqual((r["project"]["genre"], r["project"]["engines"]["shots"], r["project"]["engines"]["script"]),
                         ("Noir", "ltx-draft", "fast"))
        for bad in ({"target_s": 45}, {"aspect": "4:3"}, {"genre": "Nope"}, {"engines": {"shots": "sora"}},
                    {"engines": {"nope": "fast"}}, {"story": "A story about a 12 year old."}, {"title": "The teenager"}):
            code, r = self.call("PUT", url, bad)
            self.assertFalse(r["ok"], bad)
        saved = self.call("GET", url, headers={})[1]["project"]
        self.assertEqual((saved["story"], saved["target_s"], saved["title"]), ("Two friends meet.", 60, "My first movie"))
        self.assertEqual(saved["cast"], [])
        self.assertTrue(self.call("PUT", url, {"cast": ["nosuch0001", 5, None]})[1]["ok"])        # unknown cast ids are dropped

    def test_duplicate_and_delete_only_that_folder(self):
        a, b = self.new_project(title="Keep me"), self.new_project(title="Copy me")
        code, r = self.call("POST", "/api/projects/%s/duplicate" % b["id"], {})
        c = r["project"]
        self.assertEqual(c["title"], "Copy me (copy)")
        self.assertNotEqual(c["id"], b["id"])
        root = store.data_path("projects")
        marker = store.data_path("cast.json")
        store.write_json(marker, [])
        self.assertEqual(self.call("DELETE", "/api/projects/" + b["id"])[1], {"ok": True})
        self.assertFalse(os.path.exists(os.path.join(root, b["id"])))
        self.assertTrue(os.path.isfile(os.path.join(root, a["id"], "project.json")))
        self.assertTrue(os.path.isfile(os.path.join(root, c["id"], "project.json")))
        self.assertTrue(os.path.isfile(marker))
        self.assertFalse(self.call("DELETE", "/api/projects/" + b["id"])[1]["ok"])                # already gone
        ids = [x["id"] for x in self.call("GET", "/api/projects", headers={})[1]["items"]]
        self.assertIn(a["id"], ids)
        self.assertNotIn(b["id"], ids)


class Storyboard(ServerCase):
    def test_cards_by_hand(self):
        p = self.new_project(title="Board")
        base = "/api/projects/" + p["id"]
        p = self.call("POST", base + "/scenes", {})[1]["project"]
        scene = p["scenes"][0]
        first = scene["shots"][0]["id"]
        code, r = self.call("PUT", "%s/scenes/%s" % (base, scene["id"]), {"location": "a quiet harbour at dawn", "time_of_day": "dawn"})
        self.assertTrue(r["ok"])
        code, r = self.call("PUT", "%s/shots/%s" % (base, first), {
            "action": "A fishing boat drifts past the dock", "duration_s": 99, "shot_type": "wide", "camera_move": "pan",
            "lighting": "foggy dawn", "sound": "gulls, water lapping",
            "dialogue": [{"speaker": "narrator", "line": "The harbour woke slowly."}, {"speaker": "nobody", "line": "x"}]})
        self.assertTrue(r["ok"], r)
        s = r["project"]["scenes"][0]["shots"][0]
        self.assertEqual((s["duration_s"], s["shot_type"], len(s["dialogue"])), (15, "wide", 1))
        self.assertIn("Location: a quiet harbour at dawn, dawn.", s["video_prompt"])
        self.assertIn('A narrator says off screen', s["video_prompt"])
        self.assertTrue(s["video_prompt"].endswith("No music."))
        # too much talking is flagged, not silently changed, when a person edits a card
        r = self.call("PUT", "%s/shots/%s" % (base, first), {"duration_s": 4, "dialogue": [
            {"speaker": "narrator", "line": " ".join(["word"] * 25)}]})[1]
        s = r["project"]["scenes"][0]["shots"][0]
        self.assertEqual((s["duration_s"], s["words"], s["max_words"]), (4, 25, 10))
        # adults-only check on card text
        r = self.call("PUT", "%s/shots/%s" % (base, first), {"action": "Two children run along the dock"})[1]
        self.assertFalse(r["ok"])
        r = self.call("PUT", "%s/scenes/%s" % (base, scene["id"]), {"summary": "A schoolgirl waits"})[1]
        self.assertFalse(r["ok"])
        # add, duplicate, move, delete
        p = self.call("POST", base + "/shots", {"scene": scene["id"], "after": first})[1]["project"]
        p = self.call("POST", "%s/shots/%s/duplicate" % (base, first), {})[1]["project"]
        ids = [x["id"] for x in p["scenes"][0]["shots"]]
        self.assertEqual((len(ids), ids[0], len(set(ids))), (3, first, 3))
        p = self.call("POST", "%s/shots/%s/move" % (base, first), {"dir": "down"})[1]["project"]
        self.assertEqual([x["id"] for x in p["scenes"][0]["shots"]], [ids[1], first, ids[2]])
        p = self.call("POST", "%s/shots/%s/move" % (base, first), {"scene": scene["id"], "index": 2})[1]["project"]
        self.assertEqual([x["id"] for x in p["scenes"][0]["shots"]], [ids[1], ids[2], first])
        self.assertEqual([x["n"] for x in p["scenes"][0]["shots"]], [1, 2, 3])
        p = self.call("DELETE", "%s/shots/%s" % (base, ids[1]))[1]["project"]
        self.assertEqual(p["totals"]["shots"], 2)
        self.assertEqual(p["totals"]["seconds"], sum(x["duration_s"] for x in p["scenes"][0]["shots"]))
        est = p["totals"]["estimates"]["h3-runpod"]
        self.assertEqual(est["usd"], round(p["totals"]["seconds"] * config.SHOT_ESTIMATES["h3-runpod"]["usd_per_s"], 2))
        self.assertFalse(self.call("PUT", "%s/shots/%s" % (base, "nosuch01"), {"action": "x"})[1]["ok"])
        self.assertTrue(self.call("DELETE", "%s/scenes/%s" % (base, scene["id"]))[1]["ok"])


if __name__ == "__main__":
    unittest.main()
