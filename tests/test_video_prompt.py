"""build_video_prompt(): the text phase 2 sends to the video model."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import unittest

from lib.video_prompt import build_still_prompt, build_video_prompt, voice_text

JORDAN = {"id": "mara000001", "name": "Jordan Lee", "gender": "woman", "age": "a woman in her thirties",
        "look": "oval face, warm olive skin, shoulder-length wavy dark hair, olive field jacket.",
        "personality": "Dry humour.", "voice_desc": "warm, low, unhurried", "voice": {"pitch": "lower"}}
THEO = {"id": "theo000001", "name": "Theo Marsh", "gender": "man", "age": "a man in his forties",
        "look": "square jaw with light stubble, charcoal overcoat", "voice_desc": "", "voice": {"pitch": "lower"}}
CAST = {JORDAN["id"]: JORDAN, THEO["id"]: THEO}


def project(shot):
    return {"id": "proj000001", "title": "Test", "scenes": [
        {"id": "scene00001", "location": "small sunlit apartment kitchen with green tiles", "time_of_day": "early morning",
         "shots": [shot]}]}


def shot(**kw):
    s = {"id": "shot000001", "duration_s": 5, "shot_type": "medium", "camera_move": "dolly-in",
         "lighting": "soft window light", "characters": [JORDAN["id"]],
         "action": "Jordan stands at the counter and pours coffee into a blue mug",
         "dialogue": [{"speaker": JORDAN["id"], "line": "I didn't think you'd come back."}], "sound": "coffee pouring, quiet room"}
    s.update(kw)
    return s


class VideoPrompt(unittest.TestCase):
    def test_full_prompt_order_and_wording(self):
        s = shot()
        p = build_video_prompt(project(s), s, CAST)
        self.assertEqual(p, (
            "Photorealistic live-action film shot. "
            "Jordan Lee is a woman in her thirties, oval face, warm olive skin, shoulder-length wavy dark hair, "
            "olive field jacket. "
            "Jordan stands at the counter and pours coffee into a blue mug. "
            "Medium shot, camera slowly dollies in. "
            "Lighting: soft window light. "
            "Location: small sunlit apartment kitchen with green tiles, early morning. "
            'Jordan Lee says in a warm, low, unhurried voice: "I didn\'t think you\'d come back." '
            "Sound: coffee pouring, quiet room. "
            "Natural lip movement matched to the words. "
            "No music."))

    def test_order_subject_action_shot_camera_light_location_dialogue(self):
        s = shot()
        p = build_video_prompt(project(s), s, CAST)
        marks = ["Jordan Lee is", "pours coffee", "Medium shot", "dollies in", "Lighting:", "Location:", "says in",
                 "Natural lip movement", "No music."]
        pos = [p.index(m) for m in marks]
        self.assertEqual(pos, sorted(pos))

    def test_no_dialogue_has_no_lip_sync(self):
        s = shot(dialogue=[])
        p = build_video_prompt(project(s), s, CAST)
        self.assertNotIn("lip movement", p)
        self.assertIn("Nobody speaks.", p)
        self.assertTrue(p.endswith("No music."))

    def test_music_in_sound_keeps_music(self):
        for sound in ("soft piano music from the radio", "a busker sings", "Jazz band playing", "wind, faint cello note"):
            s = shot(sound=sound)
            self.assertNotIn("No music", build_video_prompt(project(s), s, CAST), sound)
        s = shot(sound="rain on the window")
        self.assertIn("No music.", build_video_prompt(project(s), s, CAST))

    def test_two_speakers_and_derived_voice(self):
        s = shot(characters=[JORDAN["id"], THEO["id"]],
                 dialogue=[{"speaker": JORDAN["id"], "line": "You're late."}, {"speaker": THEO["id"], "line": "Traffic."}])
        p = build_video_prompt(project(s), s, CAST)
        self.assertIn('Jordan Lee says in a warm, low, unhurried voice: "You\'re late."', p)
        self.assertIn('Theo Marsh says in a natural low male voice: "Traffic."', p)
        self.assertIn("Theo Marsh is a man in his forties, square jaw with light stubble, charcoal overcoat.", p)

    def test_narrator_only_is_voice_over(self):
        s = shot(characters=[], dialogue=[{"speaker": "narrator", "line": "Every morning began the same way."}])
        p = build_video_prompt(project(s), s, CAST)
        self.assertIn('A narrator says off screen in a calm, clear storytelling voice: "Every morning began the same way."', p)
        self.assertNotIn("lip movement", p)
        self.assertIn("Voice-over only", p)

    def test_cast_member_not_in_the_shot_speaks_off_screen(self):
        s = shot(characters=[JORDAN["id"]], dialogue=[{"speaker": THEO["id"], "line": "Jordan? Is that you?"}])
        p = build_video_prompt(project(s), s, CAST)
        self.assertIn('Theo Marsh says off screen in a natural low male voice: "Jordan? Is that you?"', p)
        self.assertNotIn("Theo Marsh is a man", p)
        self.assertNotIn("lip movement", p)
        self.assertIn("Voice-over only", p)

    def test_unknown_cast_and_missing_fields_do_not_crash(self):
        s = {"id": "shot000002", "characters": ["gone000001"], "action": "Rain falls on an empty street",
             "dialogue": [{"speaker": "gone000001", "line": "Hello?"}, {"speaker": "narrator", "line": ""}]}
        p = build_video_prompt({"scenes": []}, s, CAST)
        self.assertIn("Rain falls on an empty street.", p)
        self.assertIn("Medium shot, static locked-off camera.", p)
        self.assertNotIn("Location:", p)

    def test_quotes_and_spaces_are_tidied(self):
        s = shot(dialogue=[{"speaker": JORDAN["id"], "line": '  "Wait   for me!" '}], action="Jordan runs.  ")
        p = build_video_prompt(project(s), s, CAST)
        self.assertIn(': "Wait for me!"', p)
        self.assertNotIn("..", p)

    def test_voice_text(self):
        self.assertEqual(voice_text(JORDAN), "warm, low, unhurried")
        self.assertEqual(voice_text({"voice_desc": "Bright and quick voice."}), "Bright and quick")
        self.assertEqual(voice_text({"gender": "woman", "voice": {"pitch": "higher"}}), "natural bright female")
        self.assertEqual(voice_text({"gender": "person", "voice": None}), "natural, clear")

    def test_custom_camera_move(self):
        s = shot(camera_move="whip pan")
        self.assertIn("Medium shot, whip pan camera move.", build_video_prompt(project(s), s, CAST))

    def test_still_prompt(self):
        s = shot()
        p = build_still_prompt(project(s), s, CAST)
        self.assertTrue(p.startswith("Photorealistic cinematic film still, medium shot. Jordan Lee is a woman in her thirties"))
        self.assertIn("Location: small sunlit apartment kitchen with green tiles, early morning.", p)
        self.assertNotIn("says", p)


if __name__ == "__main__":
    unittest.main()
