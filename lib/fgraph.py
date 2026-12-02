"""fgraph.py — turns a cut (lib/cut.py) into ONE ffmpeg command: its inputs, its filter graph, its
output settings. Pure text work: nothing is run and nothing is written here (lib/movie_render.py does that).

    build(cut, preset_id, loud)  ->  {"inputs": [argv…], "graph": "…", "files": {name: text}, "size": (W, H)}
    command(built, preset_id, total_f, out, graph_file)  ->  the whole argument list (never a shell string)

The graph, piece by piece (labels in [brackets] are ffmpeg stream names):

  every piece i of the picture track gets a picture chain [v<i>] and a sound chain [a<i>]
      clip         [k:v] fps=24 → trim to the used frames → make it exactly len frames → fit the size → fades
                   [k:a] 48 kHz stereo → trim to the same samples → pad to exactly len → volume → fades
      placeholder  the storyboard still (or black) with a "not made yet" label + silence
      card         black + the title text + silence
  pieces that meet with a cut or a dip are glued with   concat      → [rv<r>] [ra<r>]  ("runs")
  runs that meet with a crossfade are blended with      xfade + acrossfade
  then text is drawn (overlays, burned subtitles)       drawtext, one per line, switched on by frame number → [vout]
  music: trim → volume → fades → delay to its start; "duck" = sidechaincompress keyed by the dialogue;
  dialogue + music are mixed (amix), then loudness is corrected (loudnorm)   → [aout]

Text never appears inside the graph: every line is written to its own small file ("files") and
drawtext reads it with textfile=, so quotes, colons and % signs in a title can not break anything.
ffmpeg runs inside the work folder, which is why those names have no path.
"""
import os

import config
from lib import rtime, speech, subtitles

AFMT = "aformat=sample_fmts=fltp:channel_layouts=stereo"
FILL_LIMIT = 0.06        # shapes that differ less than this are cropped to fill; more = black bars
TEXT_DIV = {"s": 24, "m": 16, "l": 10, "sub": 20}     # font size = short side of the picture / this


def font_file():
    return next((f for f in config.FONT_FILES if os.path.isfile(f)), "")


def font_for(words):
    """The font for one text: Japanese / Chinese / Korean characters need a font that has them
    (config.FONT_FILES_CJK - Noto Sans CJK JP Bold on this machine); everything else uses font_file()."""
    cjk = next((f for f in config.FONT_FILES_CJK if os.path.isfile(f)), "") if speech.has_cjk(words) else ""
    return cjk or font_file()


def fit(size, W, H):
    """Filters that bring a picture of `size` to exactly W x H ([] = it already is)."""
    if size and tuple(size) == (W, H):
        return []
    close = not size or abs((size[0] / size[1]) / (W / H) - 1) <= FILL_LIMIT
    if close:
        return ["scale=%d:%d:force_original_aspect_ratio=increase:flags=lanczos" % (W, H), "crop=%d:%d" % (W, H)]
    return ["scale=%d:%d:force_original_aspect_ratio=decrease:flags=lanczos" % (W, H),
            "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black" % (W, H)]


