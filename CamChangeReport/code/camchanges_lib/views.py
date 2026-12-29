"""Which pictures to take, worked out from the comparison. Pure Python."""

from __future__ import annotations

import math

MAX_PAIRS = 2           # a short report has no room for more
_WHOLE = 0.85           # a body this much of the whole part is already shown
# From the front, right and above: the usual "iso" corner view.
_DIRECTION = (1 / math.sqrt(3), -1 / math.sqrt(3), 1 / math.sqrt(3))


def plan(before: dict, after: dict, comparison: dict) -> list[dict]:
    """Each picture pair: a title, which sides exist, and the one camera both
    sides share."""
    old = {b['key']: b for b in before['design']['bodies'] if b['box'] and b['visible']}
    new = {b['key']: b for b in after['design']['bodies'] if b['box'] and b['visible']}
    if not old and not new:
        return []
    # What the setups machine, or everything when they do not say.
    parts = [s['part'] for side in (before, after) for s in side.get('setups', [])
             if s.get('part')]
    whole = _union(parts or [b['box'] for b in list(old.values()) + list(new.values())])
    changed = [e for s in comparison['sections'] if s['id'] == 'bodies' for e in s['entries']]
    cad = comparison['summary']['cad']
    # Two pictures of a part that is the same tell nothing.
    pairs = [{'title': 'Whole part', 'sides': ['before', 'after'], 'camera': _camera(whole)}
             ] if cad['part'] else []

    def size(entry: dict) -> float:
        key = entry['id'].removeprefix('body:')
        return max((_diagonal(b[key]['box']) for b in (old, new) if key in b), default=0)
    changed.sort(key=size, reverse=True)
    most = MAX_PAIRS if cad['part'] else 1
    for entry in changed:
        if len(pairs) >= most:
            break
        key = entry['id'].removeprefix('body:')
        sides = [side for side, bodies in (('before', old), ('after', new)) if key in bodies]
        if not sides:
            continue
        box = _union([bodies[key]['box'] for bodies in (old, new) if key in bodies])
        both = _diagonal(_union([box, whole]))
        if pairs and min(_diagonal(box), _diagonal(whole)) >= _WHOLE * both:
            continue
        camera = _camera(box)
        if any(pair['camera'] == camera for pair in pairs):
            continue   # a copy in the same place gives the same picture
        # Shown from both versions even when the body is only in one: the
        # empty place is the point.
        pairs.append({'title': entry['title'], 'sides': ['before', 'after'],
                      'camera': camera})
    return pairs


def _union(boxes: list[list[float]]) -> list[float]:
    return ([min(b[k] for b in boxes) for k in range(3)]
            + [max(b[k + 3] for b in boxes) for k in range(3)])


def _diagonal(box: list[float]) -> float:
    return math.dist(box[:3], box[3:])


def _camera(box: list[float]) -> dict:
    size = max(_diagonal(box), 0.1)
    target = [(box[k] + box[k + 3]) / 2 for k in range(3)]
    return {'target': target,
            'eye': [target[k] + _DIRECTION[k] * size * 3 for k in range(3)],
            'extent': size * 1.05}
