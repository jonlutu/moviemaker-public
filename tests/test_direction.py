"""Directing a shot: Talking to (the eyeline), Expression, Others / background action, Background.
Exact strings for the still, the prose video prompt and the H3 prompt; empty boxes change nothing."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import unittest
from unittest import mock

from lib import direction, h3_prompt, safety, script, text_ai
from lib.video_prompt import build_still_prompt, build_video_prompt
from tests.test_server import ServerCase

ALEX = {"id": "alex000001", "name": "Alex Moreno", "gender": "woman", "age": "a woman in her early twenties",
        "look": "round face, long black hair with a fringe", "outfit": "a cream knit cardigan", "voice_desc": "low, calm, deadpan",
        "style": "photoreal"}
CAST = {ALEX["id"]: ALEX}
REF = {"mode": "reference", "language": "Japanese", "slots": [{"kind": "image", "role": "cast", "cast": ALEX["id"], "tag": "<Picture 1>"}]}
WHO = "Alex Moreno is a woman in her early twenties, round face, long black hair with a fringe, wearing a cream knit cardigan."
ACTION = "Alex eats rice with chopsticks, her phone lying on the table on speaker"
ASIDE = dict(talking_to="the camera", expression="turns to the lens with a grim little nod",
             others="her mother rolls her eyes while washing a pan", background="a cramped kitchen with a steamed-up window")
TO_MOTHER = dict(talking_to="her mother", expression="earnest and wounded", others="her mother keeps cooking and does not turn around")
ON_PHONE = dict(talking_to="the person on the phone", expression="narrowed eyes")
WIDE_LEAD = ("Cinematic widescreen film still, 35mm anamorphic look, medium shot showing the subject from the waist up with the "
             "surroundings around them. ")
SCENE_WORDS = "Full scene visible, natural depth, subject placed within the environment, background people and details clearly visible"
NOT_AT_CAMERA = ", candid, the subject is NOT looking at the camera and is not posing"
TAIL = " Natural skin texture, a single frame from a movie, no text, no captions, no watermark."


def shot(**kw):
    s = {"id": "shot000001", "duration_s": 8, "shot_type": "medium", "camera_move": "static", "lighting": "soft window light",
         "characters": [ALEX["id"]], "action": ACTION,
         "dialogue": [{"speaker": ALEX["id"], "line": "出口は、この建物の中にある。", "subtitle": "The culprit is inside this house."}],
         "sound": "the radio murmuring"}
    s.update(kw)
    return s


def project(s, **kw):
    p = {"id": "proj000001", "title": "Sample", "language": "Japanese", "aspect": "16:9",
         "scenes": [{"id": "scene00001", "location": "a small family kitchen", "time_of_day": "morning", "shots": [s]}]}
    p.update(kw)
    return p


class Eyeline(unittest.TestCase):
    def test_where_the_speaker_looks(self):
        for text, kind in (("the camera", "camera"), ("The lens", "camera"), ("the audience", "camera"), ("the person on the phone", "away"),
                           ("herself", "away"), ("her own reflection", "away"), ("a classmate, then the phone", "away"),
                           ("her mother", "person"), ("Sam Park", "person"), ("", ""), (None, "")):
            self.assertEqual(direction.aim({"talking_to": text}), kind, text)

    def test_sentences(self):
        self.assertEqual(direction.performance(shot(**ASIDE), CAST),
                         ["Alex Moreno's expression: turns to the lens with a grim little nod.",
                          "Alex Moreno looks straight into the lens and speaks to the audience."])
        self.assertEqual(direction.performance(shot(**TO_MOTHER), CAST),
                         ["Alex Moreno's expression: earnest and wounded.", "Alex Moreno faces her mother and speaks to them, not to the camera."])
        self.assertEqual(direction.performance(shot(**ON_PHONE), CAST),
                         ["Alex Moreno's expression: narrowed eyes.", "Alex Moreno is talking to the person on the phone and does not look at the camera."])
        self.assertEqual(direction.performance(shot(characters=[], **ASIDE), CAST), ["Expression: turns to the lens with a grim little nod."])   # a voice has no eyeline
        self.assertEqual(direction.performance(shot(), CAST), [])
        self.assertEqual((direction.others(shot(others=" a train passes. ")), direction.others(shot())), ("Meanwhile, a train passes.", ""))


class Prompts(unittest.TestCase):
    def test_empty_boxes_change_nothing(self):
        plain, empty = shot(), shot(talking_to="", expression="", others=" ", background="")
        for aspect in ("16:9", "9:16"):
            p1, p2 = project(plain, aspect=aspect), project(empty, aspect=aspect)
            self.assertEqual(build_still_prompt(p1, plain, CAST), build_still_prompt(p2, empty, CAST))
            self.assertEqual(build_video_prompt(p1, plain, CAST), build_video_prompt(p2, empty, CAST))
            for plan in (REF, {"mode": "text", "slots": []}):
                self.assertEqual(h3_prompt.build(p1, plain, CAST, plan), h3_prompt.build(p2, empty, CAST, plan))
        self.assertNotIn("Expressive face", build_video_prompt(project(plain), plain, CAST))

    def test_still_aside_to_the_camera_exact(self):
        s = shot(**ASIDE)
        self.assertEqual(
            build_still_prompt(project(s), s, CAST),
            WIDE_LEAD + "Location: a cramped kitchen with a steamed-up window, morning. " + ACTION + ". "
            "Meanwhile, her mother rolls her eyes while washing a pan. " + WHO + " "
            "Alex Moreno's expression: turns to the lens with a grim little nod. "
            "Alex Moreno looks straight into the lens and speaks to the audience. Lighting: soft window light. " + SCENE_WORDS + "." + TAIL)

    def test_still_talking_to_a_person_and_to_the_phone(self):
        s = shot(**TO_MOTHER)
        self.assertEqual(
            build_still_prompt(project(s), s, CAST),
            WIDE_LEAD + "Location: a small family kitchen, morning. " + ACTION + ". "
            "Meanwhile, her mother keeps cooking and does not turn around. " + WHO + " Alex Moreno's expression: earnest and wounded. "
            "Alex Moreno faces her mother and speaks to them, not to the camera. Lighting: soft window light. " +
            SCENE_WORDS + NOT_AT_CAMERA + "." + TAIL)
        s = shot(**ON_PHONE)
        text = build_still_prompt(project(s), s, CAST)
        self.assertIn(WHO + " Alex Moreno's expression: narrowed eyes. Alex Moreno is talking to the person on the phone and does not "
                      "look at the camera. Lighting:", text)
        self.assertTrue(text.endswith(SCENE_WORDS + NOT_AT_CAMERA + "." + TAIL))

    def test_vertical_still_exact(self):
        s = shot(**TO_MOTHER)
        self.assertEqual(
            build_still_prompt(project(s, aspect="9:16"), s, CAST),
            "Photorealistic cinematic film still, medium shot. " + WHO + " Alex Moreno's expression: earnest and wounded. "
            "Alex Moreno faces her mother and speaks to them, not to the camera. " + ACTION + ". "
            "Meanwhile, her mother keeps cooking and does not turn around. Lighting: soft window light. "
            "Location: a small family kitchen, morning. Natural skin texture, shallow depth of field, 35mm film look, "
            "a single frame from a movie, no text, no captions, no watermark.")

    def test_prose_video_prompt_exact(self):
        s = shot(**ASIDE)
        self.assertEqual(
            build_video_prompt(project(s), s, CAST),
            "Photorealistic live-action film shot. " + WHO + " Alex Moreno's expression: turns to the lens with a grim little nod. "
            "Alex Moreno looks straight into the lens and speaks to the audience. " + ACTION + ". "
            "Meanwhile, her mother rolls her eyes while washing a pan. Medium shot, static locked-off camera. "
            "The subject is seen from the waist up with the surroundings around them. Lighting: soft window light. "
            "Location: a cramped kitchen with a steamed-up window, morning. Alex Moreno says in natural Japanese, in a low, calm, "
            "deadpan voice: 「出口は、この建物の中にある。」 Sound: the radio murmuring. Natural lip movement matched to the words. "
            "Expressive face, natural mouth movement while speaking. No music.")
        s = shot(**TO_MOTHER)                                                # a person: the widescreen "nobody looks at the camera" stays
        self.assertIn("The subject is seen from the waist up with the surroundings around them. It is a candid, unposed moment: "
                      "nobody looks at the camera. Lighting:", build_video_prompt(project(s), s, CAST))
        s = shot(characters=[], **ASIDE)                                     # a voice from off screen: no eyeline, no mouth
        text = build_video_prompt(project(s, aspect="9:16"), s, CAST)
        self.assertNotIn("looks straight into the lens", text)
        self.assertNotIn("Expressive face", text)

    def test_h3_reference_exact(self):
        s = shot(**ASIDE)
        self.assertEqual(
            h3_prompt.build(project(s), s, CAST, REF),
            "subject_definitions:\n"
            "<Subject 1> is Alex Moreno, a woman in her early twenties shown in <Picture 1>, round face, long black hair with a "
            "fringe, wearing a cream knit cardigan.\n\n"
            "summary:\n"
            "[reference generation] The target video is one medium shot set in a cramped kitchen with a steamed-up window, morning: "
            "<Subject 1> eats rice with chopsticks, her phone lying on the table on speaker.\n\n"
            "retention_analysis:\n"
            "<Subject 1> (appears in [Shot 1]): fully_preserved - the face, hair, build and clothing of Alex Moreno are retained.\n\n"
            "detailed_description:\n"
            "The target video is in a live-action, cinematic style, lit by soft window light.\n"
            "[Shot 1] A medium shot set in a cramped kitchen with a steamed-up window, morning. <Subject 1>, Alex Moreno, a woman in "
            "her early twenties, round face, long black hair with a fringe, wearing a cream knit cardigan, is on screen. "
            "<Subject 1>'s expression: turns to the lens with a grim little nod. <Subject 1> looks straight into the lens and speaks "
            "to the audience. <Subject 1> eats rice with chopsticks, her phone lying on the table on speaker. Meanwhile, her mother "
            "rolls her eyes while washing a pan. The camera holds a static shot. The subject is seen from the waist up with the "
            "surroundings around them. Expressive face, natural mouth movement while speaking. <Subject 1> (S1) says in a low, calm, "
            "deadpan voice, <d>[Japanese] 出口は、この建物の中にある。</d>\n\n"
            "overall_soundscape:\nthe radio murmuring.\n\n"
            "non_diegetic_music:\nN/A")
        self.assertEqual(h3_prompt.check(h3_prompt.build(project(s), s, CAST, REF), REF), [])

    def test_h3_text_exact(self):
        s = shot(**TO_MOTHER)
        self.assertEqual(
            h3_prompt.build(project(s, aspect="9:16"), s, CAST, {"mode": "text", "slots": []}),
            "integrated_multimodal_description: [Shot 1] Live-action, cinematic, a medium shot set in a small family kitchen, "
            "morning, lit by soft window light. " + WHO + " Alex Moreno's expression: earnest and wounded. Alex Moreno faces her "
            "mother and speaks to them, not to the camera. " + ACTION + ". Meanwhile, her mother keeps cooking and does not turn "
            "around. The camera holds a static shot. Expressive face, natural mouth movement while speaking. Alex Moreno, a woman in "
            "her early twenties with a low, calm, deadpan voice (S1), says: <d>[Japanese] 出口は、この建物の中にある。</d>\n\n"
            "overall_soundscape: the radio murmuring.\n\n"
            "non_diegetic_music: N/A")


class Cards(ServerCase):
    def test_the_card_keeps_and_checks_the_four_boxes(self):
        o = self.call("GET", "/api/options")[1]["project"]
        self.assertIn("the camera", o["talking_to"])
        self.assertIn("cold stare", o["expressions"])
        p = self.new_project(title="Sample", aspect="16:9")
        r = self.call("POST", "/api/projects/%s/scenes" % p["id"], {})[1]
        s = r["project"]["scenes"][0]["shots"][0]
        self.assertEqual([s[k] for k in direction.FIELDS], ["", "", "", ""])
        before = s["video_prompt"]
        path = "/api/projects/%s/shots/%s" % (p["id"], s["id"])
        r = self.call("PUT", path, {"action": "A woman waits at a crossing", "talking_to": " the camera. ", "expression": "suspicious squint",
                                    "others": "commuters stare at their phones", "background": "a railway crossing at rush hour"})[1]
        s = r["project"]["scenes"][0]["shots"][0]
        self.assertEqual([s[k] for k in direction.FIELDS], ["the camera.", "suspicious squint", "commuters stare at their phones",
                                                            "a railway crossing at rush hour"])
        self.assertNotEqual(s["video_prompt"], before)
        self.assertIn("Expression: suspicious squint. A woman waits at a crossing. Meanwhile, commuters stare at their phones.", s["video_prompt"])
        self.assertIn("Location: a railway crossing at rush hour.", s["video_prompt"])
        r = self.call("PUT", path, {"action": "She waits"})[1]                 # another edit keeps the boxes
        self.assertEqual(r["project"]["scenes"][0]["shots"][0]["expression"], "suspicious squint")
        for key in direction.FIELDS:                                          # the adults-only check covers all four
            r = self.call("PUT", path, {key: "a schoolgirl"})[1]
            self.assertEqual((r["ok"], r["error"]), (False, safety.MINOR_ERROR), key)
        r = self.call("PUT", path, {k: "" for k in direction.FIELDS})[1]
        self.assertEqual([r["project"]["scenes"][0]["shots"][0][k] for k in direction.FIELDS], ["", "", "", ""])

    def test_a_script_from_the_model_may_fill_them_and_long_text_is_cut(self):
        s = script.normalise_shot({"action": "x", "expression": "e" * 500, "talking_to": "the camera"}, [], fresh=True)
        self.assertEqual((len(s["expression"]), s["talking_to"], s["others"], s["background"]), (160, "the camera", "", ""))

    def test_helpers_for_the_new_boxes(self):
        p = self.new_project(title="Sample")
        for field in direction.FIELDS:
            with mock.patch("lib.llm.quick", return_value="a thin, polite, terrifying smile.") as quick:
                r = text_ai.assist({"kind": "surprise", "field": field, "text": "", "project": p["id"]})
            self.assertTrue(r["ok"], r)
            self.assertIn("Write ", quick.call_args[0][1])
        self.assertEqual(r["text"], "a thin, polite, terrifying smile.")       # background keeps its full stop, the others lose it
        with mock.patch("lib.llm.quick", return_value="a thin, polite, terrifying smile."):
            self.assertEqual(text_ai.assist({"kind": "surprise", "field": "expression", "text": "", "project": p["id"]})["text"],
                             "a thin, polite, terrifying smile")


if __name__ == "__main__":
    unittest.main()
