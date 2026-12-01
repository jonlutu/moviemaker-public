"""safety.py — the adults-only rule, applied on the server to every text that can reach
an image or video prompt (cast fields, story, scene and shot card text, model output).

All Movie Maker characters are fictional adults. Any text that describes a minor is refused.
"""
import re

MINOR_ERROR = "Movie Maker characters must be adults (18+) - remove words that describe a minor"

# Same list as the original Studio Cast screen (studio_movie.py), plus a few plain words.
_MINOR = re.compile(
    r"\b(child|children|childlike|kid|kids|kiddo|teen|teens|teenage|teenaged|teenager|teenagers|underage|"
    r"under-age|schoolgirl|schoolboy|schoolchild|school\s*uniform|loli|lolita|shota|preteen|"
    r"pre-teen|tween|toddler|infant|juvenile|adolescent|"
    r"little\s+(girl|boy)|young\s+(girl|boy)|middle\s*schooler|high\s*schooler|"
    r"high\s*school\s*(student|girl|boy)|"
    r"(1[0-7]|[1-9])\s*-?\s*(yo|y/o|years?\s*-?\s*old))\b", re.I)
# The same rule for Japanese text (projects can speak Japanese): only words that plainly mean a minor.
# Deliberately NOT here, because ordinary adult talk uses them all the time: 子供, 少女, 少年, 学生, 大学生, カロリー.
_MINOR_JA = re.compile(
    r"小学生|中学生|高校生|女子高生|男子高生|女子中学生|男子中学生|未成年|幼児|幼女|園児|児童|"
    r"ロリータ|ロリコン|ショタコン|"
    r"(?<![0-9０-９])(1[0-7]|[1-9]|１[０-７]|[１-９])\s*(歳|才)|"
    r"(?<![一二三四五六七八九十百])(十[一二三四五六七]?|[一二三四五六七八九])歳")           # 十六歳 - but not 二十歳, 三十五歳


def clean(s, n):
    """One tidy line of at most n characters (collapses whitespace)."""
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def clean_multiline(s, n):
    """Like clean() but keeps line breaks (for the story box)."""
    s = str(s or "").replace("\r", "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()[:n]


def find_minor(*texts):
    """Return the offending word if any text describes a minor, else None."""
    for t in texts:
        m = _MINOR.search(str(t or "")) or _MINOR_JA.search(str(t or ""))
        if m:
            return m.group(0)
    return None


def check(*texts):
    """Return an error message when any text describes a minor, else None."""
    return MINOR_ERROR if find_minor(*texts) else None


def walk_strings(obj):
    """Yield every string inside nested dicts / lists (used to check a whole script)."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from walk_strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from walk_strings(v)
