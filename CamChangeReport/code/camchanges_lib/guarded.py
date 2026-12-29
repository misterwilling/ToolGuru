"""Read from Fusion without letting one refused detail stop the whole job.

Fusion raises for some properties of some objects (an operation with no
toolpath, a feature with a broken reference). What it refused is counted and
told in the report, never passed over in silence.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from typing import Any


class Reader:
    def __init__(self) -> None:
        self._refused: Counter[str] = Counter()

    def get(self, what: str, read: Callable[[], Any], default: Any = None) -> Any:
        try:
            return read()
        except (RuntimeError, AttributeError, TypeError, ValueError):
            self._refused[what] += 1
            return default

    def problems(self) -> list[str]:
        return [f'{what} ({n} times)' if n > 1 else what
                for what, n in self._refused.most_common()]


def quiet(read: Callable[[], Any]) -> Any:
    """For details that not everything has, or that only refine what is
    already recorded: None when Fusion will not give one."""
    try:
        return read()
    except (RuntimeError, AttributeError):
        return None


def items(collection: Any) -> list:
    """Everything in a Fusion collection (PY-7)."""
    return [collection.item(i) for i in range(collection.count)] if collection else []


def short_type(entity: Any) -> str:
    """'ExtrudeFeature' for 'adsk::fusion::ExtrudeFeature'."""
    return str(entity.objectType).rsplit('::', 1)[-1]


def words(type_name: str) -> str:
    """'Extrude feature' for 'ExtrudeFeature'."""
    text = ''.join(f' {c.lower()}' if c.isupper() and i else c for i, c in enumerate(type_name))
    return text.replace('b rep ', '').strip().capitalize()


def unversioned(name: str) -> str:
    """A component's or occurrence's name without the version Fusion puts in
    it for a saved design: 'Vise v3:1' and 'Vise v4:1' are the same part."""
    return re.sub(r' v\d+(?=:\d+|\+|$)', '', name)
