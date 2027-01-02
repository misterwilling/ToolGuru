"""Which pictures to take, worked out from the comparison. Pure Python.

Each step of an area gets its own picture, all of one area from the side its tool
comes from, so they can be compared. Holes are drawn instead (drawings.py), and one
picture of the part shows where they are.
"""

from __future__ import annotations

import math

from camchanges_lib.areas import direction

CAD = 'cad'              # the id of the pictures of a changed part
MAP = 'holes'            # the id of the picture of where the holes are
MOST = 48                # pictures of steps; each takes Fusion one to two seconds
_SIDES = {'before': 'before', 'now': 'after'}    # of an area, and of the comparison
# Where the way in cuts too, or keeps clear of an edge. Elsewhere it hides the passes.
_LEADS_TELL = ('outside', 'wall', 'edge')
_MARGIN = 1.4            # around what is cut, because the tool runs outside of it
SHAPE = 3 / 4            # of a picture, height to width; Fusion fits the height
_CONTEXT = 0.2           # a small feature is shown with this much of the part
_CONTEXT_CUT = 0.17      # cut open it can be closer
_SMALL = 0.3             # of the part's size: seen from closer and nearly along the tool
# From the front, right and above: the usual "iso" corner view.
_CORNER = (1 / math.sqrt(3), -1 / math.sqrt(3), 1 / math.sqrt(3))
_TILT = (0.3, 0.4)       # right and up off the tool axis, so that depth shows
_TILT_SMALL = (0.12, 0.16)       # so that walls do not hide the floor of a small one
_RINGED = 0.25           # an edge cut this much of its area's size is too small to see


def shot_id(area_id: str, side: str, number: int) -> str:
    return f'{area_id}|{side}|{number}'


def plan(before: dict, after: dict, comparison: dict) -> list[dict]:
    """Each picture: an id, the version to take it in, the camera, and the operations
    to show, or in `missing` the reason there can be none. `marks` are the places to
    number in a picture, as fractions of its width and height."""
    parts = [s['part'] for side in (before, after) for s in side.get('setups', [])
             if s.get('part')]
    # What the setups machine, or everything when they do not say.
    whole = parts or [b['box'] for side in (before, after) for b in side['design']['bodies']
                      if b['box'] and b['visible']]
    if not whole:
        return []
    part = _union(whole)
    areas = comparison['summary']['areas']
    shots = [_shot(f'{CAD}|{side}', version, _camera(part, None), toolpaths=False)
             for side, version in _SIDES.items()] if comparison['summary']['cad']['part'] else []
    left = MOST
    chosen: dict[str, list[dict]] = {}
    for area in ranked(areas):
        found = _of_area(area, part)
        if len(found) <= left:
            chosen[area['id']] = found
            left -= len(found)
    for area in areas:
        shots += chosen.get(area['id'], [])
    stock = [s['stock'] for s in after.get('setups', []) if s.get('stock')]
    return shots + _maps([a for a in areas if a['group'] == 'hole'], part, _union(stock) if stock else None)


def pairs(area: dict) -> list[tuple[dict, dict]] | None:
    """The steps of an area that were only edited, before and now. One picture of each is
    enough then, with the figures that differ below it."""
    old, new = area['before'], area['now']
    if area['status'] != 'changed' or area['group'] == 'hole' or area['switched'] or len(old) != len(new):
        return None
    left, found = list(old), []
    for step in new:
        twin = next((s for s in left if all(s[k] == step[k] for k in ('method', 'tool', 'times', 'sides'))), None)
        if twin is None:
            return None
        left.remove(twin)
        found.append((twin, step))
    return found


def _shot(id_: str, version: str, camera: dict, operations: tuple | list = (), *,
          toolpaths: bool = True, leads: bool = False, missing: str = '', marks: tuple | list = (), lines: tuple | list = (),
          seen: str = '', cut: dict | None = None, wide: dict | None = None) -> dict:
    return {'id': id_, 'side': version, 'camera': camera, 'wide': wide, 'operations': list(operations),
            'toolpaths': toolpaths, 'leads': leads, 'missing': missing, 'marks': list(marks), 'lines': list(lines), 'seen': seen,
            'cut': cut}


