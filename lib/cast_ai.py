"""cast_ai.py — ✨ Enhance and 🎲 Surprise for the Cast form (fast local model).

enhance(): rewrite one field (look / personality / voice_desc) keeping every fact.
surprise(): invent one field, or (field="all") a whole random adult character.
When the model is busy, Surprise falls back to a small built-in list.
"""
import random

from lib import cast, llm, safety

FIELDS = {"look": 600, "outfit": 200, "personality": 400, "voice_desc": 120}       # field -> max characters

_SYS = ("You write character descriptions for a private, local movie-making studio. Every character is an "
        "ADULT. You answer with only the requested description: plain text, no title, no labels, no quotes, "
        "no markdown, no commentary.")
_ENHANCE = {
    "look": ("Rewrite the note below into a concrete, vivid description of how this character looks, for a "
             "realistic portrait. Cover face shape, skin tone and texture, eyes, hair colour and cut, outfit, "
             "accessories and overall style. 1 to 3 sentences, under 80 words, comma-rich and visual. Keep EVERY "
             "fact in the note (ethnicity, gender, age, hair, clothing, etc.) exactly - add detail, never "
             "contradict or drop anything. Do not mention the name. Do not describe personality."),
    "outfit": ("Rewrite the note below into one short phrase describing the clothes this character usually wears: "
               "garments, colours, fabric, shoes or one accessory. Clothing only - no face, hair or body, no sentence, "
               "under 25 words. Keep what the note says."),
    "personality": ("Rewrite the note below into 1 to 2 sentences describing this character's personality: core "
                    "traits, how they speak, and a mannerism or two. Keep EVERY trait in the note - add detail, "
                    "never contradict it. Do not describe their looks."),
    "voice_desc": ("Rewrite the note below into 3 to 6 words describing how this character's speaking voice "
                   "sounds (tone, pitch, pace), as adjectives separated by commas, for example: warm, low, "
                   "unhurried. No sentence, no full stop. Keep what the note says."),
}
_INVENT = {
    "look": ("1 to 3 vivid sentences, under 80 words: face shape, skin tone and texture, eyes, hair colour and "
             "cut, outfit, accessories and overall style. Fit the known details; never contradict them."),
    "outfit": ("one short phrase, under 25 words: the clothes they usually wear (garments, colours, fabric, shoes or "
               "one accessory). Clothing only - no face, hair or body."),
    "personality": "1 to 2 sentences: core traits, how they speak, and a mannerism or two. Fit the known details.",
    "voice_desc": ("3 to 6 words describing how their speaking voice sounds (tone, pitch, pace), adjectives "
                   "separated by commas, for example: bright, quick, a little raspy. No sentence."),
}
_GENRES = ["noir", "romance", "sci-fi", "thriller", "comedy", "drama", "fantasy", "western", "heist",
           "slice of life", "mystery", "road movie", "sports", "musical", "period piece"]

# built-in fallback when the local model is unavailable (adults only)
_FB_NAMES = {"woman": ["Jordan Lee", "Ines Duarte", "Hana Seo", "Clara Voss", "Amara Okafor", "Lucia Ferro"],
             "man": ["Theo Marsh", "Daniel Kwon", "Rafael Ortega", "Kofi Mensah", "Elias Brandt", "Jonah Reyes"],
             "person": ["Rowan Ellis", "Sasha Lind", "Kai Morrow", "Avery Stone"]}
