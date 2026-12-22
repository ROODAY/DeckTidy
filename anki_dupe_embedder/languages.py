"""Everything specific to the language being learned.

To support another language, add a Language here and list it in LANGUAGES.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    # What to call it in prompts and labels.
    name: str
    # Background the AI needs to judge and edit cards.
    context: str
    # How the AI should write the language.
    style: str
    # Replacements, in order, that give different spellings of a word one key.
    spelling: tuple[tuple[str, str], ...] = ()
    collapse_doubles: bool = False
    silent_start: str = ""
    # Script the learner wants replaced with Latin letters, if any.
    script: re.Pattern[str] | None = None
    # Extra instructions for the AI when proofreading.
    proofreading: str = ""
    # Formatting fixes that need no AI: (name, pattern, replacement).
    formatting: tuple[tuple[str, re.Pattern[str], str], ...] = ()

    def key(self, text: str) -> str:
        key = "".join(ch for ch in text.lower() if ch.isalnum())
        for old, new in self.spelling:
            key = key.replace(old, new)
        if self.collapse_doubles:
            key = re.sub(r"(.)\1+", r"\1", key)
        return re.sub(self.silent_start, "", key) if self.silent_start else key


TAMIL = Language(
    name="Tamil",
    context="""\
The deck teaches spoken Tamil. The learner cannot read Tamil script, so all Tamil is \
written in Latin letters. Spelling is informal and varies from card to card: th/dh/t/d, \
zh/l, single or double letters, and hyphens or spaces may all differ within one word. \
Vowel length and similar consonants can also separate real words (padam "movie", paadam \
"lesson"), so rely on the meanings given.""",
    style="""\
Write Tamil in Latin letters only, in the learner's own spelling style, and keep the \
spoken forms they use.""",
    spelling=(
        ("zh", "l"), ("ae", "e"), ("ee", "i"), ("oo", "u"),
        ("th", "t"), ("dh", "t"), ("d", "t"),
        ("kh", "k"), ("gh", "k"), ("g", "k"),
        ("ch", "s"), ("sh", "s"), ("c", "s"), ("j", "s"),
        ("b", "p"), ("w", "v"),
    ),
    collapse_doubles=True,
    silent_start=r"^y(?=[ei])",
    script=re.compile("[\u0b80-\u0bff]"),
    proofreading="""\
- Verb labels: when a card teaches one verb in its root form (vaangu "to buy", kalyanam sey \
"to marry"), its Tamil side should end with [Weak verb] or [Strong verb]. Add a missing \
label, and move one that is on the English side. Weak verbs take -r- in the present and -v- \
in the future (vaangren, vaanguven); strong verbs take -kkir- and -pp- (padikkiren, \
padippen).
- Past tense: the usual past is -n- for weak verbs and -ch- for strong ones. If the spoken \
past of the verb is formed another way, follow the label with a note in exactly this form: \
iru [Strong verb] [-ndh for past], kodu [Strong verb] [-th for past], poodu [Weak verb] \
[-tt for past]. Leave the note off when the past is usual.
- Some roots are weak in one meaning and strong in another (valar "to grow", "to raise"), so \
go by the meaning on the card.
- Other words: when a card teaches a single word or fixed phrase that is not a verb root, \
its Tamil side should end with one of [Noun], [Adj.], [Adv.], [Pronoun], [Number], \
[Question word], [Postposition], [Conj.] or [Interjection]. Go by how the word is used with \
the meaning given: veedu [Noun], azhagaana [Adj.], medhuvaa [Adv.]. Use exactly these \
labels, and move or reword an existing one that says the same thing, such as (pronoun) on \
the English side. A label describes the word; [noun] inside a pattern such as "Without \
[noun]" is a blank to fill in, so leave it.
- Do not label sentences, infinitives (saappida, padikka), conjugated forms, -um forms such \
as pidikkum, suffixes, patterns with a blank or "+", grammar notes, or cards that hold \
several words of different kinds.
- If a label or note already on a card looks wrong, leave it and say so in question. If you \
are not sure which label is right, do not add one; ask in question.""",
    formatting=(
        ("verb label", re.compile(r"[\[(]weak(?: verb)?[\])]", re.I), "[Weak verb]"),
        ("verb label", re.compile(r"[\[(]strong(?: verb)?[\])]", re.I), "[Strong verb]"),
        (
            "past tense note",
            re.compile(
                r"(?:[\[(]-?|(?<!\w)-)(ndh|nth|nj|nn|tt|th|dh|ch|t|n)"
                r"(?: for)?(?: the)? past(?: tense)?(?:[\])]|(?!\w))",
                re.I,
            ),
            r"[-\1 for past]",
        ),
    ),
)  # fmt: skip

OTHER = Language(
    name="the language being learned",
    context="Work out from the cards which language is being learned.",
    style="Keep the learner's own spelling style and script.",
)

LANGUAGES = {"tamil": TAMIL, "other": OTHER}
