"""The short account of a comparison that the report and the palette show.

`build` turns both versions into areas of the part with the steps that cut
them before and now. `headlines` puts the main points in sentences; it is
run again when an area is left out, so no sentence tells of one that is.

Pure Python. Only says what the two versions show: a reason is always the
note somebody typed.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from fractions import Fraction

from camchanges_lib import areas, tools, values

_METHODS = {
    'adaptive': 'Rough', 'adaptive2d': 'Rough', 'contour2d': 'Contour', 'flat': 'Flat',
    'horizontal': 'Flat', 'flow2': 'Flow', 'flow': 'Flow', 'ramp': 'Ramp', 'blend': 'Blend',
    'pocket2d': 'Pocket', 'bore': 'Bore', 'circular': 'Circular', 'thread': 'Thread mill', 'chamfer2d': 'Chamfer',
}
_SHAPES = {'flat end mill': 'flat', 'bull nose end mill': 'bull', 'ball end mill': 'ball'}
_DONE = {'Drill': 'drilled', 'Contour': 'milled', 'Circular': 'milled', 'Bore': 'bored',
         'Ream': 'reamed', 'Tap': 'tapped', 'Thread mill': 'thread milled',
         'Countersink': 'countersunk'}
_NOTE = 160              # characters of a setup's note
_SPEED_CHANGE = 0.1    # a tenth: smaller steps in speed are not worth a sentence
_SIZE_IN_NAME = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?|\.\d+)\s*mm\b', re.IGNORECASE)
# Edits that a programmer has to know even when a new tool or step says most
# of it, the ones that can scrap a part first.
_ALSO = ('bottomHeight', 'topHeight', 'direction', 'compensationType', 'contours', 'pockets',
         'holeFaces', 'numberOfFinishingStepovers', 'chamferWidth', 'chamferTipOffset',
         'peckingDepth', 'drillTipThroughBottom', 'breakThroughDepth', 'tolerance', 'tool_coolant', 'notes')
# Shown by the steps, except when the steps read the same before and now.
_WHEN_ALIKE = ('tool', 'tool_spindleSpeed', 'tool_surfaceSpeed', 'tool_feedCutting',
               'tool_feedPlunge', 'stockToLeave', 'verticalStockToLeave', 'useStockToLeave')


# The parts of the report, in the order of a program. Everything else is finishing.
_GROUPS = {'rough': 'rough', 'edge': 'edge', 'hole': 'hole', 'point': 'hole'}
_ORDER = ('rough', 'finish', 'edge', 'hole')


class _Side:
    """Shows the values of one version in the document's unit."""
    def __init__(self, unit: str, angle: float | None) -> None:
        self.unit = unit if unit in ('in', 'mm') else 'mm'
        self.angle = angle

    def number(self, op: dict, name: str) -> float | None:
        setting = op['settings'].get(name) or {}
        value = setting.get('v')
        if not setting.get('s') or isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value

    def length(self, op: dict, name: str) -> str:
        value = self.number(op, name)
        return '' if value is None else self.cm(value)

    def cm(self, value: float) -> str:
        """Without the unit, which the report names once."""
        text = values.length_text(value, self.unit, 4 if self.unit == 'in' else 3)
        return text.rsplit(' ', 1)[0].replace('-', '−')

    def feed(self, op: dict, name: str) -> str:
        value = self.number(op, name)
        return '' if value is None else self.per_minute(value)

    def surface(self, value: float) -> str:
        return (f'{value / 304.8:.0f} ft/min' if self.unit == 'in' else f'{value / 1000:.0f} m/min')

    def per_minute(self, value: float) -> str:
        per_minute = value / (25.4 if self.unit == 'in' else 1)
        return f'{per_minute:.1f}' if per_minute < 10 else f'{per_minute:.0f}'


def diameter(tool: dict) -> float | None:
    """In mm."""
    value = (tool.get('geometry') or {}).get('DC')
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value * (25.4 if tool.get('unit') == 'inches' else 1)


def size_text(value: float, unit: str) -> str:
    """'1/4 in' where the inch size is a usual fraction, else '0.02 in', '4 mm'."""
    if unit != 'inches':
        return f'{values.number_text(value, 3)} mm'
    fraction = Fraction(value).limit_denominator(64)
    if fraction.denominator in (2, 4, 8, 16, 32, 64) and abs(float(fraction) - value) < 2e-4:
        whole, rest = divmod(fraction.numerator, fraction.denominator)
        return f'{f"{whole}-" if whole else ""}{rest}/{fraction.denominator} in'
    return f'{values.number_text(value, 4)} in'


def cutter(tool: dict) -> str:
    """'1/2 in bull R0.03'"""
    if not tool:
        return 'no tool'
    geometry, unit = tool.get('geometry') or {}, tool.get('unit') or ''
    kind = tool.get('type') or 'tool'
    size = geometry.get('DC')
    text = f'{size_text(size, unit)} ' if isinstance(size, (int, float)) else ''
    text += _SHAPES.get(kind, kind)
    radius = geometry.get('RE')
    if kind == 'bull nose end mill' and radius:
        text += f' R{values.number_text(radius, 3)}'
    return text


def number(tool: dict) -> str:
    found = (tool.get('post-process') or {}).get('number')
    return '' if found is None else f'T{found}'


def _same_cutter(a: dict, b: dict) -> bool:
    """The same kind and size, whatever its number, holder or presets."""
    x, y = diameter(a), diameter(b)
    ra, rb = ((t.get('geometry') or {}).get('RE') or 0 for t in (a, b))
    return (a.get('type') == b.get('type') and x is not None and y is not None
            and math.isclose(x, y, abs_tol=2e-3)
            and math.isclose(ra * (25.4 if a.get('unit') == 'inches' else 1),
                             rb * (25.4 if b.get('unit') == 'inches' else 1), abs_tol=2e-3))


# --- Steps ------------------------------------------------------------------------

def _method(record: dict) -> str:
    op, tool = record['op'], record['tool']
    strategy = op['strategy']
    if strategy == 'drill':
        if record.get('spot'):
            return 'Spot'
        kind = tool.get('type') or ''
        if areas.pointed(tool):
            return 'Countersink'
        if 'reamer' in kind:
            return 'Ream'
        if 'tap' in kind:
            return 'Tap'
        cycle = (op['settings'].get('cycleType') or {}).get('v')
        return {'deep-drilling': 'Drill, full-retract pecks',
                'chip-breaking': 'Drill, chip breaking'}.get(cycle, 'Drill')
    if record['role'] == 'edge' and areas.pointed(tool):
        return 'Chamfer'
    return _METHODS.get(strategy) or re.sub(r'[23]d$|[\d_]+', ' ', strategy).strip().capitalize()


def _figures(record: dict, side: _Side) -> list[str]:
    """The few numbers that say how it cuts."""
    op, found = record['op'], []
    if op['strategy'] != 'drill':
        depth = side.length(op, 'maximumStepdown')
        if depth:
            found.append(f'{depth} deep')
        load = side.length(op, 'optimalLoad')
        if load:
            found.append(f'{load} wide')
        over = side.length(op, 'stepover') or side.length(op, 'finishingStepover')
        if over:
            found.append(f'{over} stepover')
    speed = side.number(op, 'tool_spindleSpeed')
    feed = side.feed(op, 'tool_feedPlunge' if op['strategy'] == 'drill' else 'tool_feedCutting')
    surface = side.number(op, 'tool_surfaceSpeed')
    turning = (f'S{speed:.0f}' if speed else side.surface(surface) if surface else '')
    rates = ' '.join(p for p in (turning, f'F{feed}' if feed else '') if p)
    if rates:
        found.append(rates)
    stock = _stock(op, side)
    return found + ([stock] if stock else [])


