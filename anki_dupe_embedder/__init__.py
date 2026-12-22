"""Finds duplicate cards and tidies a deck. Entry point for Anki."""

from __future__ import annotations

try:
    from aqt import mw
except ImportError:  # the matching code can be used and tested without Anki's GUI
    mw = None


def _warn_before_adding(problems: list[str], note) -> None:
    from . import ops
    from .match import DUPLICATE, IDENTICAL, find_pairs, prepare
    from .settings import config
    from .text import plain

    settings = config()
    where = ops.side_indexes(note.note_type(), settings)
    if not settings.get("warn_when_adding", True) or where is None:
        return
    front, back = (plain(note.fields[i]) for i in where)
    if not front or not back:
        return
    cards = [*ops.load_cards(mw.col, settings), (0, front, back)]
    pairs = find_pairs(prepare(cards, ops.language(settings)), only=0)
    similar = [p.b for p in pairs if p.kind in (IDENTICAL, DUPLICATE)]
    if similar:
        listed = "\n".join(f"• {e.front}  →  {e.back}" for e in similar[:5])
        problems.append(f"You may already have this card:\n\n{listed}\n\nAdd it anyway?")


def _setup() -> None:
    import aqt
    from aqt import gui_hooks
    from aqt.qt import QAction, qconnect

    from .settings import ADDON, open_settings
    from .ui import ReviewDialog

    aqt.dialogs.register_dialog("DupeEmbedder", ReviewDialog)
    action = QAction("Deck Tidy", mw)
    qconnect(action.triggered, lambda: aqt.dialogs.open("DupeEmbedder"))
    mw.form.menuTools.addAction(action)
    mw.addonManager.setConfigAction(ADDON, open_settings)
    gui_hooks.add_cards_might_add_note.append(_warn_before_adding)


if mw is not None:
    _setup()
