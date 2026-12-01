"""Per-scene wardrobe: the character's look (face, hair) stays, the outfit follows the scene or the shot.
Exact strings for the three prompt kinds, plus the Cast / Storyboard saving rules."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import unittest
from unittest import mock

from lib import cast, h3_prompt, script, text_ai, cast_ai, wardrobe
from lib.video_prompt import build_still_prompt, build_video_prompt
from tests.test_server import ServerCase

ALEX = {"id": "alex000001", "name": "Alex Moreno", "gender": "woman", "age": "a woman in her late twenties",
        "look": "round face, long black hair with a fringe", "outfit": "cream knit sweater and jeans",
        "voice_desc": "bright, quick", "style": "photoreal"}
KEN = {"id": "sam0000001", "name": "Sam Park", "gender": "man", "age": "a man in his thirties",
       "look": "short hair, square glasses, grey hoodie", "voice_desc": "calm", "style": "photoreal"}     # old style: clothes inside Look
CAST = {ALEX["id"]: ALEX, KEN["id"]: KEN}
REF = {"mode": "reference", "slots": [{"kind": "image", "role": "cast", "cast": ALEX["id"], "tag": "<Picture 1>"}]}


def shot(**kw):
    s = {"id": "shot000001", "duration_s": 5, "shot_type": "medium", "camera_move": "static", "lighting": "soft window light",
         "characters": [ALEX["id"]], "action": "Alex yawns and opens the fridge", "dialogue": [], "sound": "fridge hum"}
    s.update(kw)
    return s


def project(s, **scene):
    sc = {"id": "scene00001", "location": "a small kitchen", "time_of_day": "night", "shots": [s]}
    sc.update(scene)
    return {"id": "proj000001", "title": "Evening scene", "scenes": [sc]}


class Rules(unittest.TestCase):
    def test_who_wins(self):
        self.assertEqual(wardrobe.outfit_for(ALEX, {}, {}), ("cream knit sweater and jeans", False))
        self.assertEqual(wardrobe.outfit_for(ALEX, {"wardrobe": "loose grey jacket"}, {}), ("loose grey jacket", True))
        self.assertEqual(wardrobe.outfit_for(ALEX, {"wardrobe": "loose grey jacket"}, {"wardrobe": "a raincoat"}), ("a raincoat", True))
        self.assertEqual(wardrobe.outfit_for(KEN, {}, {}), ("", False))

    def test_one_outfit_per_person(self):
        text = "Alex: loose grey jacket; sam park: a navy suit\nold work clothes"
        self.assertEqual((wardrobe.pick(text, ALEX), wardrobe.pick(text, KEN)), ("loose grey jacket", "a navy suit"))
        self.assertEqual(wardrobe.pick(text, {"name": "Aya"}), "old work clothes")          # the part without a name is for the rest
        self.assertEqual(wardrobe.pick("Alex: jacket", KEN), "")                          # nothing for Sam: he keeps his own

    def test_wording(self):
        self.assertEqual(wardrobe.join("round face, long hair.", "Wearing loose grey jacket."), "round face, long hair, wearing loose grey jacket")
        self.assertEqual(wardrobe.join("", "in a red coat"), "wearing a red coat")
        self.assertEqual(wardrobe.join("round face", ""), "round face")

    def test_dress_never_changes_the_saved_cast(self):
        before = dict(ALEX)
        out = wardrobe.dress(CAST, {"wardrobe": "jacket"}, {})
        self.assertEqual(ALEX, before)
        self.assertEqual(out[ALEX["id"]]["look"], "round face, long black hair with a fringe, wearing jacket")
        self.assertIs(wardrobe.dress(CAST, {}, {})[KEN["id"]], KEN)                         # nothing to add: the very same dict


class Prompts(unittest.TestCase):
    def test_no_wardrobe_and_no_outfit_changes_nothing(self):
        s = shot(characters=[KEN["id"]], action="Sam reads")
        self.assertEqual(build_video_prompt(project(s), s, CAST),
                         "Photorealistic live-action film shot. Sam Park is a man in his thirties, short hair, square glasses, grey hoodie. "
                         "Sam reads. Medium shot, static locked-off camera. Lighting: soft window light. Location: a small kitchen, night. "
                         "Sound: fridge hum. Nobody speaks. No music.")

    def test_usual_outfit_then_scene_then_shot(self):
        s = shot()
        usual = build_video_prompt(project(s), s, CAST)
        self.assertEqual(usual, "Photorealistic live-action film shot. Alex Moreno is a woman in her late twenties, round face, long black "
                                "hair with a fringe, wearing cream knit sweater and jeans. Alex yawns and opens the fridge. Medium shot, static "
                                "locked-off camera. Lighting: soft window light. Location: a small kitchen, night. Sound: fridge hum. "
                                "Nobody speaks. No music.")
        scene = build_video_prompt(project(s, wardrobe="loose grey jacket"), s, CAST)
        self.assertEqual(scene, usual.replace("wearing cream knit sweater and jeans", "wearing loose grey jacket"))
        s2 = shot(wardrobe="a yellow raincoat over the jacket")
        self.assertIn("fringe, wearing a yellow raincoat over the jacket. Alex yawns",
                      build_video_prompt(project(s2, wardrobe="loose grey jacket"), s2, CAST))

    def test_still_prompt(self):
        s = shot()
        self.assertEqual(build_still_prompt(project(s, wardrobe="loose grey jacket"), s, CAST),
                         "Photorealistic cinematic film still, medium shot. Alex Moreno is a woman in her late twenties, round face, long "
                         "black hair with a fringe, wearing loose grey jacket. Alex yawns and opens the fridge. Lighting: soft window light. "
                         "Location: a small kitchen, night. Natural skin texture, shallow depth of field, 35mm film look, a single frame "
                         "from a movie, no text, no captions, no watermark.")

    def test_h3_reference_prompt_stops_keeping_the_portraits_clothes(self):
        s = shot()
        usual = h3_prompt.build(project(s), s, CAST, REF)
        self.assertIn("<Subject 1> is Alex Moreno, a woman in her late twenties shown in <Picture 1>, round face, long black hair with a "
                      "fringe, wearing cream knit sweater and jeans.", usual)
        self.assertIn("fully_preserved - the face, hair, build and clothing of Alex Moreno are retained.", usual)
        night = h3_prompt.build(project(s, wardrobe="loose grey jacket"), s, CAST, REF)
        self.assertIn("shown in <Picture 1>, round face, long black hair with a fringe, wearing loose grey jacket.", night)
        self.assertIn("<Subject 1>, Alex Moreno, a woman in her late twenties, round face, long black hair with a fringe, wearing loose grey "
                      "jacket, is on screen.", night)
        self.assertIn("<Subject 1> (appears in [Shot 1]): fully_preserved - the face, hair and build of Alex Moreno are retained; "
                      "the clothing follows the description, not the picture.", night)
        self.assertNotIn("cream knit sweater", night)
        self.assertEqual(h3_prompt.check(night, REF), [])

    def test_h3_first_frame_prompt(self):
        s = shot()
        text = h3_prompt.build(project(s, wardrobe="loose grey jacket"), s, CAST, {"mode": "text", "slots": []})
        self.assertIn("Alex Moreno is a woman in her late twenties, round face, long black hair with a fringe, wearing loose grey jacket.", text)


class Saving(ServerCase):
    def test_cast_form_field(self):
        f, err = cast.check_fields({"name": "Alex", "gender": "woman", "age": "20s-late", "look": "round face", "outfit": " cream  sweater "})
        self.assertEqual((err, f["outfit"], f["look"]), (None, "cream sweater", "round face"))
        self.assertIn("an adult, round face, wearing cream sweater.", cast.portrait_prompt(f))
        f, err = cast.check_fields({"name": "Alex", "gender": "woman", "age": "20s-late", "look": "round face"})
        self.assertEqual((f["outfit"], "wearing" in cast.portrait_prompt(f)), ("", False))
        self.assertEqual(cast.check_fields({"name": "M", "gender": "woman", "age": "30s", "outfit": "a school uniform"})[1],
                         "Movie Maker characters must be adults (18+) - remove words that describe a minor")
        self.assertIn("outfit", cast_ai.FIELDS)
        self.assertIn("wardrobe", text_ai.FIELDS)

    def test_scene_and_shot_wardrobe_are_saved_and_checked(self):
        p = self.new_project(title="Wardrobe test")
        base = "/api/projects/" + p["id"]
        r = self.call("POST", base + "/scenes", {})[1]
        sc = r["project"]["scenes"][0]
        self.assertNotIn("wardrobe", [k for k in sc if sc.get(k)])                               # empty until somebody writes one
        r = self.call("PUT", "%s/scenes/%s" % (base, sc["id"]), {"wardrobe": "  loose grey  jacket "})[1]
        self.assertEqual(r["project"]["scenes"][0]["wardrobe"], "loose grey jacket")
        sid = sc["shots"][0]["id"]
        r = self.call("PUT", "%s/shots/%s" % (base, sid), {"wardrobe": "a raincoat", "action": "She waits"})[1]
        self.assertEqual(r["project"]["scenes"][0]["shots"][0]["wardrobe"], "a raincoat")
        bad = self.call("PUT", "%s/scenes/%s" % (base, sc["id"]), {"wardrobe": "a schoolgirl outfit"})[1]
        self.assertEqual((bad["ok"], "adults" in bad["error"]), (False, True))
        bad = self.call("PUT", "%s/shots/%s" % (base, sid), {"wardrobe": "teen clothes"})[1]
        self.assertFalse(bad["ok"])

    def test_the_script_model_can_not_set_a_wardrobe(self):
        sc = script.normalise_scene({"heading": "X", "wardrobe": "from the model", "shots": [{"action": "a", "wardrobe": "also"}]}, [], fresh=True)
        self.assertEqual((sc["wardrobe"], sc["shots"][0]["wardrobe"]), ("", ""))

    def test_enhance_knows_the_field(self):
        with mock.patch("lib.llm.quick", return_value="soft grey cotton jacket, bare feet"):
            p = self.new_project(title="W")
            r = text_ai.assist({"kind": "surprise", "field": "wardrobe", "text": "", "project": p["id"]})
        self.assertEqual(r, {"ok": True, "field": "wardrobe", "text": "soft grey cotton jacket, bare feet"})


if __name__ == "__main__":
    unittest.main()
