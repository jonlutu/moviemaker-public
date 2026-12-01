"""h3_prompt.py — writes a shot card in MiniMax H3's official structured prompt format.

Source of the format: the two guides in the model's own repository,
huggingface.co/MiniMaxAI/MiniMax-H3  docs/VIDEO_PROMPT_WRITING_GUIDE_base_en.md and …_ref_en.md.

Three shapes, chosen by plan["mode"] (see lib/engines/h3_runpod.py):
  "text"       three fields: integrated_multimodal_description / overall_soundscape / non_diegetic_music
  "first"      the same, after the fixed first line that says <Picture 1> is the first frame
  "reference"  six sections: subject_definitions / summary / retention_analysis / detailed_description /
               overall_soundscape / non_diegetic_music, with <Subject N>, <Picture N>, <Audio N> tags
Rules that hold in every shape: speakers get (S1), (S2)… in the order they first speak; spoken
words go verbatim inside <d>[Language] …</d> - the project's dialogue language by its English name,
<d>[English] …</d> or <d>[Japanese] …</d> (the ref guide writes the form as "<d>[Language] ...</d>", the
model card names the 11 stable languages); the soundscape never repeats dialogue; music is
"N/A" unless the card's Sound field asks for music; picture / audio tags are numbered exactly
like the files that are sent (plan["slots"]).

build(project, shot, cast, plan) is deterministic ("Structured (rule-based)").
check(prompt, plan) lists problems of an edited or model-polished prompt.
The optional local-model polish lives in lib/h3_polish.py.
"""
import re

import config
from lib import direction, speech, video_prompt as vp, wardrobe

ALIGN_FIRST = "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."
BASE_FIELDS = ("integrated_multimodal_description:", "overall_soundscape:", "non_diegetic_music:")
REF_FIELDS = ("subject_definitions:", "summary:", "retention_analysis:", "detailed_description:",
              "overall_soundscape:", "non_diegetic_music:")
SHOT_PHRASES = {
    "wide": "a wide shot", "medium": "a medium shot", "close-up": "a close-up",
    "extreme close-up": "an extreme close-up", "over-the-shoulder": "an over-the-shoulder shot",
    "two-shot": "a two-shot", "POV": "a POV shot", "low angle": "a low-angle shot",
    "high angle": "a high-angle shot", "establishing": "a wide establishing shot",
    "insert detail": "an insert detail shot",
}
# the guide's camera vocabulary: motion type + amplitude + speed, written as a plain sentence
CAMERA_SENTENCES = {
    "static": "The camera holds a static shot.",
    "dolly-in": "The camera pushes in at slow speed.",
    "dolly-out": "The camera pulls out at slow speed.",
    "slow push-in": "The camera pushes in with small amplitude at slow speed.",
    "tracking": "The camera follows the subject in a tracking shot.",
    "handheld": "The camera shakes slightly, handheld.",
    "orbit": "The camera moves in an arc shot around the subject at slow speed.",
    "pan": "The camera pans right at slow speed.",
    "tilt": "The camera tilts up at slow speed.",
    "crane up": "The camera pedestals up at slow speed.",
}
NARRATOR_VOICE = "a calm, clear storytelling voice"
DEFAULT_SOUND = "Quiet natural ambience of the place with soft room tone."
_TAG = re.compile(r"<(Picture|Audio|Subject|Video) (\d+)>")
_D_BLOCK = re.compile(r"<d>.*?</d>", re.S)
_SPEAKER = re.compile(r"\(S\d+(?:,S\d+)*\)")


# ───────────── small pieces ─────────────
def _clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", _clean(text)) if s.strip()]


def _line(text):
    """The spoken words, verbatim, ending like a sentence (the guide asks for . ? or ! before </d>;
    a Japanese or Chinese line keeps its own 。？！)."""
    t = _clean(text).strip('"“”')
    if t[-1:] in ".!?…。！？":
        return t
    return t + ("。" if speech.has_cjk(t[-1:]) else ".")


def _d(text, language=None):
    return "<d>[%s] %s</d>" % (language or config.H3["language"], _line(text))


def _article(phrase):
    return "an" if phrase[:1].lower() in "aeiou" else "a"


def _voice(character):
    v = vp.voice_text(character)
    return "%s %s voice" % (_article(v), v)


def _style(shot, cast):
    seen = [cast[c] for c in shot.get("characters") or [] if c in cast]
    return "3D CG, animated" if seen and all(c.get("style") == "animated" for c in seen) else "Live-action, cinematic"


