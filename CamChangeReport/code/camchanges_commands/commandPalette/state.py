"""What the palette remembers between clicks."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class State:
    job: dict | None = None            # the open program: see versions.describe
    versions: list[dict] = field(default_factory=list)   # numbered ones
    older_open: int = 0                # other open documents of the same file
    progress: str = ''                 # what is running; '' when nothing is
    error: str = ''
    notice: str = ''
    comparison: dict | None = None
    pictures: dict[str, dict] = field(default_factory=dict)
    notes: dict[str, dict] = field(default_factory=dict)
    folder: Path | None = None         # where this program's files are kept


state = State()