def _stock(op: dict, side: _Side) -> str:
    used = (op['settings'].get('useStockToLeave') or {}).get('v')
    if used is not True:
        return 'stock 0' if used is False and areas._role(op, {}) == 'rough' else ''
    radial = side.number(op, 'stockToLeave') or 0
    axial = side.number(op, 'verticalStockToLeave') or 0
    if abs(radial) < 1e-6 and abs(axial) < 1e-6:
        return ''
    if math.isclose(radial, axial, abs_tol=1e-6):
        return f'stock {side.cm(radial)}'
    parts = [f'{side.cm(v)} {name}' for v, name in ((radial, 'radial'), (axial, 'axial'))
             if abs(v) >= 1e-6]
    return 'stock ' + ', '.join(parts)


def _span(numbers: list[float], text: Callable[[float], str]) -> str:
    ends = list(dict.fromkeys(text(v) for v in (min(numbers), max(numbers)))) if numbers else []
    return ' to '.join(ends)


def _path(record: dict) -> dict:
    """What a picture of the operation needs."""
    op = record['op']
    return {'id': op['id'], 'setup': record['setup'], 'axis': op.get('axis'), 'boxes': record['place'],
            'state': (op.get('toolpath') or {}).get('state', 'none')}


def _hole(record: dict) -> dict:
    """What a drawing of the hole after this step needs, in mm. `hole` is None for a spot,
    and where the picked geometry does not tell the size."""
    tool, axis = record['tool'], record['axis']
    geometry = tool.get('geometry') or {}
    factor = 25.4 if tool.get('unit') == 'inches' else 1
    size = diameter(tool)
    if record['op']['strategy'] == 'drill':
        made = None if areas.pointed(tool) else size
    else:
        box = record['place'][0] if record['place'] else None
        along = 'XYZ'.find(axis[1:]) if len(axis) == 2 else -1
        wide = sorted(box[k + 3] - box[k] for k in range(3) if k != along) if box else []
        stock = ((record['op']['settings'].get('stockToLeave') or {}).get('v') or 0
                 ) if (record['op']['settings'].get('useStockToLeave') or {}).get('v') is True else 0
        made = (wide[-1] - 2 * stock) * 10 if wide else None
    box, along = (record['place'] or [None])[0], 'XYZ'.find(axis[1:]) if len(axis) == 2 else -1
    short = _short_by(record, box, along) if made is not None else None
    spot = (record['op']['settings'].get('toChamferDiameter') or {})
    # A sloped edge makes the box longer than the hole, so a little short says nothing.
    return {'partWay': short is not None and short > 0.15, 'through': short is not None and short < 0.005,
            'spot': spot['v'] * 10 if spot.get('s') and isinstance(
                spot.get('v'), (int, float)) and record.get('spot') else None,
            'method': _method(record).split(',')[0], 'tool': size, 'hole': made,
            'radius': (geometry.get('RE') or 0) * factor, 'tip': geometry.get('SIG')}


def _short_by(record: dict, box: list[float] | None, along: int) -> float | None:
    """How much of the hole that was picked for it a drill leaves, 0 to 1. Heights are
    measured along the tool from the work origin."""
    op, wcs = record['op'], record.get('wcs')
    bottom = _height(op, 'bottomHeight')
    if op['strategy'] != 'drill' or not box or along < 0 or not wcs or bottom is None:
        return None
    long = box[along + 3] - box[along]
    if long < 0.01:
        return None
    origin, up = wcs[4 * along + 3], record['axis'][0] == '+'
    exit_ = box[along] - origin if up else origin - box[along + 3]

    def value(name: str) -> object:
        return (op['settings'].get(name) or {}).get('v')
    past = value('breakThroughDepth') if value('drillTipThroughBottom') is True else 0
    reach = bottom - (past if isinstance(past, (int, float)) else 0)
    return max(reach - exit_, 0.0) / long


def _work_side(record: dict, axis: str = '') -> str:
    """Where the tool comes from in the work axes, as '−Y'. '' where they are tilted."""
    axis, wcs = axis or record['axis'], record.get('wcs')
    if len(axis) != 2 or not wcs:
        return ''
    row, sign = 'XYZ'.index(axis[1]), 1 if axis[0] == '+' else -1
    for k in range(3):
        if abs(wcs[4 * row + k]) > 0.9998:
            return ('+' if wcs[4 * row + k] * sign > 0 else '−') + 'XYZ'[k]
    return ''


def _axes_note(records: list[dict]) -> str:
    """The sides in the report are the model's, which can be turned in the work offset."""
    found: dict[str, list[str]] = {}
    for r in records:
        if r['side'] == 'after':
            turned = [f'model {axis} is work {work}' for axis in ('+X', '+Y', '+Z')
                      if (work := _work_side(r, axis)) and work != axis]
            setups = found.setdefault(', '.join(turned), [])
            if r['setup'] not in setups:
                setups.append(r['setup'])
    if not any(found):
        return ''
    texts = [text + (f' ({", ".join(names)})' if len(found) > 1 else '') for text, names in found.items() if text]
    return f'Sides in this report are the model’s. In the work axes now, {"; ".join(texts)}.'


def _edge_steps(records: list[dict], side: _Side) -> list[dict]:
    """Edge breaks are many and alike: one line per method, cutter and side."""
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for record in records:
        groups.setdefault((_method(record), cutter(record['tool']), record['axis']), []).append(record)
    found = []
    for (method, tool, axis), members in groups.items():
        speeds = [v for r in members if (v := side.number(r['op'], 'tool_spindleSpeed'))]
        feeds = [v for r in members if (v := side.number(
            r['op'], 'tool_feedPlunge' if r['op']['strategy'] == 'drill' else 'tool_feedCutting'))]
        figures = [f'S{_span(speeds, lambda v: f"{v:.0f}")}' if speeds else '',
                   f'F{_span(feeds, side.per_minute)}' if feeds else '']
        found.append({'method': method, 'tool': tool, 'times': len(members),
                      'figures': ' · '.join(p for p in figures if p), 'sides': [axis] if axis else [], 'cutters': _cutter_ids(members), 'numbers': _numbers(members),
                      'paths': [_path(r) for r in members]})
    return found


def _steps(records: list[dict], side: _Side, hole: bool) -> list[dict]:
    """What cuts the area, in order. The same step done again is counted."""
    if records and records[0]['role'] == 'edge':
        return _edge_steps(records, side)
    found: list[dict] = []
    for record in records:
        step = {'method': _method(record), 'tool': cutter(record['tool']),
                'figures': ' · '.join(_figures(record, side)), 'times': 1,
                'sides': [record['axis']] if record['axis'] else [], 'paths': [_path(record)],
                'cutters': _cutter_ids([record]), 'numbers': _numbers([record])}
        if hole:
            step['hole'] = _hole(record)
        if not hole and found and _same_path(found[-1], step):
            last = found[-1]
            last['figures'] = _then(last['figures'], step['figures'])
            last['times'] += 1
            last['paths'] += step['paths']
            continue
        for other in found:
            if (all(other[k] == step[k] for k in ('method', 'tool', 'figures'))
                    and (hole or other['sides'] == step['sides'])):
                other['times'] += 1
                other['paths'] += step['paths']
                other['sides'] = list(dict.fromkeys(other['sides'] + step['sides']))
                break
        else:
            found.append(step)
    # 'stock 0' is worth saying only beside a step that leaves some.
    if not hole and any(' stock' in f" {s['figures']}" for s in found):
        for step in found:
            if step['method'] == 'Contour' and 'stock' not in step['figures']:
                step['figures'] += ' · stock 0'
    return found


