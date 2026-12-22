"""Turning card fields into comparable text."""

from __future__ import annotations

import html
import re

MEDIA = re.compile(r"<img|<audio|<video|\[sound:|\[anki:", re.I)

_BREAKS = re.compile(r"<br\s*/?>|</?(?:div|p|li|ul|ol|tr)\b[^>]*>", re.I)
_TAGS = re.compile(r"<[^>]+>")
_BRACKETS = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_ALTERNATIVES = re.compile(r"\s*(?:[/;]|,(?!\d{3}))\s*")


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


_LISTED = re.compile(r"[^\W\d_]\s*\([^)]+\)\s*(?:[,;/.]|$)|\s=\s")


def is_word_list(text: str) -> bool:
    """'padi (study), kudi (drink), adi (hit)' or 'kodu = give. edu = take.'"""
    found = _LISTED.findall(text)
    return len(found) >= 3 or sum("=" in f for f in found) >= 2


def words(text: str) -> list[str]:
    text = text.lower().replace("\u2019", "'")
    return re.findall(r"[^\W_]+(?:'[^\W_]+)?", text)


def meaning_key(text: str) -> str:
    """'To write.' and 'write' share a key."""
    found = words(text)
    while len(found) > 1 and found[0] in ("to", "a", "an", "the"):
        found = found[1:]
    return " ".join(found)
