"""speech.py — how much talking fits into a shot, and which language a movie is spoken in.

English-like text is counted in words (config.WORDS_PER_SECOND). Text written without spaces -
Japanese, Chinese, Korean - is counted in characters (config.CHARS_PER_SECOND); punctuation is free.
The text itself decides which way it is counted, so a Japanese line is measured right in any project.

    language(project)       "English", "Japanese", … (config.LANGUAGES; old projects = English)
    has_cjk(text)           True when the text has Japanese / Chinese / Korean characters
    measure(lines)          (count, "words" | "characters", how many fit into one second)
    room(seconds, rate)     how many words / characters fit into a shot
    seconds_needed(lines)   whole seconds needed to say the lines
    limit_text(language)    the sentence that tells a model how long a line may be
"""
import math
import re

import config

# kana, kanji (incl. extension A), half-width kana, hangul
_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿ｦ-ﾟ가-힯]")
_CJK_PUNCT = re.compile(r"[　-〿＀-･]")           # 、。「」 and full-width ！？ …
CHARACTER_LANGUAGES = ("Japanese", "Chinese", "Korean")           # written lines are planned in characters


def language(project):
    lang = (project or {}).get("language")
    return lang if lang in config.LANGUAGES else config.DEFAULT_LANGUAGE


def has_cjk(text):
    return bool(_CJK.search(str(text or "")))


def measure(lines):
    """(count, unit, per_second) for spoken lines (a list of strings)."""
    lines = [str(x or "") for x in lines]
    chars = sum(len(_CJK.findall(x)) for x in lines)
    if not chars:
        return sum(len(x.split()) for x in lines), "words", config.WORDS_PER_SECOND
    words = sum(1 for x in lines for w in _CJK_PUNCT.sub(" ", _CJK.sub(" ", x)).split() if re.search(r"\w", w))
    # a few Latin words inside a Japanese line ("OK", a name) count as much as the time they take
    return chars + int(round(words * config.CHARS_PER_SECOND / config.WORDS_PER_SECOND)), "characters", config.CHARS_PER_SECOND


def room(duration_s, per_second):
    return int(duration_s * per_second + 0.5)


def seconds_needed(lines):
    count, _unit, rate = measure(lines)
    return int(math.ceil(count / rate))


def fits(lines, duration_s):
    count, _unit, rate = measure(lines)
    return count <= room(duration_s, rate)


def limit_text(lang):
    """'12 words' or '30 characters' per 5 seconds, for the instructions a model gets."""
    if lang in CHARACTER_LANGUAGES:
        return "%d characters" % room(5, config.CHARS_PER_SECOND)
    return "%d words" % room(5, config.WORDS_PER_SECOND)