def _numbers(records: list[dict]) -> list[str]:
    return list(dict.fromkeys(number(r['tool']) for r in records))


def _cutter_ids(records: list[dict]) -> list[str]:
    """By the maker's number where there is one, as one cutter can get another number."""
    return list(dict.fromkeys(f"{r['tool'].get('product-id') or number(r['tool'])}, {_flutes(r['tool'])}" for r in records))


def _flutes(tool: dict) -> int | None:
    return (tool.get('geometry') or {}).get('NOF')


def _same_path(a: dict, b: dict) -> bool:
    """Passes along one path that only leave another stock look the same in a picture."""
    return (all(a[k] == b[k] for k in ('method', 'tool', 'sides')) and a['figures'] != b['figures']
            and bool(b['paths'][0]['boxes']) and a['paths'][-1]['boxes'] == b['paths'][0]['boxes']
            and [p for p in a['figures'].split(' · ') if not p.startswith('stock')]
            == [p for p in b['figures'].split(' · ') if not p.startswith('stock')])


def _then(first: str, second: str) -> str:
    stock = [next((p for p in text.split(' · ') if p.startswith('stock')), 'stock 0') for text in (first, second)]
    rest = [p for p in first.split(' · ') if not p.startswith('stock')]
    return ' · '.join(rest + [f'{stock[0]}, then {stock[1].removeprefix("stock ")}'])


def _alike(before: list[dict], now: list[dict]) -> bool:
    def told(steps: list[dict]) -> list[tuple]:
        return [(s['method'], s['tool'], s['figures'], s['times']) for s in steps]
    return told(before) == told(now)


def _recipe(records: list[dict]) -> Counter:
    return Counter((_method(r), cutter(r['tool'])) for r in records)


# --- Areas ------------------------------------------------------------------------

def _title(group: dict) -> str:
    records = group['before'] + group['after']
    kind = group['kind']
    if kind == 'edge':
        return 'Chamfers and deburring'
    if kind == 'outside' and len({_unnumbered(r['op']['name']) for r in records}) > 1:
        return 'Outside profile'
    if kind in ('rough', 'flat', 'wall', 'surface', 'hole', 'point') and not records[0]['place']:
        name = {'rough': 'Roughing', 'flat': 'Flats', 'wall': 'Contours',
                'surface': 'Surfaces'}.get(kind, 'Holes')
        axis = records[0]['axis']
        return f'{name} ({axis} side)' if group['several_sides'] and axis else name
    if kind == 'hole':
        sizes = Counter(size for r in records for size in set(_SIZE_IN_NAME.findall(r['op']['name'])))
        if sizes and sizes.most_common(1)[0][1] * 2 >= len(records):
            places = len({(round(b[0] + b[3], 1), round(b[1] + b[4], 1), round(b[2] + b[5], 1))
                          for r in group['after'] or group['before'] for b in r['place']})
            return f'{sizes.most_common(1)[0][0]} mm hole' + (f's ({places})' if places > 1 else '')
    plain = {_unnumbered(r['op']['name']) for r in records}
    if len(plain) == 1 and kind != 'hole':
        name = plain.pop()
        return name[:1].upper() + name[1:]
    if kind == 'local' and (mixed := _by_role(records)):
        return mixed
    names = [areas.words(r['op']['name']) for r in records]
    counts = Counter(word for found in names for word in found)
    enough = max(2, len(records) / 2) if len(records) > 1 else 1
    common = [w for w in max(names, key=lambda n: sum(counts[w] >= enough for w in n))
              if counts[w] >= enough]
    if not common:
        return records[0]['op']['name']
    # As it is written in the names: 'holes', although it is compared as 'hole'.
    written = re.findall(r'[a-z]+', ' '.join(r['op']['name'] for r in records).lower())
    text = ' '.join(next((w for w in written if w.startswith(c)), c) for c in common).capitalize()
    return text if kind != 'hole' or 'hole' in common else f'{text} hole'


def _by_role(records: list[dict]) -> str:
    """'Offset pocket and ball steep shallow', where two kinds of work that are named
    differently share one place."""
    words: dict[str, list[set[str]]] = {}
    for r in records:
        words.setdefault(r['role'], []).append(set(areas.words(r['op']['name'])))
    if len(words) != 2 or any(len(found) < 2 for found in words.values()):
        return ''
    shared = [set.intersection(*found) for found in words.values()]
    if not all(shared) or shared[0] & shared[1]:
        return ''
    texts = []
    for role in words:
        names = [re.findall(r'[a-z]{3,}', r['op']['name'].lower()) for r in records if r['role'] == role]
        texts.append(' '.join(w for w in dict.fromkeys(names[0]) if all(w in name for name in names)))
    return f'{texts[0].capitalize()} and {texts[1]}'


def _unnumbered(name: str) -> str:
    """'Finish web' for '140  Finish web': some shops number their operations."""
    return re.sub(r'^\d{2,}\s+(?=[A-Za-z])', '', ' '.join(name.split()))


def _names(records: list[dict]) -> list[str]:
    return list(dict.fromkeys(r['op']['name'] for r in records))


def _time(records: list[dict]) -> float | None:
    times = [(r['op'].get('toolpath') or {}).get('time') for r in records]
    return None if not times or None in times else sum(times)


def _area(group: dict, side: _Side, edits: dict[str, dict]) -> dict | None:
    before, after = group['before'], group['after']
    changed = [edits[r['op']['id']] for r in after if r['partner'] and r['op']['id'] in edits]
    lines = [{**line, 'op': e['title']} for e in changed for line in e['changes']]
    if before and after and _recipe(before) == _recipe(after):
        if not lines and len(before) == len(after) and all(r['partner'] for r in after):
            return None
        status = 'changed'
    else:
        status = 'new' if not before else 'gone' if not after else 'replaced'
    steps = tuple(_steps(records, side, group['kind'] == 'hole') for records in (before, after))
    first = min((r['op']['id'] for r in before or after), key=lambda id_: (len(id_), id_))
    also = _also(lines, before, after, side, status, _alike(*steps))
    if group['kind'] == 'hole' and (shift := _shift(before, after, side)):
        also.insert(0, shift)
    was, now = ({r['zone']: r['setup'] for r in records} for records in (before, after))
    if len(was) == len(now) == 1 and was.keys() != now.keys():
        also = [line for line in also if not line.startswith('setup ')]
        also.insert(0, f'Moved from setup “{[*was.values()][0]}” to “{[*now.values()][0]}”')
    for records, when in ((before, 'before'), (after, 'now')):
        if records and _time(records) is None:
            also.append(f'time {when} not known, because a toolpath is out of date or missing')
    if status == 'changed' and _alike(*steps) and all(line.startswith('name ') for line in also):
        return None   # only details that do not change how it cuts
    return {
        'id': f"area:{group['kind']}:{'' if before else 'new:'}{first}",
        'title': _title(group), 'kind': group['kind'], 'group': _GROUPS.get(group['kind'], 'finish'), 'status': status,
        'sure': group['sure'], 'before': steps[0], 'now': steps[1],
        'also': also, 'edits': len(lines),
        'names': _names(after) or _names(before),
        'timeBefore': _time(before), 'timeNow': _time(after), 'switched': _switched(group),
        'facts': _facts(before, after, side),
    }


