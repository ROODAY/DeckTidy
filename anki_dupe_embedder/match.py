"""Finds candidate duplicate pairs. No Anki imports, no network."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import combinations
from operator import mul

from .languages import TAMIL, Language
from .text import alternatives, meaning_key, normalized, words

IDENTICAL = "Identical"
DUPLICATE = "Likely duplicate"
MEANING = "Same meaning"
SPELLING = "Same spelling"

KINDS = [IDENTICAL, DUPLICATE, MEANING, SPELLING]

NEAR_SPELLING = 0.87
VERY_NEAR_SPELLING = 0.92
MIN_MEANING = 0.5
STRONG_MEANING = 0.75
# Words on more cards than this are too common to suggest a pair by themselves.
COMMON = 60


@dataclass
class Entry:
    nid: int
    front: str
    back: str
    # The two sides, swapped if needed so every entry reads target -> meaning.
    target: str = ""
    meaning: str = ""
    reversed: bool = False
    keys: set[str] = field(default_factory=set)
    meanings: set[str] = field(default_factory=set)
    tokens: set[str] = field(default_factory=set)


@dataclass
class Pair:
    a: Entry
    b: Entry
    kind: str
    score: float
    note: str = ""

    @property
    def ids(self) -> tuple[int, int]:
        return (self.a.nid, self.b.nid)


def prepare(cards: Iterable[tuple[int, str, str]], language: Language = TAMIL) -> list[Entry]:
    """Work out which side holds the meaning, then build the lookup keys.

    Most cards run target -> meaning, so a word mostly seen on backs marks the
    meaning side. That finds the cards written the other way round.
    """
    entries = [Entry(nid, front, back) for nid, front, back in cards]
    fronts: Counter[str] = Counter()
    backs: Counter[str] = Counter()
    for e in entries:
        fronts.update(set(words(e.front)))
        backs.update(set(words(e.back)))

    def lean(text: str) -> float:
        found = words(text)
        if not found:
            return 0.0
        return sum(math.log((backs[w] + 1) / (fronts[w] + 1)) for w in found) / len(found)

    for e in entries:
        e.reversed = lean(e.front) > 0.5 and lean(e.back) < -0.1
        e.target, e.meaning = (e.back, e.front) if e.reversed else (e.front, e.back)
        _index(e, language)
    return entries


def _index(e: Entry, language: Language) -> None:
    keys = {language.key(part) for part in alternatives(e.target)}
    e.keys = {k for k in keys if len(k) >= 2}
    e.meanings = {k for k in map(meaning_key, alternatives(e.meaning)) if k}
    e.tokens = set(words(e.meaning)) - {"to", "a", "an", "the"}


def find_known(entries: Iterable[Entry], front: str, back: str, language: Language) -> Entry | None:
    """A card that already teaches this word with this meaning."""
    new = Entry(0, front, back, target=front, meaning=back)
    _index(new, language)
    for e in entries:
        if new.keys & e.keys and new.keys <= e.keys:
            if _meaning(new, e, defaultdict(lambda: 1.0)) >= MIN_MEANING:
                return e
    return None


def _overlap(a: set[str], b: set[str]) -> float:
    """1.0 when one side's alternatives are all on the other card, so
    'Adhigama' matches 'Neraya / adhigama' but 'Yes / I ate' and 'Yes / I went'
    only half match."""
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def _spelling(a: Entry, b: Entry) -> float:
    best = _overlap(a.keys, b.keys)
    if best or min(len(a.keys), len(b.keys)) != 1:
        return best
    for x in a.keys:
        for y in b.keys:
            short, long = sorted((len(x), len(y)))
            if short < 5 or long - short > 2:
                continue
            m = SequenceMatcher(None, x, y, autojunk=False)
            if m.real_quick_ratio() > NEAR_SPELLING and m.quick_ratio() > NEAR_SPELLING:
                best = max(best, m.ratio())
    return best


def _meaning(a: Entry, b: Entry, weight: dict[str, float]) -> float:
    either = sum(weight[t] for t in a.tokens | b.tokens)
    shared = sum(weight[t] for t in a.tokens & b.tokens) / either if either else 0.0
    return max(shared, _overlap(a.meanings, b.meanings))


def _classify(a: Entry, b: Entry, weight: dict[str, float]) -> Pair | None:
    if a.nid > b.nid:
        a, b = b, a
    if normalized(a.front) == normalized(b.front) and normalized(a.back) == normalized(b.back):
        return Pair(a, b, IDENTICAL, 1.0)
    spelling, meaning = _spelling(a, b), _meaning(a, b, weight)
    note = "one card is reversed" if a.reversed != b.reversed else ""
    if spelling >= NEAR_SPELLING and meaning >= MIN_MEANING:
        return Pair(a, b, DUPLICATE, (spelling + meaning) / 2, note)
    if meaning >= STRONG_MEANING:
        return Pair(a, b, MEANING, meaning, note)
    # Two-letter keys clash too often to mean anything without a shared meaning.
    if spelling >= VERY_NEAR_SPELLING and max(map(len, a.keys)) > 2:
        return Pair(a, b, SPELLING, spelling, note)
    return None


def find_pairs(entries: list[Entry], only: int | None = None) -> list[Pair]:
    """Candidate pairs, best first. `only` limits the search to one note."""
    by_feature: dict[tuple[str, str], list[int]] = defaultdict(list)
    seen: Counter[str] = Counter()
    for i, e in enumerate(entries):
        seen.update(e.tokens)
        for key in e.keys:
            by_feature["key", key].append(i)
            for n in range(len(key) - 2):
                by_feature["gram", key[n : n + 3]].append(i)
        for m in e.meanings:
            by_feature["meaning", m].append(i)
        for t in e.tokens:
            by_feature["word", t].append(i)
        by_feature["same", normalized(e.front)].append(i)
    weight = {t: math.log(1 + len(entries) / n) for t, n in seen.items()}

    candidates: set[tuple[int, int]] = set()
    shared_grams: Counter[tuple[int, int]] = Counter()
    for (feature, _), members in by_feature.items():
        members = sorted(set(members))
        if only is not None:
            here = [i for i in members if entries[i].nid == only]
            pairs = [(min(i, j), max(i, j)) for i in here for j in members if i != j]
        elif feature in ("gram", "word") and len(members) > COMMON:
            continue
        else:
            pairs = list(combinations(members, 2))
        if feature == "gram":
            shared_grams.update(pairs)
        else:
            candidates.update(pairs)
    candidates.update(p for p, n in shared_grams.items() if n >= 2)

    found = (_classify(entries[i], entries[j], weight) for i, j in candidates)
    return ranked(p for p in found if p)


def ranked(pairs: Iterable[Pair]) -> list[Pair]:
    return sorted(pairs, key=lambda p: (KINDS.index(p.kind), -p.score, p.ids))


def _dot(a, b) -> float:
    return sum(map(mul, a, b))


_dot = getattr(math, "sumprod", _dot)  # Python 3.12+, much faster


def nearest(vectors: list, threshold: float, per_card: int = 5) -> dict[tuple[int, int], float]:
    """Index pairs whose unit vectors are close, keeping the best few per card."""
    close: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for i, j in combinations(range(len(vectors)), 2):
        score = _dot(vectors[i], vectors[j])
        if score >= threshold:
            close[i].append((score, j))
            close[j].append((score, i))
    found = {}
    for i, others in close.items():
        for score, j in sorted(others, reverse=True)[:per_card]:
            found[min(i, j), max(i, j)] = score
    return found
