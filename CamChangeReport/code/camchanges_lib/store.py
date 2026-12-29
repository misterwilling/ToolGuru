"""Fingerprints and notes on this PC, under `~/.camchangereport`.

One folder per program, named from a hash of its hub id. Nothing goes in the
add-in's folder or in the program itself.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def data_dir() -> Path:
    return Path.home() / '.camchangereport'


def job_dir(file_id: str, root: Path | None = None) -> Path:
    name = hashlib.sha256(file_id.encode('utf-8')).hexdigest()[:16]
    folder = (root or data_dir()) / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save_fingerprint(folder: Path, snapshot: dict) -> Path:
    path = folder / f"{snapshot['content']}.json"
    path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')
    return path


def load_notes(folder: Path, before: str) -> dict[str, dict]:
    """Notes written while comparing with the older state `before` (its
    content id), so they are found again however that state is opened. Without any,
    the last ones typed for this program: an update of the add-in that reads more
    gives the same state another content id."""
    path = _notes_path(folder, before)
    if not path.exists():
        path = max(folder.glob('notes-*.json'), key=lambda p: p.stat().st_mtime, default=None)
    return json.loads(path.read_text(encoding='utf-8')) if path else {}


def save_notes(folder: Path, before: str, notes: dict[str, dict]) -> None:
    path = _notes_path(folder, before)
    fresh = path.with_suffix('.tmp')
    fresh.write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding='utf-8')
    fresh.replace(path)   # a crash while writing must not lose typed notes


def _notes_path(folder: Path, before: str) -> Path:
    return folder / f'notes-{before}.json'