def _shift(before: list[dict], after: list[dict], side: _Side) -> str:
    """'the holes moved 0.05 in in X', when all of them moved by the same."""
    def middles(records: list[dict]) -> list[list[float]]:
        return [[(b[k] + b[k + 3]) / 2 for k in range(3)] for r in records[:1] for b in r['place']]
    axis = {r['axis'][1:] for r in before + after}
    if len(axis) != 1 or not axis <= {'X', 'Y', 'Z'}:
        return ''
    along, old, new = 'XYZ'.index(axis.pop()), middles(before), middles(after)
    if not old or len(old) != len(new):
        return ''
    found = []
    for spot in new:
        near = min(old, key=lambda o: sum((spot[k] - o[k]) ** 2 for k in range(3) if k != along))
        found.append([0.0 if k == along else spot[k] - near[k] for k in range(3)])
    # The picked geometry of a drill and of a mill can differ a little.
    if any(abs(f[k] - found[0][k]) > 0.03 for f in found for k in range(3)):
        return ''
    mean = [sum(f[k] for f in found) / len(found) for k in range(3)]
    parts = [f'{side.cm(abs(v))} {side.unit} toward model {"+" if v > 0 else "−"}{name}'
             for name, v in zip('XYZ', mean) if abs(v) > 0.03]
    return f'the hole{"" if len(new) == 1 else "s"} moved {" and ".join(parts)}' if parts else ''


def _switched(group: dict) -> str:
    """'on' or 'off' when the work is not new or gone but was switched so."""
    records = group['before'] or group['after']
    if group['before'] and group['after'] or not all(r['switched'] for r in records):
        return ''
    return 'off' if group['before'] else 'on'


def _also(lines: list[dict], before: list[dict], after: list[dict], side: _Side,
          status: str, alike: bool) -> list[str]:
    """Edits the steps do not show, each told once however many operations have it."""
    found: list[str] = []
    # In a replaced area an operation that now does another job was given other
    # settings for that, so only the ones that still do the same are told of.
    was = {r['op']['id']: r for r in before}
    same_job = {r['op']['name'] for r in after
                if (o := was.get(r['partner'] or '')) and _method(o) == _method(r)}
    shown = [line for line in lines if line['before'] != line['after'] and (
        alike and line['key'] in _WHEN_ALIKE
        or (not _in_steps(line['key']) if status == 'changed'
            else _rank(line['key']) < len(_ALSO) and line['op'] in same_job))]
    # The cutting feed is told by the steps, and the other feeds follow from it.
    shown = [line for line in shown if not line['key'].startswith('bottomHeight')
             and (line['key'] in _WHEN_ALIKE or not line['key'].startswith('tool_feed'))]
    shown.sort(key=lambda line: _rank(line['key']))
    groups: dict[str, list[str]] = {}
    for line in shown:
        if 'different ones or in a different place' in line['after']:
            text = f"{_plain(line['label'])}: other geometry picked"
        else:
            was_, now_ = (re.sub(r'\s*\(formula: .*\)$', '', line[k]) for k in ('before', 'after'))
            text = f"{_plain(line['label'])} {_minus(was_)} → {_minus(now_)}"
        groups.setdefault(text, []).append(line['op'])
    several = len(after) > 1
    for r in after:
        old = was.get(r['partner'] or '')
        if old and (status == 'changed' or r['op']['name'] in same_job):
            mine = [line for line in lines if line['op'] == r['op']['name'] and line['before'] != line['after']]
            found += [f'{t} ({r["op"]["name"]})' if several else t for t in _bottom(r, old, mine, side)]
    for text, names in groups.items():
        found.append(f'{text} ({", ".join(names[:2])}{" and others" if len(names) > 2 else ""})'
                     if several else text)
    return found


def _rank(key: str) -> int:
    return next((n for n, name in enumerate(_ALSO) if key.split('_')[0] == name or key == name),
                len(_ALSO))


def _in_steps(key: str) -> bool:
    return key in ('tool', 'preset', 'maximumStepdown', 'optimalLoad', 'stepover',
                   'finishingStepover', 'tool_spindleSpeed', 'tool_surfaceSpeed',
                   'tool_feedCutting', 'tool_feedPerTooth', 'stockToLeave',
                   'verticalStockToLeave', 'useStockToLeave') or key.startswith('view_orientation')


def _facts(before: list[dict], after: list[dict], side: _Side) -> dict:
    """What the sentences are made of."""
    def of(records: list[dict]) -> dict:
        speeds = {round(v / 304.8 if side.unit == 'in' else v / 1000)
                  for r in records if r['op']['strategy'] == 'drill' and not r.get('spot')
                  and 'reamer' not in (r['tool'].get('type') or '')
                  for v in [side.number(r['op'], 'tool_surfaceSpeed')] if v}
        return {
            'numbered': list(dict.fromkeys(
                f'{number(r["tool"])} {cutter(r["tool"])}'.strip() for r in records)),
            'cutters': list(dict.fromkeys(cutter(r['tool']) for r in records)),
            'sizes': {cutter(r['tool']): diameter(r['tool']) or 0 for r in records},
            'methods': list(dict.fromkeys(_method(r).split(',')[0] for r in records)),
            'steps': len(records), 'drillSpeed': max(speeds) if speeds else None,
            'setups': list(dict.fromkeys(r['setup'] for r in records)),
        }
    return {'before': of(before), 'now': of(after)}


# --- Everything ---------------------------------------------------------------------

def build(before: dict, after: dict, comparison: dict, unit: str, angle: float | None,
          setup_pairs: list[tuple[int, int]], op_pairs: list[tuple[str, str]]) -> dict:
    side = _Side(unit, angle)
    records = areas.number_operations(before, after, setup_pairs, op_pairs)
    edits = {e['id'].removeprefix('op:'): e for s in comparison['sections'] if s['kind'] == 'setup'
             for e in s['entries'] if e['kind'] == 'changed' and e['id'].startswith('op:')}
    switched = ({o['id'] for s in before['setups'] for o in s['operations'] if o.get('suppressed')},
                {o['id'] for s in after['setups'] for o in s['operations'] if o.get('suppressed')})
    for r in records:
        r['switched'] = r['op']['id'] in switched[r['side'] == 'before']
    groups = _moved_between_setups(areas.sort(records))
    found = [area for area in (_area(g, side, edits) for g in groups) if area]
    _tell_apart(found)
    # Small areas first, so that they share a row.
    found.sort(key=lambda a: (_ORDER.index(a['group']),
                              a['group'] == 'finish' and len(a['before']) + len(a['now']) > 3))
    old, new = ([r for r in records if r['side'] == s] for s in ('before', 'after'))
    return {
        'unit': side.unit,
        'facts': {
            'operations': [len(old), len(new)],
            'tools': [_tool_count(old), _tool_count(new)],
            'setups': [len(before['setups']), len(after['setups'])],
            'time': [_time(old), _time(new)],
        },
        'setup': _setup_lines(comparison, before, after, setup_pairs),
        'areas': found,
        'check': _check(records, side, edits, before, after, found),
        'renamed': _renamed(old, new, found), 'order': _order(records, found), 'axes': _axes_note(records),
        'tools': _tools(old, new, found),
        'cad': _cad(before, after, comparison),
        'edits': sum(len(e['changes']) + len(e['follows']) for e in edits.values()),
        'edited': len(edits),
    }


def _renamed(old: list[dict], new: list[dict], found: list[dict]) -> list[list[str]]:
    """Old and new names of operations that no area tells of."""
    told = {p['id'] for a in found for s in a['now'] for p in s['paths']}
    was = {r['op']['id']: r['op']['name'] for r in old}
    return [[was[r['partner']], r['op']['name']] for r in new if r['op']['id'] not in told
            and was.get(r['partner'], r['op']['name']) != r['op']['name']]


