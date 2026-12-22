"""Text cleaning and the spelling-insensitive key for romanized Tamil."""

from __future__ import annotations

import html
import re

TAMIL_SCRIPT = re.compile("[\u0b80-\u0bff]")
MEDIA = re.compile(r"<img|<audio|<video|\[sound:|\[anki:", re.I)

_BREAKS = re.compile(r"<br\s*/?>|</?(?:div|p|li|ul|ol|tr)\b[^>]*>", re.I)
_TAGS = re.compile(r"<[^>]+>")
_BRACKETS = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_ALTERNATIVES = re.compile(r"\s*(?:[/;]|,(?!\d{3}))\s*")

# Romanized Tamil has no single spelling: zh/l, th/dh/d/t, long/short vowels
# and doubled consonants all vary between cards. Order matters.
_TAMIL_RULES = [
    ("zh", "l"), ("ae", "e"), ("ee", "i"), ("oo", "u"),
    ("th", "t"), ("dh", "t"), ("d", "t"),
    ("kh", "k"), ("gh", "k"), ("g", "k"),
    ("ch", "s"), ("sh", "s"), ("c", "s"), ("j", "s"),
    ("b", "p"), ("w", "v"),
]  # fmt: skip


def plain(field: str) -> str:
    """Field HTML to readable text, keeping line breaks."""
    text = html.unescape(_TAGS.sub("", _BREAKS.sub("\n", field))).replace("\xa0", " ")
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def to_html(text: str) -> str:
    return html.escape(text.strip(), quote=False).replace("\n", "<br>")


def normalized(text: str) -> str:
    """Case, spacing and punctuation removed; symbols such as + are kept."""
    return " ".join(re.sub(r"[.,!?;:'\"\u2018\u2019\u201c\u201d]", "", text.lower()).split())


def alternatives(text: str) -> list[str]:
    """'Neraya / adhigama' -> ['Neraya', 'adhigama'], ignoring bracketed notes."""
    bare = _BRACKETS.sub(" ", text).strip() or text
    return [part for part in _ALTERNATIVES.split(bare) if part.strip()]


def spelling_key(text: str, phonetics: str = "tamil") -> str:
    key = "".join(ch for ch in text.lower() if ch.isalnum())
    if phonetics != "tamil":
        return key
    for old, new in _TAMIL_RULES:
        key = key.replace(old, new)
    key = re.sub(r"(.)\1+", r"\1", key)
    return re.sub(r"^y(?=[ei])", "", key)


def words(text: str) -> list[str]:
    text = text.lower().replace("\u2019", "'")
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", text)


def meaning_key(text: str) -> str:
    """'To write.' and 'write' share a key."""
    found = words(text)
    while len(found) > 1 and found[0] in ("to", "a", "an", "the"):
        found = found[1:]
    return " ".join(found)
