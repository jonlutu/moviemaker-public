"""A 16:9 project is framed like a cinema film: exact strings of the preview-still prompt and of both video
prompts per shot type. 9:16 and 1:1 projects must read exactly as before."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import unittest

from lib import h3_prompt
from lib import video_prompt as vp
from lib.video_prompt import build_still_prompt, build_video_prompt

ALEX = {"id": "alex000001", "name": "Alex Moreno", "gender": "woman", "age": "a woman in her early twenties",
        "look": "round face, long black hair with a fringe", "outfit": "a cream knit cardigan", "voice_desc": "low, calm, deadpan",
        "style": "photoreal"}
CAST = {ALEX["id"]: ALEX}
REF = {"mode": "reference", "language": "Japanese", "slots": [{"kind": "image", "role": "cast", "cast": ALEX["id"], "tag": "<Picture 1>"}]}
ACTION = "Her mother ladles miso soup at the stove while Alex sits at the small table with the phone at her ear"
WHO = "Alex Moreno is a woman in her early twenties, round face, long black hair with a fringe, wearing a cream knit cardigan."
SCENE_WORDS = ("Full scene visible, natural depth, subject placed within the environment, background people and details clearly visible")
CANDID = ", candid, the subject is NOT looking at the camera and is not posing"
TAIL = " Natural skin texture, a single frame from a movie, no text, no captions, no watermark."


def shot(**kw):
    s = {"id": "shot000001", "duration_s": 8, "shot_type": "wide", "camera_move": "static", "lighting": "soft window light",
         "characters": [ALEX["id"]], "action": ACTION,
         "dialogue": [{"speaker": ALEX["id"], "line": "出口は、この建物の中にある。", "subtitle": "The culprit is inside this house."}],
         "sound": "miso soup simmering"}
    s.update(kw)
    return s


def project(s, **kw):
    p = {"id": "proj000001", "title": "Sample", "language": "Japanese", "aspect": "16:9",
         "scenes": [{"id": "scene00001", "location": "a small family kitchen", "time_of_day": "morning", "shots": [s]}]}
    p.update(kw)
    return p


def still(**kw):
    s = shot(**kw)
    return build_still_prompt(project(s), s, CAST)


class Stills(unittest.TestCase):
    def test_wide_shot_exact(self):
        self.assertEqual(
            still(),
            "Cinematic widescreen film still, 35mm anamorphic look, wide shot filmed from far back, showing the whole location "
            "with the people as small full-body figures in the frame, nobody close to the camera, each person appearing only once. "
            "Location: a small family kitchen, morning. " + ACTION + ". " + WHO +
            " Lighting: soft window light. " + SCENE_WORDS + CANDID + "." + TAIL)

    def test_every_shot_type_says_what_is_in_frame(self):
        lead = "Cinematic widescreen film still, 35mm anamorphic look, "
        for kind, words in (
                ("establishing", "wide establishing shot filmed from far back, showing the whole location with the people as small "
                                 "full-body figures in the frame, nobody close to the camera, each person appearing only once."),
                ("medium", "medium shot showing the subject from the waist up with the surroundings around them."),
                ("close-up", "close-up with some of the background still visible."),
                ("two-shot", "two-shot showing both people from the waist up with the surroundings around them."),
                ("over-the-shoulder", "over-the-shoulder shot from behind one person with the space beyond in view."),
                ("low angle", "low-angle shot from near the ground with the surroundings in view."),
                ("high angle", "high-angle shot looking down from above with the surroundings in view."),
                ("dutch tilt", "dutch tilt shot.")):                                   # a custom shot type still works
            text = still(shot_type=kind)
            self.assertTrue(text.startswith(lead + words + " Location: a small family kitchen, morning. " + ACTION + ". " + WHO), text)
            self.assertTrue(text.endswith(SCENE_WORDS + CANDID + "." + TAIL), text)

    def test_object_shots_have_no_posing_words(self):
        for kind, words in (("insert detail", "insert detail shot, close on the object."),
                            ("POV", "POV shot seen through the character's own eyes."), ("extreme close-up", "extreme close-up.")):
            self.assertEqual(
                still(shot_type=kind, characters=[], action="Metal tongs lift one melon bread from the shelf"),
                "Cinematic widescreen film still, 35mm anamorphic look, " + words + " Location: a small family kitchen, morning. "
                "Metal tongs lift one melon bread from the shelf. Lighting: soft window light. "
                "Natural depth, a single frame from a movie, no text, no captions, no watermark.")

    def test_a_card_that_asks_for_a_look_into_the_camera_gets_it(self):
        for action in ("Alex turns to the camera and stares", "Alex looks straight into the lens", "Alex waves at the camera"):
            text = still(shot_type="medium", action=action)
            self.assertNotIn("NOT looking", text)
            self.assertTrue(text.endswith(SCENE_WORDS + "." + TAIL), text)
        for action in ("The camera travels alongside Alex as she walks", "The camera slowly pushes in on Alex"):     # the film camera
            self.assertIn(CANDID, still(shot_type="medium", action=action))

    def test_never_a_portrait_or_a_selfie_and_the_look_is_kept(self):
        for kind in vp.STILL_FRAMING:
            text = still(shot_type=kind).lower()
            for word in ("portrait", "selfie", "shallow depth of field", "looking at the camera,"):
                self.assertNotIn(word, text)
            self.assertIn("wearing a cream knit cardigan", text)
        s = shot()
        p = project(s)
        p["scenes"][0]["wardrobe"] = "loose pale blue jacket"
        self.assertIn("round face, long black hair with a fringe, wearing loose pale blue jacket.", build_still_prompt(p, s, CAST))

    def test_vertical_and_square_projects_are_unchanged(self):
        s = shot()
        old = ("Photorealistic cinematic film still, wide shot. " + WHO + " " + ACTION + ". Lighting: soft window light. "
               "Location: a small family kitchen, morning. Natural skin texture, shallow depth of field, 35mm film look, "
               "a single frame from a movie, no text, no captions, no watermark.")
        for p in (project(s, aspect="9:16"), project(s, aspect="1:1"), {k: v for k, v in project(s).items() if k != "aspect"}):
            self.assertEqual(build_still_prompt(p, s, CAST), old)
            self.assertEqual(vp.staging(p, s), [])
            self.assertNotIn("candid", build_video_prompt(p, s, CAST))
            self.assertNotIn("candid", h3_prompt.build(p, s, CAST, REF))


class Videos(unittest.TestCase):
    def test_prose_prompt_exact(self):
        s = shot()
        self.assertEqual(
            build_video_prompt(project(s), s, CAST),
            "Photorealistic live-action film shot. " + WHO + " " + ACTION + ". Wide shot, static locked-off camera. "
            "The whole location is in frame and the people are small within it, seen from head to toe. "
            "It is a candid, unposed moment: nobody looks at the camera. Lighting: soft window light. "
            "Location: a small family kitchen, morning. Alex Moreno says in natural Japanese, in a low, calm, deadpan voice: "
            "「出口は、この建物の中にある。」 Sound: miso soup simmering. Natural lip movement matched to the words. No music.")

    def test_h3_reference_exact(self):
        s = shot(shot_type="medium")
        self.assertEqual(
            h3_prompt.build(project(s), s, CAST, REF),
            "subject_definitions:\n"
            "<Subject 1> is Alex Moreno, a woman in her early twenties shown in <Picture 1>, round face, long black hair with a "
            "fringe, wearing a cream knit cardigan.\n\n"
            "summary:\n"
            "[reference generation] The target video is one medium shot set in a small family kitchen, morning: Her mother ladles "
            "miso soup at the stove while <Subject 1> sits at the small table with the phone at her ear.\n\n"
            "retention_analysis:\n"
            "<Subject 1> (appears in [Shot 1]): fully_preserved - the face, hair, build and clothing of Alex Moreno are retained.\n\n"
            "detailed_description:\n"
            "The target video is in a live-action, cinematic style, lit by soft window light.\n"
            "[Shot 1] A medium shot set in a small family kitchen, morning. <Subject 1>, Alex Moreno, a woman in her early "
            "twenties, round face, long black hair with a fringe, wearing a cream knit cardigan, is on screen. Her mother ladles "
            "miso soup at the stove while <Subject 1> sits at the small table with the phone at her ear. The camera holds a static "
            "shot. The subject is seen from the waist up with the surroundings around them. It is a candid, unposed moment: nobody "
            "looks at the camera. <Subject 1> (S1) says in a low, calm, deadpan voice, <d>[Japanese] 出口は、この建物の中にある。</d>\n\n"
            "overall_soundscape:\nmiso soup simmering.\n\n"
            "non_diegetic_music:\nN/A")
        self.assertEqual(h3_prompt.check(h3_prompt.build(project(s), s, CAST, REF), REF), [])

    def test_h3_text_shape_and_object_shots(self):
        s = shot(shot_type="close-up")
        text = h3_prompt.build(project(s), s, CAST, {"mode": "text", "slots": []})
        self.assertIn("The camera holds a static shot. The face is framed closely with some of the background still visible. "
                      "It is a candid, unposed moment: nobody looks at the camera. Alex Moreno, a woman", text)
        s = shot(shot_type="insert detail", characters=[], action="Metal tongs lift one melon bread from the shelf")
        self.assertEqual(vp.staging(project(s), s), [])
        self.assertIn("The camera holds a static shot. Alex Moreno, a woman", h3_prompt.build(project(s), s, CAST, {"mode": "text", "slots": []}))
        s = shot(shot_type="medium", action="Alex turns to the camera")
        self.assertEqual(vp.staging(project(s), s), ["The subject is seen from the waist up with the surroundings around them."])

    def test_h3_canvas_is_widescreen(self):
        from lib.engines import h3_runpod
        s = shot()
        opts = {"mode": "text", "size": "768p", "steps": "auto", "realism": "auto"}
        plan = h3_runpod.ENGINE().plan(project(s), s, opts, {})
        self.assertEqual((plan["width"], plan["height"]), (1344, 768))
        plan = h3_runpod.ENGINE().plan(project(s), s, dict(opts, size="544p"), {})
        self.assertEqual((plan["width"], plan["height"]), (960, 544))


if __name__ == "__main__":
    unittest.main()
