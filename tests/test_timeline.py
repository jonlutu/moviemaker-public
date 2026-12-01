"""The Edit step's data: frame maths, cleaning, build / refresh from the storyboard, the ops
(reorder, split, remove, music, titles), undo / redo, the layout with transitions, and the HTTP calls."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import os
import unittest

import config
from lib import cut, projects, rtime, store, subtitles, timeline, timeline_ops
from tests import sample_cut as S
from tests.test_server import ServerCase


class FrameMaths(unittest.TestCase):
    def test_seconds_and_frames(self):
        self.assertEqual((rtime.frames(1.5), rtime.frames(5.17), rtime.frames("x"), rtime.frames(None)), (36, 124, 0, 0))
        self.assertEqual((rtime.secs(124), rtime.snap(1.51), rtime.snap(0.02)), (5.1667, 1.5, 0.0))
        self.assertEqual(rtime.samples(124), 248000)

    def test_final_cut_times_are_rational_and_on_frames(self):
        self.assertEqual([rtime.fcp(f) for f in (0, 1, 24, 124)], ["0s", "100/2400s", "2400/2400s", "12400/2400s"])
        self.assertEqual([rtime.from_fcp(t) for t in ("0s", "100/2400s", "5s", "12400/2400s", "1/24s")], [0, 1, 120, 124, 1])
        for f in (0, 1, 7, 123, 86400 + 5):
            self.assertEqual(rtime.from_fcp(rtime.fcp(f)), f)
        self.assertRaises(ValueError, rtime.from_fcp, "1/48s")          # half a frame
        self.assertRaises(ValueError, rtime.from_fcp, "5")

    def test_srt_and_clock(self):
        self.assertEqual([rtime.srt(f) for f in (0, 36, 124, 24 * 3661 + 1)],
                         ["00:00:00,000", "00:00:01,500", "00:00:05,167", "01:01:01,042"])
        self.assertEqual(rtime.clock(24 * 62 + 12), "1:02.12")


class Cleaning(unittest.TestCase):
    def test_wrong_values_are_put_right(self):
        c = timeline.clean_clip({"id": "clip0001", "shot": "shot0001", "take": "../x", "src_s": 5.17, "in_s": -3, "out_s": 99,
                                 "volume": 7, "fade_in_s": "abc", "fade_out_s": 0.51,
                                 "transition_out": {"type": "wipe", "s": 0.6}})
        self.assertEqual(c, {"id": "clip0001", "shot": "shot0001", "take": None, "src_s": 5.1667, "in_s": 0.0, "out_s": 5.1667,
                             "volume": 2.0, "fade_in_s": 0.0, "fade_out_s": 0.5, "transition_out": {"type": "cut", "s": 0.5}})
        self.assertIsNone(timeline.clean_clip({"id": "x", "shot": "shot0001"}))

    def test_a_clip_is_never_shorter_than_a_quarter_second(self):
        c = timeline.clean_clip({"id": "clip0001", "shot": "shot0001", "src_s": 5, "in_s": 4.99, "out_s": 4.0})
        self.assertEqual((c["in_s"], c["out_s"]), (4.75, 5.0))

    def test_only_one_opening_card_and_titles_are_tidied(self):
        tl = timeline.clean({"titles": [{"id": "title001", "kind": "opening", "text": " A  \n\n B ", "duration_s": 99},
                                        {"id": "title002", "kind": "opening", "text": "second"},
                                        {"id": "title003", "kind": "overlay", "text": "x", "start_s": 1.01, "size": "huge"}],
                             "settings": {"fcpxml_version": "1.9", "mac_folder": "relative/path", "burn_subtitles": 1}})
        self.assertEqual([(t["kind"], t["text"], t["duration_s"], t["position"], t["size"]) for t in tl["titles"]],
                         [("opening", "A\nB", 10.0, "center", "l"), ("overlay", "x", 3.0, "lower", "m")])
        self.assertEqual(tl["titles"][1]["start_s"], 1.0)
        self.assertEqual(tl["settings"], {"burn_subtitles": True, "fcpxml_version": "1.9", "mac_folder": ""})


class Layout(unittest.TestCase):
    def test_cut_crossfade_and_dip(self):
        segs = [S.clip(1, join="crossfade", join_f=12), S.clip(2, join="dip", join_f=12), S.clip(3, join="crossfade", join_f=24)]
        total = cut.layout(segs)
        self.assertEqual([(s["start_f"], s["join"], s["join_f"]) for s in segs],
                         [(0, "crossfade", 12), (112, "dip", 12), (236, "cut", 0)])       # the last piece joins nothing
        self.assertEqual(total, 124 * 3 - 12)                                            # only the crossfade overlaps
        self.assertEqual((segs[1]["fade_out_f"], segs[2]["fade_in_f"]), (6, 6))            # the dip = two half fades

    def test_a_crossfade_is_at_most_half_of_the_shorter_clip(self):
        segs = [S.clip(1, join="crossfade", join_f=24), S.clip(2, out_f=18)]
        self.assertEqual((cut.layout(segs), segs[0]["join_f"]), (124 + 18 - 8, 8))
        segs = [S.clip(1, join="crossfade", join_f=24), S.clip(2, out_f=3)]
        self.assertEqual((cut.layout(segs), segs[0]["join"]), (127, "cut"))

    def test_which_piece_plays_at_a_frame(self):
        segs = [S.clip(1, join="crossfade", join_f=12), S.clip(2)]
        cut.layout(segs)
        self.assertEqual([cut.at_time(segs, f) for f in (0, 117, 118, 235, 236)], [0, 0, 1, 1, -1])


class Subtitles(unittest.TestCase):
    def test_lines_share_the_clip_by_their_words(self):
        self.assertEqual(subtitles.source_cues(["One two.", "Three four five six."], 124),
                         [(6, 43, "One two."), (43, 118, "Three four five six.")])
        self.assertEqual(subtitles.source_cues([" ", ""], 124), [])

    def test_trimmed_and_split_clips_show_only_their_part(self):
        a = S.clip(1, dialogue=["One two.", "Three four five six."], out_f=60)
        b = S.clip(1, dialogue=["One two.", "Three four five six."], in_f=60)
        cut.layout([a, b])
        self.assertEqual(subtitles.cues([a, b]), [{"start_f": 6, "end_f": 43, "text": "One two."},
                                                  {"start_f": 43, "end_f": 60, "text": "Three four five six."},
                                                  {"start_f": 60, "end_f": 118, "text": "Three four five six."}])

    def test_srt_text(self):
        text = subtitles.srt_text([{"start_f": 6, "end_f": 43, "text": "One two."}, {"start_f": 43, "end_f": 118, "text": "Three."}])
        self.assertEqual(text, "1\n00:00:00,250 --> 00:00:01,792\nOne two.\n\n2\n00:00:01,792 --> 00:00:04,917\nThree.\n\n")

    def test_wrap(self):
        self.assertEqual(subtitles.wrap("The demo comes back at six. We should go.\nNow", 20),
                         ["The demo comes back", "at six. We should", "go.", "Now"])


class TimelineCase(ServerCase):
    def setUp(self):
        tests.assert_safe()
        p = self.new_project(title="Edit test")
        self.pid = p["id"]
        self.url = "/api/projects/%s/timeline" % self.pid
        with projects.edit(self.pid) as pr:
            pr["scenes"] = S.project()["scenes"]

    def op(self, **body):
        code, r = self.call("POST", self.url, body)
        self.assertEqual(code, 200)
        return r

    def video(self):
        return timeline.load(self.pid)["video"]

    def give_take(self, n, tid, seconds=5.17):
        with projects.edit(self.pid) as pr:
            shot = projects.all_shots(pr)[n]
            shot.setdefault("takes", []).append({"id": tid, "n": 9, "seconds": seconds, "size": [768, 1344], "has_audio": True})
            shot["chosen"] = tid


class BuildAndRefresh(TimelineCase):
    def test_build_makes_clips_and_placeholders_in_story_order(self):
        r = self.op(op="build")
        self.assertTrue(r["ok"], r)
        self.assertEqual([(c["shot"], c["take"], c["in_s"], c["out_s"]) for c in r["timeline"]["video"]],
                         [("shot0001", "take0001", 0.0, 5.1667), ("shot0002", "take0002", 0.0, 5.1667), ("shot0003", None, 0.0, 5.0)])
        # no clip FILES exist in this test, so the view shows all three as placeholders (animatic) with the right lengths
        self.assertEqual([(s["kind"], s["label"], s["start_s"], s["len_s"]) for s in r["segments"]],
                         [("placeholder", "1.1", 0.0, 5.1667), ("placeholder", "1.2", 5.1667, 5.1667), ("placeholder", "1.3", 10.3333, 5.0)])
        self.assertEqual((r["total_s"], r["story"]), (15.3333, {"shots": 3, "with_clip": 2, "new": 0, "hidden": 0}))

    def test_refresh_keeps_trims_and_order(self):
        self.op(op="build")
        a, b, c = [x["id"] for x in self.video()]
        self.op(op="clip", id=a, in_s=1.0, out_s=4.0, volume=0.5, transition_out={"type": "crossfade", "s": 0.5})
        self.op(op="move", id=c, index=0)
        self.give_take(2, "take0009", 8.0)                       # the placeholder shot gets a clip
        self.give_take(0, "take0008", 3.0)                       # shot 1 gets a new, SHORTER take
        r = self.op(op="build")
        v = {x["id"]: x for x in r["timeline"]["video"]}
        self.assertEqual([x["id"] for x in r["timeline"]["video"]], [c, a, b])                 # my order stays
        self.assertEqual((v[c]["take"], v[c]["in_s"], v[c]["out_s"]), ("take0009", 0.0, 8.0))   # whole new clip
        self.assertEqual((v[a]["take"], v[a]["in_s"], v[a]["out_s"], v[a]["volume"]), ("take0008", 1.0, 3.0, 0.5))
        self.assertEqual(v[a]["transition_out"], {"type": "crossfade", "s": 0.5})
        self.assertEqual((v[b]["in_s"], v[b]["out_s"]), (0.0, 5.1667))

    def test_new_and_deleted_shots(self):
        self.op(op="build")
        with projects.edit(self.pid) as pr:
            shots = pr["scenes"][0]["shots"]
            shots.insert(1, dict(shots[2], id="shot0009", takes=[], chosen=None))
            del shots[0]
        r = self.op(op="build")
        self.assertEqual([c["shot"] for c in r["timeline"]["video"]], ["shot0009", "shot0002", "shot0003"])

    def test_removed_clips_stay_away_until_reset(self):
        self.op(op="build")
        first = self.video()[0]["id"]
        r = self.op(op="remove", id=first)
        self.assertEqual((len(r["timeline"]["video"]), r["timeline"]["hidden"], r["story"]["hidden"]), (2, ["shot0001"], 1))
        self.assertEqual(len(self.op(op="build")["timeline"]["video"]), 2)
        self.assertEqual(len(self.op(op="build", reset=True)["timeline"]["video"]), 3)


class Ops(TimelineCase):
    def test_move_and_split(self):
        self.op(op="build")
        a, b, c = [x["id"] for x in self.video()]
        self.assertEqual([x["id"] for x in self.op(op="move", id=a, index=2)["timeline"]["video"]], [b, c, a])
        self.assertEqual([x["id"] for x in self.op(op="move", id=a, index=-5)["timeline"]["video"]], [a, b, c])
        self.op(op="clip", id=a, fade_out_s=1, transition_out={"type": "dip", "s": 1})
        r = self.op(op="split", id=a, at_s=2.0)
        left, right = r["timeline"]["video"][:2]
        self.assertEqual((left["id"], left["in_s"], left["out_s"], left["fade_out_s"], left["transition_out"]["type"]),
                         (a, 0.0, 2.0, 0.0, "cut"))
        self.assertEqual((right["shot"], right["take"], right["in_s"], right["out_s"], right["fade_out_s"], right["transition_out"]["type"]),
                         ("shot0001", "take0001", 2.0, 5.1667, 1.0, "dip"))
        self.assertNotEqual(right["id"], a)
        self.assertEqual(r["total_s"], 15.3333)                                    # a split changes nothing you can see
        r = self.op(op="split", t=6.0)                                             # movie time: 0.8333 s into shot 2
        self.assertEqual([(x["shot"], x["in_s"], x["out_s"]) for x in r["timeline"]["video"]][2:4],
                         [("shot0002", 0.0, 0.8333), ("shot0002", 0.8333, 5.1667)])
        self.assertEqual(self.op(op="split", id=a, at_s=0.1)["error"], "too close to the edge of the clip to split there")
        self.assertEqual(self.op(op="split", t=999)["error"], "the playhead is not on a clip")

    def test_titles(self):
        self.op(op="build")
        self.assertEqual(self.op(op="title_add", kind="opening", text="")["error"], "write the text first")
        r = self.op(op="title_add", kind="opening", text="The Demo", duration_s=2)
        self.assertEqual(self.op(op="title_add", kind="opening", text="x")["error"], "there is already an opening card - change that one")
        self.assertEqual((r["segments"][0]["kind"], r["segments"][0]["len_s"], r["segments"][1]["start_s"], r["total_s"]),
                         ("card", 2.0, 2.0, 17.3333))
        r = self.op(op="title_add", kind="overlay", text="Later", start_s=3, duration_s=2, position="top", size="s")
        tid = r["timeline"]["titles"][1]["id"]
        r = self.op(op="title", id=tid, text="Much later", start_s=4.02)
        self.assertEqual((r["timeline"]["titles"][1]["text"], r["timeline"]["titles"][1]["start_s"]), ("Much later", 4.0))
        self.assertEqual(self.op(op="title", id=tid, text=" ")["error"], "a title needs some text (delete it instead)")
        self.assertEqual(len(self.op(op="title_remove", id=tid)["timeline"]["titles"]), 1)

    def test_settings_and_unknown_things(self):
        r = self.op(op="settings", burn_subtitles=True, fcpxml_version="1.9", mac_folder="/Users/j/Movies/x")
        self.assertEqual(r["timeline"]["settings"], {"burn_subtitles": True, "fcpxml_version": "1.9", "mac_folder": "/Users/j/Movies/x"})
        self.assertEqual(self.op(op="explode")["error"], "unknown timeline operation")
        self.assertEqual(self.op(op="clip", id="nope0000")["error"], "that clip is no longer on the timeline")
        self.assertEqual(self.call("POST", "/api/projects/zzzzzzzz/timeline", {"op": "build"})[1], {"ok": False, "error": "no such project"})
        self.assertEqual(self.call("GET", "/api/projects/zzzzzzzz/timeline", headers={})[1]["ok"], False)
        self.assertEqual(self.call("POST", self.url, {"op": "build"}, headers={"Content-Type": "application/json"})[0], 403)

    def test_reading_never_writes(self):
        folder = store.project_dir(self.pid)
        before = sorted(os.listdir(folder))
        self.assertTrue(self.call("GET", self.url, headers={})[1]["ok"])
        self.assertEqual(sorted(os.listdir(folder)), before)                        # no timeline.json just from looking


class UndoRedo(TimelineCase):
    def test_undo_and_redo(self):
        self.assertEqual(self.op(op="undo")["error"], "nothing to undo")
        self.op(op="build")
        a = self.video()[0]["id"]
        self.op(op="clip", id=a, in_s=1.0)
        r = self.op(op="clip", id=a, in_s=2.0)
        self.assertEqual(r["can"], {"undo": True, "redo": False})
        r = self.op(op="undo")
        self.assertEqual((r["timeline"]["video"][0]["in_s"], r["can"]), (1.0, {"undo": True, "redo": True}))
        self.assertEqual(self.op(op="undo")["timeline"]["video"][0]["in_s"], 0.0)
        self.assertEqual(self.op(op="redo")["timeline"]["video"][0]["in_s"], 1.0)
        self.op(op="clip", id=a, volume=0.3)                                       # a new change empties Redo
        self.assertEqual(self.op(op="redo")["error"], "nothing to redo")
        self.assertEqual(self.op(op="undo")["timeline"]["video"][0]["volume"], 1.0)
        self.assertEqual(len(self.op(op="undo")["timeline"]["video"]), 3)
        self.assertEqual(self.op(op="undo")["timeline"]["video"], [])              # back before the build

    def test_a_change_that_changes_nothing_is_no_undo_step(self):
        self.op(op="build")
        a = self.video()[0]["id"]
        self.op(op="clip", id=a, in_s=0)
        self.op(op="undo")
        self.assertEqual(self.video(), [])

    def test_only_the_last_30_states_are_kept(self):
        self.op(op="build")
        a = self.video()[0]["id"]
        for i in range(config.UNDO_STEPS + 5):
            self.op(op="clip", id=a, volume=round(0.01 * (i + 1), 2))
        steps = 0
        while self.op(op="undo").get("ok"):
            steps += 1
        self.assertEqual(steps, config.UNDO_STEPS)


if __name__ == "__main__":
    unittest.main()
