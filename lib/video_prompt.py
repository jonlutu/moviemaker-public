"""video_prompt.py — turns one shot card into the text prompt for the video model.

build_video_prompt(project, shot) is THE function phase 2 sends to the video engine.
The prompt is plain prose in a fixed order:
    subjects with their look -> action -> shot type -> camera -> lighting -> location
    -> dialogue as  <Name> says in a <voice description> voice: "line"
       (a project in another language: <Name> says in natural Japanese, in a <…> voice: 「line」)
    -> sound -> "Natural lip movement matched to the words." (when a character on screen speaks)
    -> "No music." (unless the shot's sound field asks for music)

A 16:9 project is filmed like cinema (widescreen()): the preview still and both video prompts say how
much of the scene the shot type shows (wide = the whole place with the people small in it, medium =
from the waist up with the surroundings, …) and that nobody looks at the camera - unless the card says
the speaker talks to the camera ("Talking to"), the action itself says so, or it is a POV / insert shot.
9:16 and 1:1 projects read exactly as before.

A card can direct the shot (lib/direction.py): Talking to (the eyeline), Expression, Others / background
action, and its own Background that replaces the scene's location. Each adds one sentence; empty = nothing.
"""
import re

from lib import direction, speech, wardrobe

STYLE_LEAD = "Photorealistic live-action film shot."

CAMERA_PHRASES = {
    "static": "static locked-off camera",
    "dolly-in": "camera slowly dollies in",
    "dolly-out": "camera slowly dollies out",
    "slow push-in": "camera pushes in very slowly",
    "tracking": "camera tracks alongside the subject",
    "handheld": "handheld camera with slight natural shake",
    "orbit": "camera orbits slowly around the subject",
    "pan": "camera pans smoothly",
    "tilt": "camera tilts smoothly",
    "crane up": "camera cranes upward",
}
_MUSIC = re.compile(r"\b(music|musical|song|songs|score|soundtrack|sing|sings|singing|melody|band|orchestra|"
                    r"piano|guitar|violin|cello|strings|drums|saxophone|trumpet|flute|synth|lullaby|tune|"
                    r"radio plays|jukebox|choir)\b", re.I)
# ── widescreen (16:9) film look: what each shot type shows. Used by the still and by both video prompts. ──
WIDE_ASPECT = "16:9"
STILL_FRAMING = {          # after "Cinematic widescreen film still, 35mm anamorphic look, "
    # Known limit (Z-Image): even with "from far back … nobody close to the camera … only once" the picture
    # model often keeps the main character large in the foreground of a wide shot and sometimes adds a second copy of
    # her in the background. The words state what is wanted; see docs/STATUS.md before changing them again.
    "wide": ("wide shot filmed from far back, showing the whole location with the people as small full-body figures in the "
             "frame, nobody close to the camera, each person appearing only once"),
    "establishing": ("wide establishing shot filmed from far back, showing the whole location with the people as small "
                     "full-body figures in the frame, nobody close to the camera, each person appearing only once"),
    "medium": "medium shot showing the subject from the waist up with the surroundings around them",
    "close-up": "close-up with some of the background still visible",
    "extreme close-up": "extreme close-up",
    "over-the-shoulder": "over-the-shoulder shot from behind one person with the space beyond in view",
    "two-shot": "two-shot showing both people from the waist up with the surroundings around them",
    "low angle": "low-angle shot from near the ground with the surroundings in view",
    "high angle": "high-angle shot looking down from above with the surroundings in view",
    "POV": "POV shot seen through the character's own eyes",
    "insert detail": "insert detail shot, close on the object",
}
FRAME_SENTENCES = {        # the same idea as one sentence, for the video prompts
    "wide": "The whole location is in frame and the people are small within it, seen from head to toe.",
    "establishing": "The whole location is in frame and the people are small within it.",
    "medium": "The subject is seen from the waist up with the surroundings around them.",
    "close-up": "The face is framed closely with some of the background still visible.",
    "over-the-shoulder": "The view is from behind one person's shoulder with the space beyond in view.",
    "two-shot": "Both people are seen from the waist up with the surroundings around them.",
    "low angle": "The camera is near the ground and the surroundings are in view.",
    "high angle": "The camera looks down from above and the surroundings are in view.",
}
OBJECT_SHOTS = ("POV", "insert detail", "extreme close-up")      # no person to keep from posing
WIDE_SCENE = ("Full scene visible, natural depth, subject placed within the environment, background people and details "
              "clearly visible")
