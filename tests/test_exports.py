"""The Export step and music: path safety, upload checks, the Studio copy, the Telegram request
(never sent: the sender is replaced by a recorder), and one small REAL render with ffmpeg."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import io
import json
import math
import os
import shutil
import struct
import subprocess
import unittest
import urllib.error
import wave
import zipfile
from unittest import mock

import config
from lib import exports, media, movie_render, music, package, projects, store, telegram_send, timeline
from tests import sample_cut as S
from tests.test_server import ServerCase

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
TOKEN = "123456789:" + "A" * 35                     # shaped like a bot token, belongs to nobody


def wav_bytes(seconds=2.0, rate=8000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(i * 0.2))) for i in range(int(seconds * rate))))
    return buf.getvalue()


class FakeJob:
    id, stop = "job000000001", False

    def set(self, **kw):
        pass


class ExportCase(ServerCase):
    def setUp(self):
        tests.assert_safe()
        self.pid = self.new_project(title="Export test")["id"]
        self.base = "/api/projects/" + self.pid
        with projects.edit(self.pid) as pr:
            pr["scenes"] = S.project()["scenes"]

    def fake_export(self, name="20261106-101500-draft", size=1000):
        os.makedirs(os.path.dirname(store.export_path(self.pid, name + ".mp4")), exist_ok=True)
        with open(store.export_path(self.pid, name + ".mp4"), "wb") as f:
            f.write(b"\0" * size)
        store.write_json(store.export_path(self.pid, name + ".json"),
                         {"name": name, "preset": "draft", "title": "Export test", "seconds": 12.5, "frames": 300, "width": 480,
                          "height": 854, "bytes": size, "render_s": 3.2})
        with open(store.export_path(self.pid, name + ".srt"), "w") as f:
            f.write("1\n00:00:00,250 --> 00:00:01,000\nHi\n\n")
        return name


class PathSafety(ExportCase):
    def test_only_well_formed_names_become_paths(self):
        ok = store.export_path(self.pid, "20261106-101500-draft.mp4")
        self.assertTrue(ok.endswith("/projects/%s/exports/20261106-101500-draft.mp4" % self.pid))
        self.assertTrue(store.export_path(self.pid, "preview.mp4") and store.export_path(self.pid, "20261106-101500-package.zip"))
        for bad in ("../project.json", "20261106-101500-draft.mp4/../../x", "x.mp4", "20261106-101500-draft.exe",
                    "20261106-101500-draft.mp4\n", "/etc/passwd", "", None):
            self.assertIsNone(store.export_path(self.pid, bad), bad)
        self.assertIsNone(store.export_path("../..", "preview.mp4"))
        self.assertTrue(store.music_path(self.pid, "abcdef12.mp3"))
        for bad in ("../x.mp3", "abcdef12.mp3.sh", "abcdef12.exe", "ab.mp3", "abcdef12.mp3\n"):
            self.assertIsNone(store.music_path(self.pid, bad), bad)

    def test_file_routes_refuse_strange_names(self):
        name = self.fake_export()
        self.assertEqual(self.call("GET", "/files/projects/%s/exports/%s.mp4" % (self.pid, name), headers={})[0], 200)
        self.assertEqual(self.call("GET", "/files/projects/%s/exports/%s.srt" % (self.pid, name), headers={})[0], 200)
        for path in ("/files/projects/%s/exports/%s.json", "/files/projects/%s/exports/..%%2F%s.mp4",
                     "/files/projects/%s/exports/../%s.mp4", "/files/projects/%s/music/../project.json?x=%s",
                     "/files/projects/%s/timeline.json?x=%s"):
            self.assertEqual(self.call("GET", path % (self.pid, name), headers={})[0], 404, path)

    def test_range_requests_and_download_name(self):
        name = self.fake_export(size=5000)
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/files/projects/%s/exports/%s.mp4?dl=1" % (self.pid, name), headers={"Range": "bytes=100-199"})
        r = c.getresponse()
        self.assertEqual((r.status, len(r.read()), r.getheader("Content-Range"), r.getheader("Content-Disposition")),
                         (206, 100, "bytes 100-199/5000", 'attachment; filename="%s.mp4"' % name))
        c.close()

    def test_listing_and_delete(self):
        name = self.fake_export()
        with open(store.export_path(self.pid, "20261106-111500-package.zip"), "wb") as f:
            f.write(b"PK")
        r = self.call("GET", self.base + "/exports", headers={})[1]
        self.assertEqual(([i["name"] for i in r["items"]], [p["name"] for p in r["packages"]], r["preview"]),
                         ([name], ["20261106-111500-package.zip"], ""))
        self.assertEqual([p["id"] for p in r["presets"]], ["draft", "standard", "high"])
        self.assertEqual(r["presets"][2]["size"], [1080, 1920])
        self.assertEqual(self.call("DELETE", self.base + "/exports/..%2Fproject.json")[0], 404)
        self.assertEqual(self.call("DELETE", self.base + "/exports/20261106-111500-package.zip")[1], {"ok": True})
        self.assertEqual(self.call("DELETE", self.base + "/exports/" + name)[1], {"ok": True})
        self.assertEqual(os.listdir(os.path.dirname(store.export_path(self.pid, "preview.mp4"))), [])
        self.assertEqual(exports.delete(self.pid, name)["error"], "that export is already gone")
        self.assertTrue(os.path.isfile(os.path.join(store.project_dir(self.pid), "project.json")))


class StudioLibrary(ExportCase):
    def test_copy_with_the_note_studio_reads(self):
        self.assertTrue(config.STUDIO_VIDEO_DIR.startswith(tests.TEST_DATA))            # never the real Studio folder in tests
        os.makedirs(os.path.dirname(config.STUDIO_VIDEO_DIR), exist_ok=True)
        name = self.fake_export()
        r = self.call("POST", "%s/exports/%s/studio" % (self.base, name), {})[1]
        self.assertEqual(r, {"ok": True, "file": "video/moviemaker_export-test_%s.mp4" % name})
        dest = os.path.join(config.STUDIO_VIDEO_DIR, "moviemaker_export-test_%s.mp4" % name)
        self.assertEqual(os.path.getsize(dest), 1000)
        with open(dest + ".json") as f:
            meta = json.load(f)
        when = meta.pop("when")
        self.assertGreater(when, 1e9)
        self.assertEqual(meta, {"kind": "video", "model": "moviemaker", "model_label": "Movie Maker", "host": "fw", "prompt": "Export test",
                                "image": None, "seed": None, "size": None, "aspect": "9:16", "w": 480, "h": 854, "frames": 300,
                                "fps": 24.0, "duration": 12.5, "seconds": 3.2, "explore_id": None})
        again = self.call("POST", "%s/exports/%s/studio" % (self.base, name), {})[1]
        self.assertEqual(again["file"], "video/moviemaker_export-test_%s_2.mp4" % name)   # never overwrites
        self.assertEqual(exports.publish_studio(self.pid, "20200101-000000-draft")["error"], "that export no longer exists")


class Telegram(ExportCase):
    def test_the_request_that_would_be_sent(self):
        name = self.fake_export(size=3000)
        req = telegram_send.build_request(TOKEN, "123456789", store.export_path(self.pid, name + ".mp4"), "My film", 480, 854, 12.5)
        self.assertEqual(req.full_url, "http://127.0.0.1:9/bot%s/sendVideo" % TOKEN)        # tests point the API at nowhere
        self.assertEqual(req.get_method(), "POST")
        boundary = req.get_header("Content-type").split("boundary=")[1]
        parts = req.data.split(("--" + boundary).encode())
        fields = {}
        for part in parts[1:-1]:
            head, _, value = part.partition(b"\r\n\r\n")
            key = head.split(b'name="')[1].split(b'"')[0].decode()
            fields[key] = value[:-2]
        self.assertEqual({k: v.decode() for k, v in fields.items() if k != "video"},
                         {"chat_id": "123456789", "caption": "My film", "supports_streaming": "true", "width": "480",
                          "height": "854", "duration": "12"})
        self.assertEqual(fields["video"], b"\0" * 3000)
        self.assertIn(b'filename="movie.mp4"\r\nContent-Type: video/mp4', req.data)

    def test_send_job_uses_the_token_file_and_never_shows_the_token(self):
        name = self.fake_export()
        token_file = os.path.join(tests.TEST_DATA, "bot.token")
        with open(token_file, "w") as f:
            f.write(TOKEN + "\n")
        seen = []

        def fake_open(req, timeout=0):
            seen.append(req)
            return io.BytesIO(b'{"ok": true, "result": {}}')
        with mock.patch.dict(config.TELEGRAM_SHARE, {"token_file": token_file}), mock.patch.object(telegram_send, "urlopen", fake_open):
            self.assertEqual(telegram_send.send(FakeJob(), self.pid, name), {"sent": name, "smaller_copy": False})
        self.assertEqual(len(seen), 1)
        self.assertIn(b"made with Movie Maker (AI-generated)", seen[0].data)

        def refuse(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"ok":false,"description":"chat not found"}'))
        with mock.patch.dict(config.TELEGRAM_SHARE, {"token_file": token_file}), mock.patch.object(telegram_send, "urlopen", refuse):
            with self.assertRaises(telegram_send.SendError) as e:
                telegram_send.send(FakeJob(), self.pid, name)
        self.assertEqual(str(e.exception), "Telegram refused the video: chat not found")
        self.assertNotIn(TOKEN, str(e.exception))

    def test_no_token_file_and_bad_names(self):
        name = self.fake_export()
        with self.assertRaises(telegram_send.SendError) as e:              # tests/__init__.py points the token at a missing file
            telegram_send.send(FakeJob(), self.pid, name)
        self.assertEqual(str(e.exception), "the Telegram bot token file is missing")
        self.assertEqual(self.call("POST", "%s/exports/20200101-000000-draft/telegram" % self.base, {})[1]["error"], "that export no longer exists")

    def test_big_files_get_a_smaller_copy(self):
        cmd = telegram_send.shrink_command("in.mp4", "out.mp4", 300.0, 1080, 1920)
        self.assertEqual(cmd, ["nice", "-n", "10", "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", "in.mp4", "-vf", "scale=720:-2",
                               "-c:v", "libx264", "-preset", "medium", "-b:v", "1100k", "-maxrate", "1100k", "-bufsize", "2200k",
                               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "out.mp4"])
        self.assertNotIn("-vf", telegram_send.shrink_command("in.mp4", "out.mp4", 60.0, 480, 854))


class MusicFiles(ExportCase):
    def upload(self, data, name="song.wav", headers=None):
        h = {"X-Requested-By": "moviemaker", "Content-Type": "application/octet-stream"} if headers is None else headers
        return self.call("POST", "%s/music/upload?name=%s" % (self.base, name), raw=data, headers=h)

    def music_dir(self):
        folder = os.path.join(store.project_dir(self.pid), "music")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def test_upload_needs_the_header_and_a_sane_size(self):
        self.assertEqual(self.upload(b"x", headers={"Content-Type": "application/octet-stream"})[0], 403)
        self.assertEqual(self.upload(b"")[0], 400)
        with mock.patch.object(config, "MUSIC_MAX_BYTES", 10):
            self.assertEqual(self.upload(b"x" * 11)[0], 413)
        self.assertEqual(self.call("POST", "/api/projects/zzzzzzzz/music/upload?name=a.wav", raw=b"x",
                                   headers={"X-Requested-By": "moviemaker"})[0], 413)
        self.assertEqual(self.music_dir(), [])

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffprobe")
    def test_only_real_audio_is_accepted(self):
        code, r = self.upload(b"this is not music at all, whatever the name says", name="evil.mp3")
        self.assertEqual((code, r["ok"], r["error"]), (200, False, "that is not a music file this app can use (mp3, wav, flac, ogg or m4a)"))
        self.assertEqual(self.music_dir(), [])                                          # nothing is left behind
        code, r = self.upload(wav_bytes(0.3))
        self.assertEqual(r["error"], "music must be between 1 second and 20 minutes long")
        code, r = self.upload(wav_bytes(2.0), name="..%2F..%2FMy%20Song.wav")
        self.assertTrue(r["ok"], r)
        item = r["timeline"]["music"][0]
        self.assertEqual((item["name"], item["source"], item["src_s"], item["in_s"], item["out_s"], item["volume"], item["duck"]),
                         ("My Song", "upload", 2.0, 0.0, 2.0, 0.5, True))
        self.assertRegex(item["file"], r"\A[a-z0-9]{10}\.wav\Z")                          # named by the app, not by the upload
        self.assertEqual(self.music_dir(), [item["file"]])
        self.assertEqual(self.call("GET", r["music_urls"][item["id"]], headers={})[0], 200)
        # removing it keeps the file while Undo can still bring it back ...
        self.call("POST", self.base + "/timeline", {"op": "music_remove", "id": item["id"]})
        self.assertEqual(self.music_dir(), [item["file"]])
        self.assertEqual(len(self.call("POST", self.base + "/timeline", {"op": "undo"})[1]["timeline"]["music"]), 1)

    @unittest.skipUnless(HAVE_FFMPEG, "needs ffprobe")
    def test_studio_library_paths_can_not_escape(self):
        root = config.STUDIO_MUSIC_ROOT
        self.assertTrue(root.startswith(tests.TEST_DATA))
        os.makedirs(os.path.join(root, "music"), exist_ok=True)
        with open(os.path.join(root, "music", "tune.wav"), "wb") as f:
            f.write(wav_bytes(1.5))
        store.write_json(os.path.join(root, "music", "tune.wav.json"), {"title": "Sample Tune"})
        secret = os.path.join(tests.TEST_DATA, "secret.wav")
        with open(secret, "wb") as f:
            f.write(wav_bytes(1.5))
        for bad in ("../secret.wav", secret, "music/../../secret.wav", "music/nope.wav", "", None):
            r = self.call("POST", self.base + "/timeline", {"op": "music_add", "library": bad})[1]
            self.assertEqual(r, {"ok": False, "error": "that song is not in Studio's library any more"}, bad)
        r = self.call("POST", self.base + "/timeline", {"op": "music_add", "library": "music/tune.wav"})[1]
        self.assertEqual((r["timeline"]["music"][0]["name"], r["timeline"]["music"][0]["source"]), ("Sample Tune", "studio"))
        self.assertTrue(os.path.isfile(os.path.join(root, "music", "tune.wav")))          # copied, the original stays


@unittest.skipUnless(HAVE_FFMPEG, "needs ffmpeg")
class RealRender(ExportCase):
    """Two generated 2-second clips (colour bars + a tone), a title card, a crossfade and a song: render the quick
    preview for real and count the frames. Takes a few seconds."""

    def test_quick_preview_and_editor_package(self):
        for n, sid in ((1, "shot0001"), (2, "shot0002")):
            path = store.clip_path(self.pid, sid, "take000%d" % n, "mp4")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=180x320:r=24:d=2", "-f", "lavfi", "-i",
                            "sine=f=%d:d=2" % (300 * n), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-shortest", path], check=True)
        self.assertEqual(media.frame_count(store.clip_path(self.pid, "shot0001", "take0001", "mp4")), 48)
        with projects.edit(self.pid) as pr:
            for s in projects.all_shots(pr)[:2]:
                s["takes"][0].update(seconds=2.0, size=[180, 320])
        op = lambda **b: self.call("POST", self.base + "/timeline", b)[1]                 # noqa: E731
        r = op(op="build")
        a = r["timeline"]["video"][0]["id"]
        op(op="clip", id=a, transition_out={"type": "crossfade", "s": 0.5})
        op(op="title_add", kind="opening", text="Test: it's 100% \"fine\"", duration_s=1)
        op(op="settings", burn_subtitles=True)
        r = self.call("POST", "%s/music/upload?name=tone.wav" % self.base, raw=wav_bytes(3.0),
                      headers={"X-Requested-By": "moviemaker"})[1]
        self.assertEqual([s["kind"] for s in r["segments"]], ["card", "clip", "clip", "placeholder"])
        total_f = 24 + 48 + 48 + 120 - 12
        self.assertEqual(r["total_s"], round(total_f / 24, 4))
        rec = movie_render.render(FakeJob(), self.pid, "proxy")
        out = store.export_path(self.pid, "preview.mp4")
        info = media.probe(out)
        self.assertEqual((rec["name"], rec["frames"], media.frame_count(out)), ("preview", total_f, total_f))
        self.assertEqual((info["video"], info["audio"], info["pix_fmt"], info["width"], info["height"], info["audio_rate"]),
                         ("h264", "aac", "yuv420p", 360, 640, 48000))
        self.assertLess(abs(info["seconds"] - total_f / 24), 1 / 24)
        self.assertTrue(media._moov_first(out))                                           # "faststart": plays while it loads
        self.assertEqual(os.listdir(os.path.dirname(out)), ["preview.mp4"])               # the work folder is gone
        # the editor package: every file the timeline names is inside the zip
        res = package.make(FakeJob(), self.pid)
        with zipfile.ZipFile(store.export_path(self.pid, res["name"])) as z:
            names = sorted(z.namelist())
            xml = z.read("Export-test/Export-test.fcpxml").decode()
        self.assertEqual(names[:4], ["Export-test/Export-test.fcpxml", "Export-test/Export-test.otio", "Export-test/Export-test.srt",
                                     "Export-test/README.txt"])
        self.assertEqual([n for n in names if "/media/" in n][-2:],
                         ["Export-test/media/shot-1-1-take0001.mp4", "Export-test/media/shot-1-2-take0002.mp4"])
        for n in names[4:]:
            self.assertIn('src="./%s"' % n.split("/", 1)[1], xml)

    def test_loudness_numbers_are_read_from_ffmpeg(self):
        text = 'x\n[Parsed_loudnorm_3 @ 0x1]\n{\n\t"input_i" : "-23.54",\n\t"input_tp" : "-7.10",\n\t"input_lra" : "2.30",\n' \
               '\t"input_thresh" : "-33.80",\n\t"output_i" : "-14.0",\n\t"target_offset" : "0.12"\n}\n'
        self.assertEqual(movie_render.parse_loudnorm(text), {"input_i": "-23.54", "input_tp": "-7.10", "input_lra": "2.30",
                                                             "input_thresh": "-33.80", "target_offset": "0.12"})
        self.assertIsNone(movie_render.parse_loudnorm(text.replace("-23.54", "-inf")))      # a silent movie
        self.assertIsNone(movie_render.parse_loudnorm("no numbers here"))

    def test_only_one_render_at_a_time_in_the_whole_app(self):
        self.call("POST", self.base + "/timeline", {"op": "build"})
        self.assertTrue(movie_render._slot.acquire(False))               # pretend another project is rendering
        try:
            r = self.call("POST", self.base + "/movie/render", {"preset": "draft"})[1]
        finally:
            movie_render._slot.release()
        self.assertEqual(r, {"ok": False, "error": "another movie is being rendered right now - try again when it is done"})

    def test_empty_timeline_is_refused_in_plain_words(self):
        r = self.call("POST", self.base + "/movie/render", {"preset": "draft"})[1]
        self.assertEqual(r, {"ok": False, "error": "the timeline is empty - open Edit and tap Build from storyboard first"})
        self.assertEqual(self.call("POST", self.base + "/movie/render", {"preset": "8k"})[1]["error"], "pick a render size")


if __name__ == "__main__":
    unittest.main()