def _order(records: list[dict], found: list[dict]) -> list[dict]:
    """The areas in the order that the program cuts them now, '' for what did not change."""
    in_area = {p['id']: a['id'] for a in found for s in a['now'] for p in s['paths']}
    out: list[dict] = []
    for r in records:
        if r['side'] == 'after':
            if not out or out[-1]['setup'] != r['setup']:
                out.append({'setup': r['setup'], 'areas': []})
            area, held = in_area.get(r['op']['id'], ''), out[-1]['areas']
            if not held or held[-1] != area:
                held.append(area)
    return out


def _moved_between_setups(groups: list[dict]) -> list[dict]:
    """The same operations in another setup were moved, not removed and added."""
    out = [dict(g) for g in groups]
    for gone in [g for g in out if g['before'] and not g['after']]:
        ids = {r['op']['id'] for r in gone['before']}
        for new in out:
            if (new['after'] and not new['before'] and new['kind'] == gone['kind']
                    and {r['partner'] for r in new['after']} == ids):
                new['before'] = gone['before']
                gone['before'] = []
                break
    return [g for g in out if g['before'] or g['after']]


def _tool_count(records: list[dict]) -> int:
    return len({(number(r['tool']), cutter(r['tool'])) for r in records if r['tool']})


def _tell_apart(found: list[dict]) -> None:
    for more in (lambda a: _unnumbered(a['names'][0]), lambda a: (a['facts']['now'] if a['now'] else
                                                     a['facts']['before'])['setups'][0]):
        counts = Counter(a['title'] for a in found)
        for area in found:
            if counts[area['title']] > 1 and more(area) != area['title']:
                area['title'] += f' ({more(area)})'
    used: Counter[str] = Counter()
    for area in found:
        title = area['title']
        used[title] += 1
        if used[title] > 1:
            area['title'] += f' ({used[title]})'


def _setup_lines(comparison: dict, before: dict, after: dict,
                 pairs: list[tuple[int, int]]) -> list[dict]:
    lines = []
    for section in comparison['sections']:
        for entry in section['entries'] if section['kind'] == 'setup' else []:
            if entry['id'].startswith('op:') or entry['kind'] != 'changed':
                continue
            kept = entry['changes'] + [f for f in entry['follows']
                                       if f['key'] in ('origin', 'orientation')]
            lines += [{'setup': section['title'], 'label': line['label'], 'key': line['key'],
                       'before': line['before'], 'after': line['after']} for line in kept]
    kept_new, kept_old = {j for _, j in pairs}, {i for i, _ in pairs}
    for snapshot, kept, texts in ((after, kept_new, ('not there', 'new')),
                                  (before, kept_old, ('there', 'removed'))):
        for n, setup in enumerate(snapshot['setups']):
            if n not in kept:
                count = len(setup['operations'])
                what = f'{count} operation{"" if count == 1 else "s"}'
                if (setup['settings'].get('job_stockMode') or {}).get('v') == 'previoussetup':
                    what += ', starts from the stock the setup before it leaves'
                lines.append({'setup': setup['name'], 'label': 'Setup', 'key': texts[1],
                              'before': texts[0], 'after': f'{texts[1]}: {what}'})
    return lines


def _check(records: list[dict], side: _Side, edits: dict[str, dict], before: dict, after: dict,
           found: list[dict]) -> list[dict]:
    """What could scrap a part when it is missed, so the report never cuts it short.
    Each is a text and the ids of the areas it is about."""
    lines: list[dict] = []
    in_area = {p['id']: a['id'] for a in found for s in a['now'] for p in s['paths']}

    def add(text: str, about: list[dict]) -> None:
        ids = list(dict.fromkeys(in_area[r['op']['id']] for r in about if r['op']['id'] in in_area))
        lines.append({'text': text, 'areas': ids})

    old = {r['op']['id']: r for r in records if r['side'] == 'before'}
    new = [r for r in records if r['side'] == 'after']
    by_id = {r['op']['id']: r for r in new}
    # What is cut from another side now, whichever operation does it.
    sides_told: set[str] = set()
    opposite: dict[str, list[tuple]] = {}
    for area in found:
        was, now = ({x for s in area[k] for x in s['sides']} for k in ('before', 'now'))
        if was and now and not was & now:
            ids = [p['id'] for s in area['now'] for p in s['paths']]
            sides_told |= set(ids)
            text = f'now cut from the model’s {" and ".join(sorted(now))} side (was {" and ".join(sorted(was))})'
            opposite.setdefault(text, []).append((area['title'], [by_id[i] for i in ids]))
    for text, about in opposite.items():
        add(f'{_listed([title for title, _ in about], 6)}: {text}.', [r for _, rs in about for r in rs])
    for text, titles in _note_lines(before, after, found):
        ids = [a['id'] for a in found if a['title'] in titles]
        lines.append({'text': text, 'areas': ids})
    turned: dict[str, list[dict]] = {}
    for r in new:
        was = old.get(r['partner'] or '')
        # The name still fits when the work axes were turned along with it.
        if was and _work_side(was) and _work_side(was) == _work_side(r):
            continue
        if was and was['axis'] and r['axis'] and was['axis'] != r['axis'] and r['op']['id'] not in sides_told:
            turned.setdefault(f"{was['axis']} → {r['axis']}", []).append(r)
    for sides, members in turned.items():
        add(f'Kept the name but cuts another side now ({sides}): {_quoted_of(members)}.', members)
    edited: dict[str, list[dict]] = {}
    for r in new:
        told = []
        changes = (edits.get(r['op']['id']) or {'changes': []})['changes']
        for line in changes:
            if line['key'] == 'compensationType':
                told.append(f"cutter compensation {line['before']} → {line['after']}")
        told += _bottom(r, old.get(r['partner'] or ''), changes, side)
        if told:
            edited.setdefault('; '.join(told), []).append(r)
    for text, members in edited.items():
        add(f'{_quoted_of(members)}: {text}.', members)
    below: dict[str, list[dict]] = {}
    for r in new:
        op, was = r['op'], old.get(r['partner'] or '')
        if (op['settings'].get('useStockToLeave') or {}).get('v') is not True:
            continue
        for name, word in (('stockToLeave', 'radial'), ('verticalStockToLeave', 'axial')):
            value = side.number(op, name)
            if was and side.number(was['op'], name) == value:
                continue   # as it was, so nothing to warn the programmer of
            if value is not None and value < -1e-6:
                below.setdefault(f'{side.cm(value)} {word}', []).append(r)
    if below:
        add(f'Negative stock to leave ({side.unit}), which cuts past the picked geometry: '
            + '; '.join(f'{_quoted_of(rs)} {text}' for text, rs in below.items()) + '.',
            [r for rs in below.values() for r in rs])
    close: dict[str, list[tuple[dict, str]]] = {}
    for r in new:
        was = old.get(r['partner'] or '')
        # An edge break gets the height of the whole wall, and goes nowhere near that deep.
        if (r['role'] != 'edge' and (reach := _too_deep(r))
                and not (was and _too_deep(was) and _same_cutter(was['tool'], r['tool']))):
            close.setdefault(side.cm(reach[1]), []).append((r, side.cm(reach[0])))
    for out, members in close.items():
        add(' and '.join(f'{_quoted_of([r])} cuts {deep} {side.unit} deep' for r, deep in members)
            + f' with a tool that sticks out {out} {side.unit}. Check that the holder clears.', [r for r, _ in members])
    unlike = []
    for r in new:
        sizes = _SIZE_IN_NAME.findall(r['op']['name'])
        actual = diameter(r['tool'])
        was = old.get(r['partner'] or '')
        if was and was['op']['name'] == r['op']['name'] and _same_cutter(was['tool'], r['tool']):
            continue
        # The size in the name of a spot, a bore or a milled hole is the hole's.
        is_cutter = r['op']['strategy'] == 'drill' or r['role'] not in ('hole', 'point')
        if (is_cutter and not r.get('spot') and len(sizes) == 1 and actual
                and abs(float(sizes[0]) - actual) > 0.011):
            unlike.append((r, f"uses a {cutter(r['tool'])}"
                              + (f' ({values.number_text(actual, 3)} mm)' if r['tool'].get('unit') == 'inches' else '')))
    for r in new:
        named = re.search(r'(?<![A-Za-z])([XYZ])\s?([+\-−])(?!\d)', r['op']['name'])
        work, was = _work_side(r), old.get(r['partner'] or '')
        if (named and work and work[1] == named[1] and (work[0] == '+') != (named[2] == '+')
                and not (was and was['op']['name'] == r['op']['name'] and _work_side(was) == work)):
            unlike.append((r, f'cuts from work {work}'))
    holders = {number(r['tool']): t for r in new if (t := _taper(r['tool']))}
    counts = Counter(holders.values())
    usual, how_many = counts.most_common(1)[0] if counts else ('', 0)
    # One or two among many look like a slip; more are how the shop works.
    if 0 < len(holders) - how_many <= min(2, how_many - 1):
        odd = [f'{n} is in a {t} holder' for n, t in holders.items() if t != usual]
        add(f'{", ".join(odd)}; the others that give a taper are {usual}.', [])
    was_off = {o['id']: o.get('suppressed') for s in before['setups'] for o in s['operations']}
    all_now = [o for s in after['setups'] for o in s['operations']]
    if turned_on := [o['name'] for o in all_now if was_off.get(o['id']) and not o.get('suppressed')]:
        add(f'Switched on again: {", ".join(turned_on)}.', [])
    for o in all_now:
        if o['strategy'] == 'pattern' and o['id'] in edits:
            add(f"Pattern “{o['name']}”: " + ', '.join(
                f"{_plain(c['label'])} {c['before']} → {c['after']}"
                for c in edits[o['id']]['changes']) + '.', [])
    if off := [o['name'] for o in all_now if o.get('suppressed') and not was_off.get(o['id'], False)]:
        add(f'Switched off (suppressed): {", ".join(off)}.', [])
    if unlike:
        by_name: dict[str, list[str]] = {}
        for r, text in unlike:
            by_name.setdefault(_quoted_of([r]), []).append(text)
        add('Names that no longer fit: ' + ', '.join(
            f'{name} {" and ".join(dict.fromkeys(texts))}' for name, texts in by_name.items()) + '.',
            [r for r, _ in unlike])
    return lines


