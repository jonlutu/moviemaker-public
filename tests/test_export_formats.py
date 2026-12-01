"""The editor package's text files: FCPXML (parsed back and checked for structure and times),
OpenTimelineIO JSON, the README. Also the editing-program layout (crossfades as centred transitions)."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

from lib import cut, fcpxml, nle, otio, package, rtime, timeline
from tests import sample_cut as S

DTD_DIR = os.environ.get("FCPXML_DTD_DIR", "")
F = rtime.from_fcp


def placeholder(n):
    return dict(S.clip(n), kind="placeholder", file=None, take=None, has_audio=False)


def big_cut():
    """card, clip 1 --crossfade--> clip 2 (trimmed) --dip--> shot 3 (not made yet); song from frame 60; overlay at 200."""
    c = S.small_cut([dict(S.CARD), S.clip(1, join="crossfade", join_f=12),
                     S.clip(2, in_f=24, out_f=96, volume=0.5, size=[544, 960], join="dip", join_f=12), placeholder(3)])
    c["music"][0].update(start_f=60, in_f=24, out_f=144)
    c["overlays"][0].update(start_f=200, end_f=248)
    return c


class EditingLayout(unittest.TestCase):
    def test_crossfades_become_clips_end_to_end_with_a_centred_transition(self):
        items = nle.spine(big_cut())
        self.assertEqual([(i["kind"], i["offset_f"], i["len_f"], i["src_in_f"]) for i in items],
                         [("gap", 0, 48, 0), ("clip", 48, 118, 0), ("transition", 160, 12, 0), ("clip", 166, 66, 30), ("gap", 232, 124, 0)])
        solid = [i for i in items if i["kind"] != "transition"]
        self.assertEqual(sum(i["len_f"] for i in solid), big_cut()["total_f"])
        for a, b in zip(solid, solid[1:]):
            self.assertEqual(a["offset_f"] + a["len_f"], b["offset_f"])            # no holes, no overlaps

    def test_media_names(self):
        names, order = nle.media_names(big_cut())
        self.assertEqual(names, {"/clips/1.mp4": "media/shot-1-1-take0001.mp4", "/clips/2.mp4": "media/shot-1-2-take0002.mp4",
                                 "/music/a.mp3": "media/music-1-Song-1.mp3"})
        self.assertEqual([p for p, _n in order], ["/clips/1.mp4", "/clips/2.mp4", "/music/a.mp3"])


class FinalCut(unittest.TestCase):
    def setUp(self):
        self.cut = big_cut()
        self.names, _ = nle.media_names(self.cut)
        self.text = fcpxml.build(self.cut, self.names, S.FACTS)
        self.root = ET.fromstring(self.text.split("<!DOCTYPE fcpxml>\n", 1)[1])

    def test_head_and_resources(self):
        self.assertTrue(self.text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.10">'))
        res = self.root.find("resources")
        seq_format = res.find("format")
        self.assertEqual((seq_format.get("frameDuration"), seq_format.get("width"), seq_format.get("height")), ("100/2400s", "768", "1344"))
        assets = {a.get("name"): a for a in res.findall("asset")}
        self.assertEqual(sorted(assets), ["music-1-Song-1", "shot-1-1-take0001", "shot-1-2-take0002"])
        clip = assets["shot-1-1-take0001"]
        self.assertEqual((clip.get("duration"), clip.get("hasVideo"), clip.get("hasAudio"), clip.get("audioRate"), clip.get("start")),
                         ("12400/2400s", "1", "1", "32000", "0s"))
        self.assertEqual(clip.find("media-rep").get("src"), "./media/shot-1-1-take0001.mp4")       # relative: works wherever it is unzipped
        self.assertIsNone(assets["music-1-Song-1"].get("hasVideo"))
        ids = [e.get("id") for e in res]
        self.assertEqual(len(ids), len(set(ids)))
        formats = {f.get("id") for f in res.findall("format")}
        self.assertTrue(all(a.get("format") in formats for a in res.findall("asset") if a.get("hasVideo")))
        self.assertEqual(sorted(e.get("name") for e in res.findall("effect")), ["Audio Crossfade", "Basic Title", "Cross Dissolve"])

    def test_spine_adds_up_to_the_movie(self):
        seq = self.root.find("library/event/project/sequence")
        self.assertEqual((F(seq.get("duration")), seq.get("tcFormat"), seq.get("audioRate")), (self.cut["total_f"], "NDF", "48k"))
        spine = list(seq.find("spine"))
        self.assertEqual([e.tag for e in spine], ["gap", "asset-clip", "transition", "asset-clip", "gap"])
        at = 0
        for e in spine:
            if e.tag == "transition":
                self.assertEqual((F(e.get("offset")), F(e.get("duration"))), (at - 6, 12))          # centred on the cut
                continue
            self.assertEqual(F(e.get("offset")), at)
            at += F(e.get("duration"))
        self.assertEqual(at, self.cut["total_f"])
        first, second = spine[1], spine[3]
        self.assertEqual((first.get("name"), F(first.get("start")), F(first.get("duration")), first.get("audioRole")),
                         ("Shot 1.1", 0, 118, "dialogue"))
        self.assertEqual((F(second.get("start")), F(second.get("duration")), second.find("adjust-volume").get("amount")), (30, 66, "-6.0dB"))
        ids = {e.get("id") for e in self.root.find("resources")}
        self.assertTrue(all(e.get("ref") in ids for e in self.root.iter() if e.get("ref") and e.tag != "text-style"))

    def test_music_titles_and_markers_hang_on_the_right_clip(self):
        spine = list(self.root.find("library/event/project/sequence/spine"))
        card = spine[0].find("title")
        self.assertEqual((card.get("lane"), F(card.get("offset")), F(card.get("duration")), card.find("text/text-style").text),
                         ("1", 86400, 48, "The Demo"))
        song = spine[1].find("asset-clip")                       # starts at movie frame 60 = 12 frames into shot 1.1
        self.assertEqual((song.get("lane"), song.get("audioRole"), F(song.get("offset")), F(song.get("start")), F(song.get("duration")),
                          song.get("name"), song.find("adjust-volume").get("amount")), ("-1", "music", 12, 24, 120, "Song <1>", "-6.0dB"))
        over = spine[3].find("title")                            # movie frame 200 = 34 frames into shot 1.2, which starts at source frame 30
        self.assertEqual((F(over.get("offset")), F(over.get("duration")), over.find("text/text-style").text), (64, 48, "Sample, 6 pm"))
        self.assertEqual([m.get("value") for m in spine[4].findall("marker")], ["Dip to black here (0.50 s)", "Shot 1.3 - not made yet"])

    def test_every_time_is_on_a_frame(self):
        for e in self.root.iter():
            for key in ("offset", "start", "duration"):
                if e.get(key):
                    F(e.get(key))                                # raises when it is not a whole frame

    def test_version_switch_and_mac_folder(self):
        text = fcpxml.build(self.cut, self.names, S.FACTS, "1.9", "/Users/jon/Movies/My Film")
        self.assertIn('<fcpxml version="1.9">', text)
        self.assertIn('src="file:///Users/jon/Movies/My%20Film/media/shot-1-1-take0001.mp4"', text)

    @unittest.skipUnless(shutil.which("xmllint") and os.path.isfile(os.path.join(DTD_DIR, "FCPXMLv1_10.dtd")),
                         "needs xmllint and Apple's FCPXML DTD files (see docs/ARCHITECTURE.md)")
    def test_valid_against_apples_dtd(self):
        for version, dtd in (("1.10", "FCPXMLv1_10.dtd"), ("1.9", "FCPXMLv1_9.dtd")):
            with tempfile.NamedTemporaryFile("w", suffix=".fcpxml", delete=False) as f:
                f.write(fcpxml.build(self.cut, self.names, S.FACTS, version))
            try:
                r = subprocess.run(["xmllint", "--noout", "--dtdvalid", os.path.join(DTD_DIR, dtd), f.name], capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stderr), (0, ""))
            finally:
                os.remove(f.name)


class OpenTimeline(unittest.TestCase):
    def setUp(self):
        self.cut = big_cut()
        names, _ = nle.media_names(self.cut)
        self.doc = json.loads(json.dumps(otio.build(self.cut, names, S.FACTS)))

    def length(self, track):
        return sum(c["source_range"]["duration"]["value"] for c in track["children"] if c["OTIO_SCHEMA"] != "Transition.1")

    def test_shape_and_lengths(self):
        d = self.doc
        self.assertEqual((d["OTIO_SCHEMA"], d["tracks"]["OTIO_SCHEMA"], d["global_start_time"]),
                         ("Timeline.1", "Stack.1", {"OTIO_SCHEMA": "RationalTime.1", "rate": 24.0, "value": 0.0}))
        video, sound, song = d["tracks"]["children"]
        self.assertEqual([(t["OTIO_SCHEMA"], t["name"], t["kind"]) for t in (video, sound, song)],
                         [("Track.1", "Video", "Video"), ("Track.1", "Dialogue", "Audio"), ("Track.1", "Music 1", "Audio")])
        self.assertEqual([c["OTIO_SCHEMA"] for c in video["children"]], ["Gap.1", "Clip.1", "Transition.1", "Clip.1", "Gap.1"])
        self.assertEqual(self.length(video), self.cut["total_f"])
        self.assertEqual(self.length(sound), self.cut["total_f"])
        clip = video["children"][3]
        self.assertEqual((clip["name"], clip["source_range"]["start_time"]["value"], clip["source_range"]["duration"]["value"]), ("Shot 1.2", 30.0, 66.0))
        ref = clip["media_reference"]
        self.assertEqual((ref["OTIO_SCHEMA"], ref["target_url"], ref["available_range"]["duration"]["value"]),
                         ("ExternalReference.1", "media/shot-1-2-take0002.mp4", 124.0))
        fade = video["children"][2]
        self.assertEqual((fade["transition_type"], fade["in_offset"]["value"], fade["out_offset"]["value"]), ("SMPTE_Dissolve", 6.0, 6.0))
        self.assertEqual(sound["children"][3]["metadata"], {"moviemaker": {"volume": 0.5}})
        self.assertEqual([(c["OTIO_SCHEMA"], c["source_range"]["duration"]["value"]) for c in song["children"]], [("Gap.1", 60.0), ("Clip.1", 120.0)])
        self.assertEqual(song["children"][1]["source_range"]["start_time"]["value"], 24.0)
        self.assertEqual([(m["OTIO_SCHEMA"], m["name"], m["marked_range"]["start_time"]["value"]) for m in video["markers"]],
                         [("Marker.2", "Title card: The Demo", 0.0), ("Marker.2", "Shot 1.3 (not made yet)", 232.0),
                          ("Marker.2", "Title: Sample, 6 pm", 200.0)])


class PackageTexts(unittest.TestCase):
    def test_the_four_text_files(self):
        c = big_cut()
        names, _ = nle.media_names(c)
        out = package.texts(c, names, S.FACTS, timeline.DEFAULT_SETTINGS, made="2026-11-06 10:00")
        self.assertEqual(sorted(out), ["Demo-Co-Test.fcpxml", "Demo-Co-Test.otio", "Demo-Co-Test.srt", "README.txt"])
        readme = out["README.txt"]
        for must in ("File > Import > XML...", "Relink Files", "Demo-Co-Test.fcpxml", "FCPXML version 1.10", "0:14.20",
                     "2 video clip(s) and 1 music file(s)", "NOT been opened in a", "1 shot(s) had no clip yet"):
            self.assertIn(must, readme)
        self.assertTrue(out["Demo-Co-Test.srt"].startswith("1\n00:00:02,250 --> "))
        self.assertEqual(json.loads(out["Demo-Co-Test.otio"])["OTIO_SCHEMA"], "Timeline.1")
        self.assertEqual(cut.layout(c["segments"]), c["total_f"])


if __name__ == "__main__":
    unittest.main()