def _of_area(area: dict, part: list[float]) -> list[dict]:
    boxes = [box for side in _SIDES for step in area[side] for p in step['paths'] for box in p['boxes']]
    frame = _union(boxes) if boxes else part
    shots = []
    cut = _cut(area, frame, part) if boxes else None
    for side, version in _SIDES.items():
        if side == 'before' and pairs(area):
            continue   # the picture of now stands for both
        for n, step in enumerate(area[side]):
            stale = any(p['state'] != 'valid' for p in step['paths'])
            camera = _camera(frame, _axis(step['paths']), part)
            # A drill's path is a line along the tool, and an edge break's a tiny circle.
            small = [] if stale or area['group'] != 'edge' else [
                _mark(camera, box, p['axis'], area['id']) for p in step['paths'] for box in p['boxes']
                if all(_size(b) < _size(frame) * _RINGED for b in p['boxes'])]
            shots.append(_shot(
                shot_id(area['id'], side, n), version, camera,
                [] if stale else [p['id'] for p in step['paths']], leads=area['kind'] in _LEADS_TELL,
                missing='toolpath out of date or missing' if stale else '', marks=small, cut=cut,
                wide=_camera(part, _axis(step['paths']), part)))
    return shots


def _cut(area: dict, frame: list[float], part: list[float]) -> dict | None:
    """A small feature inside the part, cut open through its middle, so that the depth
    of each step shows. Fusion's own camera is used where the part cannot be cut."""
    ways = {tuple(p['axis'] or ()) for side in _SIDES for step in area[side] for p in step['paths']}
    axis = ways.pop() if len(ways) == 1 else ()
    if (area['group'] != 'finish' or not axis or max(abs(v) for v in axis) < 0.9998
            or _size(frame) >= _size(part) * _SMALL):
        return None
    along = max(range(3), key=lambda k: abs(axis[k]))
    if any(frame[k] <= part[k] or frame[k + 3] >= part[k + 3] for k in range(3) if k != along):
        return None   # at the edge of the part it is open already
    normal = (0.0, 0.0, 1.0) if along != 2 else (0.0, -1.0, 0.0)
    right = _cross(axis, normal)
    middle = [(frame[k] + frame[k + 3]) / 2 for k in range(3)]
    way = [0.15 * right[k] + 0.3 * axis[k] + 0.94 * normal[k] for k in range(3)]
    length = math.hypot(*way)
    extent = max(_size(frame) * 1.55, math.dist(part[:3], part[3:]) * _CONTEXT_CUT)
    return {'at': middle, 'normal': list(normal), 'axis': list(axis), 'reach': _size(part) * 4,
            'camera': {'target': middle, 'eye': [middle[k] + way[k] / length * extent * 3 for k in range(3)],
                       'up': list(axis), 'extent': extent}}


def _size(box: list[float]) -> float:
    return max(box[k + 3] - box[k] for k in range(3))


def ranked(areas: list[dict]) -> list[dict]:
    """The areas that get toolpath pictures, the ones that say most first."""
    def worth(area: dict) -> tuple:
        return (area['status'] in ('new', 'gone'), abs(len(area['now']) - len(area['before'])),
                abs((area['timeNow'] or 0) - (area['timeBefore'] or 0)))
    return sorted((a for a in areas if a['group'] != 'hole'), key=worth, reverse=True)


def _maps(holes: list[dict], part: list[float], stock: list[float] | None) -> list[dict]:
    """The part from each side that holes are cut from, with their places."""
    by_side: dict[tuple, list[dict]] = {}
    for area in holes:
        paths = [p for step in area['now'] or area['before'] for p in step['paths']]
        axis = _axis(paths)
        if axis and any(p['boxes'] for p in paths):
            by_side.setdefault((tuple(axis), 'after' if area['now'] else 'before'), []).append(area)
    # A side seen anyway shows the holes cut from more than one side too.
    shots = []
    for (axis, version), areas in by_side.items():
        paths = [(a, p) for a in areas for step in a['now'] or a['before'] for p in step['paths']]
        frame = _union([part] + [box for _, p in paths for box in p['boxes']])
        # Clearance holes can lie beside the part, in stock that the picture does not show.
        beside = any(_outside(box, part, axis) for _, p in paths for box in p['boxes'])
        around = stock if beside and stock and _size(stock) < 2.5 * _size(frame) else None
        if around:
            frame = _union([frame, around])
        camera = _camera(frame, list(axis), part)
        marks: dict[tuple, dict] = {}
        for area, path in paths:
            for box in path['boxes']:
                mark = {**_mark(camera, box, path['axis'] and list(axis), area['id']),
                        'beside': _outside(box, part, axis)}
                marks.setdefault((area['id'], round(mark['x'], 2), round(mark['y'], 2)), mark)
        shots.append(_shot(f'{MAP}|{len(shots)}', version, camera, toolpaths=False, marks=marks.values(),
                           lines=_edges(camera, around) if around else (),
                           seen=direction(list(axis))))
    return shots


