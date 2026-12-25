"""Formatting fixes that need no AI, and the spelling record given to the AI."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from html import unescape

from .languages import Language
from .match import Entry
from .text import MEDIA, plain, words

_TAG = re.compile(r"(<[^>]*>)")
_LEAVE_ALONE = re.compile(r"\{\{|\\[(\[]|\[latex\]|\[\$")
_PLACEHOLDER = r"\[?\b(?:noun|verb|infinitive|adjective|number)\b\]?"
_PLUS_AFTER = re.compile(rf"({_PLACEHOLDER})\s*\+\s*", re.I)
_PLUS_BEFORE = re.compile(rf"(?<=\S)\s*\+\s*(?={_PLACEHOLDER})", re.I)
_PARENS = re.compile(r"(\([^)]*\)|\[[^\]]*\])")
_QUOTE_CODES = re.compile(r"&(?:#x27|#0*39|apos|quot|#34);", re.I)
_BOLD = re.compile(r"font-weight:\s*(?:bold|[6-9]00)")
# Styles that come along when text is pasted, and that nobody would pick on purpose.
_PASTED_STYLE = re.compile(
    r"(?:font-(?:family|size|variant|feature|kerning|optical|size-adjust|stretch|language)"
    r"|white-space|line-height|vertical-align:\s*baseline|letter-spacing|text-wrap)[^;]*"
    r"|font-weight:\s*(?:normal|400)|font-style:\s*normal|text-decoration[\w-]*:\s*none"
    r"|background(?:-color)?:\s*(?:transparent|initial)"
    r"|color:\s*(?:rgb\((?:0, ?0, ?0|255, ?255, ?255)\)|inherit|black|white)"
)
_SLASH = re.compile(r"(?<=[^\W\d_])(?: */ *)(?=[^\W\d_])")


def _in_text(html: str, change) -> str:
    """Apply `change` to the text between tags."""
    return "".join(p if p.startswith("<") else change(p) for p in _TAG.split(html))


def _span(tag: str) -> str:
    """What a <span> should become: nothing, bold, or itself if it may be deliberate."""
    style = re.search(r'\bstyle="([^"]*)"', tag)
    if re.search(r"\b(?!style|id)[\w-]+=\"", re.sub(r'style="[^"]*"', "", tag)):
        return tag
    rules = [r.strip().lower() for r in (style[1] if style else "").split(";") if r.strip()]
    kept = [r for r in rules if not _PASTED_STYLE.fullmatch(r)]
    if not kept:
        return ""
    return "<b>" if all(_BOLD.fullmatch(r) for r in kept) else tag


def _hidden_code(html: str) -> str:
    """Leftovers from pasting and importing that only show in the HTML editor."""
    html = _in_text(html, lambda t: _QUOTE_CODES.sub(lambda m: unescape(m[0]), t))
    parts, open_spans = [], []
    for part in _TAG.split(html):
        if re.match(r"<span\b", part, re.I):
            part = _span(part)
            open_spans.append({"": "", "<b>": "</b>"}.get(part, "</span>"))
        elif re.match(r"</span\b", part, re.I) and open_spans:
            part = open_spans.pop()
        parts.append(part)
    html = "".join(parts)
    if re.search(r"<div\s", html, re.I) or html.count("<div>") != html.count("</div>"):
        return html
    html = re.sub(r"<div><br\s*/?></div>", "<div></div>", html)
    html = re.sub(r"<br\s*/?>(?=<div>)", "", html)
    return re.sub(r"(?:</div>)+(?:<div>)+|(?:<div>)+|(?:</div>)+", "<br>", html)


def _spaces(html: str) -> str:
    html = _in_text(html.replace("\xa0", "&nbsp;"), lambda t: t.replace("&nbsp;", " "))
    html = _in_text(html, lambda t: re.sub(r"[ \t]{2,}", " ", t))
    html = _in_text(html, lambda t: re.sub(r"(?<=\w) +([,?!]|\.(?!\.))", r"\1", t))
    return re.sub(r"^(?:\s|<br\s*/?>)+|(?:\s|<br\s*/?>)+$", "", html)


def _slashes(html: str) -> str:
    def change(text: str) -> str:
        parts = _PARENS.split(text)
        return "".join(p if p[:1] in "([" and p else _SLASH.sub(" / ", p) for p in parts)

    return _in_text(html, change)


def _pluses(html: str) -> str:
    return _in_text(html, lambda t: _PLUS_BEFORE.sub(" + ", _PLUS_AFTER.sub(r"\1 + ", t)))


def _capital(html: str) -> str:
    text = plain(html)
    if not text[:1].islower():
        return html
    done = False

    def change(part: str) -> str:
        nonlocal done
        if done or not part.strip():
            return part
        done = True
        at = len(part) - len(part.lstrip())
        return part[:at] + part[at].upper() + part[at + 1 :]

    return _in_text(html, change)


def _full_stop(html: str) -> str:
    """'To write.' and 'Day.' are definitions, not sentences."""
    text = plain(html)
    if not re.search(r"[^.]\.$", text) or re.search(r"[.?!\n]", text[:-1]):
        return html
    if len(text.split()) > 1 and not text.lower().startswith("to "):
        return html
    return re.sub(r"\.((?:\s|<[^>]*>)*)$", r"\1", html)


_RULES = [
    ("hidden code", _hidden_code),
    ("spacing", _spaces),
    ("spaces around /", _slashes),
    ("spaces around +", _pluses),
    ("capital letter", _capital),
    ("full stop on a definition", _full_stop),
]


def tidy(html: str, language: Language) -> tuple[str, list[str]]:
    """The field with consistent formatting, and the names of the fixes made."""
    if MEDIA.search(html) or _LEAVE_ALONE.search(html):
        return html, []
    made = []
    for name, pattern, replacement in language.formatting:
        after = _in_text(html, lambda t, p=pattern, r=replacement: p.sub(r, t))
        if after != html:
            made.append(name)
            html = after
    for name, rule in _RULES:
        after = rule(html)
        if after != html:
            made.append(name)
            html = after
    return html, list(dict.fromkeys(made))


def spellings(entries: Iterable[Entry], language: Language) -> dict[str, Counter[str]]:
    """How the learner has spelled each word so far, grouped by sound."""
    found: dict[str, Counter[str]] = defaultdict(Counter)
    for e in entries:
        for word in words(e.target):
            found[language.key(word)][word] += 1
    return found


def variants(e: Entry, known: dict[str, Counter[str]], language: Language) -> dict[str, dict]:
    """Words on this card that the deck also spells another way, with counts."""
    result = {}
    for word in words(e.target):
        group = known.get(language.key(word), Counter())
        if len(word) > 2 and len(group) > 1:
            result[word] = dict(group.most_common(5))
    return result


def only_labels_differ(before: str, after: str) -> bool:
    """True when nothing outside brackets changed, ignoring spacing and case."""

    def bare(text: str) -> list[str]:
        return re.sub(r"[.\s]+", " ", _PARENS.sub(" ", text)).lower().split()

    return bare(before) == bare(after)


def new_spellings(
    e: Entry, front: str, back: str, known: dict[str, Counter[str]], language: Language
) -> list[str]:
    """Words the edit would introduce that appear nowhere else in the deck."""
    before = set(words(e.target))
    after = words(_PARENS.sub(" ", back if e.reversed else front))
    return [w for w in after if w not in before and w not in known.get(language.key(w), ())]
