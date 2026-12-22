"""The review window."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import aqt
from aqt import mw
from aqt.operations import CollectionOp, QueryOp
from aqt.qt import *
from aqt.utils import askUser, restoreGeom, saveGeom, showWarning, tooltip

from . import assistant, cleanup, ops
from .match import (
    DUPLICATE,
    IDENTICAL,
    MEANING,
    SPELLING,
    Entry,
    Pair,
    find_known,
    find_pairs,
    nearest,
    prepare,
)
from .providers import Chat, Embedder
from .settings import ADDON, config, open_settings
from .store import Store, embed_cached
from .text import alternatives, is_word_list, plain, to_html

AI_FOUND = "Found by AI"
CLOSE = "Close meaning"
AI_LABELS = {
    assistant.DUPLICATE: "Duplicate",
    assistant.RELATED: "Related, keep both",
    assistant.DIFFERENT: "Different",
}


def user_files() -> Path:
    return Path(mw.addonManager.addonsFolder(ADDON)) / "user_files"


def button(text: str, action: Callable[[], Any], tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setToolTip(tip)
    b.clicked.connect(lambda _=False: action())
    return b


def row(*items: QWidget | QLayout | None) -> QHBoxLayout:
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)
    return layout


def text_box() -> QPlainTextEdit:
    box = QPlainTextEdit()
    box.setTabChangesFocus(True)
    box.setFixedHeight(64)
    return box


class CardTable(QTableWidget):
    """Read-only rows with one current item."""

    def __init__(self, headers: list[str], on_select: Callable[[], None]) -> None:
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().hide()
        self.setWordWrap(False)
        self.items: list[Any] = []
        self.itemSelectionChanged.connect(on_select)

    def fill(self, items: list[Any], cells: Callable[[Any], list[str]]) -> None:
        at = max(self.currentRow(), 0)
        self.blockSignals(True)
        self.items = items
        self.setRowCount(len(items))
        for r, item in enumerate(items):
            for c, text in enumerate(cells(item)):
                cell = QTableWidgetItem(text.replace("\n", "  "))
                cell.setToolTip(text)
                self.setItem(r, c, cell)
        self.clearSelection()
        self.setCurrentCell(-1, -1)
        self.blockSignals(False)
        if items:
            self.selectRow(min(at, len(items) - 1))
        else:
            self.itemSelectionChanged.emit()

    def current(self) -> Any | None:
        r = self.currentRow()
        return self.items[r] if 0 <= r < len(self.items) else None


WORDING, QUESTION, LABELS, FORMATTING = "Wording", "Check meaning", "Labels", "Formatting"
CLEAN_KINDS = [WORDING, QUESTION, LABELS, FORMATTING]


@dataclass
class CleanRow:
    entry: Entry
    tidied: Entry
    fixes: list[str]
    answer: dict[str, str]

    @property
    def kind(self) -> str:
        if self.answer.get("question"):
            return QUESTION
        if not self.answer:
            return FORMATTING
        same = cleanup.only_labels_differ
        if same(self.tidied.front, self.front) and same(self.tidied.back, self.back):
            return LABELS
        return WORDING

    @property
    def front(self) -> str:
        return self.answer.get("front") or self.tidied.front

    @property
    def back(self) -> str:
        return self.answer.get("back") or self.tidied.back


class ReviewDialog(QDialog):
    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle("Deck Tidy")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.config = config()
        self.language = ops.language(self.config)
        self.store = Store(user_files() / "decisions.json")
        self.entries: list[Entry] = []
        self.pairs: list[Pair] = []
        self.tidied: list[tuple[Entry, Entry, list[str]]] = []
        self.close_pairs: dict[tuple[int, int], float] = {}
        self.swept: dict[tuple[int, int], str] = {}
        self.rewrites = self._saved_rewrites()
        self.busy = False

        self.deck = QComboBox()
        self.deck.addItem("All decks", None)
        for name, did in ops.deck_choices(mw.col):
            self.deck.addItem(name, did)
        self.deck.currentIndexChanged.connect(lambda _: self.scan())
        self.tabs = QTabWidget()
        self.tabs.addTab(self._duplicates_tab(), "Duplicates")
        self.tabs.addTab(self._split_tab(), "Split")
        self.tabs.addTab(self._clean_tab(), "Clean up")
        self.romanize_at = self.tabs.addTab(self._romanize_tab(), "Romanize")
        self._apply_settings()
        layout = QVBoxLayout(self)
        settings = button("Settings", lambda: open_settings(self))
        rescan = button("Rescan", self.scan)
        layout.addLayout(row(QLabel("Deck:"), self.deck, rescan, None, settings))
        layout.addWidget(self.tabs)
        self.resize(1050, 720)
        restoreGeom(self, "dupeEmbedder")
        self.show()
        self.scan()

    # Window plumbing

    def reject(self) -> None:
        self.close()

    def closeEvent(self, evt: QCloseEvent) -> None:
        if self.busy:
            evt.ignore()
            return
        saveGeom(self, "dupeEmbedder")
        aqt.dialogs.markClosed("DupeEmbedder")
        super().closeEvent(evt)

    def closeWithCallback(self, callback: Callable[[], None]) -> None:
        self.close()
        callback()

    def reopen(self, *_args: Any) -> None:
        self._apply_settings()
        self.scan()

    def _apply_settings(self) -> None:
        self.config = config()
        self.language = ops.language(self.config)
        self.tabs.setTabVisible(self.romanize_at, self.language.script is not None)
        self.embed_button.setVisible(bool(self.config.get("embeddings", {}).get("provider")))

    def _background(self, label: str, work: Callable[[], Any], done: Callable[[Any], None]) -> None:
        """Run `work` off the main thread, with the window blocked meanwhile."""
        if self.busy:
            return
        self.busy = True

        def success(result: Any) -> None:
            self.busy = False
            done(result)

        def failure(exc: Exception) -> None:
            self.busy = False
            showWarning(str(exc) or type(exc).__name__, parent=self)

        QueryOp(parent=self, op=lambda _col: work(), success=success).failure(
            failure
        ).with_progress(label).run_in_background()

    def _progress(self, label: str) -> Callable[[int, int], None]:
        def update(done: int, total: int) -> None:
            mw.taskman.run_on_main(
                lambda: mw.progress.update(label=f"{label} {done}/{total}", value=done, max=total)
            )

        return update

    def _change(self, op: Callable[[Any], Any], message: str) -> None:
        """Change the collection as one undoable step, then rescan."""

        def done(_changes: Any) -> None:
            tooltip(f"{message} Undo with Ctrl+Z in Anki's main window.", parent=self)
            self.scan()

        CollectionOp(self, op).success(done).run_in_background()

    # Scanning

    def scan(self) -> None:
        deck_id = self.deck.currentData()

        def work() -> tuple[list[Entry], list[Pair], list]:
            cards = ops.load_html(mw.col, self.config, deck_id)
            entries = prepare(ops.as_text(cards), self.language)
            tidied = [self._tidied(e, *card[1:]) for e, card in zip(entries, cards)]
            return entries, find_pairs(entries), tidied

        def done(result: tuple[list[Entry], list[Pair], list]) -> None:
            self.entries, self.pairs, self.tidied = result
            self.refresh()

        self._background("Scanning cards...", work, done)

    def _tidied(self, e: Entry, front: str, back: str) -> tuple[Entry, Entry, list[str]]:
        """A card, the same card with its formatting fixed, and what was fixed."""
        front, front_fixes = cleanup.tidy(front, self.language)
        back, back_fixes = cleanup.tidy(back, self.language)
        front, back = plain(front), plain(back)
        target, meaning = (back, front) if e.reversed else (front, back)
        fixes = list(dict.fromkeys(front_fixes + back_fixes))
        return e, replace(e, front=front, back=back, target=target, meaning=meaning), fixes

    def refresh(self) -> None:
        self._refresh_pairs()
        self._refresh_splits()
        self._refresh_clean()
        if self.language.script:
            self._refresh_romanize()

    def all_pairs(self) -> list[Pair]:
        """Local matches plus any from the AI sweep or embedder, minus dismissed."""
        by_id = {e.nid: e for e in self.entries}
        pairs = list(self.pairs)
        have = {p.ids for p in pairs}
        for ids, reason in self.swept.items():
            if ids not in have and all(i in by_id for i in ids):
                pairs.append(Pair(by_id[ids[0]], by_id[ids[1]], AI_FOUND, 1.0, reason))
                have.add(ids)
        for ids, score in self.close_pairs.items():
            if ids not in have and all(i in by_id for i in ids):
                pairs.append(Pair(by_id[ids[0]], by_id[ids[1]], CLOSE, score))
        return [p for p in pairs if not self.store.get("kept", p.a, p.b)]

    # Duplicates tab

    def _duplicates_tab(self) -> QWidget:
        self.kind = QComboBox()
        for name, kinds in (
            ("Best matches", {IDENTICAL, DUPLICATE, AI_FOUND}),
            ("AI says duplicate", None),
            (MEANING, {MEANING, CLOSE}),
            (SPELLING, {SPELLING}),
            ("Everything", {IDENTICAL, DUPLICATE, MEANING, SPELLING, AI_FOUND, CLOSE}),
        ):
            self.kind.addItem(name, kinds)
        self.kind.currentIndexChanged.connect(lambda _: self._refresh_pairs())
        self.count = QLabel()
        self.merge_all = button("Merge identical", self.merge_identical)
        top = row(
            QLabel("Show:"),
            self.kind,
            self.count,
            None,
            self.merge_all,
            button("Check with AI", self.judge, "Ask the AI about every pair shown here"),
            button(
                "AI sweep", self.sweep, "Send the whole deck to the AI to find missed duplicates"
            ),
        )
        self.embed_button = button("Embedding search", self.embed)
        top.addWidget(self.embed_button)

        self.table = CardTable(["Match", "AI verdict", "Card A", "Card B"], self._show_pair)
        header = self.table.horizontalHeader()
        for c, width in enumerate((130, 140, 370)):
            self.table.setColumnWidth(c, width)
        header.setStretchLastSection(True)

        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.keep_a, self.keep_b = QRadioButton(), QRadioButton()
        for choice in (self.keep_a, self.keep_b):
            choice.toggled.connect(self._fill_merge)
        self.front, self.back = text_box(), text_box()
        form = QFormLayout()
        form.addRow("Keep:", self.keep_a)
        form.addRow("", self.keep_b)
        form.addRow("Front:", self.front)
        form.addRow("Back:", self.back)
        self.pair_buttons = QWidget()
        actions = row(
            button("Merge", self.merge, "Save this text on the kept card and delete the other"),
            button("Keep both", self.keep_both, "Don't suggest this pair again"),
            button("Show in browser", self.browse_pair),
            None,
        )
        actions.setContentsMargins(0, 0, 0, 0)
        self.pair_buttons.setLayout(actions)
        lower = QWidget()
        below = QVBoxLayout(lower)
        below.addWidget(self.detail)
        below.addLayout(form)
        below.addWidget(self.pair_buttons)
        return self._page(top, self.table, lower)

    def _page(self, top: QLayout, table: QWidget, lower: QWidget) -> QWidget:
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(table)
        splitter.addWidget(lower)
        splitter.setStretchFactor(0, 1)
        splitter.setChildrenCollapsible(False)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addLayout(top)
        layout.addWidget(splitter, 1)
        return page

    def _verdict(self, pair: Pair) -> dict[str, str]:
        return self.store.get("verdicts", pair.a, pair.b) or {}

    def _refresh_pairs(self) -> None:
        pairs = self.all_pairs()
        identical = [p for p in pairs if p.kind == IDENTICAL]
        self.merge_all.setText(f"Merge {len(identical)} identical")
        self.merge_all.setEnabled(bool(identical))
        kinds = self.kind.currentData()
        if kinds is None:
            shown = [p for p in pairs if self._verdict(p).get("verdict") == assistant.DUPLICATE]
        else:
            shown = [p for p in pairs if p.kind in kinds]
        order = [assistant.DUPLICATE, None, assistant.RELATED, assistant.DIFFERENT]
        shown.sort(key=lambda p: order.index(self._verdict(p).get("verdict")))
        self.count.setText(f"{len(shown)} pairs")
        self.table.fill(
            shown,
            lambda p: [
                p.kind,
                AI_LABELS.get(self._verdict(p).get("verdict", ""), ""),
                f"{p.a.front}  →  {p.a.back}",
                f"{p.b.front}  →  {p.b.back}",
            ],
        )

    def _show_pair(self) -> None:
        pair: Pair | None = self.table.current()
        for widget in (self.pair_buttons, self.keep_a, self.keep_b, self.front, self.back):
            widget.setEnabled(pair is not None)
        if pair is None:
            self.detail.setText("Nothing to review here.")
            self.keep_a.setText("")
            self.keep_b.setText("")
            self.front.clear()
            self.back.clear()
            return
        best = ops.best_to_keep(mw.col, pair.ids)
        for choice, name, entry in ((self.keep_a, "A", pair.a), (self.keep_b, "B", pair.b)):
            media = ", has audio or images" if ops.has_media(mw.col, entry.nid) else ""
            choice.setText(f"Card {name} ({ops.reviews(mw.col, entry.nid)} reviews{media})")
            choice.blockSignals(True)
            choice.setChecked(entry.nid == best)
            choice.blockSignals(False)
        verdict = self._verdict(pair)
        notes = [pair.note, f"AI: {verdict['reason']}" if verdict.get("reason") else ""]
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setText("\n".join(n for n in notes if n))
        self._fill_merge()

    def _fill_merge(self) -> None:
        pair: Pair | None = self.table.current()
        if pair is None:
            return
        verdict = self._verdict(pair)
        kept = pair.a if self.keep_a.isChecked() else pair.b
        use_ai = verdict.get("verdict") == assistant.DUPLICATE
        self.front.setPlainText((use_ai and verdict.get("front")) or kept.front)
        self.back.setPlainText((use_ai and verdict.get("back")) or kept.back)

    def merge(self) -> None:
        pair: Pair | None = self.table.current()
        if pair is None:
            return
        keep, drop = pair.ids if self.keep_a.isChecked() else pair.ids[::-1]
        front, back = self.front.toPlainText().strip(), self.back.toPlainText().strip()
        if not front or not back:
            showWarning("Front and back can't be empty.", parent=self)
            return
        if ops.has_media(mw.col, drop) and not askUser(
            "The card being deleted has audio or images, which won't be copied over. Merge anyway?",
            parent=self,
            defaultno=True,
        ):
            return
        self._change(lambda col: ops.merge(col, keep, drop, front, back, self.config), "Merged.")

    def merge_identical(self) -> None:
        pairs = [
            p.ids
            for p in self.all_pairs()
            if p.kind == IDENTICAL and not any(ops.has_media(mw.col, n) for n in p.ids)
        ]
        if not pairs:
            tooltip("Identical cards with audio or images need merging one by one.", parent=self)
            return
        if askUser(
            f"Merge {len(pairs)} identical pairs? The most reviewed card of each is kept.",
            parent=self,
        ):
            self._change(lambda col: ops.merge_identical(col, pairs), "Merged identical cards.")

    def keep_both(self) -> None:
        if pair := self.table.current():
            self.store.put("kept", True, pair.a, pair.b)
            self.store.save()
            self._refresh_pairs()

    def browse_pair(self) -> None:
        if pair := self.table.current():
            self._browse(pair.ids)

    def _browse(self, nids: tuple[int, ...]) -> None:
        aqt.dialogs.open("Browser", mw, search=("nid:" + ",".join(map(str, nids)),))

    # AI and embeddings

    def _chat(self) -> Chat | None:
        try:
            return Chat(self.config.get("chat", {}))
        except Exception as exc:
            showWarning(str(exc), parent=self)
            return None

    def _ask_ai(
        self, label: str, work: Callable[[Callable], tuple[dict, str]], done: Callable[[dict], None]
    ) -> None:
        def finished(result: tuple[dict, str]) -> None:
            answers, error = result
            done(answers)
            self.store.save()
            self.refresh()
            if error:
                showWarning(f"Stopped early; {len(answers)} answers saved.\n\n{error}", parent=self)

        self._background(label, lambda: work(self._progress(label)), finished)

    def judge(self) -> None:
        pairs = [p for p in self.table.items if not self._verdict(p)]
        if not pairs:
            tooltip("Every pair shown has been checked.", parent=self)
            return
        if not (chat := self._chat()):
            return

        def done(answers: dict) -> None:
            for pair in pairs:
                if pair.ids in answers:
                    self.store.put("verdicts", answers[pair.ids], pair.a, pair.b)

        self._ask_ai(
            "Checking pairs...", lambda p: assistant.judge(chat, self.language, pairs, p), done
        )

    def sweep(self) -> None:
        if not self.entries or not (chat := self._chat()):
            return
        entries = self.entries
        have = {p.ids for p in self.pairs}

        def done(found: dict) -> None:
            self.swept.update(found)
            new = sum(ids not in have for ids in found)
            tooltip(f"The AI suggested {new} new pairs.", parent=self)

        self._ask_ai(
            "Sweeping the deck...", lambda p: assistant.sweep(chat, self.language, entries, p), done
        )

    def embed(self) -> None:
        settings = self.config["embeddings"]
        entries = self.entries
        label = "Embedding cards..."

        def work() -> dict[tuple[int, int], float]:
            vectors = embed_cached(
                Embedder(settings),
                [e.meaning for e in entries],
                user_files() / "embeddings.db",
                self._progress(label),
            )
            close = nearest(vectors, float(settings.get("threshold") or 0.9))
            return {(entries[i].nid, entries[j].nid): s for (i, j), s in close.items()}

        def done(found: dict[tuple[int, int], float]) -> None:
            self.close_pairs = found
            self.refresh()
            tooltip(f"{len(found)} pairs with close meanings.", parent=self)

        self._background(label, work, done)

    # Split tab

    def _split_tab(self) -> QWidget:
        self.split_count = QLabel()
        top = row(
            self.split_count,
            None,
            button("Suggest with AI", self.suggest_splits, "Ask the AI how to split these cards"),
        )
        self.split_table = CardTable(["AI verdict", "Front", "Back"], self._show_split)
        self.split_table.setColumnWidth(0, 110)
        self.split_table.setColumnWidth(1, 430)
        self.split_table.horizontalHeader().setStretchLastSection(True)
        self.split_note = QLabel()
        self.split_note.setWordWrap(True)
        self.parts = QTableWidget(0, 3)
        self.parts.setHorizontalHeaderLabels(["Front", "Back", "Already in your deck"])
        self.parts.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.parts.setMinimumHeight(150)
        lower = QWidget()
        layout = QVBoxLayout(lower)
        layout.addWidget(self.split_note)
        layout.addWidget(self.parts)
        layout.addLayout(
            row(
                button("Split", self.split, "Makes a card from each ticked row"),
                button("Leave as is", self.leave_whole, "Don't suggest splitting this card again"),
                button("Add row", lambda: self._add_part("", "")),
                button("Remove row", lambda: self.parts.removeRow(self.parts.currentRow())),
                None,
            )
        )
        return self._page(top, self.split_table, lower)

    @staticmethod
    def _is_list(e: Entry) -> bool:
        return len(alternatives(e.target)) < 2 and is_word_list(e.meaning)

    def _packed(self, e: Entry) -> bool:
        return len(alternatives(e.target)) > 1 or self._is_list(e)

    def _add_part(self, front: str, back: str) -> None:
        """Ticked unless another card already teaches it."""
        known = find_known(self.single, front, back, self.language) if front else None
        r = self.parts.rowCount()
        self.parts.insertRow(r)
        first = QTableWidgetItem(front)
        first.setCheckState(Qt.CheckState.Unchecked if known else Qt.CheckState.Checked)
        there = QTableWidgetItem(f"{known.front}  →  {known.back}" if known else "")
        there.setFlags(there.flags() & ~Qt.ItemFlag.ItemIsEditable)
        for c, cell in enumerate((first, QTableWidgetItem(back), there)):
            self.parts.setItem(r, c, cell)

    def _refresh_splits(self) -> None:
        def answer(e: Entry) -> dict:
            return self.store.get("splits", e) or {}

        packed = [e for e in self.entries if self._packed(e)]
        self.single = [e for e in self.entries if not self._packed(e)]
        cards = [e for e in packed if not self.store.get("whole", e)]
        cards.sort(key=lambda e: {True: 0, None: 1, False: 2}[answer(e).get("split")])
        self.split_count.setText(f"{len(cards)} cards with more than one thing on them")
        label = {True: "Split", False: "Leave as is", None: ""}
        self.split_table.fill(cards, lambda e: [label[answer(e).get("split")], e.front, e.back])

    def _show_split(self) -> None:
        self.parts.setRowCount(0)
        e: Entry | None = self.split_table.current()
        if e is None:
            self.split_note.setText("Nothing to split.")
            return
        answer = self.store.get("splits", e) or {}
        parts = answer.get("parts") or self._simple_split(e)
        self.split_note.setTextFormat(Qt.TextFormat.PlainText)
        self.split_note.setText(f"AI: {answer['reason']}" if answer.get("reason") else "")
        for front, back in parts:
            self._add_part(front, back)

    @staticmethod
    def _simple_split(e: Entry) -> list[tuple[str, str]]:
        """Pair the slashes up when both sides have the same number."""
        fronts, backs = (re.split(r"\s*/\s*", side) for side in (e.front, e.back))
        if len(fronts) == len(backs) > 1 and all(fronts) and all(backs):
            return list(zip(fronts, backs))
        return [(e.front, e.back)]

    def split(self) -> None:
        e: Entry | None = self.split_table.current()
        if e is None:
            return
        self.parts.setCurrentCell(-1, -1)  # commits a cell still being edited
        parts, unticked = [], 0
        for r in range(self.parts.rowCount()):
            cells = [self.parts.item(r, c) for c in (0, 1)]
            front, back = (cell.text().strip() if cell else "" for cell in cells)
            if bool(front) != bool(back):
                showWarning(f"Row {r + 1} needs both a front and a back.", parent=self)
                return
            if front and cells[0].checkState() == Qt.CheckState.Checked:
                parts.append((front, back))
            elif front:
                unticked += 1
        if len(parts) + unticked < 2:
            showWarning("Add at least two rows to split this card.", parent=self)
            return
        if ops.has_media(mw.col, e.nid):
            showWarning("This card has audio or images. Split it in the browser.", parent=self)
            return
        if not parts and not askUser(
            "No rows are ticked, so this deletes the card without making new ones. Delete it?",
            parent=self,
            defaultno=True,
        ):
            return
        # A list's review history says nothing about any one word on it.
        reuse = not self._is_list(e)
        self._change(
            lambda col: ops.split(col, e.nid, parts, self.config, reuse),
            f"Replaced with {len(parts)} cards.",
        )

    def leave_whole(self) -> None:
        if e := self.split_table.current():
            self.store.put("whole", True, e)
            self.store.save()
            self._refresh_splits()

    def suggest_splits(self) -> None:
        cards = [e for e in self.split_table.items if not self.store.get("splits", e)]
        if not cards:
            tooltip("Every card shown has been checked.", parent=self)
            return
        if not (chat := self._chat()):
            return

        def done(answers: dict) -> None:
            for e in cards:
                if e.nid in answers:
                    self.store.put("splits", answers[e.nid], e)

        self._ask_ai(
            "Suggesting splits...", lambda p: assistant.split(chat, self.language, cards, p), done
        )

    # Clean up tab

    def _proofread_prompt(self) -> str:
        return assistant.proofread_prompt(
            self.language, self.config.get("proofreading_rules") or []
        )

    def _proofread_section(self) -> str:
        """Answers are kept per set of instructions, so new rules mean a new check."""
        digest = hashlib.sha256(self._proofread_prompt().encode()).hexdigest()[:12]
        return f"proofread-{digest}"

    def _clean_tab(self) -> QWidget:
        self.clean_kind = QComboBox()
        for kind in ("Everything", *CLEAN_KINDS):
            self.clean_kind.addItem(kind)
        self.clean_kind.currentIndexChanged.connect(lambda _: self._refresh_clean())
        self.clean_count = QLabel()
        self.tidy_all = button("Fix formatting", self.fix_formatting)
        self.label_all = button("Save labels", self.save_labels, "Only bracketed labels change")
        top = row(
            QLabel("Show:"),
            self.clean_kind,
            self.clean_count,
            None,
            self.tidy_all,
            self.label_all,
            button("Proofread with AI", self.proofread, "Check spelling, grammar and meaning"),
        )
        self.clean_table = CardTable(["Type", "Now", "After"], self._show_clean)
        self.clean_table.setColumnWidth(0, 110)
        self.clean_table.setColumnWidth(1, 440)
        self.clean_table.horizontalHeader().setStretchLastSection(True)
        self.clean_note = QLabel()
        self.clean_note.setWordWrap(True)
        self.clean_note.setTextFormat(Qt.TextFormat.PlainText)
        self.clean_front, self.clean_back = text_box(), text_box()
        form = QFormLayout()
        form.addRow("Front:", self.clean_front)
        form.addRow("Back:", self.clean_back)
        lower = QWidget()
        layout = QVBoxLayout(lower)
        layout.addWidget(self.clean_note)
        layout.addLayout(form)
        layout.addLayout(
            row(
                button("Save card", self.save_clean),
                button("Skip", self.skip_clean, "Leave this card alone from now on"),
                button("Show in browser", self.browse_clean),
                None,
            )
        )
        return self._page(top, self.clean_table, lower)

    def _refresh_clean(self) -> None:
        rows = []
        section = self._proofread_section()
        for e, tidied, fixes in self.tidied:
            answer = self.store.get(section, tidied) or {}
            if (fixes or answer) and not self.store.get("clean_skip", e):
                rows.append(CleanRow(e, tidied, fixes, answer))
        self.to_tidy = [r.entry.nid for r in rows if r.fixes]
        self.tidy_all.setText(f"Fix formatting on {len(self.to_tidy)} cards")
        self.tidy_all.setEnabled(bool(self.to_tidy))
        self.labelled = [r for r in rows if r.kind == LABELS]
        self.label_all.setText(f"Save {len(self.labelled)} labels")
        self.label_all.setEnabled(bool(self.labelled))
        shown = self.clean_kind.currentText()
        rows = [r for r in rows if shown in ("Everything", r.kind)]
        rows.sort(key=lambda r: CLEAN_KINDS.index(r.kind))
        self.clean_count.setText(f"{len(rows)} cards")
        self.clean_table.fill(
            rows,
            lambda r: [
                r.kind,
                f"{r.entry.front}  →  {r.entry.back}",
                f"{r.front}  →  {r.back}",
            ],
        )

    def _show_clean(self) -> None:
        r: CleanRow | None = self.clean_table.current()
        self.clean_front.setPlainText(r.front if r else "")
        self.clean_back.setPlainText(r.back if r else "")
        if r is None:
            self.clean_note.setText("Nothing to clean up here.")
            return
        notes = []
        if r.answer.get("question"):
            notes.append(f"Check: {r.answer['question']}")
        if r.answer.get("reason"):
            notes.append(f"AI: {r.answer['reason']}")
        known = cleanup.spellings(self.entries, self.language) if r.answer else {}
        unseen = cleanup.new_spellings(r.tidied, r.front, r.back, known, self.language)
        if r.answer and unseen:
            notes.append(f"Not spelled this way anywhere else in your deck: {', '.join(unseen)}")
        if r.fixes:
            notes.append(f"Formatting: {', '.join(r.fixes)}")
        self.clean_note.setText("\n".join(notes))

    def fix_formatting(self) -> None:
        nids = self.to_tidy
        if askUser(f"Fix formatting on {len(nids)} cards? The words don't change.", parent=self):
            self._change(lambda col: ops.tidy_notes(col, nids, self.config), "Formatting fixed.")

    def proofread(self) -> None:
        section, prompt = self._proofread_section(), self._proofread_prompt()
        cards = [
            (e, tidied)
            for e, tidied, _ in self.tidied
            if self.store.get(section, tidied) is None and not self.store.get("clean_skip", e)
        ]
        if not cards:
            tooltip("Every card has been proofread.", parent=self)
            return
        if not (chat := self._chat()):
            return
        if not askUser(
            f"Send {len(cards)} cards to {chat.cfg['model']} for proofreading?\n\n"
            "Split cards and merge duplicates first, so you don't pay to check cards twice.",
            parent=self,
        ):
            return
        known = cleanup.spellings(self.entries, self.language)
        request = [(t, cleanup.variants(t, known, self.language)) for _, t in cards]

        def done(answers: dict) -> None:
            for _, tidied in cards:
                if tidied.nid in answers:
                    self.store.put(section, answers[tidied.nid], tidied)

        self._ask_ai(
            "Proofreading...", lambda p: assistant.proofread(chat, prompt, request, p), done
        )

    def save_clean(self) -> None:
        r: CleanRow | None = self.clean_table.current()
        if r is None:
            return
        front = self.clean_front.toPlainText().strip()
        back = self.clean_back.toPlainText().strip()
        if not front or not back:
            showWarning("Front and back can't be empty.", parent=self)
            return
        if r.answer:
            self._mark_proofread(r.entry, front, back)
            self.store.save()
        card = (r.entry.nid, front, back)
        self._change(lambda col: ops.rewrite(col, [card], self.config), "Card saved.")

    def _mark_proofread(self, e: Entry, front: str, back: str) -> None:
        """The result has been looked at, so don't pay to proofread it again."""
        _, saved, _ = self._tidied(e, to_html(front), to_html(back))
        self.store.put(self._proofread_section(), {}, saved)

    def save_labels(self) -> None:
        rows = [r for r in self.labelled if not ops.has_media(mw.col, r.entry.nid)]
        if not rows or not askUser(
            f"Save the label changes on {len(rows)} cards? "
            "To look through them first, choose Labels in the Show list.",
            parent=self,
        ):
            return
        for r in rows:
            self._mark_proofread(r.entry, r.front, r.back)
        self.store.save()
        cards = [(r.entry.nid, r.front, r.back) for r in rows]
        self._change(lambda col: ops.rewrite(col, cards, self.config), "Labels saved.")

    def skip_clean(self) -> None:
        if r := self.clean_table.current():
            self.store.put("clean_skip", True, r.entry)
            self.store.put("clean_skip", True, r.tidied)
            self.store.save()
            self._refresh_clean()

    def browse_clean(self) -> None:
        if r := self.clean_table.current():
            self._browse((r.entry.nid,))

    # Romanize tab

    def _romanize_tab(self) -> QWidget:
        self.roman_count = QLabel()
        top = row(self.roman_count, None, button("Suggest with AI", self.suggest_romanized))
        self.roman_table = CardTable(["Suggestion", "Front", "Back"], self._show_roman)
        self.roman_table.setColumnWidth(0, 110)
        self.roman_table.setColumnWidth(1, 430)
        self.roman_table.horizontalHeader().setStretchLastSection(True)
        self.roman_note = QLabel()
        self.roman_note.setWordWrap(True)
        self.roman_front, self.roman_back = text_box(), text_box()
        form = QFormLayout()
        form.addRow("Front:", self.roman_front)
        form.addRow("Back:", self.roman_back)
        lower = QWidget()
        layout = QVBoxLayout(lower)
        layout.addWidget(self.roman_note)
        layout.addLayout(form)
        layout.addLayout(row(button("Save card", self.save_roman), None))
        return self._page(top, self.roman_table, lower)

    @staticmethod
    def _saved_rewrites() -> dict[int, dict[str, str]]:
        """Prepared suggestions from user_files/rewrites.json, if there are any."""
        path = user_files() / "rewrites.json"
        if not path.exists():
            return {}
        return {int(r["note_id"]): r for r in json.loads(path.read_text(encoding="utf-8"))}

    def _refresh_romanize(self) -> None:
        cards = [e for e in self.entries if self.language.script.search(e.front + e.back)]
        self.roman_count.setText(f"{len(cards)} cards contain {self.language.name} script")
        self.roman_table.fill(
            cards, lambda e: ["Ready" if e.nid in self.rewrites else "", e.front, e.back]
        )

    def _show_roman(self) -> None:
        e: Entry | None = self.roman_table.current()
        new = self.rewrites.get(e.nid, {}) if e else {}
        self.roman_front.setPlainText(new.get("front") or (e.front if e else ""))
        self.roman_back.setPlainText(new.get("back") or (e.back if e else ""))
        self.roman_note.setTextFormat(Qt.TextFormat.PlainText)
        self.roman_note.setText(new.get("note", ""))

    def suggest_romanized(self) -> None:
        cards = [e for e in self.roman_table.items if e.nid not in self.rewrites]
        if not cards:
            tooltip("Nothing left to suggest.", parent=self)
            return
        if not (chat := self._chat()):
            return
        # Longer cards show more of the learner's spelling habits.
        clean = [e for e in self.entries if not self.language.script.search(e.front + e.back)]
        samples = sorted(clean, key=lambda e: -len(e.target))[:200:4]
        self._ask_ai(
            "Romanizing...",
            lambda p: assistant.romanize(chat, self.language, cards, samples, p),
            self.rewrites.update,
        )

    def save_roman(self) -> None:
        e: Entry | None = self.roman_table.current()
        if e is None:
            return
        front = self.roman_front.toPlainText().strip()
        back = self.roman_back.toPlainText().strip()
        if not front or not back:
            showWarning("Front and back can't be empty.", parent=self)
            return
        self._change(
            lambda col: ops.rewrite(col, [(e.nid, front, back)], self.config), "Card saved."
        )
