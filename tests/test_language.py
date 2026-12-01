"""A movie in another language: the "language" setting, the Japanese tag in both prompts (exact strings),
the per-line subtitle (card, SRT, burned-in), the characters-per-second rule, the fonts, the safety check."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import os
import tempfile
import unittest
from unittest import mock

import config
from lib import fgraph, h3_prompt, projects, safety, script, speech, subtitles, text_ai
from lib.video_prompt import build_video_prompt
from tests.test_server import ServerCase

ALEX = {"id": "alex000001", "name": "Alex Moreno", "gender": "woman", "age": "a woman in her early twenties",
        "look": "round face, long black hair with a fringe", "voice_desc": "low, calm, deadpan", "style": "photoreal"}
CAST = {ALEX["id"]: ALEX}
LINE = "今日の朝、駅前の広場で友達に会って話す。笑って別れた。"
SUB = "This morning I met a friend at the station and we talked."
REF = {"mode": "reference", "language": "Japanese",
       "slots": [{"kind": "image", "role": "cast", "cast": ALEX["id"], "tag": "<Picture 1>"},
                 {"kind": "audio", "role": "voice", "cast": ALEX["id"], "tag": "<Audio 1>"}]}
# ordinary Japanese lines of the kind a storyboard holds - none of them describes a minor
NORMAL_JA = ["おはよう。今日の予定を先に言っておく。", "駅はこちらです。マジックで、でかく。",
             "子供の頃から旅が好きだった。大学生になっても変わらない。", "カロリーなんて気にしない。三皿食べる。",
             "二十歳の誕生日にも旅をした。少女のように笑って。", "出口は、この建物の中にある。"]


def shot(**kw):
    s = {"id": "shot000001", "duration_s": 7, "shot_type": "close-up", "camera_move": "handheld", "lighting": "soft window light",
         "characters": [ALEX["id"]], "action": "Alex sits up in bed and stares into her phone",
         "dialogue": [{"speaker": ALEX["id"], "line": LINE, "subtitle": SUB}], "sound": "quiet room tone, a crow outside"}
    s.update(kw)
    return s


def project(s, **kw):
    p = {"id": "proj000001", "title": "Sample", "language": "Japanese",
         "scenes": [{"id": "scene00001", "location": "a small bedroom", "time_of_day": "morning",
                     "wardrobe": "pale blue jacket", "shots": [s]}]}
    p.update(kw)
    return p


class Prompts(unittest.TestCase):
    def test_prose_prompt_exact(self):
        s = shot()
        self.assertEqual(
            build_video_prompt(project(s), s, CAST),
            "Photorealistic live-action film shot. Alex Moreno is a woman in her early twenties, round face, long black hair "
            "with a fringe, wearing pale blue jacket. Alex sits up in bed and stares into her phone. Close-up shot, handheld "
            "camera with slight natural shake. Lighting: soft window light. Location: a small bedroom, morning. "
            "Alex Moreno says in natural Japanese, in a low, calm, deadpan voice: 「" + LINE + "」 "
            "Sound: quiet room tone, a crow outside. Natural lip movement matched to the words. No music.")

    def test_prose_prompt_off_screen_and_narrator(self):
        s = shot(characters=[], dialogue=[{"speaker": ALEX["id"], "line": "駅はこちらです"}, {"speaker": "narrator", "line": "本当に？"}])
        p = build_video_prompt(project(s), s, CAST)
        self.assertIn("Alex Moreno says off screen in natural Japanese, in a low, calm, deadpan voice: 「駅はこちらです」", p)
        self.assertIn("A narrator says off screen in natural Japanese, in a calm, clear storytelling voice: 「本当に？」", p)

    def test_an_english_project_reads_as_before(self):
        s = shot(dialogue=[{"speaker": ALEX["id"], "line": "Good morning, everyone."}])
        for p in (project(s, language="English"), {k: v for k, v in project(s).items() if k != "language"}):     # old projects have no key
            self.assertIn('Alex Moreno says in a low, calm, deadpan voice: "Good morning, everyone."', build_video_prompt(p, s, CAST))
            self.assertIn("<d>[English] Good morning, everyone.</d>", h3_prompt.build(p, s, CAST, {"mode": "text", "slots": []}))

    def test_h3_reference_exact(self):
        s = shot()
        self.assertEqual(
            h3_prompt.build(project(s), s, CAST, REF),
            "subject_definitions:\n"
            "<Subject 1> is Alex Moreno, a woman in her early twenties shown in <Picture 1>, round face, long black hair with a "
            "fringe, wearing pale blue jacket.\n"
            "<Audio 1> is the voice-timbre reference for <Subject 1> (S1).\n\n"
            "summary:\n"
            "[reference generation + audio reference] The target video is one close-up set in a small bedroom, morning: "
            "<Subject 1> sits up in bed and stares into her phone. <Audio 1> is used only as the voice-timbre reference for "
            "<Subject 1>.\n\n"
            "retention_analysis:\n"
            "<Subject 1> (appears in [Shot 1]): fully_preserved - the face, hair and build of Alex Moreno are retained; the "
            "clothing follows the description, not the picture.\n"
            "<Audio 1>: reference - timbre only; no original dialogue is carried over.\n\n"
            "detailed_description:\n"
            "The target video is in a live-action, cinematic style, lit by soft window light.\n"
            "[Shot 1] A close-up set in a small bedroom, morning. <Subject 1>, Alex Moreno, a woman in her early twenties, "
            "round face, long black hair with a fringe, wearing pale blue jacket, is on screen. <Subject 1> sits up in bed and "
            "stares into her phone. The camera shakes slightly, handheld. <Subject 1> (S1) says in a low, calm, deadpan voice, "
            "using the voice timbre referenced from <Audio 1>, <d>[Japanese] " + LINE + "</d>\n\n"
            "overall_soundscape:\nquiet room tone, a crow outside.\n\n"
            "non_diegetic_music:\nN/A")

    def test_h3_text_exact_with_voiceover(self):
        s = shot(characters=[], dialogue=[{"speaker": ALEX["id"], "line": "駅はこちらです"}, {"speaker": "narrator", "line": "本当に？"}])
        self.assertEqual(
            h3_prompt.build(project(s), s, CAST, {"mode": "text", "slots": []}),
            "integrated_multimodal_description: [Shot 1] Live-action, cinematic, a close-up set in a small bedroom, "
            "morning, lit by soft window light. Alex sits up in bed and stares into her phone. The camera shakes slightly, "
            "handheld. Alex Moreno, a woman in her early twenties with a low, calm, deadpan voice (S1), says in an off-screen "
            "voiceover: <d>[Japanese] 駅はこちらです。</d> A narrator with a calm, clear storytelling voice (S2) says in "
            "an off-screen voiceover: <d>[Japanese] 本当に？</d>\n\n"
            "overall_soundscape: quiet room tone, a crow outside.\n\n"
            "non_diegetic_music: N/A")

    def test_the_subtitle_never_reaches_a_prompt(self):
        s = shot()
        for text in (build_video_prompt(project(s), s, CAST), h3_prompt.build(project(s), s, CAST, REF)):
            self.assertNotIn("Last night", text)

    def test_check_wants_the_projects_language_tag(self):
        s = shot()
        good = h3_prompt.build(project(s), s, CAST, REF)
        self.assertEqual(h3_prompt.check(good, REF), [])
        self.assertEqual(h3_prompt.check(good.replace("[Japanese]", "[English]"), REF),
                         ["every spoken line must look like <d>[Japanese] words.</d>"])
        self.assertEqual(h3_prompt.check(good, dict(REF, language="English")), ["every spoken line must look like <d>[English] words.</d>"])
        loose = {k: v for k, v in REF.items() if k != "language"}                 # a plan that does not know: any listed language
        self.assertEqual(h3_prompt.check(good, loose), [])
        self.assertEqual(h3_prompt.check(good.replace("[Japanese]", "[Klingon]"), loose), ["every spoken line must look like <d>[English] words.</d>"])

    def test_the_engine_plan_carries_the_language(self):
        from lib.engines import h3_runpod
        opts = {"mode": "text", "size": "768p", "steps": "auto", "realism": "auto"}
        s = shot()
        self.assertEqual(h3_runpod.ENGINE().plan(project(s, aspect="9:16"), s, opts, {})["language"], "Japanese")
        self.assertEqual(h3_runpod.ENGINE().plan({"id": "proj000001", "aspect": "9:16", "scenes": []}, s, opts, {})["language"], "English")


class Length(unittest.TestCase):
    def test_words_or_characters(self):
        self.assertEqual(speech.measure(["One two three.", "Four."]), (4, "words", config.WORDS_PER_SECOND))
        self.assertEqual(speech.measure([LINE]), (24, "characters", config.CHARS_PER_SECOND))            # 、。 are free
        self.assertEqual(speech.measure(["OK、行こう。"]), (5, "characters", 6.0))                         # "OK" = one word = 2.5 characters
        self.assertEqual(speech.measure(["你好，今天天气很好。"])[:2], (8, "characters"))
        self.assertEqual(speech.measure(["안녕하세요, 오늘 날씨가 좋네요."])[:2], (13, "characters"))
        self.assertEqual(speech.measure([]), (0, "words", config.WORDS_PER_SECOND))
        self.assertEqual((config.CHARS_PER_SECOND, speech.room(5, 6.0), speech.room(5, 2.4)), (6.0, 30, 12))
        self.assertEqual((speech.seconds_needed([LINE]), speech.fits([LINE], 4), speech.fits([LINE], 3)), (4, True, False))
        self.assertEqual((speech.limit_text("Japanese"), speech.limit_text("English"), speech.limit_text("French")),
                         ("30 characters", "12 words", "12 words"))

    def test_the_card_warning_counts_characters(self):
        long_line = "あ" * 43
        p = projects.public(project(shot(duration_s=7, dialogue=[{"speaker": ALEX["id"], "line": long_line}])))
        s = p["scenes"][0]["shots"][0]
        self.assertEqual((s["words"], s["max_words"], s["words_unit"]), (43, 42, "characters"))
        p = projects.public(project(shot(duration_s=7)))
        s = p["scenes"][0]["shots"][0]
        self.assertEqual((s["words"], s["max_words"], s["words_unit"]), (24, 42, "characters"))
        p = projects.public(project(shot(duration_s=5, dialogue=[{"speaker": ALEX["id"], "line": "One two three."}])))
        s = p["scenes"][0]["shots"][0]
        self.assertEqual((s["words"], s["max_words"], s["words_unit"]), (3, 12, "words"))

    def test_the_script_repair_makes_room_for_japanese(self):
        raw = {"duration_s": 4, "action": "Alex talks", "dialogue": [{"speaker": "Alex", "line": "あ" * 40, "subtitle": " \"Forty.\" "}]}
        s = script.normalise_shot(raw, [ALEX], repair=True)
        self.assertEqual((s["duration_s"], s["dialogue"]), (7, [{"speaker": ALEX["id"], "line": "あ" * 40, "subtitle": "Forty."}]))
        raw = {"duration_s": 4, "dialogue": [{"speaker": "Alex", "line": "あ" * 20}, {"speaker": "Alex", "line": "い" * 90}]}
        notes = []
        s = script.normalise_shot(raw, [ALEX], repair=True, notes=notes)
        self.assertEqual((s["duration_s"], len(s["dialogue"]), notes), (15, 1, ["dropped a line that did not fit the shot"]))
        kept = script.normalise_shot(raw, [ALEX], repair=False)                    # a person's edit is never cut
        self.assertEqual((kept["duration_s"], len(kept["dialogue"])), (4, 2))

    def test_a_line_without_subtitle_has_no_subtitle_key(self):
        s = script.normalise_shot({"dialogue": [{"speaker": "narrator", "line": "Hello.", "subtitle": "  "}]}, [], repair=False)
        self.assertEqual(s["dialogue"], [{"speaker": "narrator", "line": "Hello."}])


class Writer(unittest.TestCase):
    P = {"target_s": 240, "story": "A character misses a train.", "title": "Sample", "genre": "Comedy", "mood": "Playful", "aspect": "9:16"}

    def test_english_request_is_unchanged_and_japanese_adds_the_rule(self):
        en = script.build_messages(self.P, [ALEX])[1]["content"]
        self.assertEqual(en, script.build_messages(dict(self.P, language="English"), [ALEX])[1]["content"])
        self.assertIn("at most\n   12 words per 5 seconds", en)
        self.assertNotIn("DIALOGUE LANGUAGE", en)
        self.assertNotIn("subtitle", en)
        ja = script.build_messages(dict(self.P, language="Japanese"), [ALEX])[1]["content"]
        self.assertIn("LENGTH: 240 seconds.", ja)
        self.assertIn("at most\n   30 characters per 5 seconds", ja)
        self.assertIn('11. DIALOGUE LANGUAGE: Japanese. Every "line" is written in natural, everyday spoken Japanese', ja)
        self.assertIn('{"speaker": "<cast id or narrator>", "line": "short spoken line in Japanese", "subtitle": "its meaning in English"}', ja)
        self.assertGreater(script.needed_tokens(240, "careful", "Japanese"), script.needed_tokens(240, "careful"))

    def test_a_japanese_script_keeps_its_subtitles(self):
        data = {"title": "Sample", "scenes": [{"heading": "INT. ROOM", "location": "a room", "shots": [
            {"duration_s": 7, "action": "Alex talks to her phone", "characters": ["alex000001"],
             "dialogue": [{"speaker": "alex000001", "line": LINE, "subtitle": SUB}]}] * 4}]}
        out, errors, _notes = script.validate(data, dict(self.P, target_s=30, language="Japanese"), [ALEX])
        self.assertEqual(errors, [])
        self.assertEqual(out["scenes"][0]["shots"][0]["dialogue"], [{"speaker": ALEX["id"], "line": LINE, "subtitle": SUB}])

    def test_translate_helper_sends_the_line_and_returns_english(self):
        from lib import store
        made = projects.create({"title": "Sample", "language": "Japanese"})["project"]
        with mock.patch("lib.llm.quick", return_value='"Good morning, everyone."') as quick:
            r = text_ai.assist({"kind": "enhance", "field": "subtitle", "text": LINE, "project": made["id"]})
        self.assertEqual(r, {"ok": True, "field": "subtitle", "text": "Good morning, everyone."})
        ask = quick.call_args[0][1]
        self.assertIn("Translate the spoken line below into English for an on-screen subtitle.", ask)
        self.assertIn("SPOKEN LINE (Japanese): " + LINE, ask)
        self.assertEqual(text_ai.assist({"kind": "surprise", "field": "subtitle", "text": LINE, "project": made["id"]})["ok"], False)
        with mock.patch("lib.llm.quick", return_value="a schoolgirl ate it"):
            self.assertEqual(text_ai.assist({"kind": "enhance", "field": "subtitle", "text": LINE, "project": made["id"]})["ok"], False)
        with mock.patch("lib.llm.quick", return_value="駅は、どこ？") as quick:      # ✨ / 🎲 on the line itself: in the movie's language
            r = text_ai.assist({"kind": "surprise", "field": "line", "text": "", "project": made["id"]})
        self.assertEqual(r["text"], "駅は、どこ？")
        self.assertIn("one natural spoken line in everyday Japanese", quick.call_args[0][1])
        self.assertIn("at most 30 characters", quick.call_args[0][1])
        self.assertTrue(store.valid_id(made["id"]))


class Subtitles(unittest.TestCase):
    def test_subtitle_when_present_else_the_line(self):
        self.assertEqual(subtitles.shown({"line": LINE, "subtitle": SUB}), SUB)
        self.assertEqual(subtitles.shown({"line": LINE, "subtitle": "  "}), LINE)
        self.assertEqual(subtitles.shown({"line": LINE}), LINE)

    def test_the_cut_shows_subtitles_and_times_them_by_the_spoken_line(self):
        from lib import cut, timeline
        from tests import sample_cut as S
        p = S.project()
        p["scenes"][0]["shots"][0]["dialogue"] = [{"speaker": "narrator", "line": "おはよう。", "subtitle": "Good morning."},
                                                  {"speaker": "narrator", "line": "誰かが私ので友達に会って話す。笑って別れた。"}]
        tl = timeline.clean(dict(timeline.empty(), video=[{"id": "clip0001", "shot": "shot0001", "take": None, "src_s": 124 / 24,
                                                           "in_s": 0, "out_s": 124 / 24}]))
        c = cut.assemble(S.PID, p, tl)
        self.assertEqual(c["segments"][0]["dialogue"], ["Good morning.", "誰かが私ので友達に会って話す。笑って別れた。"])
        self.assertEqual(c["segments"][0]["spoken"], ["おはよう。", "誰かが私ので友達に会って話す。笑って別れた。"])
        self.assertEqual(c["cues"], [{"start_f": 6, "end_f": 28, "text": "Good morning."},                 # 4 of 24 characters
                                     {"start_f": 28, "end_f": 118, "text": "誰かが私ので友達に会って話す。笑って別れた。"}])
        self.assertEqual(subtitles.srt_text(c["cues"]),
                         "1\n00:00:00,250 --> 00:00:01,167\nGood morning.\n\n"
                         "2\n00:00:01,167 --> 00:00:04,917\n誰かが私ので友達に会って話す。笑って別れた。\n\n")

    def test_wrapping_japanese(self):
        self.assertEqual(subtitles.wrap(LINE, 20), ["今日の朝、駅前の広場", "で友達に会って話す。", "笑って別れた。"])
        self.assertEqual(subtitles.wrap("ああああ。", 8), ["ああああ。"])                 # 。 never starts a line
        self.assertEqual(subtitles.wrap("One two three four", 9), ["One two", "three", "four"])

    def test_burned_in_japanese_uses_a_font_that_has_it(self):
        with tempfile.TemporaryDirectory(dir=config.DATA) as d:
            latin, cjk = os.path.join(d, "latin.ttf"), os.path.join(d, "cjk.ttc")
            for f in (latin, cjk):
                open(f, "w").close()
            with mock.patch.object(config, "FONT_FILES", ["/nope.ttf", latin]), \
                    mock.patch.object(config, "FONT_FILES_CJK", ["/nope.ttc", cjk]):
                self.assertEqual((fgraph.font_for("Hello"), fgraph.font_for("おはよう"), fgraph.font_for("3個 OK")), (latin, cjk, cjk))
                files = {}
                draw = fgraph.text(files, "s0", LINE, 480, 854, "sub", "sub", 6, 117)
                self.assertEqual(files, {"s0_0.txt": "今日の朝、駅前の広場で友達に会", "s0_1.txt": "って話す。笑って別れた。"})     # 15 wide characters fit
                self.assertTrue(all(x.startswith("drawtext=fontfile=%s:textfile=s0_" % cjk) for x in draw), draw)
                self.assertTrue(fgraph.text({}, "s1", SUB, 480, 854, "sub", "sub", 6, 117)[0].startswith("drawtext=fontfile=%s:" % latin))
            with mock.patch.object(config, "FONT_FILES", [latin]), mock.patch.object(config, "FONT_FILES_CJK", ["/nope.ttc"]):
                self.assertEqual(fgraph.font_for("おはよう"), latin)                 # no CJK font on the machine: the usual one


class Safety(unittest.TestCase):
    def test_normal_japanese_is_not_refused(self):
        self.assertIsNone(safety.find_minor(*NORMAL_JA))
        self.assertIsNone(safety.check(LINE, SUB, "A short comedy about a day at a university. Alex, a student in her early twenties."))

    def test_japanese_words_for_a_minor_are_refused(self):
        for text in ("彼女は高校生だ。", "小学生の弟", "未成年です", "まだ16歳だよ", "１５才の時", "女子高生の制服", "十六歳の夏", "七歳の時"):
            self.assertEqual(safety.check(text), safety.MINOR_ERROR, text)
        for text in ("私は20歳。", "18歳になった。", "116歳のおばあちゃん", "二十歳の誕生日", "三十五歳です", "十八歳になった", "唯一才能がある"):
            self.assertIsNone(safety.check(text), text)


class Api(ServerCase):
    def test_language_setting(self):
        code, o = self.call("GET", "/api/options")
        self.assertEqual(o["project"]["languages"], ["English", "Japanese", "Korean", "Chinese", "Spanish", "French", "German",
                                                     "Italian", "Portuguese", "Arabic", "Russian"])
        self.assertIn({"id": 240, "label": "4 minutes"}, o["project"]["targets"])
        self.assertEqual(o["project"]["chars_per_second"], 6.0)
        p = self.new_project(title="Plain")
        self.assertEqual(p["language"], "English")
        p = self.new_project(title="Sample", language="Japanese", target_s=240)
        self.assertEqual((p["language"], p["target_s"]), ("Japanese", 240))
        code, r = self.call("PUT", "/api/projects/" + p["id"], {"language": "Klingon"})
        self.assertEqual((r["ok"], r["error"]), (False, "pick a language from the list"))
        self.assertEqual(self.call("GET", "/api/projects/" + p["id"])[1]["project"]["language"], "Japanese")       # refused = unchanged
        self.assertEqual(self.call("PUT", "/api/projects/" + p["id"], {"language": "Korean"})[1]["project"]["language"], "Korean")
        self.assertEqual(self.call("POST", "/api/projects", {"title": "x", "language": "japanese"})[1]["ok"], False)
        listed = {x["id"]: x for x in self.call("GET", "/api/projects")[1]["items"]}
        self.assertEqual(listed[p["id"]]["language"], "Korean")

    def test_a_project_saved_before_the_setting_speaks_english(self):
        from lib import store
        p = self.new_project(title="Old")
        f = os.path.join(store.project_dir(p["id"]), "project.json")
        old = store.read_json(f, None)
        del old["language"]
        store.write_json(f, old)
        self.assertEqual(self.call("GET", "/api/projects/" + p["id"])[1]["project"]["language"], "English")
        self.assertNotIn("language", store.read_json(f, None))                     # reading never rewrites the file

    def test_card_with_japanese_line_and_subtitle(self):
        p = self.new_project(title="Sample", language="Japanese")
        code, r = self.call("POST", "/api/projects/%s/scenes" % p["id"], {})
        sid = r["project"]["scenes"][0]["shots"][0]["id"]
        path = "/api/projects/%s/shots/%s" % (p["id"], sid)
        code, r = self.call("PUT", path, {"duration_s": 7, "action": "A hand lifts an empty paper bag",
                                          "dialogue": [{"speaker": "narrator", "line": LINE, "subtitle": SUB}]})
        self.assertTrue(r["ok"], r)
        s = r["project"]["scenes"][0]["shots"][0]
        self.assertEqual(s["dialogue"], [{"speaker": "narrator", "line": LINE, "subtitle": SUB}])
        self.assertEqual((s["words"], s["max_words"], s["words_unit"]), (24, 42, "characters"))
        self.assertIn("A narrator says off screen in natural Japanese, in a calm, clear storytelling voice: 「" + LINE + "」", s["video_prompt"])
        self.assertNotIn(SUB, s["video_prompt"])
        for line in NORMAL_JA:                                                     # ordinary Japanese is never refused
            self.assertTrue(self.call("PUT", path, {"dialogue": [{"speaker": "narrator", "line": line, "subtitle": "x"}]})[1]["ok"], line)
        for bad in ({"line": LINE, "subtitle": "says the schoolgirl"}, {"line": "彼女は高校生だ。", "subtitle": SUB}):
            code, r = self.call("PUT", path, {"dialogue": [dict(bad, speaker="narrator")]})
            self.assertEqual((r["ok"], r["error"]), (False, safety.MINOR_ERROR))
        code, r = self.call("PUT", path, {"dialogue": [{"speaker": "narrator", "line": LINE, "subtitle": SUB}]})
        code, r = self.call("GET", "/api/projects/%s/subtitles" % p["id"])        # nothing on the timeline yet: empty, but it answers
        self.assertEqual(code, 200)
        code, r = self.call("POST", "/api/projects/%s/timeline" % p["id"], {"op": "build"})
        self.assertTrue(r["ok"], r)
        code, r = self.call("GET", "/api/projects/%s/subtitles" % p["id"])
        self.assertIn("00:00:00,250 --> 00:00:06,750\n" + SUB + "\n", r["srt"] if isinstance(r, dict) else r.decode())


if __name__ == "__main__":
    unittest.main()
