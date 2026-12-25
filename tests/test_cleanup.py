import pytest

from anki_dupe_embedder.cleanup import new_spellings, only_labels_differ, spellings, tidy, variants
from anki_dupe_embedder.languages import OTHER, TAMIL
from anki_dupe_embedder.match import prepare


@pytest.mark.parametrize(
    "before, after",
    [
        ("Kuvalai&nbsp;", "Kuvalai"),
        ("Vilai<br>", "Vilai"),
        ("one&nbsp; two ,three", "One two,three"),
        ("to write (weak verb).", "To write [Weak verb]"),
        ("kathu (strong)", "Kathu [Strong verb]"),
        ("Mara [Strong verb] -ndh for the past", "Mara [Strong verb] [-ndh for past]"),
        ("Pira [Weak verb] [ndh for past tense]", "Pira [Weak verb] [-ndh for past]"),
        ("Kee(l) (-tt for the past tense)", "Kee(l) [-tt for past]"),
        ("Valar [-ndh past tense]", "Valar [-ndh for past]"),
        ("A form used in the past", "A form used in the past"),
        ("I&#x27;m &quot;here&quot; &gt; there", 'I\'m "here" &gt; there'),
        ('<span style="font-weight: 700;">Maths</span>', "<b>Maths</b>"),
        ('Neera<span style="color: rgb(255, 255, 255);"> </span>sey', "Neera sey"),
        ('<span style="color: red;">Red</span>', '<span style="color: red;">Red</span>'),
        ('<span class="x">Red</span>', '<span class="x">Red</span>'),
        (
            '<span style="font-size: 9px;">A <span style="color: red;">b</span> c</span>',
            'A <span style="color: red;">b</span> c',
        ),
        ("<div>For you</div>", "For you"),
        ("A<div>b</div><div><br></div><div>c</div>", "A<br>b<br><br>c"),
        ('<div align="center">A</div>', '<div align="center">A</div>'),
        ("Day.", "Day"),
        ("It came.", "It came."),
        ("To go. To come.", "To go. To come."),
        ("Noun+kooda", "Noun + kooda"),
        ("Ovvoru+Noun+um", "Ovvoru + Noun + um"),
        ("Naan peesu+nen", "Naan peesu+nen"),
        ("Hard/effort (yes/no)", "Hard / effort (yes/no)"),
        ("10/12", "10/12"),
        ("-aarambi", "-aarambi"),
        ("Yes ...", "Yes ..."),
        ('<span style="a/b">big</span>', '<span style="a/b">Big</span>'),
        ('moon <img src="a/b.png">', 'moon <img src="a/b.png">'),
        ("it&#x27;s", "It's"),
    ],
)
def test_tidy(before, after):
    result, fixes = tidy(before, TAMIL)
    assert result == after
    assert bool(fixes) == (before != after)
    assert tidy(after, TAMIL) == (after, [])


def test_other_languages_keep_their_labels():
    assert tidy("Correr (weak verb)", OTHER) == ("Correr (weak verb)", [])


@pytest.mark.parametrize(
    "before, after, same",
    [
        ("Veedu", "Veedu [Noun]", True),
        ("To write [Weak verb]", "To write", True),
        ("Iru", "Iru [Strong verb] [-ndh for past]", True),
        ("Veedu", "Veeduu [Noun]", False),
        ("Idhu / Adhu", "Idhu [Pronoun]", False),
    ],
)
def test_only_labels_differ(before, after, same):
    assert only_labels_differ(before, after) == same


def test_spelling_record():
    entries = prepare(
        [
            (1, "Naan kalaippa iruken", "I am tired"),
            (2, "Kalaippa irukku", "It is tiring"),
            (3, "Naan kalaipaa pooren", "I am going tired"),
        ]
    )
    known = spellings(entries, TAMIL)
    assert variants(entries[2], known, TAMIL) == {"kalaipaa": {"kalaippa": 2, "kalaipaa": 1}}
    check = entries[2]
    assert new_spellings(check, "Naan kalaippa pooren", check.back, known, TAMIL) == []
    assert new_spellings(check, "Naan pooren [Weak verb]", check.back, known, TAMIL) == []
    assert new_spellings(check, "Naan kalaipppu pooren", check.back, known, TAMIL) == ["kalaipppu"]
