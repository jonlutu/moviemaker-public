"""text_ai.py — ✨ Enhance and 🎲 Surprise for the free-text boxes of a project
(title, story, scene fields, shot action / sound / dialogue line / subtitle), using the fast local model.
For "subtitle", ✨ means: translate the spoken line (sent as "text") into English for the screen.

assist(body): body = {"kind": "enhance"|"surprise", "field": one of FIELDS, "text": current text,
                      "project": id, "scene": scene id?, "shot": shot id?, "speaker": cast id?}
Returns {"ok": True, "text": "..."} or {"ok": False, "error": "..."}.
To support a new text box: add one entry to FIELDS.
"""
from lib import cast, llm, projects, safety, speech

# field -> (max characters, what a good answer looks like)
FIELDS = {
    "title": (80, "a film title of 1 to 5 words, no quotes, no subtitle"),
    "story": (1500, "the story of a short film in 3 to 6 plain sentences: who, where, what they want, what "
                    "happens, how it ends. Small enough to film in the given length. Use the cast names"),
    "heading": (80, "a screenplay scene heading like INT. KITCHEN - MORNING"),
    "location": (200, "one phrase describing the place concretely (materials, colours, size, weather), "
                      "reusable word for word in every shot of the scene"),
    "time_of_day": (40, "a time of day in 1 to 3 words, e.g. early morning"),
    "summary": (300, "one sentence saying what happens in this scene"),
    "action": (600, "1 or 2 present-tense sentences of concrete blocking for ONE continuous action: who is "
                    "where, doing what, looking at what, using the character names. No camera or lighting words"),
    "wardrobe": (200, "what the people wear here, as one short phrase of clothing only (garments, colours, fabric), "
                      "e.g. loose grey jacket and bare feet. No faces, no hair, no actions"),
    "sound": (200, "the ambient sounds and effects of this shot in a few words, no music unless needed"),
    "line": (300, "one natural spoken line of at most 12 words, as the character would really say it, "
                  "without quotes or the speaker's name"),
    "talking_to": (80, "who the speaker of this shot talks to, in 2 to 5 words: the camera (an aside to the audience), the "
                       "person on the phone, herself, her own reflection, or one person who is in the scene (her mother, a friend)"),
    "expression": (160, "the speaker's facial expression and small body language in this shot as one short phrase, vivid and "
                        "specific, fitting the personality and the line, e.g. a thin, polite, terrifying smile. Never blank or neutral"),
    "others": (300, "what the OTHER people and the background are doing during this shot, as one short phrase or two "
                    "joined by a semicolon, e.g. her mother keeps cooking and does not turn around; a train passes outside"),
    "background": (200, "one phrase describing what is behind and around the people in THIS shot concretely (place, objects, "
                        "colours, depth), used instead of the scene's location"),
    "subtitle": (300, "the English subtitle for that line: what it means, in natural spoken English, short enough to "
                      "read on screen, same tone. One line, no quotes, no speaker's name, no notes"),
}
_SYS = ("You help write short photorealistic films in a private, local studio. Every person in the film is a "
        "fictional adult. You answer with only the requested text: plain text, no labels, no quotes, no "
        "markdown, no commentary.")


def _context(p, scene, shot, speaker):
    known = cast.by_id()
    members = [known[c] for c in p.get("cast") or [] if c in known]
    lines = ["FILM: %s. Genre: %s. Mood: %s. Length: %d seconds." % (
        p.get("title"), p.get("genre"), p.get("mood"), p.get("target_s"))]
    if p.get("story"):
        lines.append("STORY: %s" % p["story"][:1500])
    if members:
        lines.append("CAST: " + "; ".join("%s (%s; %s)" % (c["name"], c.get("age"),
                                                          (c.get("personality") or "")[:160]) for c in members))
    if scene:
        lines.append("SCENE: %s - %s, %s. %s" % (scene.get("heading"), scene.get("location"),
                                                scene.get("time_of_day"), scene.get("summary")))
    if shot:
        names = [known[c]["name"] for c in shot.get("characters") or [] if c in known]
        lines.append("SHOT (%d s, %s): %s%s" % (shot.get("duration_s") or 5, shot.get("shot_type"),
                                              shot.get("action") or "(not written yet)",
                                              (" On screen: " + ", ".join(names)) if names else ""))
        said = " / ".join((d.get("subtitle") or d.get("line") or "") for d in shot.get("dialogue") or [])
        if said:
            lines.append("SAID IN THIS SHOT: %s" % said[:300])
    if speaker in known:
        lines.append("SPEAKER: %s - %s" % (known[speaker]["name"], known[speaker].get("personality") or ""))
    elif speaker == "narrator":
        lines.append("SPEAKER: the narrator (voice-over)")
    return "\n".join(lines)


def assist(body):
    kind, field = body.get("kind"), body.get("field")
    if kind not in ("enhance", "surprise") or field not in FIELDS:
        return {"ok": False, "error": "unknown helper"}
    limit, good = FIELDS[field]
    text = safety.clean_multiline(body.get("text"), 6000)
    err = safety.check(text)
    if err:
        return {"ok": False, "error": err}
    if kind == "enhance" and not text:
        return {"ok": False, "error": "write a few words first (or use 🎲 Surprise)"}
    p = projects.load(body.get("project") or "")
    if p is None:
        return {"ok": False, "error": "no such project"}
    scene = next((sc for sc in p["scenes"] if sc["id"] == body.get("scene")), None)
    shot = next((s for s in projects.all_shots(p) if s["id"] == body.get("shot")), None)
    if shot and not scene:
        scene = next(sc for sc in p["scenes"] if shot in sc["shots"])
    if field == "story":
        p = dict(p, story="")                    # the story box itself is the thing being written
    lang = speech.language(p)
    if field == "line" and lang != "English":    # the characters of this movie speak another language
        good = ("one natural spoken line in everyday %s, in that language's own writing (never romanised, never English), "
                "of at most %s, as the character would really say it, without quotes or the speaker's name"
                % (lang, speech.limit_text(lang)))
    ctx = _context(p, scene, shot, body.get("speaker"))
    if field == "subtitle":                      # ✨ on a subtitle box = translate the line above it
        if kind != "enhance":
            return {"ok": False, "error": "unknown helper"}
        ask = ("Translate the spoken line below into English for an on-screen subtitle. Keep the meaning, the tone "
               "and the humour; do not add or explain anything. If it already is English, tidy it only.\n\n"
               "SPOKEN LINE (%s): %s\n\nWrite %s." % (lang, text, good))
    elif kind == "enhance":
        ask = ("Improve the draft below. Keep every fact and the meaning; make it clearer, more concrete and "
               "more filmable. Never change who the people are.\n\nDRAFT: %s\n\nWrite %s." % (text, good))
    else:
        ask = "Invent something fresh that fits everything above%s.\n\nWrite %s." % (
            (" and is different from this: " + text[:300]) if text else "", good)
    try:
        raw = llm.quick(_SYS, ctx + "\n\n" + ask,
                        temperature=0.3 if field == "subtitle" else 0.7 if kind == "enhance" else 1.0,
                        max_tokens=900 if field == "story" else 400)
    except llm.LLMError as e:
        return {"ok": False, "error": "local model unavailable: %s" % e}
    out = llm.one_paragraph(raw, limit)
    if field in ("title", "time_of_day", "heading", "talking_to", "expression", "others"):
        out = out.rstrip(".")
    if not out:
        return {"ok": False, "error": "the model sent back nothing - try again"}
    if safety.check(out):
        return {"ok": False, "error": "the result described a minor, so it was dropped - try again"}
    return {"ok": True, "field": field, "text": out}