def _note_lines(before: dict, after: dict, found: list[dict]) -> list[tuple[str, list[str]]]:
    """A note that was left as it was, with the areas it seems to be about."""
    lines: list[tuple[str, list[str]]] = []
    earlier = {s['id']: s.get('notes') for s in before['setups']}
    kept: dict[str, list[str]] = {}
    for s in after['setups']:
        note = ' '.join((s.get('notes') or '').split())
        if note and s.get('notes') == earlier.get(s['id']) and found:
            kept.setdefault(note, []).append(s['name'])
    for note, setups in kept.items():
        told = set(areas.words(note))
        about = [a['title'] for a in found if a['status'] != 'changed' and told & set(areas.words(a['title']))]
        ask = (f'But this changed: {_listed([_lower(t) for t in about])}. Ask the shop which is right.' if about
               else 'Ask the shop where it differs from this report.')
        lines.append((f'The note of {_quoted(setups)} was not changed: “{note[:_NOTE]}'
                      f'{"…" if len(note) > _NOTE else ""}” {ask}', about))
    return lines


def _height(op: dict, name: str) -> float | None:
    """In cm, as Fusion works it out from whatever the height is measured from. When a
    chamfer diameter sets the depth, Fusion leaves the bottom at 0, which says nothing."""
    if name == 'bottomHeight' and _by_chamfer(op):
        return None
    value = (op['settings'].get(f'{name}_value') or {}).get('v')
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _by_chamfer(op: dict) -> bool:
    return 'chamfer' in str((op['settings'].get('bottomHeight_mode') or {}).get('v') or '').lower()


def _bottom(r: dict, was: dict | None, changes: list[dict], side: _Side) -> list[str]:
    """How much deeper it cuts now. The offset alone does not tell, because what it is
    measured from can have changed too."""
    lines = [c for c in changes if c['key'].startswith('bottomHeight') and c['key'] != 'bottomHeight_value']
    if not was or not lines:
        return []
    old, new = (_height(x['op'], 'bottomHeight') for x in (was, r))
    origins = [[(x.get('wcs') or [0] * 16)[k] for k in (3, 7, 11)] for x in (was, r)]
    if _by_chamfer(was['op']) or _by_chamfer(r['op']):
        return []   # the size of the spot is shown instead
    if was['axis'] != r['axis']:
        return []   # that it is cut from another side is told, and heights cannot be compared
    if old is None or new is None or origins[0] != origins[1]:
        return [f"{_plain(c['label'])} {_minus(c['before'])} → {_minus(c['after'])}" for c in lines]
    if abs(new - old) < 1e-4:
        return []
    return [f'stops {side.cm(new - old)} {side.unit} higher than before' if new > old
            else f'cuts {side.cm(old - new)} {side.unit} deeper than before']


def _too_deep(r: dict) -> tuple[float, float] | None:
    """Depth and stickout in cm, where a milling cutter goes in as far as it sticks out."""
    top, bottom = (_height(r['op'], n) for n in ('topHeight', 'bottomHeight'))
    reach = (r['tool'].get('geometry') or {}).get('LB')
    if r['op']['strategy'] == 'drill' or None in (top, bottom) or not isinstance(reach, (int, float)) or not reach:
        return None
    out = reach * (2.54 if r['tool'].get('unit') == 'inches' else 0.1)
    return (top - bottom, out) if top - bottom > out - 1e-3 else None


def _taper(tool: dict) -> str:
    """'CAT 40', where the holder says so."""
    holder = tool.get('holder') or {}
    text = ' '.join(str(holder.get(k) or '') for k in ('description', 'product-id'))
    found = re.search(r'\b(BT|CAT|CV|SK|HSK)[ -]?(A?\d{2,3})', text)
    return f'{"CAT" if found[1] == "CV" else found[1]} {found[2]}' if found else ''


def _quoted_of(records: list[dict]) -> str:
    return _quoted(list(dict.fromkeys(r['op']['name'] for r in records)))


def _quoted(names: list[str]) -> str:
    return ', '.join(f'“{n}”' for n in names)


def _swaps(old: list[dict], new: list[dict], was: dict[tuple, dict], now: dict[tuple, dict]) -> dict[tuple, tuple]:
    """By a new tool, the old one that it took over from: in every operation that was kept,
    for the same kind of cut. A tool that is still in use was not replaced."""
    def key_of(r: dict) -> tuple:
        return number(r['tool']), cutter(r['tool'])
    before, found = {r['op']['id']: r for r in old}, {}
    for r in new:
        last = before.get(r['partner'] or '')
        if last and r['tool'] and last['tool'] and key_of(r) not in was:
            found.setdefault(key_of(r), []).append((last, r))
    swaps = {}
    for key, pairs in found.items():
        lasts = {key_of(last) for last, _ in pairs}
        if (len(lasts) == 1 and not lasts & now.keys() and not lasts & set(swaps.values())
                and all(_method(a) == _method(b) for a, b in pairs) and _similar(was[min(lasts)], now[key])):
            swaps[key] = lasts.pop()
    # The same cutter under another number is told as that.
    return {key: last for key, last in swaps.items() if not (
        _same_cutter(was[last], now[key]) and was[last].get('product-id')
        and was[last].get('product-id') == now[key].get('product-id'))}


