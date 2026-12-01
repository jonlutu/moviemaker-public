"""Script JSON: finding it in a model answer, validating, repairing, retry and fallback."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import json
import unittest
from unittest import mock

import config
from lib import llm, script

JORDAN = {"id": "mara000001", "name": "Jordan Lee", "age": "a woman in her thirties", "look": "olive jacket",
        "personality": "dry"}
THEO = {"id": "theo000001", "name": "Theo Marsh", "age": "a man in his forties", "look": "overcoat", "personality": "calm"}
MEMBERS = [JORDAN, THEO]
PROJECT = {"id": "proj000001", "title": "Test", "story": "Two friends meet again.", "target_s": 30, "aspect": "9:16",
           "genre": "Drama", "mood": "Warm"}


def good(n_shots=6, dur=5):
    return {"title": "Back Again", "logline": "Two friends meet.", "scenes": [
        {"n": 1, "heading": "INT. KITCHEN - MORNING", "location": "small kitchen", "time_of_day": "morning",
         "summary": "They meet.", "shots": [
             {"n": i + 1, "duration_s": dur, "shot_type": "medium", "camera_move": "static",
              "lighting": "soft window light", "characters": ["mara000001"], "action": "Jordan pours coffee.",
              "dialogue": [], "sound": "room tone"} for i in range(n_shots)]}]}


class ExtractJson(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(llm.extract_json('{"a": 1}'), ({"a": 1}, None))

    def test_fenced_and_chatty(self):
        d, err = llm.extract_json('Sure! Here it is:\n```json\n{"a": [1, 2]}\n```\nHope it helps.')
        self.assertEqual(d, {"a": [1, 2]})
        self.assertIsNone(err)

    def test_thinking_removed(self):
        d, _ = llm.extract_json('<think>{"not": "this"} hmm</think>\n{"a": 1}')
        self.assertEqual(d, {"a": 1})
        d, _ = llm.extract_json('notes without opening tag</think>{"a": 2}')
        self.assertEqual(d, {"a": 2})

    def test_trailing_commas_repaired(self):
        d, _ = llm.extract_json('{"a": [1, 2,], "b": {"c": 1,},}')
        self.assertEqual(d, {"a": [1, 2], "b": {"c": 1}})

    def test_garbage(self):
        for t in ("", "no json here", "{broken", '["a list"]', '{"a": }'):
            d, err = llm.extract_json(t)
            self.assertIsNone(d, t)
            self.assertTrue(err)


class Validate(unittest.TestCase):
    def test_good_script(self):
        s, errors, notes = script.validate(good(), PROJECT, MEMBERS)
        self.assertEqual(errors, [])
        self.assertEqual(len(s["scenes"][0]["shots"]), 6)
        shot = s["scenes"][0]["shots"][0]
        self.assertRegex(shot["id"], r"^[a-z0-9]{8}$")
        self.assertEqual(shot["characters"], ["mara000001"])
        self.assertIsNone(shot["still"])
        self.assertEqual(len({x["id"] for x in s["scenes"][0]["shots"]}), 6)

    def test_missing_scenes_or_shots(self):
        for bad in ({}, {"scenes": []}, {"scenes": "x"}, [], None, {"scenes": [{"heading": "x", "shots": []}]}):
            s, errors, _ = script.validate(bad, PROJECT, MEMBERS)
            self.assertIsNone(s)
            self.assertTrue(errors)

    def test_missing_action_is_an_error(self):
        d = good()
        d["scenes"][0]["shots"][2]["action"] = ""
        s, errors, _ = script.validate(d, PROJECT, MEMBERS)
        self.assertIsNone(s)
        self.assertIn('shot 3 has no "action"', errors)

    def test_durations_clamped_and_defaults(self):
        d = good()
        shots = d["scenes"][0]["shots"]
        shots[0]["duration_s"], shots[1]["duration_s"], shots[2]["duration_s"] = 1, 99, "abc"
        del shots[3]["duration_s"]
        s, errors, _ = script.validate(d, PROJECT, MEMBERS, strict=False)
        self.assertEqual([x["duration_s"] for x in s["scenes"][0]["shots"]][:4],
                         [config.MIN_SHOT_S, config.MAX_SHOT_S, config.DEFAULT_SHOT_S, config.DEFAULT_SHOT_S])

    def test_vocabulary_mapped(self):
        d = good()
        d["scenes"][0]["shots"][0].update(shot_type="Close-Up", camera_move="slow dolly in", lighting="Golden Hour light")
        d["scenes"][0]["shots"][1].update(shot_type="OTS weird", camera_move="", lighting=None)
        s, _, _ = script.validate(d, PROJECT, MEMBERS)
        a, b = s["scenes"][0]["shots"][:2]
        self.assertEqual((a["shot_type"], a["camera_move"], a["lighting"]), ("close-up", "dolly-in", "golden hour"))
        self.assertEqual((b["shot_type"], b["camera_move"], b["lighting"]), ("OTS weird", "static", config.LIGHTINGS[0]))

    def test_names_become_ids_and_unknown_people_are_dropped(self):
        d = good()
        d["scenes"][0]["shots"][0].update(
            characters=["Jordan Lee", "theo", "A Stranger", "mara000001"],
            dialogue=[{"speaker": "Jordan", "line": "Hi."}, {"speaker": "NARRATOR", "line": "They met."},
                      {"speaker": "Barista", "line": "Next!"}, {"speaker": "theo000001", "line": ""}, "junk"])
        s, _, notes = script.validate(d, PROJECT, MEMBERS)
        shot = s["scenes"][0]["shots"][0]
        self.assertEqual(shot["characters"], ["mara000001", "theo000001"])
        self.assertEqual(shot["dialogue"], [{"speaker": "mara000001", "line": "Hi."},
                                            {"speaker": "narrator", "line": "They met."}])
        self.assertTrue(any("Barista" in n for n in notes))

    def test_dialogue_never_longer_than_the_shot(self):
        d = good()
        long_line = " ".join(["word"] * 20)                       # 20 words need 9 s
        d["scenes"][0]["shots"][0].update(duration_s=5, dialogue=[{"speaker": "mara000001", "line": long_line}])
        d["scenes"][0]["shots"][1].update(duration_s=5, dialogue=[{"speaker": "mara000001", "line": long_line}] * 3)
        s, _, notes = script.validate(d, PROJECT, MEMBERS, strict=False)
        a, b = s["scenes"][0]["shots"][:2]
        self.assertEqual(a["duration_s"], 9)
        self.assertEqual(b["duration_s"], 15)
        for shot in (a, b):
            words = sum(len(x["line"].split()) for x in shot["dialogue"])
            self.assertLessEqual(words, int(shot["duration_s"] * config.WORDS_PER_SECOND + 0.5))
        self.assertTrue(any("did not fit" in n for n in notes))

    def test_minor_words_are_an_error(self):
        d = good()
        d["scenes"][0]["shots"][1]["action"] = "Jordan waves at two kids in the yard."
        s, errors, _ = script.validate(d, PROJECT, MEMBERS)
        self.assertIsNone(s)
        self.assertTrue(any("adult" in e for e in errors))

    def test_total_length_strict_then_lenient(self):
        s, errors, _ = script.validate(good(n_shots=12), PROJECT, MEMBERS, strict=True)       # 60 s for a 30 s film
        self.assertIsNone(s)
        self.assertTrue(any("60 seconds" in e for e in errors))
        s, errors, notes = script.validate(good(n_shots=12), PROJECT, MEMBERS, strict=False)
        self.assertIsNotNone(s)
        self.assertTrue(any("60 seconds" in n for n in notes))

    def test_model_supplied_ids_and_stills_are_ignored(self):
        d = good()
        for sh in d["scenes"][0]["shots"]:
            sh["id"], sh["still"] = "sameid00", {"file": "/etc/passwd"}
        s, _, _ = script.validate(d, PROJECT, MEMBERS)
        self.assertEqual(len({x["id"] for x in s["scenes"][0]["shots"]}), 6)
        self.assertTrue(all(x["still"] is None for x in s["scenes"][0]["shots"]))

    def test_normalise_shot_keeps_id_on_edit_and_does_not_repair(self):
        raw = {"id": "keepme01", "duration_s": 5, "action": "x",
               "dialogue": [{"speaker": "narrator", "line": " ".join(["w"] * 30)}]}
        out = script.normalise_shot(raw, MEMBERS, repair=False)
        self.assertEqual((out["id"], out["duration_s"], len(out["dialogue"])), ("keepme01", 5, 1))

    def test_prompt_mentions_cast_and_length(self):
        msgs = script.build_messages(PROJECT, MEMBERS)
        self.assertIn('id "mara000001": Jordan Lee', msgs[1]["content"])
        self.assertIn("between 27 and 33", msgs[1]["content"])
        self.assertIn("ONE continuous action", msgs[1]["content"])


def answer(obj, seconds=1.0, model="m"):
    return {"text": obj if isinstance(obj, str) else json.dumps(obj), "model": model, "seconds": seconds, "thinking": 0}


class WriteWithFallback(unittest.TestCase):
    def run_write(self, side_effect, which="careful"):
        calls = []

        def fake(key, messages, **kw):
            calls.append((key, len(messages)))
            r = side_effect[len(calls) - 1]
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(llm, "chat", fake):
            try:
                return script.write(PROJECT, MEMBERS, which), calls
            except script.ScriptError as e:
                return e, calls

    def test_first_try_works(self):
        r, calls = self.run_write([answer(good())])
        self.assertEqual((r["by"], r["fallback"], calls), ("careful", False, [("careful", 2)]))

    def test_retry_once_with_the_error_message(self):
        r, calls = self.run_write([answer("I cannot find my JSON"), answer(good())])
        self.assertEqual((r["by"], r["fallback"]), ("careful", False))
        self.assertEqual(calls, [("careful", 2), ("careful", 4)])          # second call carries answer + problems

    def test_busy_careful_falls_back_to_fast(self):
        r, calls = self.run_write([llm.Busy("busy"), answer(good())])
        self.assertEqual((r["by"], r["fallback"]), ("fast", True))
        self.assertEqual([c[0] for c in calls], ["careful", "fast"])

    def test_two_bad_answers_then_fallback(self):
        r, calls = self.run_write([answer("nope"), answer({"scenes": []}), answer(good())])
        self.assertEqual((r["by"], r["fallback"]), ("fast", True))
        self.assertEqual([c[0] for c in calls], ["careful", "careful", "fast"])
        self.assertEqual(len(r["log"]), 3)

    def test_fast_choice_falls_back_to_careful(self):
        r, calls = self.run_write([llm.LLMError("down"), answer(good())], which="fast")
        self.assertEqual((r["by"], r["fallback"]), ("careful", True))

    def test_everything_fails(self):
        r, calls = self.run_write([llm.Busy("busy"), llm.LLMError("down")])
        self.assertIsInstance(r, script.ScriptError)
        self.assertEqual(len(calls), 2)

    def test_cancel_stops_at_once(self):
        with mock.patch.object(llm, "chat", side_effect=llm.Cancelled("stopped")):
            with self.assertRaises(llm.Cancelled):
                script.write(PROJECT, MEMBERS, "careful")

    def test_minor_in_story_is_refused_before_asking(self):
        with mock.patch.object(llm, "chat", side_effect=AssertionError("must not be called")):
            with self.assertRaises(script.ScriptError):
                script.write(dict(PROJECT, story="A story about a teenager."), MEMBERS, "fast")


if __name__ == "__main__":
    unittest.main()
