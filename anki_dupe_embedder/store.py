"""Local files: decisions and answers already given, and the embedding cache."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from array import array
from contextlib import closing
from pathlib import Path
from typing import Any

from .match import Entry


def fingerprint(*entries: Entry) -> str:
    """Changes when a card is edited, so an edited card is looked at again."""
    parts = sorted([e.nid, e.front, e.back] for e in entries)
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]


class Store:
    """JSON file of dismissed items and model answers, keyed by fingerprint."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, dict[str, Any]] = {}
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))

    def get(self, section: str, *entries: Entry) -> Any:
        return self.data.get(section, {}).get(fingerprint(*entries))

    def put(self, section: str, value: Any, *entries: Entry) -> None:
        self.data.setdefault(section, {})[fingerprint(*entries)] = value

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, self.path)


def _unit(vector: list[float]) -> array:
    size = math.sqrt(sum(x * x for x in vector)) or 1.0
    return array("f", (x / size for x in vector))


def embed_cached(embedder, texts: list[str], path: Path, progress=None, batch=100) -> list[array]:
    """Unit vectors for texts, only sending ones not embedded before."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("create table if not exists v (model, text, data, primary key (model, text))")
        rows = db.execute("select text, data from v where model = ?", (embedder.model,))
        known = {text: array("f", data) for text, data in rows}
        missing = [t for t in dict.fromkeys(texts) if t not in known]
        for start in range(0, len(missing), batch):
            chunk = missing[start : start + batch]
            for text, vector in zip(chunk, embedder.embed(chunk)):
                known[text] = _unit(vector)
                db.execute(
                    "insert or replace into v values (?, ?, ?)",
                    (embedder.model, text, known[text].tobytes()),
                )
            db.commit()
            if progress:
                progress(min(start + batch, len(missing)), len(missing))
    return [known[t] for t in texts]
