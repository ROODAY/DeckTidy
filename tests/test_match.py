import pytest

from anki_dupe_embedder.match import (
    DUPLICATE,
    IDENTICAL,
    MEANING,
    SPELLING,
    find_pairs,
    nearest,
    prepare,
)
from anki_dupe_embedder.text import plain, spelling_key, to_html

# Enough ordinary cards for the meaning side to be recognisable.
DECK = [
    ("Naai", "The dog"),
    ("Poonai", "The cat"),
    ("Naan veetukku pooren", "I am going to the house"),
    ("Avan palli kku pooraan", "He is going to the school"),
    ("Naan sooru saappiduren", "I am eating the rice"),
    ("Ava paal kudikkiraa", "She is drinking the milk"),
]


def kinds(*cards, only=None):
    entries = prepare((i, f, b) for i, (f, b) in enumerate([*cards, *DECK], 1))
    return {p.ids: p.kind for p in find_pairs(entries, only)}


@pytest.mark.parametrize(
    "a, b, kind",
    [
        (("Vilai", "price"), ("vilai", "Price."), IDENTICAL),
        (("ezhudhu", "to write (weak verb)."), ("Yezhudhu", "To write"), DUPLICATE),
        (
            ("Naan kalaippa iruken", "I am tired."),
            ("Naan kalaipaa iruken", "I am tired"),
            DUPLICATE,
        ),
        (("Adhigama", "A lot / more"), ("Neraya / adhigama", "A lot"), DUPLICATE),
        (("Thavaru", "Wrong / incorrect"), ("Thappu", "Wrong"), MEANING),
        (("Padam", "movie"), ("Paadam", "Lesson"), SPELLING),
        (("Pathu", "10"), ("Pathayiram", "10,000"), None),
        (("Aamaa / padichen", "Yes / I studied"), ("Aamaa / mudipen", "Yes / I will end"), None),
        (("Vaanam", "Sky"), ("Milagu", "Pepper"), None),
    ],
)
def test_kinds(a, b, kind):
    assert kinds(a, b).get((1, 2)) == kind


def test_reversed_card_is_matched():
    found = kinds(
        ("Naan veelaikku pooren", "I am going to the work"),
        ("I am going to the work", "Naan velaikku pooren"),
    )
    assert found[1, 2] == DUPLICATE


def test_only_limits_to_one_note():
    cards = [("Nila", "Moon"), ("Nila", "Moon"), ("Kadal", "Sea"), ("Kadal", "Sea")]
    assert set(kinds(*cards)) == {(1, 2), (3, 4)}
    assert set(kinds(*cards, only=3)) == {(3, 4)}


def test_spelling_key():
    assert spelling_key("Thodarndhu") == spelling_key("thodarnthu")
    assert spelling_key("Thodarndhu", "none") != spelling_key("thodarnthu", "none")


def test_html_round_trip():
    assert plain("<div>it&#x27;s</div>a&nbsp;b<br>c") == "it's\na b\nc"
    assert plain(to_html("a < b\nc & d")) == "a < b\nc & d"


def test_nearest():
    found = nearest([[1.0, 0.0], [0.96, 0.28], [0.0, 1.0]], 0.9)
    assert set(found) == {(0, 1)}