_FB_LOOKS_BY = {"woman": (0, 2, 4), "man": (1, 3), "person": (0, 1, 2, 3, 4)}
_FB_LOOKS = [
    "oval face with high cheekbones, warm olive skin with a few freckles, deep brown eyes, shoulder-length wavy "
    "dark hair, olive field jacket over a cream knit sweater, small silver hoop earrings, relaxed outdoorsy style",
    "square jaw with light stubble, medium brown skin with natural texture, steady hazel eyes, short textured "
    "black hair with a fade, charcoal overcoat over a navy turtleneck, understated city style",
    "heart-shaped face, fair skin with rosy cheeks, bright grey-green eyes, cropped platinum pixie cut, oversized "
    "vintage denim jacket, thin gold chain necklace, playful retro style",
    "long angular face, deep brown skin with a soft sheen, dark almond eyes, close-cropped natural hair with a "
    "neat line-up, crisp white shirt under a tan linen blazer, tortoiseshell glasses, smart minimalist style",
    "round face with dimples, golden tan skin, dark brown eyes, glossy black hair in a low bun, burgundy wrap "
    "blouse, small pearl studs, warm polished style"]
_FB_PERS = [
    "Dry humour and quietly confident; speaks in short, measured sentences and raises one eyebrow when amused.",
    "Warm and talkative, quick to laugh; tucks hair behind an ear when thinking and leans in when listening.",
    "Calm and observant, a little guarded; answers questions with questions and rarely raises their voice.",
    "Restless and curious, full of ideas; talks fast, gestures with both hands, drums fingers on tables.",
    "Gentle but stubborn; chooses words carefully, smiles with the eyes, folds arms when unconvinced."]
_FB_OUTFITS = ["olive field jacket over a cream knit sweater, dark jeans, worn leather boots",
               "charcoal overcoat over a navy turtleneck, grey wool trousers",
               "oversized vintage denim jacket, white t-shirt, black jeans, canvas sneakers",
               "crisp white shirt under a tan linen blazer, dark chinos",
               "burgundy wrap blouse, high-waisted black trousers, small pearl studs"]
_FB_VOICE = ["warm, low, unhurried", "bright, quick, a little breathless", "soft, dry, deliberate",
             "gravelly, calm, slow", "clear, steady, friendly"]


def _who(body):
    """(age text, error) from the form's gender + age."""
    text = cast.age_text(body.get("gender") or "", body.get("age") or "")
    return (text, None) if text else (None, "pick who they are and an adult age range first")


def enhance(body):
    field = body.get("field")
    if field not in FIELDS:
        return {"ok": False, "error": "unknown field"}
    who, err = _who(body)
    if err:
        return {"ok": False, "error": err}
    note = safety.clean(body.get("text"), 600)
    name = safety.clean(body.get("name"), 60)
    other = safety.clean(body.get("other"), 800)
    err = safety.check(note, name, other)
    if err:
        return {"ok": False, "error": err}
    if not note:
        return {"ok": False, "error": "write a short note first (or use 🎲 Surprise)"}
    user = "The character is %s - an adult (18+).%s%s\n\nNote: %s\n\n%s Return ONLY the description." % (
        who, (" Name: %s." % name) if name else "",
        (" Other details (for consistency only): %s" % other) if other else "", note, _ENHANCE[field])
    try:
        out = llm.one_paragraph(llm.quick(_SYS, user, temperature=0.7), FIELDS[field])
    except llm.LLMError as e:
        return {"ok": False, "error": "local model unavailable: %s" % e}
    if not out:
        return {"ok": False, "error": "the model sent back nothing - try again"}
    if safety.check(out):
        return {"ok": False, "error": "the result described a minor, so it was dropped - try again"}
    return {"ok": True, "field": field, "text": out.rstrip(".") if field == "voice_desc" else out}


def _fallback(field, gender, rnd):
    if field == "look":
        return _FB_LOOKS[rnd.choice(_FB_LOOKS_BY[gender])]
    if field == "outfit":
        return rnd.choice(_FB_OUTFITS)
    return rnd.choice(_FB_PERS if field == "personality" else _FB_VOICE)