def _place(project, shot):
    scene = vp.find_scene(project, shot)                     # the shot's own Background replaces the scene's location
    return ", ".join(x for x in (_clean(direction.location(scene, shot)).rstrip("."), _clean(scene.get("time_of_day")).rstrip(".")) if x)


def _camera(shot):
    move = _clean(shot.get("camera_move")) or "static"
    return CAMERA_SENTENCES.get(move, "The camera makes a %s move." % move)


def _shot_phrase(shot):
    kind = _clean(shot.get("shot_type")) or "medium"
    return SHOT_PHRASES.get(kind, "%s %s shot" % (_article(kind), kind))


def speaker_ids(shot):
    """{speaker: "S1", …} in the order of their first line (speaker = cast id or "narrator")."""
    out = {}
    for d in shot.get("dialogue") or []:
        if _clean(d.get("line")) and d.get("speaker") not in out:
            out[d.get("speaker")] = "S%d" % (len(out) + 1)
    return out


def sound_fields(shot):
    """(overall_soundscape text, non_diegetic_music text). Music only when the Sound field asks for it."""
    parts = _sentences(shot.get("sound"))
    parts = [p if p[-1] in ".!?" else p + "." for p in parts]
    music = [p for p in parts if vp._MUSIC.search(p)]
    rest = [p for p in parts if p not in music]
    return " ".join(rest[:4]) or DEFAULT_SOUND, " ".join(music[:3]) or "N/A"


def _dialogue(shot, cast, subjects, audio_of, language=None):
    """One sentence per spoken line. language: the tag inside <d>[…] (the project's dialogue language).

    subjects: {cast id: "<Subject N>"} (reference mode; {} otherwise).  audio_of: {cast id: "<Audio N>"}.
    The first time somebody speaks, the sentence also says who they are and how they sound.
    """
    ids, said, out = speaker_ids(shot), set(), []
    visible = shot.get("characters") or []
    lips = " while the lips of everyone on screen remain completely closed." if visible else ""
    for d in shot.get("dialogue") or []:
        if not _clean(d.get("line")):
            continue
        who, sid = d.get("speaker"), ids[d.get("speaker")]
        first = who not in said
        said.add(who)
        timbre = ", using the voice timbre referenced from %s" % audio_of[who] if (who in audio_of and first) else ""
        if who in cast and who in visible and who in subjects:          # a referenced subject speaks on screen
            how = " in %s%s" % (_voice(cast[who]), timbre) if first else ""
            out.append("%s (%s) says%s, %s" % (subjects[who], sid, how, _d(d["line"], language)))
        elif who in cast and who in visible:                            # a cast member speaks on screen
            name = _introduce(cast[who]) if first else cast[who]["name"]
            out.append("%s (%s)%s says: %s" % (name, sid, "," if first else "", _d(d["line"], language)))
        elif who in cast:                                               # a cast member who is not in the picture
            name = _introduce(cast[who]) if first else cast[who]["name"]
            out.append("%s (%s)%s says in an off-screen voiceover%s: %s%s" % (name, sid, "," if first else "", timbre,
                                                                         _d(d["line"], language), lips))
        else:
            name = "A narrator with %s" % NARRATOR_VOICE if first else "The narrator"
            out.append("%s (%s) says in an off-screen voiceover: %s%s" % (name, sid, _d(d["line"], language), lips))
    return out


def _introduce(character):
    """'Jordan Lee, a woman in her thirties with a warm, low voice' - used the first time someone speaks."""
    return "%s, %s with %s" % (character["name"], character.get("age") or "an adult", _voice(character))


def _expressive(shot, lines):
    """One sentence for a directed shot in which somebody on screen speaks: a lively face, not a blank one."""
    visible = shot.get("characters") or []
    on_screen = any(d.get("speaker") in visible and _clean(d.get("line")) for d in shot.get("dialogue") or [])
    return [direction.EXPRESSIVE] if (lines and on_screen and direction.directed(shot)) else []


# ───────────── first-frame and text-only shapes ─────────────
def build_base(project, shot, cast, plan):
    first = plan.get("mode") == "first"
    place, light = _place(project, shot), _clean(shot.get("lighting")).rstrip(".")
    opening = "%s, %s" % (_style(shot, cast), _shot_phrase(shot))
    if place:
        opening += " set in %s" % place
    if light:
        opening += ", lit by %s" % light
    if first:
        opening += ", beginning exactly on <Picture 1> and keeping its people, clothing, positions and setting"
    body = [opening + "."]
    body += [vp._sentence(s) for s in vp.subjects(shot, cast)]
    body += direction.performance(shot, cast)                # expression + eyeline (Talking to), right after the people
    body.append(vp._sentence(shot.get("action")))
    body.append(direction.others(shot))
    body.append(_camera(shot))
    body += vp.staging(project, shot)                        # 16:9 projects: how much of the scene, nobody poses
    lines = _dialogue(shot, cast, {}, {}, speech.language(project))
    body += _expressive(shot, lines)
    body += lines
    if not lines and shot.get("characters"):
        body.append("No one speaks.")
    sound, music = sound_fields(shot)
    text = "integrated_multimodal_description: [Shot 1] %s\n\noverall_soundscape: %s\n\nnon_diegetic_music: %s" % (
        " ".join(b for b in body if b), sound, music)
    return (ALIGN_FIRST + "\n\n" + text) if first else text


