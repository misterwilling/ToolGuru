"""Which pictures to take, worked out from the comparison. Pure Python.

One pair for each area worth it, with the toolpaths of that area before and
now from one shared view, and one of the part if the part itself changed.
"""

from __future__ import annotations

import math

CAD = 'cad'             # the id of the pair without toolpaths
MOST = 10               # areas with a picture; more would not fit in the report
# Where the way in cuts too, or keeps clear of an edge. Elsewhere it hides the passes.
_LEADS_TELL = ('outside', 'wall', 'edge')
_MARGIN = 1.4           # around what is cut, because the tool runs outside of it
_SHAPE = 3 / 4          # of a picture, height to width; Fusion fits the height
_CONTEXT = 0.35         # a small feature is shown with this much of the part
# From the front, right and above: the usual "iso" corner view.
_CORNER = (1 / math.sqrt(3), -1 / math.sqrt(3), 1 / math.sqrt(3))
_TILT = (0.3, 0.4)      # right and up off the tool axis, so that depth shows


def plan(before: dict, after: dict, comparison: dict) -> list[dict]:
    """Each pair: an id, the one camera both sides share, and for each side the
    operations to show, or the reason there can be no picture."""
    parts = [s['part'] for side in (before, after) for s in side.get('setups', [])
             if s.get('part')]
    # What the setups machine, or everything when they do not say.
    whole = parts or [b['box'] for side in (before, after) for b in side['design']['bodies']
                      if b['box'] and b['visible']]
    if not whole:
        return []
    part = _union(whole)
    pairs = [{'id': CAD, 'camera': _camera(part, None), 'operations': {'before': [], 'after': []},
              'toolpaths': False, 'leads': False, 'missing': {}}] if comparison['summary']['cad']['part'] else []
    for area in ranked(comparison['summary']['areas'])[:MOST]:
        paths = area['paths']
        boxes = [box for side in paths.values() for path in side for box in path['boxes']]
        missing = {side: 'its toolpath is out of date or missing' for side, found in paths.items()
                   if found and any(p['state'] != 'valid' for p in found)}
        pairs.append({
            'id': area['id'], 'camera': _camera(_union(boxes) if boxes else part, _axis(paths), part),
            'operations': {side: [p['id'] for p in found] if side not in missing else []
                           for side, found in paths.items()},
            'toolpaths': True, 'leads': area['kind'] in _LEADS_TELL, 'missing': missing})
    return pairs


def ranked(areas: list[dict]) -> list[dict]:
    """The areas a picture says something about, the best first."""
    def worth(area: dict) -> tuple:
        return (area['kind'] != 'edge', area['status'] in ('new', 'gone'),
                abs(len(area['now']) - len(area['before'])),
                abs((area['timeNow'] or 0) - (area['timeBefore'] or 0)))
    return sorted((a for a in areas if tells(a)), key=worth, reverse=True)


def tells(area: dict) -> bool:
    """A hole is one thin line whatever makes it, and a flat the same rows over the same
    face with any tool, unless it is new or gone."""
    return area['kind'] not in ('hole', 'point') and (
        area['kind'] != 'flat' or area['status'] in ('new', 'gone'))


def _axis(paths: dict[str, list[dict]]) -> list[float] | None:
    """Where the tool comes from most often now, or before when nothing cuts now."""
    axes = [tuple(p['axis']) for p in paths['after'] or paths['before'] if p['axis']]
    return list(max(axes, key=axes.count)) if axes else None


def _union(boxes: list[list[float]]) -> list[float]:
    return ([min(b[k] for b in boxes) for k in range(3)]
            + [max(b[k + 3] for b in boxes) for k in range(3)])


def _camera(box: list[float], axis: list[float] | None, part: list[float] | None = None) -> dict:
    target = [(box[k] + box[k + 3]) / 2 for k in range(3)]
    if axis is None:
        way, up = _CORNER, (0.0, 0.0, 1.0)
    else:
        up = (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (0.0, 1.0, 0.0)
        right = _cross(up, axis)
        # Seen from a little to the right and above of the tool axis.
        way = tuple(axis[k] + _TILT[0] * right[k] + _TILT[1] * up[k] for k in range(3))
        length = math.hypot(*way)
        way = tuple(v / length for v in way)
    right = _cross(up, way)
    right = tuple(v / math.hypot(*right) for v in right)
    # How wide and high the box is in the picture.
    wide, high = (sum(abs(side[k]) * (box[k + 3] - box[k]) for k in range(3))
                  for side in (right, _cross(way, right)))
    size = max(high, wide * _SHAPE, 0.1) * _MARGIN
    if part:
        size = max(size, math.dist(part[:3], part[3:]) * _CONTEXT)
    return {'target': target, 'eye': [target[k] + way[k] * size * 3 for k in range(3)],
            'up': list(up), 'extent': size}


def _cross(a: tuple | list, b: tuple | list) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