def _similar(a: dict, b: dict) -> bool:
    """The same kind of cutter, and not half the size: else it is another process."""
    sizes = diameter(a), diameter(b)
    ends = {'flat end mill', 'bull nose end mill'}
    return (a.get('type') == b.get('type') or areas.pointed(a) and areas.pointed(b)
            or {a.get('type'), b.get('type')} <= ends) and (
        None not in sizes and max(sizes) < 1.5 * min(sizes))


def _teeth(last: dict, tool: dict) -> str:
    a, b = _flutes(last), _flutes(tool)
    return f', {a} → {b} flutes' if cutter(last) == cutter(tool) and None not in (a, b) and a != b else ''


def _swap_text(last: dict, tool: dict) -> str:
    """'1/4 in flat, 4 → 3 flutes', or '0.081 in drill → 2.3 mm drill'."""
    names = dict.fromkeys((cutter(last), cutter(tool)))
    return ' → '.join(names) + _teeth(last, tool)


def _tools(old: list[dict], new: list[dict], found: list[dict]) -> dict:
    """The tools the program uses now, and those it no longer does."""
    def table(records: list[dict]) -> dict[tuple, dict]:
        out: dict[tuple, dict] = {}
        for r in records:
            if r['tool']:
                out.setdefault((number(r['tool']), cutter(r['tool'])), r['tool'])
        return out
    was, now = table(old), table(new)
    swaps = _swaps(old, new, was, now)
    rows, renumbered = [], {}
    for key, tool in now.items():
        geometry = tool.get('geometry') or {}
        unit = 'in' if tool.get('unit') == 'inches' else 'mm'
        reach = geometry.get('LB')
        holder = (tool.get('holder') or {}).get('description') or ''
        before = was.get(key)
        note, status = '', 'new'
        if before:
            status = 'kept'
            lines = [d for d in tools.differences(before, tool)
                     if d['key'] in ('geometry.LB', 'holder', 'geometry.LCF', 'geometry.NOF')]
            if lines:
                status = 'changed'
                note = '; '.join(f"{d['label'].split(' (')[0].lower()} {d['before']} → {d['after']}"
                                 for d in lines)
        else:
            twin = next((t for k, t in was.items() if k not in now and _same_cutter(t, tool)
                         and t.get('product-id') and t.get('product-id') == tool.get('product-id')),
                        None)
            if twin:
                status, note = 'kept', f'the same cutter as {number(twin)} before'
                renumbered[(number(twin), cutter(twin))] = key[0]
            elif key in swaps:
                last = was[swaps[key]]
                status, note = 'swapped', f'replaces {number(last)}{_teeth(last, tool)}'
        users = {r['op']['name'] for r in new
                 if (number(r['tool']), cutter(r['tool'])) == key}
        rows.append({
            'number': key[0], 'cutter': key[1], 'status': status, 'note': note,
            'name': tool.get('description') or '',
            'holder': holder,
            'reach': f'{values.number_text(reach, 3)} {unit}' if isinstance(reach, (int, float)) else '',
            'used': [a['title'] for a in found if a['status'] != 'gone' and users & set(a['names'])],
        })
    def by_number(n: str) -> int:
        return int(n[1:]) if n[1:].isdigit() else 0
    rows.sort(key=lambda r: (r['status'] == 'kept' and not r['note'], int(r['number'][1:] or 0)
                             if r['number'][1:].isdigit() else 0))
    replaced = {old_key: key[0] for key, old_key in swaps.items()}
    return {'now': rows, 'swaps': [
        f'{old_key[0]} → {key[0]} ({_swap_text(was[old_key], now[key])})' for key, old_key in swaps.items()], 'gone': [
        {'number': n, 'cutter': c, 'now': renumbered.get((n, c), ''), 'by': replaced.get((n, c), ''), 'used': [a['title'] for a in found
                                            if f'{n} {c}'.strip() in a['facts']['before']['numbered']]}
        for n, c in sorted(was, key=lambda key: by_number(key[0])) if (n, c) not in now]}


def _cad(before: dict, after: dict, comparison: dict) -> dict:
    part = areas._part(after) or areas._part(before)
    entries = [e for s in comparison['sections'] if s['id'] == 'bodies' for e in s['entries']]
    boxes = {b['key']: b['box'] for snapshot in (before, after)
             for b in snapshot['design']['bodies'] if b['box']}
    inside, outside = [], []
    for entry in entries:
        box = boxes.get(entry['id'].removeprefix('body:'))
        fits = bool(part and box and all(box[k] >= part[k] - 0.01 and box[k + 3] <= part[k + 3] + 0.01
                                         for k in range(3)))
        (inside if fits or not part else outside).append(entry)
    dimensions = [line for s in comparison['sections'] if s['id'] == 'dims'
                  for e in s['entries'] for line in e['changes']]
    features = [e for s in comparison['sections'] if s['id'] == 'features' for e in s['entries']]
    moved = [e for e in entries if e['kind'] == 'changed']
    return {
        'known': part is not None, 'part': [e['title'] for e in inside],
        'other': list(dict.fromkeys(_whose(e) for e in outside)),
        'dimensions': [{'label': d['label'], 'before': _short(d['before']), 'after': _short(d['after'])}
                       for d in dimensions],
        'features': dict(Counter(e['kind'] for e in features)), 'reshaped': len(moved),
    }


def _whose(entry: dict) -> str:
    """A body by its name, or by what holds it where the name is only 'Body1'."""
    holder = re.sub(r':\d+$', '', entry['detail'].split(' / ')[0])
    name = entry['title'] if not re.fullmatch(r'Body\s?\d*', entry['title']) or not holder else holder
    return name + {'added': ' (added)', 'removed': ' (removed)'}.get(entry['kind'], '')


def _short(text: str) -> str:
    """Fusion gives the digits that were typed: '-0.1771654 in'."""
    return re.sub(r'(?<![\w.])-?\d+\.\d+', lambda m: values.number_text(float(m[0])).replace('-', '−'), text)


# --- Sentences ----------------------------------------------------------------------

def _listed(items: list[str], most: int = 4) -> str:
    shown = items[:most] + ([f'{len(items) - most} more'] if len(items) > most else [])
    return shown[0] if len(shown) == 1 else f'{", ".join(shown[:-1])} and {shown[-1]}'


def _lower(title: str) -> str:
    return title[:1].lower() + title[1:]


def _minus(text: str) -> str:
    return re.sub(r'(?<![\w.])-(?=[\d.])', '−', text)


def _plain(label: str) -> str:
    """Fusion's 'Number of Finishing Passes' inside a sentence. 'X' and 'WCS' stay."""
    return re.sub(r'\b[A-Z][a-z]+', lambda m: m[0].lower(), label)