# ───────────── reference shape ─────────────
def _tag_names(text, subjects, cast):
    """Replace a character's name in free text by '<Subject N>' (full name first, then first name)."""
    for cid, tag in subjects.items():
        name = _clean(cast[cid].get("name"))
        for word in dict.fromkeys([name, name.split(" ")[0]]):
            if len(word) >= 3:
                text = re.sub(r"(?<![\w<])%s(?![\w>])(?:'s\b)?" % re.escape(word),
                              lambda m: tag + ("'s" if m.group(0).endswith("'s") else ""), text)
    return text


def build_reference(project, shot, cast, plan):
    slots = plan.get("slots") or []
    subjects, audio_of, defs, keep = {}, {}, [], []
    ids = speaker_ids(shot)
    for s in slots:
        if s["role"] == "cast":
            c = cast[s["cast"]]
            tag = subjects[s["cast"]] = "<Subject %d>" % (len(subjects) + 1)
            look = _clean(c.get("look")).rstrip(".")
            defs.append("%s is %s, %s shown in %s%s." % (tag, c["name"], c.get("age") or "an adult", s["tag"],
                                                        (", " + look) if look else ""))
            if c.get("wardrobe_changed"):        # the scene dresses them differently from the portrait
                keep.append("%s (appears in [Shot 1]): fully_preserved - the face, hair and build of %s are retained; "
                            "the clothing follows the description, not the picture." % (tag, c["name"]))
            else:
                keep.append("%s (appears in [Shot 1]): fully_preserved - the face, hair, build and clothing of %s are retained."
                            % (tag, c["name"]))
    for s in slots:
        if s["role"] == "still":
            defs.append("%s is a storyboard reference for [Shot 1], defining its viewpoint, subject placement and setting." % s["tag"])
            keep.append("%s ([Shot 1] composition): weak_reference - only its viewpoint, subject placement and setting are followed."
                        % s["tag"])
    for s in slots:
        if s["role"] == "voice" and s["cast"] in ids:
            who = s["cast"]
            audio_of[who] = s["tag"]
            owner = subjects.get(who) or "%s, the speaker with %s" % (cast[who]["name"], _voice(cast[who]))
            defs.append("%s is the voice-timbre reference for %s (%s)." % (s["tag"], owner, ids[who]))
            keep.append("%s: reference - timbre only; no original dialogue is carried over." % s["tag"])
    place, light = _place(project, shot), _clean(shot.get("lighting")).rstrip(".")
    action = _tag_names(vp._sentence(shot.get("action")), subjects, cast)
    kind = "[reference generation + audio reference]" if audio_of else "[reference generation]"
    summary = "%s The target video is one %s%s: %s" % (kind, _shot_phrase(shot).split(" ", 1)[1],
                                                      (" set in %s" % place) if place else "", action or "a quiet moment.")
    for who, tag in audio_of.items():
        summary += " %s is used only as the voice-timbre reference for %s." % (tag, subjects.get(who) or cast[who]["name"])

    intro = "The target video is in a %s style%s." % (_style(shot, cast).lower().replace("3d cg", "3D CG"),
                                                      (", lit by %s" % light) if light else "")
    body = ["%s%s." % (_shot_phrase(shot)[:1].upper() + _shot_phrase(shot)[1:], (" set in %s" % place) if place else "")]
    for cid in shot.get("characters") or []:
        if cid in subjects:
            c = cast[cid]
            look = _clean(c.get("look")).rstrip(".")
            body.append("%s, %s, %s%s, is on screen." % (subjects[cid], c["name"], c.get("age") or "an adult",
                                                         (", " + look) if look else ""))
        elif cid in cast:
            body.append(vp._sentence(vp.subject_text(cast[cid])))
    body += [_tag_names(x, subjects, cast) for x in direction.performance(shot, cast)]
    body.append(action)
    body.append(_tag_names(direction.others(shot), subjects, cast))
    body.append(_camera(shot))
    body += vp.staging(project, shot)
    lines = _dialogue(shot, cast, subjects, audio_of, speech.language(project))
    body += _expressive(shot, lines)
    body += lines
    if not lines and shot.get("characters"):
        body.append("No one speaks.")
    sound, music = sound_fields(shot)
    return "\n\n".join([
        "subject_definitions:\n" + "\n".join(defs),
        "summary:\n" + summary,
        "retention_analysis:\n" + "\n".join(keep),
        "detailed_description:\n%s\n[Shot 1] %s" % (intro, " ".join(b for b in body if b)),
        "overall_soundscape:\n" + sound,
        "non_diegetic_music:\n" + music])


