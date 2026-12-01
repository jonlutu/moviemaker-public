"""h3_polish.py — "Structured + polish (local model)": the fast local model refines the wording
of a rule-based H3 prompt WITHOUT changing its skeleton.

polish(project, shot, rule_prompt, plan) -> (text, note)
    text  the polished prompt, or the rule-based one when the model is busy / down / broke a rule
    note  "" when polished, otherwise why the rule-based prompt is used (shown on the card)

What must stay exactly as it was (checked by h3_prompt.same_skeleton and h3_prompt.check):
the section names and their order, the first-frame line, every <d>[Language] …</d> block, every
<Picture N> / <Audio N> / <Subject N> tag, every (S1) speaker id, and "N/A" music.
"""
from lib import h3_prompt, llm, safety

SYSTEM = (
    "You improve prompts for the MiniMax H3 video model. You get a prompt that already has the official "
    "structure. Your job: make the DESCRIPTION richer and more filmable, and change nothing else.\n"
    "What to rewrite:\n"
    "- the action sentences after [Shot 1]: turn them into 3 to 5 concrete sentences - the starting pose, the "
    "movement beat by beat, the facial expression, what the background and the light look like, and what the "
    "speaker does just before and just after speaking (lips closed again at the end). Small natural motion only;\n"
    "- overall_soundscape: 2 to 4 sentences of ambience and physical sounds tied to what happens, never dialogue.\n"
    "What must stay EXACTLY as it is, character for character:\n"
    "- every section name and their order, the blank lines and line breaks, and the very first line;\n"
    "- every <d>[Language] ...</d> block with its language tag and its words in their own language (never translate "
    "them), every <Picture N>, <Audio N>, <Subject N> tag and every (S1) speaker id;\n"
    "- the lines under subject_definitions and retention_analysis, each character's look and clothing words, "
    "and the camera sentence;\n"
    "- non_diegetic_music (N/A stays N/A).\n"
    "Do not invent new people, props, text on screen or music. Everybody is an adult. "
    "No commentary, no markdown, no quotes: answer with the improved prompt only."
)


START, END = "<<<PROMPT", "PROMPT>>>"


def polish(project, shot, rule_prompt, plan):
    user = ("Film: %s (%s, %s mood). Shot length: %s seconds.\nImprove the prompt between the markers and answer with "
            "the improved prompt only (no markers, no heading, nothing before or after it).\n\n%s\n%s\n%s" % (
                project.get("title") or "", project.get("genre") or "", project.get("mood") or "",
                shot.get("duration_s"), START, rule_prompt, END))
    try:
        answer = llm.quick(SYSTEM, user, temperature=0.5, max_tokens=2200)
    except llm.LLMError as e:
        return rule_prompt, "the local model was not available (%s), so the rule-based prompt is used" % str(e)[:80]
    text = tidy(answer)
    problems = []
    if text.split("\n", 1)[0].strip() != rule_prompt.split("\n", 1)[0].strip() and plan.get("mode") != "text":
        problems.append("it did not start with the same first line")          # catches echoed instructions and chatter
    if not text.startswith(rule_prompt.split(":", 1)[0]) and plan.get("mode") == "text":
        problems.append("it did not start with the first section")
    problems += h3_prompt.same_skeleton(rule_prompt, text) + h3_prompt.check(text, plan)
    if len(text) > 2.5 * len(rule_prompt) + 400:
        problems.append("it became far too long")
    if safety.check(text):
        problems.append("it described a minor")
    if problems:
        return rule_prompt, "the local model's rewrite was dropped (%s), so the rule-based prompt is used" % problems[0]
    if text.strip() == rule_prompt.strip():
        return rule_prompt, "the local model left the wording as it was"
    return text, ""


def tidy(answer):
    """Strip what a model may wrap around its answer: thinking, code fences, our markers, stray quotes."""
    t = llm.strip_thinking(answer).strip()
    if START in t:
        t = t.split(START, 1)[1]
    if END in t:
        t = t.split(END, 1)[0]
    t = t.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    return t.strip().strip('"').strip()
