"""wardrobe.py — what a character wears in a shot.

A character has a `look` (face, hair, body - what never changes) and an optional usual `outfit`.
A scene can have a `wardrobe` text, and a single shot can override it. Whoever is most specific wins:

    shot wardrobe  >  scene wardrobe  >  the character's usual outfit  >  nothing extra

The wardrobe text is either one outfit for everybody in the shot ("loose grey jacket"), or one per
person, separated by ; or new lines:   "Alex: loose grey jacket; Sam: a navy suit".
A part without a name applies to everyone who has no part of their own.

dress(cast, scene, shot) returns a copy of the cast in which each `look` already ends with
", wearing <outfit>" - so every prompt builder (stills, prose video prompt, H3 structured prompt)
picks it up without knowing about wardrobes. A character with no outfit and no wardrobe is returned
unchanged, so prompts of older projects stay exactly as they were.
Note: clothing written inside an old character's Look stays there until the user moves it to
"Usual outfit" on the Cast screen; only then can a scene replace it.
"""
import re

from lib import safety

MAX = 200
_LEAD = re.compile(r"^(wearing|dressed in|wears|in)\s+", re.I)


def clean(text):
    return safety.clean(text, MAX)


def phrase(outfit):
    """'Wearing a red coat.' -> 'wearing a red coat' ('' when there is nothing)."""
    t = clean(outfit).rstrip(". ")
    t = _LEAD.sub("", t)
    return ("wearing " + t) if t else ""


def join(look, outfit):
    """A look with the outfit added: 'oval face, dark hair, wearing loose grey jacket'."""
    look, worn = str(look or "").strip().rstrip("."), phrase(outfit)
    return ", ".join(x for x in (look, worn) if x)


def pick(text, character):
    """The part of a wardrobe text that is meant for this character ('' = none)."""
    name = str(character.get("name") or "").strip().lower()
    names = {name, name.split(" ")[0]} - {""}
    everyone = ""
    for part in re.split(r"[;\n]+", str(text or "")):
        who, colon, what = part.partition(":")
        if colon and who.strip().lower() in names:
            return clean(what)
        if not colon and part.strip() and not everyone:
            everyone = clean(part)
    return everyone


def outfit_for(character, scene, shot):
    """(outfit text, True when it comes from the scene or the shot instead of the character)."""
    for holder in (shot, scene):
        got = pick((holder or {}).get("wardrobe"), character)
        if got:
            return got, True
    return clean(character.get("outfit")), False


def dress(cast, scene, shot):
    """{cast id: character} with the outfit of THIS shot written into each look. Never changes `cast`."""
    out = {}
    for cid, c in cast.items():
        outfit, changed = outfit_for(c, scene, shot)
        if outfit:
            c = dict(c, look=join(c.get("look"), outfit), wardrobe_changed=changed)
        out[cid] = c
    return out