WIDE_CANDID = "candid, the subject is NOT looking at the camera and is not posing"
CANDID_SENTENCE = "It is a candid, unposed moment: nobody looks at the camera."
_TO_CAMERA = re.compile(r"\b(?:to|at|into|toward|towards)\s+(?:the\s+|her\s+|his\s+|their\s+)?(?:camera|lens|viewer|audience)\b", re.I)
_PITCH = {"lower": "low", "higher": "bright"}
_GENDER = {"man": "male", "woman": "female"}


def _sentence(text):
    """Trim and make sure the text ends like a sentence."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return ""
    return t if t[-1] in ".!?…\"”" else t + "."


def _article(phrase):
    return "an" if phrase[:1].lower() in "aeiou" else "a"


def find_scene(project, shot):
    """The scene that contains this shot (matched by shot id), or {}."""
    for sc in project.get("scenes") or []:
        if any(s is shot or (s.get("id") and s.get("id") == shot.get("id")) for s in sc.get("shots") or []):
            return sc
    return {}


def widescreen(project):
    """True for a 16:9 project: it is framed like a cinema film, not like a phone video."""
    return (project or {}).get("aspect") == WIDE_ASPECT


def candid(shot):
    """True when nobody should look at the camera: a shot of people, unless the card says the speaker
    talks to the camera or the action itself says so."""
    kind = str(shot.get("shot_type") or "medium").strip()
    return (kind not in OBJECT_SHOTS and direction.aim(shot) != "camera"
            and not _TO_CAMERA.search(str(shot.get("action") or "")))


def place_text(scene, shot):
    """'small kitchen with green tiles, early morning' - the shot's own Background replaces the scene's location."""
    return ", ".join(x for x in (direction.location(scene, shot), str(scene.get("time_of_day") or "").strip().rstrip(".")) if x)


def staging(project, shot):
    """Extra sentences for a VIDEO prompt of a widescreen project ([] for 9:16 and 1:1)."""
    if not widescreen(project):
        return []
    kind = str(shot.get("shot_type") or "medium").strip()
    out = [FRAME_SENTENCES[kind]] if kind in FRAME_SENTENCES else []
    return out + ([CANDID_SENTENCE] if candid(shot) else [])


def subject_text(character):
    """'Jordan Lee is a woman in her thirties, oval face, …' (one sentence, no trailing stop)."""
    look = str(character.get("look") or "").strip().rstrip(".")
    who = character.get("age") or "an adult"
    return "%s is %s%s" % (character.get("name") or "A person", who, (", " + look) if look else "")


def subjects(shot, cast):
    """Sentences describing every cast member visible in the shot."""
    return [subject_text(cast[c]) for c in shot.get("characters") or [] if c in cast]


def voice_text(character):
    """'warm, low, unhurried' - how a character sounds, for: says in a <…> voice."""
    desc = re.sub(r"\s+", " ", str(character.get("voice_desc") or "")).strip().rstrip(".")
    desc = re.sub(r"\s*\bvoice$", "", desc, flags=re.I).strip(" ,")
    if desc:
        return desc
    parts = [_PITCH.get(((character.get("voice") or {}).get("pitch") or "")), _GENDER.get(character.get("gender"))]
    parts = [p for p in parts if p]
    return ("natural " + " ".join(parts)) if parts else "natural, clear"


def _quote(line):
    """The spoken words in quotation marks: "…" - or 「…」 for Japanese / Chinese text."""
    return ("「%s」" if speech.has_cjk(line) else '"%s"') % line


def dialogue_lines(shot, cast, language=None):
    """([sentences], someone_on_screen_speaks). A cast member who is not in the shot's
    "characters" speaks off screen, like the narrator, so no lip-sync is asked for them.
    language: the project's dialogue language; anything but English is named in the sentence."""
    out, on_screen = [], False
    lang = "" if language in (None, "", "English") else " in natural %s," % language
    visible = shot.get("characters") or []
    for d in shot.get("dialogue") or []:
        line = re.sub(r"\s+", " ", str(d.get("line") or "")).strip().strip('"“”')
        if not line:
            continue
        who = d.get("speaker")
        if who in cast:
            v = voice_text(cast[who])
            off = "" if who in visible else " off screen"
            out.append('%s says%s%s in %s %s voice: %s' % (cast[who]["name"], off, lang, _article(v), v, _quote(line)))
            on_screen = on_screen or who in visible
        else:
            out.append('A narrator says off screen%s in a calm, clear storytelling voice: %s' % (lang, _quote(line)))
    return out, on_screen


