import pytest

pytest.importorskip("anki.collection")
from anki.collection import Collection

from anki_dupe_embedder import ops


@pytest.fixture
def col(tmp_path):
    c = Collection(str(tmp_path / "collection.anki2"))
    yield c
    c.close()


def add(col, front, back, tags=(), reps=0):
    note = col.new_note(col.models.by_name("Basic"))
    note["Front"], note["Back"], note.tags = front, back, list(tags)
    col.add_note(note, col.decks.id("Tamil"))
    if reps:
        card = note.cards()[0]
        card.reps = reps
        col.update_card(card)
    return note.id


def cards(col):
    return [(f, b) for _, f, b in ops.load_cards(col, {})]


def test_merge_keeps_history_and_undoes_in_one_step(col):
    a = add(col, "ezhudhu", "to write", ["x"])
    b = add(col, "Yezhudhu", "<b>To write</b>", ["y"], reps=7)
    assert ops.best_to_keep(col, [a, b]) == b
    ops.merge(col, b, a, "Ezhudhu", "To write", {})
    note = col.get_note(b)
    assert (note["Front"], note["Back"]) == ("Ezhudhu", "<b>To write</b>")
    assert note.tags == ["x", "y"]
    assert note.cards()[0].reps == 7
    assert cards(col) == [("Ezhudhu", "To write")]
    col.undo()
    assert cards(col) == [("ezhudhu", "to write"), ("Yezhudhu", "To write")]
    assert col.get_note(b).tags == ["y"]


def test_merge_identical_handles_groups(col):
    a, b, c = (add(col, "Vilai", "Price", reps=r) for r in (1, 5, 2))
    add(col, "Nila", "Moon")
    ops.merge_identical(col, [(a, b), (b, c), (a, c)])
    assert [n for n, *_ in ops.load_cards(col, {})][0] == b
    assert len(cards(col)) == 2
    col.undo()
    assert len(cards(col)) == 4


def test_split_keeps_original_and_deck(col):
    nid = add(col, "paadu / aadu", "to sing / to dance", ["verbs"], reps=4)
    ops.split(col, nid, [("paadu", "to sing"), ("aadu", "to dance")], {})
    assert cards(col) == [("paadu", "to sing"), ("aadu", "to dance")]
    assert ops.reviews(col, nid) == 4
    new = col.get_note(max(col.find_notes("")))
    assert new.tags == ["verbs"]
    assert col.decks.name(new.cards()[0].did) == "Tamil"
    col.undo()
    assert cards(col) == [("paadu / aadu", "to sing / to dance")]


def test_split_list_replaces_the_card(col):
    nid = add(col, "Common strong verbs", "padi (study), kudi (drink), adi (hit)", reps=9)
    ops.split(col, nid, [("kudi", "to drink"), ("adi", "to hit")], {}, reuse=False)
    assert cards(col) == [("kudi", "to drink"), ("adi", "to hit")]
    assert nid not in col.find_notes("")
    col.undo()
    assert ops.reviews(col, nid) == 9
    ops.split(col, nid, [], {}, reuse=False)
    assert cards(col) == []


def test_rewrite_escapes_text(col):
    nid = add(col, "x", "y")
    ops.rewrite(col, [(nid, "a < b", "one\ntwo")], {})
    assert col.get_note(nid).fields == ["a &lt; b", "one<br>two"]


def test_load_cards_by_deck_skips_cloze(col):
    add(col, "Nila", "Moon")
    cloze = col.new_note(col.models.by_name("Cloze"))
    cloze["Text"], cloze["Back Extra"] = "{{c1::a}}", "b"
    col.add_note(cloze, col.decks.id("Other"))
    assert cards(col) == [("Nila", "Moon")]
    assert ops.load_cards(col, {}, col.decks.id("Other")) == []
    assert [name for name, _ in ops.deck_choices(col)] == ["Other", "Tamil"]


def test_tidy_notes_keeps_markup_and_undoes(col):
    nid = add(col, "ezhudhu&nbsp;", "<b>to write</b> (weak verb).")
    ops.tidy_notes(col, [nid], {})
    assert col.get_note(nid).fields == ["Ezhudhu", "<b>To write</b> [Weak verb]"]
    col.undo()
    assert col.get_note(nid)["Front"] == "ezhudhu&nbsp;"


def test_editing_never_drops_media(col):
    a = add(col, "Nila", 'Moon <img src="m.png">')
    b = add(col, "nila", "moon")
    with pytest.raises(ops.SidesError):
        ops.rewrite(col, [(b, "Nilaa", "Moon"), (a, "Nila", "The moon")], {})
    with pytest.raises(ops.SidesError):
        ops.merge(col, a, b, "Nila", "The moon", {})
    assert cards(col) == [("Nila", "Moon"), ("nila", "moon")]
    ops.merge(col, a, b, "Nilaa", "Moon", {})
    assert col.get_note(a).fields == ["Nilaa", 'Moon <img src="m.png">']
