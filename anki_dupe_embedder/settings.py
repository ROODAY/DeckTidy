"""The settings window."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import aqt
from aqt import mw
from aqt.qt import *

from .languages import LANGUAGES
from .providers import CHAT_PRESETS, EMBEDDING_PRESETS

ADDON = __name__.split(".")[0]
NAMES = {
    "": "Off",
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "deepseek": "DeepSeek",
    "voyage": "Voyage AI",
    "ollama": "Ollama (on this computer)",
    "custom": "Other OpenAI-style server",
}
# These only make sense for the provider they were entered for.
PER_PROVIDER = ("api_key", "model", "base_url")


def config() -> dict[str, Any]:
    return mw.addonManager.getConfig(ADDON) or {}


def choice(options: dict[str, str], value: str) -> QComboBox:
    box = QComboBox()
    for key, label in options.items():
        box.addItem(label, key)
    if box.findData(value) < 0:  # keep a value typed into the JSON by hand
        box.addItem(value, value)
    box.setCurrentIndex(box.findData(value))
    return box


class ProviderFields:
    """Provider, key, model and address, for either chat or embeddings."""

    def __init__(self, form: QFormLayout, saved: dict[str, Any], presets: dict, optional: bool):
        self.presets = presets
        names = ["", *presets] if optional else list(presets)
        self.provider = choice({n: NAMES[n] for n in names}, saved.get("provider", ""))
        self.boxes = {name: QLineEdit(str(saved.get(name) or "")) for name in PER_PROVIDER}
        self.boxes["api_key"].setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Provider", self.provider)
        form.addRow("API key", self.boxes["api_key"])
        form.addRow("Model", self.boxes["model"])
        form.addRow("Server address", self.boxes["base_url"])
        self.before = self.provider.currentData()
        self.typed: dict[str, dict[str, str]] = {}
        self.provider.currentIndexChanged.connect(lambda _: self._switch())
        self._hints()

    def _switch(self) -> None:
        """Swap in the new provider's values, so a key is never sent to the wrong company."""
        self.typed[self.before] = {name: box.text() for name, box in self.boxes.items()}
        self.before = self.provider.currentData()
        values = self.typed.get(self.before, {})
        for name, box in self.boxes.items():
            box.setText(values.get(name, ""))
        self._hints()

    def _hints(self) -> None:
        name = self.provider.currentData()
        preset = self.presets.get(name, {})
        env = preset.get("env")
        self.boxes["api_key"].setPlaceholderText(f"Or set {env}" if env else "Not needed")
        if name == "custom":
            self.boxes["api_key"].setPlaceholderText("If the server needs one")
        for field in ("model", "base_url"):
            self.boxes[field].setPlaceholderText(preset.get(field, "Required"))
        for box in self.boxes.values():
            box.setEnabled(bool(name))
            if not name:
                box.setPlaceholderText("")

    def values(self) -> dict[str, str]:
        boxes = {name: box.text().strip() for name, box in self.boxes.items()}
        return {"provider": self.provider.currentData(), **boxes}


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Deck Tidy Settings")
        self.saved = saved = config()
        chat, embeddings = saved.get("chat", {}), saved.get("embeddings", {})

        chat_box = QGroupBox("AI")
        form = QFormLayout(chat_box)
        self.chat = ProviderFields(form, chat, CHAT_PRESETS, optional=False)
        self.effort = choice(
            {"low": "Low", "medium": "Medium", "high": "High", "": "Not set"},
            chat.get("effort", ""),
        )
        self.effort.setToolTip("Higher costs more. Choose Not set for models without this option.")
        form.addRow("Effort", self.effort)
        self.chat.provider.currentIndexChanged.connect(lambda _: self._effort_applies())
        self._effort_applies()

        cards_box = QGroupBox("Cards")
        form = QFormLayout(cards_box)
        self.language = choice(
            {key: "Other" if key == "other" else lang.name for key, lang in LANGUAGES.items()},
            saved.get("language", "tamil"),
        )
        self.front = QLineEdit(saved.get("front_field", ""))
        self.front.setPlaceholderText("First field")
        self.back = QLineEdit(saved.get("back_field", ""))
        self.back.setPlaceholderText("Second field")
        self.rules = QPlainTextEdit("\n".join(saved.get("proofreading_rules") or []))
        self.rules.setPlaceholderText("Write numbers as digits on the English side.")
        self.rules.setTabChangesFocus(True)
        self.rules.setFixedHeight(80)
        self.warn = QCheckBox("Warn before adding a card I may already have")
        self.warn.setChecked(bool(saved.get("warn_when_adding", True)))
        form.addRow("Language", self.language)
        form.addRow("Front field name", self.front)
        form.addRow("Back field name", self.back)
        form.addRow("Proofreading rules,\none per line", self.rules)
        form.addRow(self.warn)

        embed_box = QGroupBox("Embedding search (optional)")
        form = QFormLayout(embed_box)
        self.embeddings = ProviderFields(form, embeddings, EMBEDDING_PRESETS, optional=True)
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(0, 1)
        self.threshold.setSingleStep(0.01)
        self.threshold.setValue(float(embeddings.get("threshold", 0.9)))
        form.addRow("Closeness needed", self.threshold)

        note = QLabel("API keys are stored as plain text in the add-on's folder and aren't synced.")
        note.setWordWrap(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        for item in (chat_box, cards_box, embed_box, note, buttons):
            layout.addWidget(item)
        self.resize(520, self.sizeHint().height())

    def _effort_applies(self) -> None:
        self.effort.setEnabled(self.chat.provider.currentData() == "anthropic")

    def values(self) -> dict[str, Any]:
        new = deepcopy(self.saved)
        new.setdefault("chat", {}).update(self.chat.values(), effort=self.effort.currentData())
        new.setdefault("embeddings", {}).update(
            self.embeddings.values(), threshold=round(self.threshold.value(), 2)
        )
        rules = [line.strip() for line in self.rules.toPlainText().splitlines()]
        new.update(
            language=self.language.currentData(),
            front_field=self.front.text().strip(),
            back_field=self.back.text().strip(),
            proofreading_rules=[r for r in rules if r],
            warn_when_adding=self.warn.isChecked(),
        )
        return new

    def accept(self) -> None:
        mw.addonManager.writeConfig(ADDON, self.values())
        super().accept()


def open_settings(parent: QWidget | None = None) -> None:
    """Edit the settings and apply them to the main window if it is open."""
    if SettingsDialog(parent or mw.app.activeWindow() or mw).exec():
        window = aqt.dialogs._dialogs["DupeEmbedder"][1]
        if window:
            window.reopen()