def wants_music(shot):
    return bool(_MUSIC.search(str(shot.get("sound") or "")))


def build_video_prompt(project, shot, cast=None):
    """The ready-to-send video prompt for one shot.

    project: the project dict (scenes are searched for the shot to get its location).
    shot:    the shot card dict.
    cast:    {cast id: character}; when None the saved Cast is loaded.
    """
    if cast is None:
        from lib import cast as cast_mod
        cast = cast_mod.by_id()
    scene = find_scene(project, shot)
    cast = wardrobe.dress(cast, scene, shot)                 # the outfit of this scene / shot goes into each look
    parts = [STYLE_LEAD] if STYLE_LEAD else []
    parts += [_sentence(s) for s in subjects(shot, cast)]
    parts += direction.performance(shot, cast)               # expression + eyeline, right after the people
    parts.append(_sentence(shot.get("action")))
    parts.append(direction.others(shot))
    shot_type = str(shot.get("shot_type") or "medium").strip()
    move = str(shot.get("camera_move") or "static").strip()
    camera = CAMERA_PHRASES.get(move, "%s camera move" % move)
    parts.append("%s shot, %s." % (shot_type[:1].upper() + shot_type[1:], camera))
    parts += staging(project, shot)                          # widescreen projects: how much of the scene, nobody poses
    if shot.get("lighting"):
        parts.append("Lighting: %s." % str(shot["lighting"]).strip().rstrip("."))
    place = place_text(scene, shot)
    if place:
        parts.append("Location: %s." % place)
    lines, on_screen = dialogue_lines(shot, cast, speech.language(project))
    parts += lines
    sound = str(shot.get("sound") or "").strip().rstrip(".")
    if sound:
        parts.append("Sound: %s." % sound)
    if on_screen:
        parts.append("Natural lip movement matched to the words.")
        if direction.directed(shot):
            parts.append(direction.EXPRESSIVE)
    elif lines:
        parts.append("Voice-over only, nobody on screen is speaking.")
    else:
        parts.append("Nobody speaks.")
    if not wants_music(shot):
        parts.append("No music.")
    return " ".join(p for p in parts if p)


def build_still_prompt(project, shot, cast=None):
    """The Z-Image prompt for a storyboard preview still of one shot."""
    if cast is None:
        from lib import cast as cast_mod
        cast = cast_mod.by_id()
    scene = find_scene(project, shot)
    cast = wardrobe.dress(cast, scene, shot)
    shot_type = str(shot.get("shot_type") or "medium").strip()
    if widescreen(project):
        return _wide_still(scene, shot, cast, shot_type)
    parts = ["Photorealistic cinematic film still, %s shot." % shot_type]
    parts += [_sentence(s) for s in subjects(shot, cast)]
    parts += direction.performance(shot, cast)
    parts.append(_sentence(shot.get("action")))
    parts.append(direction.others(shot))
    if shot.get("lighting"):
        parts.append("Lighting: %s." % str(shot["lighting"]).strip().rstrip("."))
    place = place_text(scene, shot)
    if place:
        parts.append("Location: %s." % place)
    parts.append("Natural skin texture, shallow depth of field, 35mm film look, a single frame from a movie, "
                 "no text, no captions, no watermark.")
    return " ".join(p for p in parts if p)


def _wide_still(scene, shot, cast, shot_type):
    """The still of a 16:9 project: a film frame. The place and the action come first, then who is in it."""
    parts = ["Cinematic widescreen film still, 35mm anamorphic look, %s." % STILL_FRAMING.get(shot_type, "%s shot" % shot_type)]
    place = place_text(scene, shot)
    if place:
        parts.append("Location: %s." % place)
    parts.append(_sentence(shot.get("action")))
    parts.append(direction.others(shot))
    parts += [_sentence(s) for s in subjects(shot, cast)]
    parts += direction.performance(shot, cast)               # the face is never left blank when the card says how it looks
    if shot.get("lighting"):
        parts.append("Lighting: %s." % str(shot["lighting"]).strip().rstrip("."))
    if shot_type in OBJECT_SHOTS:
        parts.append("Natural depth, a single frame from a movie, no text, no captions, no watermark.")
    else:
        parts.append("%s%s. Natural skin texture, a single frame from a movie, no text, no captions, no watermark."
                     % (WIDE_SCENE, (", " + WIDE_CANDID) if candid(shot) else ""))
    return " ".join(p for p in parts if p)
