"""Pair the setups, operations and features of two versions."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Hashable


def pair_up(before: list[dict], after: list[dict],
            keys: list[Callable[[dict], Hashable | None]],
            accept: Callable[[dict, dict], bool] = lambda a, b: True,
            ) -> list[tuple[int, int, int]]:
    """Pairs as (index before, index after, which key matched), trying each
    key in turn on what is still unpaired. A key that is None, or that is
    shared by several items on either side, pairs nothing."""
    left, right = set(range(len(before))), set(range(len(after)))
    pairs = []
    for rank, key in enumerate(keys):
        old, new = _unique(before, left, key), _unique(after, right, key)
        for value, i in old.items():
            j = new.get(value)
            if j is not None and accept(before[i], after[j]):
                pairs.append((i, j, rank))
                left.discard(i)
                right.discard(j)
    return sorted(pairs, key=lambda p: p[1])


def _unique(items: list[dict], open_: set[int],
            key: Callable[[dict], Hashable | None]) -> dict[Hashable, int]:
    found: dict[Hashable, int] = {}
    repeated = set()
    for i in sorted(open_):
        value = key(items[i])
        if value is None:
            continue
        if value in found:
            repeated.add(value)
        found[value] = i
    return {value: i for value, i in found.items() if value not in repeated}


def moved(old_positions: list[int]) -> set[int]:
    """Given old positions in their new order, the fewest items (by index in
    the list) that must have moved to get that order."""
    tails: list[int] = []
    tail_index: list[int] = []
    previous = [-1] * len(old_positions)
    for i, position in enumerate(old_positions):
        at = bisect_left(tails, position)
        previous[i] = tail_index[at - 1] if at else -1
        if at == len(tails):
            tails.append(position)
            tail_index.append(i)
        else:
            tails[at] = position
            tail_index[at] = i
    kept = set()
    i = tail_index[-1] if tail_index else -1
    while i != -1:
        kept.add(i)
        i = previous[i]
    return set(range(len(old_positions))) - kept
