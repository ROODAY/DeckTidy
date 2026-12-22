"""Packs the add-on into dist/anki_dupe_embedder.ankiaddon."""

import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
SOURCE = ROOT / "anki_dupe_embedder"
# user_files and meta.json hold API keys and card text, so only ship known types.
FILES = [*SOURCE.glob("*.py"), *(SOURCE / n for n in ("config.json", "config.md", "manifest.json"))]


def build() -> Path:
    target = ROOT / "dist" / "anki_dupe_embedder.ankiaddon"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(FILES):
            z.write(path, path.name)
    return target


if __name__ == "__main__":
    print(build())
