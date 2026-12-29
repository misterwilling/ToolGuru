"""Sort the operations of both versions into areas of the part.

A programmer who changes a process keeps some operations, copies others and
reuses a third for something else, so neither Fusion's id nor the name says
what replaced what. What stays is the place that is cut. Operations of both
versions that cut the same place form one area, and what an area held before
is what its operations now replace.

Pure Python, and nothing here depends on one job: the rules use the kind of
operation, the kind of cutter, the side and the selected geometry.
"""

from __future__ import annotations

import re

_POINTED = ('chamfer mill', 'spot drill', 'center drill', 'counter sink', 'countersink')
_EDGE_WORDS = {'chamfer', 'deburr', 'countersink', 'csink', 'break'}
_HOLE_STRATEGIES = ('drill', 'bore', 'thread', 'circular')
_FLAT_STRATEGIES = ('flat', 'horizontal', 'face')
# The settings that say where an operation cuts. Height references and axis
# picks are not places; a boundary only is one when it is small.
_PLACES = ('contours', 'pockets', 'holeFaces', 'circularFaces', 'driveSurfaces', 'blend_curves')
_BOUNDARY = 'machiningBoundarySel'
_SAME = 0.5          # overlap from which two selections are the same place
_NEAR = 0.3          # enough when the names agree too
_EXACT = 0.85        # enough for a contour to be the milling of a hole
_WHOLE = 0.6         # a place this much of the part is no particular place
_PAD = 0.01          # cm, so that a flat or thin selection has an area

GENERIC = set('''rough roughing finish finishing semi rest top bottom side main drill drilling mill
milling contour contours adaptive pocket face flat ramp blend bore spot ream reamer tap chamfer
deburr 2d 3d op the a an and on in of for with around thru through copy new old'''.split())


def number_operations(before: dict, after: dict, setup_pairs: list[tuple[int, int]],
                      op_pairs: list[tuple[str, str]]) -> list[dict]:
    """One record per operation of either version, with what sorting needs."""
    zone_of_new = {j: i for i, j in setup_pairs}
    part = _part(after) or _part(before)
    partner = {**{('before', a): b for a, b in op_pairs}, **{('after', b): a for a, b in op_pairs}}
    records = []
    for side, snapshot in (('before', before), ('after', after)):
        for s, setup in enumerate(snapshot['setups']):
            zone = f'{s}' if side == 'before' else (
                f'{zone_of_new[s]}' if s in zone_of_new else f'new{s}')
            for op in setup['operations']:
                if op['strategy'] in ('folder', 'pattern') or op.get('suppressed') or not op.get('tool'):
                    continue
                tool = snapshot['tools'].get(op.get('tool') or '') or {}
                record = {
                    'side': side, 'op': op, 'tool': tool, 'zone': zone, 'setup': setup['name'],
                    'role': _role(op, tool), 'axis': direction(op.get('axis')),
                    'partner': partner.get((side, op['id'])), 'order': len(records),
                    'part': setup.get('part'), 'wcs': setup.get('wcs'),
                }
                record['place'], record['whole'] = _place(record, setup.get('part') or part)
                records.append(record)
    _tell_spots_from_edges(records)
    return records


def _part(snapshot: dict) -> list[float] | None:
    boxes = [s['part'] for s in snapshot['setups'] if s.get('part')]
    return union(boxes) if boxes else None


def union(boxes: list[list[float]]) -> list[float]:
    return ([min(b[k] for b in boxes) for k in range(3)]
            + [max(b[k + 3] for b in boxes) for k in range(3)])


def direction(axis: list[float] | None) -> str:
    """Where the tool comes from, by the axes of the model: '−Y'."""
    if not axis:
        return ''
    k = max(range(3), key=lambda n: abs(axis[n]))
    if abs(axis[k]) > 0.9998:   # within one degree
        return ('+' if axis[k] > 0 else '−') + 'XYZ'[k]
    return 'tilted ' + ', '.join(f'{v:.2f}' for v in axis)


def pointed(tool: dict) -> bool:
    return tool.get('type') in _POINTED


def words(name: str) -> list[str]:
    """'Mill bolt holes 2 (3)' -> ['bolt', 'hole']"""
    found = []
    for word in re.findall(r'[a-z]+', re.sub(r'\d+(\.\d+)?\s*(mm|in)\b', ' ', name.lower())):
        word = word[:-1] if len(word) > 3 and word.endswith('s') and not word.endswith('ss') else word
        if len(word) > 1 and word not in GENERIC and word not in found:
            found.append(word)
    return found