def _mark(camera: dict, box: list[float], axis: list[float] | None, area: str) -> dict:
    """Where the tool goes in: the middle of the end of the box that looks at it.
    `r` is half the size of the hole, as a fraction of the picture's height."""
    half = [(box[k + 3] - box[k]) / 2 for k in range(3)]
    way = axis or [0.0, 0.0, 0.0]
    deep = sum(abs(w) * h for w, h in zip(way, half))
    x, y = _seen(camera, [box[k] + half[k] + way[k] * deep for k in range(3)])
    wide = max(h for h, w in zip(half, way) if abs(w) < 0.9)
    return {'area': area, 'x': x, 'y': y, 'r': wide / camera['extent']}


def _outside(box: list[float], part: list[float], axis: tuple | list) -> bool:
    """Whether its middle is beside the part, seen along the tool."""
    return any(not part[k] <= (box[k] + box[k + 3]) / 2 <= part[k + 3]
               for k in range(3) if abs(axis[k]) < 0.9)


def _edges(camera: dict, box: list[float]) -> list[list[float]]:
    """The twelve edges of a box in the picture, each x, y, x, y."""
    corners = [[box[k + 3 * (n >> k & 1)] for k in range(3)] for n in range(8)]
    return [[*_seen(camera, corners[n]), *_seen(camera, corners[n | 1 << k])]
            for n in range(8) for k in range(3) if not n >> k & 1]


def _axis(paths: list[dict]) -> list[float] | None:
    """Where the tool comes from most often."""
    axes = [tuple(p['axis']) for p in paths if p['axis']]
    return list(max(axes, key=axes.count)) if axes else None


def _union(boxes: list[list[float]]) -> list[float]:
    return ([min(b[k] for b in boxes) for k in range(3)]
            + [max(b[k + 3] for b in boxes) for k in range(3)])


def _camera(box: list[float], axis: list[float] | None, part: list[float] | None = None) -> dict:
    target = [(box[k] + box[k + 3]) / 2 for k in range(3)]
    if axis is None:
        way, up = _CORNER, (0.0, 0.0, 1.0)
    else:
        small = part and _size(box) < _size(part) * _SMALL
        tilt = _TILT_SMALL if small else _TILT
        up = (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (0.0, 1.0, 0.0)
        right = _cross(up, axis)
        # Seen from a little to the right and above of the tool axis.
        way = tuple(axis[k] + tilt[0] * right[k] + tilt[1] * up[k] for k in range(3))
        length = math.hypot(*way)
        way = tuple(v / length for v in way)
    right, above = _across(way, up)
    # How wide and high the box is in the picture.
    wide, high = (sum(abs(side[k]) * (box[k + 3] - box[k]) for k in range(3))
                  for side in (right, above))
    size = max(high, wide * SHAPE, 0.1) * _MARGIN
    if part:
        size = max(size, math.dist(part[:3], part[3:]) * _CONTEXT)
    return {'target': target, 'eye': [target[k] + way[k] * size * 3 for k in range(3)],
            'up': list(up), 'extent': size}


def _across(way: tuple | list, up: tuple | list) -> tuple[tuple, tuple]:
    """The directions that are right and up in a picture."""
    right = _cross(up, way)
    length = math.hypot(*right)
    right = tuple(v / length for v in right)
    return right, _cross(way, right)


def _seen(camera: dict, point: list[float]) -> tuple[float, float]:
    """Where a point is in the picture, from its left and top edge, 0 to 1."""
    away = [camera['eye'][k] - camera['target'][k] for k in range(3)]
    length = math.hypot(*away)
    right, above = _across([v / length for v in away], camera['up'])
    off = [point[k] - camera['target'][k] for k in range(3)]
    x, y = (sum(a * b for a, b in zip(side, off)) / camera['extent'] for side in (right, above))
    return 0.5 + x * SHAPE, 0.5 - y


def _cross(a: tuple | list, b: tuple | list) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
