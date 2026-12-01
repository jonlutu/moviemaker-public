"""The MiniMax H3 structured prompt: exact strings for the three shapes, the checks, and the polish fallback."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import unittest
from unittest import mock

from lib import h3_polish, h3_prompt, llm

JORDAN = {"id": "aaaaaa01", "name": "Jordan Lee", "gender": "woman", "age": "a woman in her thirties",
        "look": "oval face, shoulder-length auburn hair, green wool coat", "voice_desc": "warm, low, unhurried", "style": "photoreal"}
TOM = {"id": "aaaaaa02", "name": "Tom Reyes", "gender": "man", "age": "a man in his forties", "look": "short grey beard, navy peacoat",
       "voice_desc": "", "voice": {"pitch": "lower"}, "style": "photoreal"}
CAST = {JORDAN["id"]: JORDAN, TOM["id"]: TOM}


def shot(**kw):
    s = {"id": "s1s1s1s1", "duration_s": 5, "shot_type": "medium", "camera_move": "slow push-in", "lighting": "foggy dawn",
         "characters": [JORDAN["id"]], "action": "Jordan leans on the dock railing and turns to the camera",
         "dialogue": [{"speaker": JORDAN["id"], "line": "I get off at the next station"}], "sound": "Gulls cry over slow waves"}
    s.update(kw)
    return s


def project(s):
    return {"title": "Dock", "genre": "Drama", "mood": "Calm",
            "scenes": [{"location": "an old wooden dock", "time_of_day": "dawn", "shots": [s]}]}


FIRST = {"mode": "first", "slots": [{"kind": "image", "role": "first_frame", "tag": "<Picture 1>"}]}
REF = {"mode": "reference", "slots": [{"kind": "image", "role": "cast", "cast": JORDAN["id"], "tag": "<Picture 1>"},
                                      {"kind": "audio", "role": "voice", "cast": JORDAN["id"], "tag": "<Audio 1>"}]}


class Shapes(unittest.TestCase):
    def test_text_only_exact(self):
        s = shot()
        self.assertEqual(h3_prompt.build(project(s), s, CAST, {"mode": "text", "slots": []}),
                         "integrated_multimodal_description: [Shot 1] Live-action, cinematic, a medium shot set in an old wooden "
                         "dock, dawn, lit by foggy dawn. Jordan Lee is a woman in her thirties, oval face, shoulder-length auburn "
                         "hair, green wool coat. Jordan leans on the dock railing and turns to the camera. The camera pushes in with "
                         "small amplitude at slow speed. Jordan Lee, a woman in her thirties with a warm, low, unhurried voice (S1), "
                         "says: <d>[English] I get off at the next station.</d>\n\n"
                         "overall_soundscape: Gulls cry over slow waves.\n\n"
                         "non_diegetic_music: N/A")

    def test_first_frame_exact(self):
        s = shot(dialogue=[], characters=[], action="Waves roll under the dock", camera_move="static")
        self.assertEqual(h3_prompt.build(project(s), s, CAST, FIRST),
                         "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                         "integrated_multimodal_description: [Shot 1] Live-action, cinematic, a medium shot set in an old wooden "
                         "dock, dawn, lit by foggy dawn, beginning exactly on <Picture 1> and keeping its people, clothing, positions "
                         "and setting. Waves roll under the dock. The camera holds a static shot.\n\n"
                         "overall_soundscape: Gulls cry over slow waves.\n\n"
                         "non_diegetic_music: N/A")

    def test_reference_exact(self):
        s = shot()
        self.assertEqual(h3_prompt.build(project(s), s, CAST, REF),
                         "subject_definitions:\n"
                         "<Subject 1> is Jordan Lee, a woman in her thirties shown in <Picture 1>, oval face, shoulder-length auburn "
                         "hair, green wool coat.\n"
                         "<Audio 1> is the voice-timbre reference for <Subject 1> (S1).\n\n"
                         "summary:\n"
                         "[reference generation + audio reference] The target video is one medium shot set in an old wooden dock, "
                         "dawn: <Subject 1> leans on the dock railing and turns to the camera. <Audio 1> is used only as the "
                         "voice-timbre reference for <Subject 1>.\n\n"
                         "retention_analysis:\n"
                         "<Subject 1> (appears in [Shot 1]): fully_preserved - the face, hair, build and clothing of Jordan Lee are retained.\n"
                         "<Audio 1>: reference - timbre only; no original dialogue is carried over.\n\n"
                         "detailed_description:\n"
                         "The target video is in a live-action, cinematic style, lit by foggy dawn.\n"
                         "[Shot 1] A medium shot set in an old wooden dock, dawn. <Subject 1>, Jordan Lee, a woman in her thirties, "
                         "oval face, shoulder-length auburn hair, green wool coat, is on screen. <Subject 1> leans on the dock railing "
                         "and turns to the camera. The camera pushes in with small amplitude at slow speed. <Subject 1> (S1) says in "
                         "a warm, low, unhurried voice, using the voice timbre referenced from <Audio 1>, <d>[English] I get off at "
                         "the next station.</d>\n\n"
                         "overall_soundscape:\nGulls cry over slow waves.\n\n"
                         "non_diegetic_music:\nN/A")

    def test_speakers_voiceover_and_music(self):
        s = shot(dialogue=[{"speaker": JORDAN["id"], "line": "Wait!"}, {"speaker": TOM["id"], "line": "Then hurry."},
                           {"speaker": "narrator", "line": "She never did"}, {"speaker": JORDAN["id"], "line": '"Fine."'}],
                 sound="Gulls cry. A soft piano melody plays")
        text = h3_prompt.build(project(s), s, CAST, {"mode": "text", "slots": []})
        self.assertEqual(h3_prompt.speaker_ids(s), {JORDAN["id"]: "S1", TOM["id"]: "S2", "narrator": "S3"})
        self.assertIn("(S1), says: <d>[English] Wait!</d>", text)
        self.assertIn("Tom Reyes, a man in his forties with a natural low male voice (S2), says in an off-screen voiceover: "
                      "<d>[English] Then hurry.</d> while the lips of everyone on screen remain completely closed.", text)
        self.assertIn("A narrator with a calm, clear storytelling voice (S3) says in an off-screen voiceover: "
                      "<d>[English] She never did.</d>", text)
        self.assertIn("Jordan Lee (S1) says: <d>[English] Fine.</d>", text)                 # second time: no re-introduction
        self.assertIn("overall_soundscape: Gulls cry.\n\nnon_diegetic_music: A soft piano melody plays.", text)
        self.assertNotIn("Wait", text.split("overall_soundscape:")[1])                      # dialogue never repeated in the soundscape

    def test_no_dialogue_and_tags_match_slots(self):
        s = shot(dialogue=[])
        self.assertIn("No one speaks.", h3_prompt.build(project(s), s, CAST, {"mode": "text", "slots": []}))
        plan = {"mode": "reference", "slots": REF["slots"][:1]}                             # portrait only, no voice sample sent
        text = h3_prompt.build(project(shot()), shot(), CAST, plan)
        self.assertEqual(h3_prompt.tags(text), {"Subject": {1}, "Picture": {1}})
        self.assertIn("[reference generation] The target video", text)
        self.assertEqual(h3_prompt.check(text, plan), [])


class Checks(unittest.TestCase):
    def test_rule_based_prompts_pass_their_own_check(self):
        s = shot()
        for plan in ({"mode": "text", "slots": []}, FIRST, REF):
            self.assertEqual(h3_prompt.check(h3_prompt.build(project(s), s, CAST, plan), plan), [], plan["mode"])

    def test_check_finds_problems(self):
        s = shot()
        good = h3_prompt.build(project(s), s, CAST, REF)
        self.assertIn("<Picture 2>", h3_prompt.check(good.replace("[Shot 1] A medium", "[Shot 1] As in <Picture 2>, a medium"), REF)[0])
        no_audio = {"mode": "reference", "slots": REF["slots"][:1]}
        self.assertTrue(any("<Audio 1>" in p for p in h3_prompt.check(good, no_audio)))        # tag for a file that is not sent
        self.assertTrue(any("never mentioned" in p for p in h3_prompt.check(good.replace("<Audio 1>", "the sample"), REF)))
        self.assertTrue(any("summary" in p for p in h3_prompt.check(good.replace("summary:", "sum:"), REF)))
        first = h3_prompt.build(project(s), s, CAST, FIRST)
        self.assertTrue(any("first-frame" in p for p in h3_prompt.check(first.split("\n\n", 1)[1], FIRST)))
        self.assertTrue(any("<d>" in p for p in h3_prompt.check(first.replace("</d>", ""), FIRST)))

    def test_pinned_text_only_has_to_match_the_files_sent(self):
        prose = 'Casey turns to the camera and says: "We should go."'
        self.assertTrue(h3_prompt.check(prose, FIRST))                                   # strict: sections are missing
        self.assertEqual(h3_prompt.check(prose, FIRST, strict=False), [])                # pinned: free text is fine
        self.assertTrue(any("<Picture 2>" in p for p in h3_prompt.check(prose + " <Picture 2>", FIRST, strict=False)))
        self.assertTrue(any("never mentioned" in p for p in h3_prompt.check(prose, REF, strict=False)))   # references must be named
        self.assertTrue(h3_prompt.check("  ", FIRST, strict=False))

    def test_same_skeleton(self):
        s = shot()
        rule = h3_prompt.build(project(s), s, CAST, FIRST)
        self.assertEqual(h3_prompt.same_skeleton(rule, rule.replace("leans on", "rests against")), [])
        self.assertTrue(h3_prompt.same_skeleton(rule, rule.replace("next station", "next stop")))
        self.assertTrue(h3_prompt.same_skeleton(rule, rule.replace("(S1)", "(S2)")))
        self.assertTrue(h3_prompt.same_skeleton(rule, rule.replace("N/A", "Soft piano.")))
        self.assertTrue(h3_prompt.same_skeleton(rule, rule + " <Picture 2>"))


class Polish(unittest.TestCase):
    def setUp(self):
        self.s = shot()
        self.rule = h3_prompt.build(project(self.s), self.s, CAST, FIRST)

    def test_good_rewrite_is_used(self):
        better = self.rule.replace("Jordan leans on the dock railing", "Jordan rests both forearms on the weathered dock railing")
        with mock.patch.object(llm, "quick", return_value="```\n" + better + "\n```"):
            self.assertEqual(h3_polish.polish(project(self.s), self.s, self.rule, FIRST), (better, ""))

    def test_broken_rewrite_falls_back(self):
        for bad in (self.rule.replace("next station", "next stop"), "Here is a nicer prompt: a woman on a dock.",
                    self.rule.replace("Jordan leans", "A teenager leans"),
                    "FILM: Dock (Drama).\n\nPROMPT TO IMPROVE:\n" + self.rule,              # the model echoed its instructions
                    "Sure! Here is the improved prompt:\n\n" + self.rule.replace("leans on", "rests against")):
            with mock.patch.object(llm, "quick", return_value=bad):
                text, note = h3_polish.polish(project(self.s), self.s, self.rule, FIRST)
            self.assertEqual(text, self.rule)
            self.assertIn("rule-based prompt is used", note)

    def test_markers_are_stripped_and_unchanged_text_is_reported(self):
        better = self.rule.replace("turns to the camera", "slowly turns her head to the camera")
        with mock.patch.object(llm, "quick", return_value="<<<PROMPT\n" + better + "\nPROMPT>>>"):
            self.assertEqual(h3_polish.polish(project(self.s), self.s, self.rule, FIRST), (better, ""))
        with mock.patch.object(llm, "quick", return_value=self.rule):
            text, note = h3_polish.polish(project(self.s), self.s, self.rule, FIRST)
        self.assertEqual(text, self.rule)
        self.assertIn("left the wording as it was", note)

    def test_model_down_falls_back(self):
        with mock.patch.object(llm, "quick", side_effect=llm.Busy("busy")):
            text, note = h3_polish.polish(project(self.s), self.s, self.rule, FIRST)
        self.assertEqual(text, self.rule)
        self.assertIn("not available", note)