def _role(op: dict, tool: dict) -> str:
    strategy = op['strategy'].lower()
    if strategy == 'drill':
        return 'point' if pointed(tool) else 'hole'
    if (strategy == 'chamfer2d' or pointed(tool) and strategy != 'engrave'
            or not strategy.startswith(('adaptive', 'pocket'))
            and _EDGE_WORDS & set(re.findall(r'[a-z]+', op['name'].lower()))):
        return 'edge'
    if strategy.startswith(_HOLE_STRATEGIES):
        return 'hole'
    if 'adaptive' in strategy or 'pocket' in strategy:
        return 'rough'
    if strategy in _FLAT_STRATEGIES:
        return 'flat'
    return 'wall' if strategy.startswith('contour') else 'surface'


def _tell_spots_from_edges(records: list[dict]) -> None:
    """A pointed tool before the drill makes a spot; after it, a countersink."""
    for r in records:
        if r['role'] != 'point':
            continue
        cuts = [o for o in records if o['side'] == r['side'] and o['role'] == 'hole'
                and not o.get('spot') and coverage(r, o) >= _SAME]
        first = bool(cuts) and r['order'] < min(o['order'] for o in cuts)
        r['role'], r['spot'] = ('hole', True) if first else ('edge', False)


def _boxes(op: dict, name: str) -> list[list[float]]:
    found = []
    setting = op['settings'].get(name) or {}
    for item in setting.get('sel') or []:
        box = item.get('box')
        if not box:
            continue
        found += [union(box)] if isinstance(box[0], list) else [box]
    return found + (setting.get('alike') or [])


def _place(record: dict, part: list[float] | None) -> tuple[list[list[float]], bool]:
    """The boxes an operation cuts, and whether that is the whole part."""
    op = record['op']
    boxes = [box for name in _PLACES for box in _boxes(op, name)]
    contours = (op['settings'].get('contours') or {}).get('sel') or []
    if any(item.get('whole') for item in contours):
        return [], True
    if not boxes and record['role'] not in ('hole', 'point'):
        boxes = _boxes(op, _BOUNDARY)
    if boxes and part and record['role'] not in ('hole', 'point', 'edge'):
        if _area(union(boxes), record['axis']) >= _WHOLE * _area(part, record['axis']):
            return [], True
    return boxes, False


def _flat(box: list[float], axis: str) -> list[tuple[float, float]]:
    """The box seen along the tool; as a solid when the tool is tilted."""
    skip = 'XYZ'.find(axis[-1]) if axis[:1] in ('+', '−') else -1
    return [(box[k] - _PAD, box[k + 3] + _PAD) for k in range(3) if k != skip]


def _area(box: list[float], axis: str) -> float:
    size = 1.0
    for low, high in _flat(box, axis):
        size *= high - low
    return size


def overlap(a: list[float], b: list[float], axis: str) -> float:
    """Shared part of two boxes, 0 to 1."""
    shared = 1.0
    for (low_a, high_a), (low_b, high_b) in zip(_flat(a, axis), _flat(b, axis)):
        shared *= max(0.0, min(high_a, high_b) - max(low_a, low_b))
    return shared / (_area(a, axis) + _area(b, axis) - shared)


def coverage(a: dict, b: dict) -> float:
    """How well the places of one operation are found among the other's; the
    better of both ways round, as one operation may do several places."""
    if not a['place'] or not b['place']:
        return 0.0
    axis = a['axis'] if a['axis'][1:] == b['axis'][1:] else ''

    def one_way(these: list, those: list) -> float:
        return sum(max(overlap(x, y, axis) for y in those) for x in these) / len(these)
    return max(one_way(a['place'], b['place']), one_way(b['place'], a['place']))


def _sizes(record: dict) -> set[tuple]:
    """One picked face can stand for all holes of its size."""
    return {tuple(round(b[k + 3] - b[k], 2) for k in range(3)) for b in record['place']}


def _near(a: dict, b: dict) -> bool:
    """Moved a little is the same hole; one across the part is another that was added."""
    x, y = union(a['place']), union(b['place'])
    wide = max(q[k + 3] - q[k] for q in a['place'] for k in range(3) if k != 'XYZ'.find(a['axis'][-1:]))
    return all(abs((x[k] + x[k + 3]) - (y[k] + y[k + 3])) / 2 <= 2 * wide for k in range(3))