def text(files, key, words, W, H, size, position, first=None, last=None):
    """drawtext filters for a block of text (one filter per line, each line centred)."""
    fs = int(min(W, H) / TEXT_DIV[size])
    lines = subtitles.wrap(words, int(W * 0.88 / (fs * 0.56)))[:6]
    step = int(fs * 1.4)
    block = step * len(lines)
    top = {"top": int(H * 0.08), "center": (H - block) // 2, "lower": int(H * 0.76) - block,
           "sub": int(H * 0.90) - block}[position]
    font = font_for(words)
    out = []
    for i, line in enumerate(lines):
        name = "%s_%d.txt" % (key, i)
        files[name] = line
        f = "drawtext=%stextfile=%s:expansion=none:fontsize=%d:fontcolor=white:x=(w-text_w)/2:y=%d" % (
            ("fontfile=%s:" % font) if font else "", name, fs, top + i * step)
        f += ":box=1:boxcolor=black@0.55:boxborderw=%d" % max(4, fs // 4)
        if first is not None:
            f += ":enable='between(n,%d,%d)'" % (first, last)
        out.append(f)
    return out


def _fades(n, seg):
    v, a = [], []
    if seg["fade_in_f"]:
        v.append("fade=t=in:s=0:n=%d" % seg["fade_in_f"])
        a.append("afade=t=in:ss=0:ns=%d" % rtime.samples(seg["fade_in_f"]))
    if seg["fade_out_f"]:
        v.append("fade=t=out:s=%d:n=%d" % (n - seg["fade_out_f"], seg["fade_out_f"]))
        a.append("afade=t=out:ss=%d:ns=%d" % (rtime.samples(n - seg["fade_out_f"]), rtime.samples(seg["fade_out_f"])))
    return v, a


def _piece(i, seg, W, H, inputs, files, audio_only):
    """The two chains of one piece: (picture chain or None, sound chain), as text."""
    n, v, a = seg["len_f"], None, None
    black = ["color=c=black:s=%dx%d:r=%d" % (W, H, config.FPS), "trim=end_frame=%d" % n, "setsar=1", "format=yuv420p"]
    if seg["kind"] == "clip":
        k = len(inputs)
        inputs.append(["-i", seg["file"]])
        v = ["[%d:v]fps=%d" % (k, config.FPS), "trim=start_frame=%d:end_frame=%d" % (seg["in_f"], seg["out_f"]),
             "setpts=PTS-STARTPTS", "tpad=stop_mode=clone:stop_duration=2", "trim=end_frame=%d" % n]
        v += fit(seg["size"], W, H) + ["setsar=1", "format=yuv420p"]
        if seg["has_audio"]:
            a = ["[%d:a]aresample=%d" % (k, rtime.AUDIO_RATE), AFMT,
                 "atrim=start_sample=%d:end_sample=%d" % (rtime.samples(seg["in_f"]), rtime.samples(seg["out_f"])),
                 "asetpts=PTS-STARTPTS", "apad=whole_len=%d" % rtime.samples(n), "atrim=end_sample=%d" % rtime.samples(n)]
            if seg["volume"] != 1:
                a.append("volume=%.2f" % seg["volume"])
    elif seg["kind"] == "placeholder":
        note = text(files, "p%d" % i, "Shot %s - not made yet" % seg["label"], W, H, "s", "top")
        if seg["still"] and not audio_only:
            k = len(inputs)
            inputs.append(["-loop", "1", "-framerate", str(config.FPS), "-t", "%.3f" % (n / config.FPS + 1), "-i", seg["still"]])
            v = ["[%d:v]fps=%d" % (k, config.FPS), "trim=end_frame=%d" % n, "setpts=PTS-STARTPTS"]
            v += fit(None, W, H) + ["setsar=1", "format=yuv420p"] + note
        else:
            v = black + note
    else:
        v = black + text(files, "c%d" % i, seg["text"], W, H, seg["size_key"], seg["position"])
    if a is None:
        a = ["anullsrc=r=%d:cl=stereo" % rtime.AUDIO_RATE, AFMT, "atrim=end_sample=%d" % rtime.samples(n)]
    fv, fa = _fades(n, seg)
    return (None if audio_only else ",".join(v + fv) + "[v%d]" % i), ",".join(a + fa) + "[a%d]" % i


def _join(segs, lines, audio_only):
    """Glue the pieces: concat inside a run, xfade between runs. Returns the (picture, sound) labels."""
    runs = [[0]]
    for i in range(1, len(segs)):
        if segs[i - 1]["join"] == "crossfade":
            runs.append([i])
        else:
            runs[-1].append(i)
    labels = []
    for r, run in enumerate(runs):
        if len(run) == 1:
            labels.append(("[v%d]" % run[0], "[a%d]" % run[0]))
        elif audio_only:
            lines.append("".join("[a%d]" % i for i in run) + "concat=n=%d:v=0:a=1[ra%d]" % (len(run), r))
            labels.append(("", "[ra%d]" % r))
        else:
            lines.append("".join("[v%d][a%d]" % (i, i) for i in run) + "concat=n=%d:v=1:a=1[cv%d][ra%d]" % (len(run), r, r))
            lines.append("[cv%d]settb=1/%d,fps=%d[rv%d]" % (r, config.FPS, config.FPS, r))  # xfade wants the same clock AND a declared constant rate (ffmpeg 7.x checks it)
            labels.append(("[rv%d]" % r, "[ra%d]" % r))
    (vacc, aacc), length = labels[0], sum(segs[i]["len_f"] for i in runs[0])
    for r in range(1, len(runs)):
        d = segs[runs[r][0] - 1]["join_f"]
        if not audio_only:
            lines.append("%s%sxfade=transition=fade:duration=%.6f:offset=%.6f[xv%d]" % (
                vacc, labels[r][0], d / config.FPS, (length - d) / config.FPS, r))
        lines.append("%s%sacrossfade=ns=%d:c1=tri:c2=tri[xa%d]" % (aacc, labels[r][1], rtime.samples(d), r))
        vacc, aacc = "[xv%d]" % r, "[xa%d]" % r
        length += sum(segs[i]["len_f"] for i in runs[r]) - d
    return vacc, aacc


def _loudnorm(loud):
    """loud: None = leave the level alone · "measure" = pass 1 · "single" = one pass · dict = pass 2 with the measured values."""
    t = "loudnorm=I=%.1f:TP=%.1f:LRA=%.1f" % (config.LOUDNESS["I"], config.LOUDNESS["TP"], config.LOUDNESS["LRA"])
    if loud is None:
        return "anull"
    if loud == "measure":
        return t + ":print_format=json"
    if loud == "single":
        return t + ",aresample=%d" % rtime.AUDIO_RATE
    return t + ":measured_I=%s:measured_TP=%s:measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true,aresample=%d" % (
        loud["input_i"], loud["input_tp"], loud["input_lra"], loud["input_thresh"], loud["target_offset"], rtime.AUDIO_RATE)


def _sound(cut, aacc, inputs, lines, loud):
    music = cut["music"]
    if not music:
        lines.append("%s%s[aout]" % (aacc, _loudnorm(loud)))
        return
    ducked = [m for m in music if m["duck"]]
    if ducked:
        lines.append("%sasplit=%d[dlg]%s" % (aacc, len(ducked) + 1, "".join("[key%d]" % i for i in range(len(ducked)))))
        aacc = "[dlg]"
    mix, key = [aacc], 0
    for j, m in enumerate(music):
        k = len(inputs)
        inputs.append(["-i", m["file"]])
        a = ["[%d:a]aresample=%d" % (k, rtime.AUDIO_RATE), AFMT,
             "atrim=start_sample=%d:end_sample=%d" % (rtime.samples(m["in_f"]), rtime.samples(m["out_f"])),
             "asetpts=PTS-STARTPTS"]
        if m["volume"] != 1:
            a.append("volume=%.2f" % m["volume"])
        a += _fades(m["len_f"], m)[1]
        if m["start_f"]:
            a.append("adelay=delays=%dS:all=1" % rtime.samples(m["start_f"]))
        lines.append(",".join(a) + "[mu%d]" % j)
        if m["duck"]:
            d = config.DUCK
            lines.append("[mu%d][key%d]sidechaincompress=threshold=%s:ratio=%s:attack=%s:release=%s[md%d]" % (
                j, key, d["threshold"], d["ratio"], d["attack"], d["release"], j))
            key += 1
            mix.append("[md%d]" % j)
        else:
            mix.append("[mu%d]" % j)
    lines.append("%samix=inputs=%d:duration=first:dropout_transition=0:normalize=0[mix]" % ("".join(mix), len(mix)))
    lines.append("[mix]%s[aout]" % _loudnorm(loud))


def build(cut, preset_id, loud="single", audio_only=False):
    """The inputs and the filter graph for a cut. audio_only=True leaves every picture out (loudness pass)."""
    W, H = config.RENDER_PRESETS[preset_id]["sizes"][cut["aspect"]]
    segs, inputs, files, lines = cut["segments"], [], {}, []
    if not segs:
        raise ValueError("the timeline is empty")
    for i, seg in enumerate(segs):
        v, a = _piece(i, seg, W, H, inputs, files, audio_only)
        lines += [x for x in (v, a) if x]
    vacc, aacc = _join(segs, lines, audio_only)
    if not audio_only:
        draw = []
        for j, o in enumerate(cut["overlays"]):
            draw += text(files, "o%d" % j, o["text"], W, H, o["size_key"], o["position"], o["start_f"], o["end_f"] - 1)
        for j, c in enumerate(cut["cues"] if cut["burn"] else []):
            draw += text(files, "s%d" % j, c["text"], W, H, "sub", "sub", c["start_f"], c["end_f"] - 1)
        lines.append("%s%s[vout]" % (vacc, ",".join(draw) or "null"))
    _sound(cut, aacc, inputs, lines, loud)
    return {"inputs": inputs, "graph": ";\n".join(lines) + "\n", "files": files, "size": (W, H)}


def command(built, preset_id, total_f, out, graph_file="graph.txt", audio_only=False):
    """The full ffmpeg argument list. audio_only: decode + measure, write nothing (out is ignored)."""
    p = config.RENDER_PRESETS[preset_id]
    cmd = ["nice", "-n", str(config.RENDER_NICE), "ffmpeg", "-hide_banner", "-nostdin", "-y",
           "-v", "info" if audio_only else "error", "-nostats", "-progress", "pipe:1"]
    for one in built["inputs"]:
        cmd += one
    cmd += [config.FFMPEG_GRAPH_FLAG, graph_file]
    if audio_only:
        return cmd + ["-map", "[aout]", "-f", "null", "-"]
    return cmd + ["-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-preset", p["x264"], "-crf", str(p["crf"]),
                  "-pix_fmt", "yuv420p", "-r", str(config.FPS), "-c:a", "aac", "-b:a", "%dk" % p["audio_k"],
                  "-ar", str(rtime.AUDIO_RATE), "-ac", "2", "-movflags", "+faststart",
                  "-t", "%.6f" % (total_f / config.FPS), out]