def headlines(summary: dict, hidden: set[str] = frozenset()) -> list[tuple[str, str]]:
    """The main points as (lead word, sentence), the widest first."""
    shown = [a for a in summary['areas'] if a['id'] not in hidden]
    points: list[tuple[str, str]] = []
    cad = summary['cad']
    if cad['known'] and not cad['part']:
        points.append(('Part', 'No change was found in the bodies the setups machine.' + (
            ' The CAD changes are in the fixture or stock around it.'
            if cad['other'] or cad['dimensions'] else '')))
    elif cad['part']:
        points.append(('Part', f'The part model changed: {_listed(cad["part"])}.'))
    points += _setup_points(summary['setup'])
    if summary['axes']:
        points.append(('Sides', summary['axes']))
    if len(swaps := summary['tools'].get('swaps') or []) > 1:   # one is in the table of tools
        points.append(('Tools', f'Replaced for the same work: {"; ".join(swaps[:6])}{"; and more" if len(swaps) > 6 else ""}.'))
    if names := summary['renamed']:
        points.append(('Names', f'{len(names)} operation{" was" if len(names) == 1 else "s were"} only renamed: '
                       + ', '.join(f'“{a}” → “{b}”' for a, b in names[:3])
                       + (f' and {len(names) - 3} more' if len(names) > 3 else '') + '.'))
    points += _rough_points(shown)
    points += _finish_points(shown)
    points += _hole_points(shown, summary['unit'])
    points += _edge_points(shown)
    for lead, text, members in (
            ('New', 'no matching older operation was found.',
             [a for a in shown if a['status'] == 'new' and a['kind'] != 'rough' and not a['switched']]),
            ('No longer there', 'no operation was found that replaces this.',
             [a for a in shown if a['status'] == 'gone' and not a['switched']]),
            ('Switched on', 'it was in the older version, but suppressed.',
             [a for a in shown if a['switched'] == 'on']),
            ('Switched off', 'still in the program, but suppressed.',
             [a for a in shown if a['switched'] == 'off'])):
        if members:
            points.append((lead, f'{_listed([a["title"] for a in members], 8)}: {text}'))
    return points


def _setup_points(lines: list[dict]) -> list[tuple[str, str]]:
    parts = []
    flipped = any('flip' in line['key'].lower() for line in lines) and not any(
        'turned ' in line['after'] for line in lines if line['key'] == 'orientation')
    for line in lines:
        if line['key'] == 'orientation' and flipped:
            continue   # the flip already says so
        if line['key'] == 'machine':
            parts.append(f'machine set to {line["after"]}' if line['before'] == 'none'
                         else f'machine {line["before"]} → {line["after"]}')
        elif line['key'] == 'job_workOffset':
            parts.append(f'work offset {line["before"]} → {line["after"]}')
        elif line['key'] == 'orientation':
            parts.append(line['after'] if 'turned ' in line['after'] else 'work axes turned')
        elif 'flip' in line['key'].lower() and not flipped:
            continue   # the turn already says so
        elif 'flip' in line['key'].lower():
            axis = re.search(r'\b([XYZ])\b', line['label'])
            parts.append(f'{axis[1]} axis reversed' if axis else 'work axis reversed')
        elif line['key'] == 'origin':
            parts.append(f'work origin {line["after"]}')
        elif line['key'] == 'new':
            parts.append(f'new setup “{line["setup"]}” ({line["after"].removeprefix("new: ")})')
        elif line['key'] == 'removed':
            parts.append(f'setup “{line["setup"]}” removed')
        else:
            parts.append(f'{_plain(line["label"])} {line["before"]} → {line["after"]}')
    text = ', '.join(dict.fromkeys(parts))
    return [('Setup', f'{text[:1].upper()}{text[1:]}.')] if text else []


def _rough_points(shown: list[dict]) -> list[tuple[str, str]]:
    rough = [a for a in shown if a['kind'] == 'rough' and a['status'] in ('replaced', 'new')]
    if not rough:
        return []

    def ladder(when: str) -> list[str]:
        sizes: dict[str, float] = {}
        for area in rough:
            sizes.update(area['facts'][when]['sizes'])
        return [c for c, _ in sorted(sizes.items(), key=lambda s: -s[1])]
    was, now = ladder('before'), ladder('now')
    if set(was) == set(now):
        return []
    text = f'Now uses {_listed(now, 5)}'
    return [('Roughing', f'{text} (was {_listed(was, 5)}).' if was else f'{text}.')]


def _finish_points(shown: list[dict]) -> list[tuple[str, str]]:
    points = []
    finish = [a for a in shown if a['kind'] in ('flat', 'local', 'wall', 'surface')
              and a['status'] == 'replaced']
    uses: dict[str, list[dict]] = {}
    for area in finish:
        for name in area['facts']['now']['cutters']:
            if name not in area['facts']['before']['cutters']:
                uses.setdefault(name, []).append(area)
    told = set()
    for name, where in sorted(uses.items(), key=lambda u: -len(u[1])):
        if len(where) < 2:
            continue
        was = list(dict.fromkeys(c for a in where for c in a['facts']['before']['cutters']))
        also = 'also ' if any(len(a['facts']['now']['cutters']) > 1 for a in where) else ''
        points.append(('Finishing', f'One tool, {name}, now {also}cuts {_listed([_lower(a["title"]) for a in where], 5)} '
                                    f'(was {_listed(was)}).'))
        told |= {a['id'] for a in where}
        break
    for area in finish:
        was, now = area['facts']['before'], area['facts']['now']
        if area['id'] in told or len(now['cutters']) <= len(was['cutters']):
            continue
        points.append((area['title'], f'{was["steps"]} step{"" if was["steps"] == 1 else "s"} with '
                       f'{_listed(was["cutters"])} became {now["steps"]} with {_listed(now["cutters"], 5)}.'))
    return points


def _hole_points(shown: list[dict], unit: str) -> list[tuple[str, str]]:
    holes = [a for a in shown if a['kind'] == 'hole' and a['before'] and a['now']]
    points = []
    spotted = [a for a in holes if 'Spot' in a['facts']['now']['methods']
               and 'Spot' not in a['facts']['before']['methods']]
    sentences = []
    if len(spotted) > 1:
        sentences.append(f'{len(spotted)} hole sizes are now spotted first.')
    for area in holes:
        was = [m for m in area['facts']['before']['methods'] if m != 'Spot']
        now = [m for m in area['facts']['now']['methods'] if m != 'Spot']
        if was != now:
            done = [', then '.join(_DONE.get(m, m.lower()) for m in ms) for ms in (now, was)]
            sentences.append(f'{area["title"]}: now {done[0]} (was {done[1]}).')
    speeds = [(a['facts']['before']['drillSpeed'], a['facts']['now']['drillSpeed']) for a in holes]
    speeds = [(b, n) for b, n in speeds if b and n]
    if len(speeds) > 1 and all(n < b * (1 - _SPEED_CHANGE) for b, n in speeds) or (
            len(speeds) > 1 and all(n > b * (1 + _SPEED_CHANGE) for b, n in speeds)):
        word = 'ft/min' if unit == 'in' else 'm/min'
        sentences.append(f'Drills run {"slower" if speeds[0][1] < speeds[0][0] else "faster"}: '
                         + ', '.join(f'{b} → {n}' for b, n in speeds) + f' {word}.')
    if sentences:
        points.append(('Holes', ' '.join(sentences)))
    return points


def _edge_points(shown: list[dict]) -> list[tuple[str, str]]:
    points = []
    for area in shown:
        was, now = area['facts']['before']['numbered'], area['facts']['now']['numbered']
        if area['kind'] == 'edge' and area['status'] == 'replaced' and set(was) != set(now):
            points.append(('Edges', f'Chamfers and deburring now use {_listed(now)} (was {_listed(was)}).'))
    return points