def _back_to_back(a: dict, b: dict) -> bool:
    """Cut from opposite sides, at depths that do not meet."""
    if a['axis'][:1] == b['axis'][:1] or a['axis'][1:] not in ('X', 'Y', 'Z') or a['axis'][1:] != b['axis'][1:]:
        return False
    k = 'XYZ'.index(a['axis'][1:])
    one, two = union(a['place']), union(b['place'])
    return one[k + 3] + _PAD < two[k] or two[k + 3] + _PAD < one[k]


def _together(a: dict, b: dict) -> str:
    """'sure', 'likely' or '' for two operations at one place."""
    if a['zone'] != b['zone'] and not (a['zone'][:1] == 'n' or b['zone'][:1] == 'n'):
        # Moved to another setup, unless its own setup still holds a counterpart.
        if a['side'] == b['side'] or a['home'] or b['home'] or a['axis'] != b['axis']:
            return ''
    holes = (a['role'] == 'hole') + (b['role'] == 'hole')
    same_operation = a['side'] != b['side'] and a['partner'] == b['op']['id']
    if holes != 1 and same_operation and a['role'] == b['role'] and not (a['met'] or b['met']):
        return 'sure'
    found = 0.0 if (a['met'] or b['met']) and _back_to_back(a, b) else coverage(a, b)
    if (holes == 2 and a['side'] != b['side'] and not (a['met'] or b['met'])
            and a['axis'] == b['axis'] and _sizes(a) == _sizes(b) and _near(a, b)):
        return 'likely'
    if holes == 1:
        if 'rough' in (a['role'], b['role']) or 'surface' in (a['role'], b['role']):
            return ''
        if found >= _EXACT:
            return 'sure'
        shared = set(words(a['op']['name'])) & set(words(b['op']['name']))
        return 'likely' if shared and found >= _NEAR else ''
    return 'sure' if found >= _SAME else ''


def sort(records: list[dict]) -> list[dict]:
    """The areas, each {'kind', 'axis', 'zone', 'before', 'after', 'sure'}, in
    machining order."""
    several_sides = len({r['axis'] for r in records if r['role'] in ('rough', 'flat')}) > 1
    leader = list(range(len(records)))

    def find(i: int) -> int:
        while leader[i] != i:
            i = leader[i]
        return i
    doubtful: list[int] = []
    local = [i for i, r in enumerate(records) if r['place'] and r['role'] != 'edge']
    for r in records:
        r['met'] = any(o['side'] != r['side'] and o['role'] == r['role'] and o['axis'] == r['axis']
                       and coverage(r, o) >= _SAME for o in records)
        r['home'] = any(o['side'] != r['side'] and o['zone'] == r['zone'] and o['axis'] == r['axis']
                        and coverage(r, o) >= _SAME for o in records)
    for n, i in enumerate(local):
        for j in local[n + 1:]:
            how = _together(records[i], records[j])
            if how:
                leader[find(j)] = find(i)
                if how == 'likely':
                    doubtful.append(i)
    groups: dict[tuple, dict] = {}
    for i, r in enumerate(records):
        if i in local:
            key: tuple = ('hole' if any(records[j]['role'] == 'hole' for j in local
                                        if find(j) == find(i)) else 'local', find(i))
        elif r['whole'] and r['role'] in ('wall',):
            key = ('outside', tuple(r['part'] or ()))
        elif r['role'] == 'edge':
            key = ('edge', r['zone'])
        else:
            key = (r['role'], r['axis'], r['zone'])
        group = groups.setdefault(key, {'kind': key[0], 'before': [], 'after': [], 'sure': True,
                                        'several_sides': several_sides})
        group[r['side']].append(r)
    for i in doubtful:
        for key, group in groups.items():
            if key[0] in ('hole', 'local') and key[1] == find(i):
                group['sure'] = False
    return sorted(groups.values(), key=lambda g: (g['after'] or g['before'])[0]['order']
                  if g['after'] else _where_it_was(g, records))


def _where_it_was(group: dict, records: list[dict]) -> float:
    """An area that is gone is listed after the nearest earlier operation that stayed."""
    first = group['before'][0]['order']
    new_order = {r['op']['id']: r['order'] for r in records if r['side'] == 'after'}
    for r in sorted((r for r in records if r['side'] == 'before' and r['order'] < first),
                    key=lambda r: -r['order']):
        if r['partner'] in new_order:
            return new_order[r['partner']] + 0.5
    return -1
