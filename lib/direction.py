"""direction.py — directing a shot: four optional texts on a shot card that every prompt picks up.

    talking_to   who the speaker talks to: "the camera", "the person on the phone", "her mother", "her own reflection" …
    expression   the face: "cold stare", "raised eyebrow", "a thin, polite, terrifying smile" …
    others       what the other people and the background are doing
    background   the place for THIS shot only; when set it replaces the scene's location wording

The eyeline follows talking_to:
    the camera / the lens / the audience   -> looks straight into the lens and speaks to the audience (an aside)
    the phone, herself, her own reflection -> talks to that; does not look at the camera
    anybody else                           -> faces that person and speaks to them, not to the camera
An empty field adds nothing, so cards without them give exactly the prompts they gave before.
Used by lib/video_prompt.py (still + prose video prompt) and lib/h3_prompt.py (H3 structured prompt).
"""
import re

from lib import safety

FIELDS = {"talking_to": 80, "expression": 160, "others": 300, "background": 200}     # field -> longest text
_CAMERA = re.compile(r"\b(camera|lens|audience|viewers?)\b", re.I)
_AWAY = re.compile(r"\b(phone|call|caller|herself|himself|themselves|themself|myself|reflection|mirror|nobody|no one)\b", re.I)
EXPRESSIVE = "Expressive face, natural mouth movement while speaking."


def clean(raw):
    """The four fields of a raw shot dict as tidy one-line texts ("" when not given)."""
    return {k: safety.clean(raw.get(k), n) for k, n in FIELDS.items()}


def texts(shot):
    """The four texts of a shot, for the safety check."""
    return [shot.get(k) or "" for k in FIELDS]


def _text(shot, key):
    return re.sub(r"\s+", " ", str(shot.get(key) or "")).strip().rstrip(". ")


def aim(shot):
    """Where the speaker looks: "camera", "away" (phone, mirror, herself), "person" - or "" when the card does not say."""
    who = _text(shot, "talking_to")
    if not who:
        return ""
    return "camera" if _CAMERA.search(who) else "away" if _AWAY.search(who) else "person"


def lead(shot, cast):
    """The character the direction is about: the first speaker who is on screen, else the first cast member on screen."""
    visible = [c for c in shot.get("characters") or [] if c in cast]
    for d in shot.get("dialogue") or []:
        if d.get("speaker") in visible and str(d.get("line") or "").strip():
            return cast[d["speaker"]]
    return cast[visible[0]] if visible else None


def performance(shot, cast):
    """Sentences that belong right after the description of the people: the expression, then the eyeline."""
    who, out = lead(shot, cast), []
    face, to = _text(shot, "expression"), _text(shot, "talking_to")
    if face:
        out.append("%s: %s." % ("%s's expression" % who["name"] if who else "Expression", face))
    if to and who:                                   # an off-screen voice has no eyeline
        kind = aim(shot)
        if kind == "camera":
            out.append("%s looks straight into the lens and speaks to the audience." % who["name"])
        elif kind == "away":
            out.append("%s is talking to %s and does not look at the camera." % (who["name"], to))
        else:
            out.append("%s faces %s and speaks to them, not to the camera." % (who["name"], to))
    return out


def others(shot):
    """One sentence about the other people and the background action ('' when the card has none)."""
    t = _text(shot, "others")
    return ("Meanwhile, %s." % t) if t else ""


def location(scene, shot):
    """The place wording of a shot: its own background when written, else the scene's location."""
    return str(shot.get("background") or "").strip().rstrip(".") or str(scene.get("location") or "").strip().rstrip(".")


def directed(shot):
    """True when the card says how the speaker performs (expression or who they talk to)."""
    return bool(_text(shot, "expression") or _text(shot, "talking_to"))
