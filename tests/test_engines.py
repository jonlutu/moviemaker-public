"""The engine adapter layer: registry, the H3 plan + workflow graph, LTX clamps and the LTX runner's
safety checks. No network, no GPU."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import os
import unittest
from unittest import mock

import config
from lib import engines, store, studio_api
from lib.engines import h3_graph
from lib.engines.base import Engine, EngineError, provenance
from tests import fake_engine

CAST = {"aaaaaa01": {"id": "aaaaaa01", "name": "Jordan Lee", "age": "a woman in her thirties", "look": "auburn hair",
                     "voice": {"id": "free:donated/x", "file": "voicelab/free/donated/x.wav"}}}


def shot(**kw):
    s = {"id": "s1s1s1s1", "duration_s": 5, "shot_type": "medium", "camera_move": "static", "lighting": "overcast",
         "characters": [], "action": "Rain falls", "dialogue": [], "sound": "", "still": None}
    s.update(kw)
    return s


def project(s, aspect="9:16"):
    return {"id": "pppppp0001", "aspect": aspect, "scenes": [{"location": "a street", "time_of_day": "night", "shots": [s]}]}


OPTS = {"steps": 4, "realism": False, "realism_strength": 0.6, "size": "768p", "mode": "auto", "voice_ref": True, "still_ref": False}


class Registry(unittest.TestCase):
    def tearDown(self):
        fake_engine.uninstall()

    def test_every_configured_engine_loads_and_describes_itself(self):
        ids = [e.id for e in engines.all()]
        self.assertEqual(ids, ["h3-runpod", "ltx-draft", "h3-fw"])
        for e in engines.all():
            self.assertIsInstance(e, Engine)
            info = e.info()
            self.assertEqual(set(info), {"id", "label", "paid", "ready", "note", "prompt_style", "caps"})
            for cap in ("max_s", "sizes", "first_frame", "references", "audio_reference", "speech"):
                self.assertIn(cap, info["caps"])
        self.assertEqual([(e.id, e.paid, e.ready) for e in engines.all()],
                         [("h3-runpod", True, True), ("ltx-draft", False, True), ("h3-fw", False, False)])
        with self.assertRaises(KeyError):
            engines.get("nope")

    def test_adding_an_engine_is_one_module_plus_one_config_entry(self):
        e = fake_engine.install()
        self.assertIs(engines.get("fake"), e)
        self.assertEqual((e.id, e.label), ("fake", "Fake engine"))
        self.assertIn("fake", [x["id"] for x in engines.public()])

    def test_h3_local_is_listed_but_refuses(self):
        e = engines.get("h3-fw")
        self.assertIn("Not set up yet", e.note)
        with self.assertRaises(EngineError) as ctx:
            e.submit({})
        self.assertTrue(ctx.exception.stop_batch)

    def test_provenance_record_has_everything(self):
        e = engines.get("h3-runpod")
        plan = e.plan(project(shot()), shot(), OPTS, {})
        rec = provenance(e, plan, "the prompt", "rule", 7, {"job_id": "j1", "waited_s": 9, "rendered_s": 70, "cost_usd": 0.08})
        for key in ("engine", "model_files", "loras", "steps", "seed", "prompt", "size", "frames", "seconds", "waited_s",
                    "rendered_s", "cost_usd", "job_id", "made", "mode", "refs", "shift"):
            self.assertIn(key, rec)
        self.assertEqual((rec["engine"], rec["seed"], rec["steps"], rec["size"], rec["frames"]), ("h3-runpod", 7, 4, [768, 1344], 124))
        self.assertEqual(rec["loras"], [{"file": config.H3["first"]["turbo"][4]["lora"], "strength": 1.0}])


class H3Plan(unittest.TestCase):
    def setUp(self):
        self.e = engines.get("h3-runpod")
        self.s = shot(characters=["aaaaaa01"], dialogue=[{"speaker": "aaaaaa01", "line": "Hi."}], still={"file": "x"})
        self.p = project(self.s)
        os.makedirs(store.data_path("cast"), exist_ok=True)
        os.makedirs(os.path.dirname(store.still_path(self.p["id"], self.s["id"])), exist_ok=True)
        self.portrait, self.still = store.data_path("cast", "aaaaaa01.png"), store.still_path(self.p["id"], self.s["id"])

    def tearDown(self):
        store.remove(self.portrait)
        store.remove(self.still)

    def touch(self, path):
        with open(path, "wb") as f:
            f.write(b"png")

    def test_mode_is_chosen_from_what_exists(self):
        self.assertEqual(self.e.plan(self.p, self.s, OPTS, CAST)["mode"], "text")
        self.touch(self.still)
        self.assertEqual(self.e.plan(self.p, self.s, OPTS, CAST)["mode"], "first")
        self.touch(self.portrait)
        with mock.patch.object(studio_api, "find_voice", return_value=None):
            plan = self.e.plan(self.p, self.s, OPTS, CAST)
        self.assertEqual((plan["mode"], plan["model"]), ("reference", config.H3["reference"]["model"]))
        self.assertEqual([(s["tag"], s["role"], s["file"]) for s in plan["slots"]], [("<Picture 1>", "cast", "mm_image_1.jpg")])
        auto = self.e.plan(self.p, self.s, dict(OPTS, steps="auto", realism="auto"), CAST)                 # reference family
        self.assertEqual((auto["steps"], bool(auto["realism"])), (8, True))                                # 768p reference: 8 steps + realism
        small = self.e.plan(self.p, self.s, dict(OPTS, steps="auto", realism="auto", size="544p"), CAST)
        self.assertEqual((small["steps"], bool(small["realism"]), small["width"]), (4, True, 544))         # 544p reference: 4 steps are enough
        self.assertEqual(self.e.plan(self.p, self.s, dict(OPTS, mode="first"), CAST)["mode"], "first")     # per-shot override
        self.assertEqual(self.e.plan(self.p, self.s, dict(OPTS, mode="text"), CAST)["mode"], "text")

    def test_reference_slots_voice_only_when_allowed(self):
        self.touch(self.portrait)
        self.touch(self.still)
        wav = os.path.join(config.VOICELAB_ROOT, "voicelab/free/donated/x.wav")
        allowed = {"id": "free:donated/x", "file": "voicelab/free/donated/x.wav"}
        real_isfile = os.path.isfile
        with mock.patch.object(studio_api, "find_voice", return_value=allowed), \
                mock.patch("os.path.isfile", lambda p: True if p == os.path.realpath(wav) else real_isfile(p)):
            plan = self.e.plan(self.p, self.s, dict(OPTS, still_ref=True), CAST)
            off = self.e.plan(self.p, self.s, dict(OPTS, voice_ref=False), CAST)
        self.assertEqual([(s["tag"], s["role"]) for s in plan["slots"]],
                         [("<Picture 1>", "cast"), ("<Picture 2>", "still"), ("<Audio 1>", "voice")])
        self.assertEqual([s["role"] for s in off["slots"]], ["cast"])
        with mock.patch.object(studio_api, "find_voice", return_value=None):             # voice no longer on the allowed list
            self.assertEqual([s["role"] for s in self.e.plan(self.p, self.s, OPTS, CAST)["slots"]], ["cast"])
        prompt = self.e.format_prompt(self.p, self.s, CAST, plan)
        self.assertEqual(self.e.check_prompt(prompt, plan), [])

    def test_sizes_frames_steps_realism(self):
        for aspect, size, want in (("9:16", "768p", (768, 1344)), ("16:9", "768p", (1344, 768)), ("1:1", "768p", (1024, 1024)),
                                   ("9:16", "480p", (480, 864)), ("16:9", "480p", (864, 480))):
            plan = self.e.plan(project(self.s, aspect), self.s, dict(OPTS, size=size), {})
            self.assertEqual((plan["width"], plan["height"]), want)
        self.assertEqual([h3_graph.frames_for(s) for s in (4, 5, 8, 15)], [107, 124, 192, 362])
        plan = self.e.plan(self.p, self.s, dict(OPTS, steps=8, realism=True, realism_strength=0.8), {})
        self.assertEqual((plan["steps"], plan["realism"], plan["shift"]), (8, 0.8, [6.0, 3.0]))
        self.assertEqual(plan["loras"][1], {"file": config.H3["realism_lora"], "strength": 0.8})
        self.assertEqual(self.e.plan(self.p, self.s, dict(OPTS, steps=99), {})["steps"], 4)
        auto = self.e.plan(self.p, self.s, dict(OPTS, steps="auto", realism="auto"), {})                 # text / first-frame family
        self.assertEqual((auto["steps"], auto["realism"]), (config.H3["first"]["auto_steps"]["768p"], 0))
        cheap, dear = self.e.estimate(self.e.plan(self.p, self.s, OPTS, {})), self.e.estimate(plan, first=True)
        self.assertGreater(dear["usd"], cheap["usd"])
        self.assertGreater(cheap["usd"], 0)


class H3Graph(unittest.TestCase):
    def plan(self, mode, **kw):
        fam = config.H3["reference" if mode == "reference" else "first"]
        p = {"mode": mode, "width": 768, "height": 1344, "frames": 124, "steps": 4, "model": fam["model"],
             "turbo_lora": fam["turbo"][4]["lora"], "shift": fam["turbo"][4]["shift"], "realism": 0, "slots": []}
        p.update(kw)
        return p

    def test_first_frame_graph(self):
        g = h3_graph.build(self.plan("first", slots=[{"kind": "image", "file": "mm_image_1.jpg"}]), "PROMPT", 42)
        self.assertEqual(g["cond"]["class_type"], "MiniMaxH3ImageToVideo")
        self.assertEqual(g["cond"]["inputs"]["first_frame"], ["img1", 0])
        self.assertEqual((g["cond"]["inputs"]["width"], g["cond"]["inputs"]["height"], g["cond"]["inputs"]["length"]), (768, 1344, 124))
        self.assertEqual(g["img1"]["inputs"]["image"], "mm_image_1.jpg")
        self.assertEqual(g["shift"]["inputs"], {"model": ["turbo", 0], "shift_video": 6.0, "shift_audio": 3.0})   # the 768p LoRA's own shift
        self.assertEqual(g["sigmas"]["inputs"]["model"], ["shift", 0])
        self.assertEqual(g["guide"]["inputs"]["model"], ["shift", 0])
        self.assertEqual((g["sigmas"]["inputs"]["steps"], g["noise"]["inputs"]["noise_seed"], g["cond"]["inputs"]["prompt"]), (4, 42, "PROMPT"))
        self.assertEqual(g["unet"]["inputs"]["unet_name"], "minimax_h3_fl2va_bf16.safetensors")
        self.assertEqual(g["save"]["class_type"], "SaveVideo")
        self.assertNotIn("real", g)

    def test_text_graph_has_no_picture(self):
        g = h3_graph.build(self.plan("text"), "P", 1)
        self.assertNotIn("first_frame", g["cond"]["inputs"])
        self.assertNotIn("img1", g)

    def test_reference_graph(self):
        slots = [{"kind": "image", "file": "mm_image_1.jpg"}, {"kind": "image", "file": "mm_image_2.jpg"},
                 {"kind": "audio", "file": "mm_audio_1.wav"}]
        g = h3_graph.build(self.plan("reference", slots=slots, realism=0.6, steps=8), "P", 5)
        c = g["cond"]
        self.assertEqual(c["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertEqual((c["inputs"]["ref_images.ref_image_0"], c["inputs"]["ref_images.ref_image_1"]), (["img1", 0], ["img2", 0]))
        self.assertEqual(c["inputs"]["ref_audios.ref_audio_0"], ["aud1", 0])
        self.assertEqual((g["aud1"]["class_type"], g["aud1"]["inputs"]["audio"]), ("LoadAudio", "mm_audio_1.wav"))
        self.assertEqual(c["inputs"]["ref_image_size"], "match")
        self.assertEqual(g["unet"]["inputs"]["unet_name"], "minimax_h3_ref2va_pruned_int8_convrot.safetensors")
        self.assertEqual(g["real"]["inputs"], {"model": ["turbo", 0], "lora_name": "h3_realism_people.safetensors", "strength_model": 0.6})
        self.assertNotIn("shift", g)                                    # 12 / 3 is the model's own shift: no extra node
        self.assertEqual((g["guide"]["inputs"]["model"], g["sigmas"]["inputs"]["steps"]), (["real", 0], 8))


class Ltx(unittest.TestCase):
    def setUp(self):
        self.e = engines.get("ltx-draft")

    def test_sizes_and_lengths_are_clamped_to_what_fits(self):
        for aspect, seconds, want, frames in (("16:9", 5, (896, 512), 121), ("9:16", 5, (512, 896), 121), ("16:9", 8, (640, 384), 193),
                                              ("9:16", 15, (384, 640), 361), ("1:1", 4, (640, 640), 97)):
            plan = self.e.plan(project(shot(duration_s=seconds), aspect), shot(duration_s=seconds), OPTS, {})
            self.assertEqual(((plan["width"], plan["height"]), plan["frames"]), (want, frames), (aspect, seconds))
        self.assertEqual(self.e.plan(project(shot(duration_s=99)), shot(duration_s=99), OPTS, {})["frames"], 361)
        self.assertEqual(self.e.estimate(self.e.plan(project(shot()), shot(), OPTS, {}))["usd"], 0.0)
        self.assertFalse(self.e.paid)
        self.assertEqual(self.e.prompt_style, "prose")

    def test_runner_quiet_rules_and_messages(self):
        from lib.engines import ltx_local
        r = ltx_local._runner()
        self.assertEqual(r.quiet(free=80, careful=False, studio=False, port_busy=False), (True, ""))
        self.assertIn("Studio's image engine to unload", r.quiet(free=80, careful=False, studio=True, port_busy=False)[1])
        self.assertIn("careful model to unload", r.quiet(free=80, careful=True, studio=False, port_busy=False)[1])
        self.assertIn("memory (61 GB free, 62 GB needed)", r.quiet(free=61, careful=False, studio=False, port_busy=False)[1])
        self.assertIn("another LTX test", r.quiet(free=80, careful=False, studio=False, port_busy=True)[1])
        self.assertGreaterEqual(r.QUIET_FREE_GB, 50)                    # never looser than the bench recipe
        self.assertEqual((r.WATCHDOG_GB, r.PORT), (15, 8198))

    def test_runner_only_recognises_its_own_server(self):
        r = __import__("lib.engines.ltx_local", fromlist=["x"])._runner()
        ours = ["python", "main.py", "--listen", "127.0.0.1", "--port", "8198", "--output-directory", r.OUT_DIR, "--fp32-vae"]
        self.assertTrue(r.is_our_server(ours))
        self.assertFalse(r.is_our_server([a.replace("8198", "8188") for a in ours]))                      # production ComfyUI
        self.assertFalse(r.is_our_server(ours[:6] + ["--output-directory", "/opt/bench/ltx25/out"]))  # the bench's copy
        self.assertFalse(r.is_our_server(["bash", "-lc", " ".join(ours)]))                                # a wrapper shell
        self.assertFalse(r.is_our_server(["llama-server", "--port", "8198"]))

    def test_graphs(self):
        g = __import__("lib.engines.ltx_local", fromlist=["x"])._runner().ltx_graph
        s = g.sample_graph("P", 896, 512, 121, 3, "mmx", image="mmx.png")
        self.assertEqual((s["evid"]["inputs"]["width"], s["evid"]["inputs"]["height"], s["evid"]["inputs"]["length"]), (448, 256, 121))
        self.assertEqual(s["c1"]["inputs"]["video_latent"], ["iv1", 0])
        self.assertEqual(s["sv"]["inputs"]["filename_prefix"], "latents/mmx-v")
        d = g.decode_graph("mmx")["dec"]["inputs"]
        self.assertEqual((d["temporal_size"], d["temporal_overlap"]), (256, 32))
        self.assertNotIn("iv1", g.sample_graph("P", 896, 512, 121, 3, "mmx"))
