"""The ffmpeg command for a small timeline, as exact text. If you change lib/fgraph.py on purpose,
run this test, read the difference, and paste the new text here."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import unittest
from unittest import mock

from lib import fgraph
from tests import sample_cut as S

A = "aformat=sample_fmts=fltp:channel_layouts=stereo"
T = "drawtext=fontfile=/fonts/Test.ttf:textfile=%s:expansion=none:fontsize=%d:fontcolor=white:x=(w-text_w)/2:y=%d:box=1:boxcolor=black@0.55:boxborderw=%d"
CLIP_V = ("[%d:v]fps=24,trim=start_frame=%d:end_frame=%d,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=2,trim=end_frame=%d,"
          "scale=480:854:force_original_aspect_ratio=increase:flags=lanczos,crop=480:854,setsar=1,format=yuv420p")
SOUND = [
    "anullsrc=r=48000:cl=stereo," + A + ",atrim=end_sample=96000,afade=t=in:ss=0:ns=24000,afade=t=out:ss=72000:ns=24000[a0]",
    "[0:a]aresample=48000," + A + ",atrim=start_sample=0:end_sample=248000,asetpts=PTS-STARTPTS,apad=whole_len=248000,atrim=end_sample=248000[a1]",
    "[1:a]aresample=48000," + A + ",atrim=start_sample=48000:end_sample=192000,asetpts=PTS-STARTPTS,apad=whole_len=144000,"
    "atrim=end_sample=144000,volume=0.50,afade=t=out:ss=132000:ns=12000[a2]"]
MUSIC = [
    "[xa1]asplit=2[dlg][key0]",
    "[2:a]aresample=48000," + A + ",atrim=start_sample=0:end_sample=240000,asetpts=PTS-STARTPTS,volume=0.50,"
    "afade=t=out:ss=192000:ns=48000,adelay=delays=96000S:all=1[mu0]",
    "[mu0][key0]sidechaincompress=threshold=0.02:ratio=6:attack=150:release=900[md0]",
    "[dlg][md0]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix]"]
HEAD = ["nice", "-n", "10", "ffmpeg", "-hide_banner", "-nostdin", "-y", "-v"]
INPUTS = ["-i", "/clips/1.mp4", "-i", "/clips/2.mp4", "-i", "/music/a.mp3", "-/filter_complex", "graph.txt"]


@mock.patch.object(fgraph, "font_file", lambda: "/fonts/Test.ttf")
class Graph(unittest.TestCase):
    def test_the_whole_graph_of_a_small_timeline(self):
        cut = S.small_cut()
        self.assertEqual(cut["total_f"], 48 + 124 + 72 - 12)
        built = fgraph.build(cut, "draft", loud="single")
        self.assertEqual(built["graph"].rstrip("\n").split(";\n"), [
            "color=c=black:s=480x854:r=24,trim=end_frame=48,setsar=1,format=yuv420p," + T % ("c0_0.txt", 48, 393, 12)
            + ",fade=t=in:s=0:n=12,fade=t=out:s=36:n=12[v0]",
            SOUND[0],
            CLIP_V % (0, 0, 124, 124) + "[v1]",
            SOUND[1],
            CLIP_V % (1, 24, 96, 72) + ",fade=t=out:s=66:n=6[v2]",
            SOUND[2],
            "[v0][a0][v1][a1]concat=n=2:v=1:a=1[cv0][ra0]",
            "[cv0]settb=1/24,fps=24[rv0]",
            "[rv0][v2]xfade=transition=fade:duration=0.500000:offset=6.666667[xv1]",
            "[ra0][a2]acrossfade=ns=24000:c1=tri:c2=tri[xa1]",
            "[xv1]" + T % ("o0_0.txt", 30, 607, 7) + ":enable='between(n,60,107)',"
            + T % ("s0_0.txt", 24, 735, 6) + ":enable='between(n,54,165)',"
            + T % ("s1_0.txt", 24, 735, 6) + ":enable='between(n,166,231)'[vout]",
        ] + MUSIC + ["[mix]loudnorm=I=-14.0:TP=-1.5:LRA=11.0,aresample=48000[aout]"])
        self.assertEqual(built["files"], {"c0_0.txt": "The Demo", "o0_0.txt": "Sample, 6 pm",
                                          "s0_0.txt": "Hello there.", "s1_0.txt": "Hello there."})
        self.assertEqual(built["inputs"], [["-i", "/clips/1.mp4"], ["-i", "/clips/2.mp4"], ["-i", "/music/a.mp3"]])
        self.assertEqual(built["size"], (480, 854))

    def test_the_command_is_an_argument_list(self):
        cut = S.small_cut()
        cmd = fgraph.command(fgraph.build(cut, "draft"), "draft", cut["total_f"], "out.mp4")
        self.assertEqual(cmd, HEAD + ["error", "-nostats", "-progress", "pipe:1"] + INPUTS + [
            "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
            "-r", "24", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart",
            "-t", "9.666667", "out.mp4"])
        self.assertTrue(all(isinstance(x, str) for x in cmd))

    def test_the_loudness_pass_has_no_picture(self):
        cut = S.small_cut()
        built = fgraph.build(cut, "draft", loud="measure", audio_only=True)
        self.assertEqual(built["graph"].rstrip("\n").split(";\n"), SOUND + [
            "[a0][a1]concat=n=2:v=0:a=1[ra0]", "[ra0][a2]acrossfade=ns=24000:c1=tri:c2=tri[xa1]"] + MUSIC + [
            "[mix]loudnorm=I=-14.0:TP=-1.5:LRA=11.0:print_format=json[aout]"])
        self.assertEqual(fgraph.command(built, "draft", cut["total_f"], "", audio_only=True),
                         HEAD + ["info", "-nostats", "-progress", "pipe:1"] + INPUTS + ["-map", "[aout]", "-f", "null", "-"])

    def test_second_pass_uses_the_measured_loudness_and_no_music_is_simpler(self):
        cut = S.small_cut(music=[], overlays=[], burn=False)
        loud = {"input_i": "-23.10", "input_tp": "-5.20", "input_lra": "3.40", "input_thresh": "-33.50", "target_offset": "0.30"}
        lines = fgraph.build(cut, "draft", loud=loud)["graph"].rstrip("\n").split(";\n")
        self.assertEqual(lines[-2:], [
            "[xv1]null[vout]",
            "[xa1]loudnorm=I=-14.0:TP=-1.5:LRA=11.0:measured_I=-23.10:measured_TP=-5.20:measured_LRA=3.40:measured_thresh=-33.50:"
            "offset=0.30:linear=true,aresample=48000[aout]"])
        self.assertEqual(fgraph.build(cut, "draft", loud=None)["graph"].rstrip("\n").split(";\n")[-1], "[xa1]anull[aout]")

    def test_placeholders_and_unducked_music(self):
        still = dict(S.clip(1), kind="placeholder", file=None, take=None, has_audio=False, still="/stills/1.png")
        blank = dict(S.clip(2), kind="placeholder", file=None, take=None, has_audio=False)
        cut = S.small_cut([still, blank], overlays=[], burn=False)
        cut["music"][0].update(duck=False, start_f=0, volume=1.0, fade_out_f=0)
        built = fgraph.build(cut, "proxy")
        lines = built["graph"].rstrip("\n").split(";\n")
        self.assertEqual(built["inputs"], [["-loop", "1", "-framerate", "24", "-t", "6.167", "-i", "/stills/1.png"], ["-i", "/music/a.mp3"]])
        self.assertEqual(lines[0], "[0:v]fps=24,trim=end_frame=124,setpts=PTS-STARTPTS,scale=360:640:force_original_aspect_ratio=increase:"
                         "flags=lanczos,crop=360:640,setsar=1,format=yuv420p," + T % ("p0_0.txt", 15, 51, 4) + "[v0]")
        self.assertEqual(lines[2], "color=c=black:s=360x640:r=24,trim=end_frame=124,setsar=1,format=yuv420p," + T % ("p1_0.txt", 15, 51, 4) + "[v1]")
        self.assertEqual(built["files"], {"p0_0.txt": "Shot 1.1 - not made yet", "p1_0.txt": "Shot 1.2 - not made yet"})
        self.assertEqual(lines[4:], [
            "[v0][a0][v1][a1]concat=n=2:v=1:a=1[cv0][ra0]", "[cv0]settb=1/24,fps=24[rv0]", "[rv0]null[vout]",
            "[1:a]aresample=48000," + A + ",atrim=start_sample=0:end_sample=240000,asetpts=PTS-STARTPTS[mu0]",
            "[ra0][mu0]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mix]",
            "[mix]loudnorm=I=-14.0:TP=-1.5:LRA=11.0,aresample=48000[aout]"])

    def test_fitting_a_picture_into_the_frame(self):
        self.assertEqual(fgraph.fit([768, 1344], 768, 1344), [])                                   # same size: untouched
        self.assertEqual(fgraph.fit([768, 1344], 1080, 1920),                                      # nearly the same shape: fill
                         ["scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos", "crop=1080:1920"])
        self.assertEqual(fgraph.fit([1344, 768], 1080, 1920),                                      # other shape: black bars
                         ["scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos", "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black"])

    def test_text_never_enters_the_graph(self):
        files = {}
        nasty = "It's 100% \"done\": a,b;c[d]\\e %{pts}"
        out = fgraph.text(files, "x", nasty, 768, 1344, "s", "top")
        self.assertEqual("".join(files.values()).replace(" ", ""), nasty.replace(" ", ""))
        self.assertTrue(all("expansion=none" in f and "textfile=x_" in f for f in out))
        self.assertFalse(any(ch in "".join(out) for ch in ("'", '"', "%", ";", "[")))

    def test_empty_timeline(self):
        self.assertRaises(ValueError, fgraph.build, dict(S.small_cut(), segments=[]), "draft")


if __name__ == "__main__":
    unittest.main()
