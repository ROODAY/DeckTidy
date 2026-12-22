"""Everything that reads or changes the collection. Each change is one undo step."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from anki.collection import Collection, OpChanges
from anki.consts import MODEL_CLOZE
from anki.notes import Note
from anki.utils import ids2str

from .cleanup import tidy
from .languages import LANGUAGES, OTHER, Language
from .text import MEDIA, plain, to_html


class SidesError(Exception):
    """The note has no usable front and back."""


def side_indexes(notetype: dict[str, Any], config: dict[str, Any]) -> tuple[int, int] | None:
    """Positions of the front and back fields, or None if the type doesn't fit."""
    names = [f["name"] for f in notetype["flds"]]
    if notetype["type"] == MODEL_CLOZE or len(names) < 2:
        return None
    front, back = config.get("front_field"), config.get("back_field")
    if front in names and back in names and front != back:
        return names.index(front), names.index(back)
    return 0, 1


Card = tuple[int, str, str]


def language(config: dict[str, Any]) -> Language:
    return LANGUAGES.get(config.get("language", "tamil"), OTHER)


def load_html(col: Collection, config: dict[str, Any], deck_id: int | None = None) -> list[Card]:
    """(note id, front, back) as stored, for every note that has both sides."""
    query = "select id, mid, flds from notes"
    if deck_id is not None:
        decks = ids2str(col.decks.deck_and_child_ids(deck_id))
        query += f" where id in (select nid from cards where did in {decks} or odid in {decks})"
    sides = {nt["id"]: side_indexes(nt, config) for nt in col.models.all()}
    found = []
    for nid, mid, flds in col.db.all(query + " order by id"):
        if where := sides.get(mid):
            fields = flds.split("\x1f")
            front, back = fields[where[0]], fields[where[1]]
            if plain(front) and plain(back):
                found.append((nid, front, back))
    return found


def as_text(cards: Iterable[Card]) -> list[Card]:
    return [(nid, plain(front), plain(back)) for nid, front, back in cards]


def load_cards(col: Collection, config: dict[str, Any], deck_id: int | None = None) -> list[Card]:
    return as_text(load_html(col, config, deck_id))


def _sides(note: Note, config: dict[str, Any]) -> tuple[int, int]:
    where = side_indexes(note.note_type(), config)
    if where is None:
        raise SidesError("This note type has no separate front and back.")
    return where


def reviews(col: Collection, nid: int) -> int:
    return col.db.scalar("select coalesce(sum(reps), 0) from cards where nid = ?", nid)


def best_to_keep(col: Collection, nids: Iterable[int]) -> int:
    """The most reviewed note; the oldest one on a tie."""
    return min(nids, key=lambda nid: (-reviews(col, nid), nid))


def has_media(col: Collection, nid: int) -> bool:
    return bool(MEDIA.search("\x1f".join(col.get_note(nid).fields)))


def _write(note: Note, where: tuple[int, int], front: str, back: str) -> None:
    """Only touches a field whose visible text changed, to keep its formatting."""
    for index, text in zip(where, (front, back)):
        if plain(note.fields[index]) != text.strip():
            if MEDIA.search(note.fields[index]):
                raise SidesError("This field has audio or images. Edit it in the browser.")
            note.fields[index] = to_html(text)


def _absorb(keep: Note, drop: Note) -> None:
    """Carry over tags, and extra fields that are empty on the kept note."""
    keep.tags = sorted({*keep.tags, *drop.tags})
    if keep.mid == drop.mid:
        for i, value in enumerate(drop.fields):
            if value.strip() and not keep.fields[i].strip():
                keep.fields[i] = value


def merge(
    col: Collection, keep: int, drop: int, front: str, back: str, config: dict[str, Any]
) -> OpChanges:
    """Save the wording on `keep`, which retains its scheduling, and delete `drop`."""
    note = col.get_note(keep)
    where = _sides(note, config)
    _absorb(note, col.get_note(drop))
    _write(note, where, front, back)
    undo = col.add_custom_undo_entry("Merge duplicate cards")
    col.update_note(note)
    col.remove_notes([drop])
    return col.merge_undo_entries(undo)


def merge_identical(col: Collection, pairs: Iterable[tuple[int, int]]) -> OpChanges:
    """Collapse each group of identical notes into its most reviewed one."""
    groups: dict[int, set[int]] = {}
    for a, b in pairs:
        joined = groups.get(a, {a}) | groups.get(b, {b})
        for nid in joined:
            groups[nid] = joined
    undo = col.add_custom_undo_entry("Merge identical cards")
    updated, removed = [], []
    for group in {min(g): g for g in groups.values()}.values():
        keep = best_to_keep(col, group)
        note = col.get_note(keep)
        for nid in sorted(group - {keep}):
            _absorb(note, col.get_note(nid))
            removed.append(nid)
        updated.append(note)
    col.update_notes(updated)
    col.remove_notes(removed)
    return col.merge_undo_entries(undo)


def split(
    col: Collection,
    nid: int,
    parts: Sequence[tuple[str, str]],
    config: dict[str, Any],
    reuse: bool = True,
) -> OpChanges:
    """With `reuse` the original note becomes the first part, keeping its history.
    Otherwise every part is a new note and the original is deleted."""
    note = col.get_note(nid)
    where = _sides(note, config)
    card = note.cards()[0]
    deck = card.odid or card.did  # odid is the home deck of a card in a filtered deck
    reuse = reuse and bool(parts)
    if reuse:
        _write(note, where, *parts[0])
    undo = col.add_custom_undo_entry("Split card")
    if reuse:
        col.update_note(note)
    for front, back in parts[1:] if reuse else parts:
        new = col.new_note(note.note_type())
        new.tags = list(note.tags)
        new.fields[where[0]], new.fields[where[1]] = to_html(front), to_html(back)
        col.add_note(new, deck)
    if not reuse:
        col.remove_notes([nid])
    return col.merge_undo_entries(undo)


def rewrite(col: Collection, cards: Iterable[Card], config: dict[str, Any]) -> OpChanges:
    """Save new wording. Formatting is tidied first so markup such as bold
    survives when the visible text ends up the same."""
    notes = []
    for nid, front, back in cards:
        note = col.get_note(nid)
        where = _sides(note, config)
        for index in where:
            note.fields[index] = tidy(note.fields[index], language(config))[0]
        _write(note, where, front, back)
        notes.append(note)
    undo = col.add_custom_undo_entry("Rewrite cards")
    col.update_notes(notes)
    return col.merge_undo_entries(undo)


def tidy_notes(col: Collection, nids: Iterable[int], config: dict[str, Any]) -> OpChanges:
    """Apply the formatting rules to both sides, leaving other fields alone."""
    changed = []
    for nid in nids:
        note = col.get_note(nid)
        for index in _sides(note, config):
            note.fields[index] = tidy(note.fields[index], language(config))[0]
        changed.append(note)
    undo = col.add_custom_undo_entry("Fix card formatting")
    col.update_notes(changed)
    return col.merge_undo_entries(undo)


def deck_choices(col: Collection) -> list[tuple[str, int]]:
    counts: dict[int, int] = defaultdict(int)
    for did, n in col.db.all(
        "select case when odid then odid else did end, count(distinct nid) from cards group by 1"
    ):
        counts[did] += n
    return [(d.name, d.id) for d in col.decks.all_names_and_ids() if counts.get(d.id)]