def build(project, shot, cast, plan):
    """The rule-based H3 prompt for one shot. plan comes from the engine (mode + slots)."""
    cast = wardrobe.dress(cast, vp.find_scene(project, shot), shot)      # scene / shot wardrobe replaces the usual outfit
    return build_reference(project, shot, cast, plan) if plan.get("mode") == "reference" else build_base(project, shot, cast, plan)


# ───────────── checking a prompt that a person or a model wrote ─────────────
def tags(prompt):
    """{"Picture": {1, 2}, "Audio": {1}, "Subject": {1}} as found in the text."""
    out = {}
    for kind, n in _TAG.findall(prompt or ""):
        out.setdefault(kind, set()).add(int(n))
    return out


def d_blocks(prompt):
    return _D_BLOCK.findall(prompt or "")


def check(prompt, plan, strict=True):
    """Problems as plain sentences; [] when the prompt is fine.

    Always checked: tags must match the files that are sent, <d> blocks must be well formed, length.
    Every <d> block must start with the language tag: the project's language when the plan knows it
    (plan["language"]), else any language of config.LANGUAGES.
    strict=True (rule-based and model-polished prompts) also demands the official sections in order.
    A prompt the user pinned is checked with strict=False: H3 also accepts free text.
    """
    problems, text = [], str(prompt or "")
    mode = plan.get("mode")
    if strict:
        at = -1
        for f in (REF_FIELDS if mode == "reference" else BASE_FIELDS):
            pos = text.find(f)
            if pos < 0 or pos < at:
                problems.append("the section '%s' is missing or out of order" % f.rstrip(":"))
            at = max(at, pos)
        if mode == "first" and not text.startswith(ALIGN_FIRST):
            problems.append("a first-frame prompt must start with the fixed <Picture 1> line")
        if "[Shot 1]" not in text:
            problems.append("the description must contain [Shot 1]")
    langs = [plan["language"]] if plan.get("language") in config.LANGUAGES else config.LANGUAGES
    if text.count("<d>") != text.count("</d>") or any(not b.startswith(tuple("<d>[%s] " % x for x in langs))
                                                      for b in d_blocks(text)):
        problems.append("every spoken line must look like <d>[%s] words.</d>" % (plan.get("language") or config.H3["language"]))
    sent = {"Picture": sum(1 for s in plan.get("slots") or [] if s["kind"] == "image"),
            "Audio": sum(1 for s in plan.get("slots") or [] if s["kind"] == "audio")}
    used = tags(text)
    for kind, label in (("Picture", "picture"), ("Audio", "voice sample")):
        nums = used.get(kind, set())
        if nums and max(nums) > sent[kind]:
            problems.append("the prompt mentions <%s %d> but only %d %s(s) are sent" % (kind, max(nums), sent[kind], label))
        missing = [n for n in range(1, sent[kind] + 1) if n not in nums]
        if missing and (strict or mode == "reference"):
            problems.append("<%s %d> is sent but never mentioned in the prompt" % (kind, missing[0]))
    if used.get("Video"):
        problems.append("<Video N> references are not supported here")
    if not text.strip():
        problems.append("the prompt is empty")
    if len(text) > 7000:
        problems.append("the prompt is too long (%d characters, 7000 fit)" % len(text))
    return problems


def same_skeleton(rule, other):
    """Problems when a rewrite changed what must stay fixed: spoken lines, tags, speaker ids, first line."""
    problems = []
    if d_blocks(rule) != d_blocks(other):
        problems.append("the spoken lines were changed")
    if tags(rule) != tags(other):
        problems.append("reference tags were added or dropped")
    if set(_SPEAKER.findall(rule)) != set(_SPEAKER.findall(other)):
        problems.append("speaker ids were changed")
    if rule.startswith(ALIGN_FIRST) != other.startswith(ALIGN_FIRST):
        problems.append("the first-frame line was changed")
    if rule.rstrip().endswith("N/A") and not other.rstrip().endswith("N/A"):
        problems.append("music was added although the card does not ask for music")
    return problems