def surprise(body):
    """field = look | personality | voice_desc -> just that field; field = all -> a whole character."""
    field = body.get("field") or "all"
    rnd = random.Random()
    if field == "all":
        return _random_character(rnd)
    if field not in FIELDS:
        return {"ok": False, "error": "unknown field"}
    who, err = _who(body)
    if err:
        return {"ok": False, "error": err}
    known = " ".join(safety.clean(body.get(k), 800) for k in ("name", "other")).strip()
    err = safety.check(known)
    if err:
        return {"ok": False, "error": err}
    user = ("The character is %s - an adult (18+).%s Genre flavour: %s.\n\nInvent a fresh, specific %s for them. "
            "%s Return ONLY the description." % (
                who, (" Known details: %s." % known) if known else "", rnd.choice(_GENRES),
                {"look": "look", "outfit": "usual outfit", "personality": "personality", "voice_desc": "speaking voice"}[field],
                _INVENT[field]))
    try:
        out = llm.one_paragraph(llm.quick(_SYS, user, temperature=1.0), FIELDS[field])
        if not out or safety.check(out):
            raise llm.LLMError("unusable")
        return {"ok": True, "field": field, "source": "llm",
                "text": out.rstrip(".") if field == "voice_desc" else out}
    except llm.LLMError:
        return {"ok": True, "field": field, "source": "builtin",
                "text": _fallback(field, body.get("gender"), rnd)}


def _random_character(rnd):
    gender = rnd.choice(["woman", "man", "woman", "man", "person"])
    age = rnd.choice(list(cast.AGES))
    user = ("Invent one original, memorable movie character. Genre flavour: %s. They are a %s, an adult %s. Vary "
            "ethnicity, build, and style - avoid cliches.%s\nJSON keys:\n"
            ' "name": first and last name; first name starts with "%s" (avoid overused names like Elara, Vance, '
            'Thorne, Kael),\n'
            ' "look": 1-3 vivid sentences, under 70 words: face shape, skin tone and texture, eyes, hair colour '
            'and cut, outfit, accessories, overall style (no name, no personality),\n'
            ' "personality": 1-2 sentences: traits, how they speak, a mannerism,\n'
            ' "voice_desc": 3-6 words on how their voice sounds, e.g. "warm, low, unhurried",\n'
            ' "style": one of %s (photoreal is usually best).\n'
            % (rnd.choice(_GENRES), cast.GENDERS[gender][0], cast.AGES[age][0],
               " Gender-neutral: write about them with they/them, never she/he." if gender == "person" else "",
               rnd.choice("ABCDEFGHIJKLMNOPRSTVWYZ"), ", ".join(cast.STYLES)))
    item, source = None, "llm"
    try:
        d, _err = llm.extract_json(llm.quick(
            "You invent original adult characters for a private, local movie-making studio. Every character is "
            "an ADULT (at least early twenties). Answer with JSON only, no markdown, no commentary.",
            user, temperature=1.0, max_tokens=1200))
        if d:
            name = safety.clean(d.get("name"), 60)
            look = llm.one_paragraph(str(d.get("look") or ""), 600)
            pers = llm.one_paragraph(str(d.get("personality") or ""), 400)
            vdesc = llm.one_paragraph(str(d.get("voice_desc") or ""), 120).rstrip(".")
            style = d.get("style") if d.get("style") in cast.STYLES else cast.DEFAULT_STYLE
            if rnd.random() < 0.6:
                style = cast.DEFAULT_STYLE        # photoreal most of the time: it animates best in video
            if name and look and pers and not safety.check(name, look, pers, vdesc):
                item = {"name": name, "look": look, "personality": pers, "voice_desc": vdesc, "style": style}
    except llm.LLMError:
        item = None
    if not item:
        source = "builtin"
        item = {"name": rnd.choice(_FB_NAMES[gender]), "look": _fallback("look", gender, rnd),
                "personality": rnd.choice(_FB_PERS), "voice_desc": rnd.choice(_FB_VOICE),
                "style": cast.DEFAULT_STYLE}
    item.update({"gender": gender, "age": age, "voice": cast.pick_voice(gender)})
    return {"ok": True, "field": "all", "item": item, "source": source}
