"""Compare two tools as Fusion describes them (`Tool.toJson()`).

Pure Python. The conversions follow ToolGuru's `cutter.py`, so 0.1875 in and
4.7625 mm count as the same size.
"""

from __future__ import annotations

import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal

_UNIT_FACTORS = {'millimeters': Decimal(1), 'inches': Decimal('25.4')}
_UNIT_SHORT = {'millimeters': 'mm', 'inches': 'in'}
_QUANTUM = Decimal('0.001')

# Geometry that is a length, by Fusion's key. Anything else in the geometry
# is an angle, a count or a switch, and is compared as it stands.
_LENGTHS = {
    'DC': 'Diameter', 'LCF': 'Flute length', 'shoulder-length': 'Shoulder length',
    'shoulder-diameter': 'Shoulder diameter', 'OAL': 'Overall length',
    'SFDM': 'Shaft diameter', 'RE': 'Corner radius', 'TP': 'Thread pitch',
    'tip-diameter': 'Tip diameter', 'LB': 'Stickout (length below holder)',
    'assemblyGaugeLength': 'Gauge length',
}
_OTHER_GEOMETRY = {
    'NOF': 'Flutes', 'TA': 'Taper angle', 'SIG': 'Tip angle',
    'HAND': 'Right-hand rotation', 'CSP': 'Coolant through',
}
_FIELDS = {
    'type': 'Type', 'description': 'Description', 'vendor': 'Vendor',
    'product-id': 'Product ID', 'BMC': 'Cutter material',
}
_POST = {
    'number': 'Tool number', 'diameter-offset': 'Diameter offset',
    'length-offset': 'Length offset', 'comment': 'Comment',
    'break-control': 'Break control', 'manual-tool-change': 'Manual tool change',
}
# On these the tip diameter follows from the diameter and the corner radius, and
# Fusion only fills it in once an operation that uses the tool is edited.
_TIP_FOLLOWS = ('flat end mill', 'bull nose end mill', 'ball end mill')
_SEGMENT_KEYS = ('height', 'lower-diameter', 'upper-diameter')


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _to_mm(value: float, unit: str) -> Decimal:
    exact = Decimal(repr(value)) * _UNIT_FACTORS.get(unit, Decimal(1))
    return exact.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def _plain(value: object) -> str:
    if value is None or value == '':
        return 'none'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, float):
        return f'{value:.4f}'.rstrip('0').rstrip('.')
    return str(value)


def _comparable(tool: dict) -> dict[str, tuple[object, str, str]]:
    """Every compared field: key -> (value to compare, label, text to show)."""
    unit = str(tool.get('unit') or '')
    out: dict[str, tuple[object, str, str]] = {}
    for key, label in _FIELDS.items():
        value = tool.get(key) or ''
        out[key] = (value, label, _plain(value))
    post = tool.get('post-process') or {}
    for key, label in _POST.items():
        value = post.get(key)
        out[f'post.{key}'] = (value or '', label, _plain(value))
    geometry = tool.get('geometry') or {}
    for key, value in geometry.items():
        if key == 'tip-diameter' and tool.get('type') in _TIP_FOLLOWS:
            continue
        name = f'geometry.{key}'
        number = _number(value)
        if key in _LENGTHS:
            if number is not None:
                text = f'{_plain(number)} {_UNIT_SHORT.get(unit, unit)}'.strip()
                out[name] = (_to_mm(number, unit), _LENGTHS[key], text)
        else:
            compared = value if number is None else round(number, 4)
            out[name] = (compared, _OTHER_GEOMETRY.get(key, key), _plain(value))
    holder = tool.get('holder') or {}
    holder_unit = str(holder.get('unit') or unit)
    holder_name = str(holder.get('description') or holder.get('product-id') or '')
    out['holder'] = (holder_name, 'Holder', _plain(holder_name))
    shape = tuple(
        tuple(_to_mm(_number(segment.get(key)) or 0.0, holder_unit)
              for key in _SEGMENT_KEYS)
        for segment in holder.get('segments') or [])
    out['holder.shape'] = (shape, 'Holder shape', f'{len(shape)} sections')
    return out


def _presets(tool: dict) -> dict[str, str]:
    """Cutting data by preset name, without the ids Fusion gives each copy."""
    found = {}
    for preset in (tool.get('start-values') or {}).get('presets') or []:
        data = {k: v for k, v in preset.items() if k != 'guid'}
        found[str(preset.get('name') or '')] = json.dumps(data, sort_keys=True)
    return found


def content_key(tool: dict) -> str:
    """The same for two tools that show no difference."""
    fields = {key: str(entry[0]) for key, entry in _comparable(tool).items()}
    text = json.dumps([fields, _presets(tool)], sort_keys=True)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def label(tool: dict | None) -> str:
    """'T7 1/2 flat end mill'."""
    if not tool:
        return 'no tool'
    number = (tool.get('post-process') or {}).get('number')
    name = str(tool.get('description') or tool.get('product-id')
               or tool.get('type') or 'unnamed tool')
    return name if number is None else f'T{number} {name}'


def differences(before: dict, after: dict) -> list[dict]:
    """What is different between two tools, as lines for the report."""
    old, new = _comparable(before), _comparable(after)
    lines = []
    for key in list(old) + [k for k in new if k not in old]:
        a, b = old.get(key), new.get(key)
        if (a and a[0]) == (b and b[0]):
            continue
        text_a, text_b = a[2] if a else 'none', b[2] if b else 'none'
        if key == 'holder.shape' and text_a == text_b:
            text_a, text_b = 'as before', 'different profile'
        lines.append({'key': key, 'label': (b or a)[1],
                      'before': text_a, 'after': text_b})
    old_sets, new_sets = _presets(before), _presets(after)
    if any(old[key][0] != new[key][0] for key in ('type', 'description', 'product-id')):
        # Another tool: its presets came with it, nobody edited them one by one.
        if old_sets != new_sets:
            lines.append({'key': 'presets', 'label': 'Cutting presets',
                          'before': 'as before', 'after': 'cutting presets differ'})
        return lines
    for name in sorted(set(old_sets) | set(new_sets)):
        if old_sets.get(name) == new_sets.get(name):
            continue
        lines.append({
            'key': f'preset.{name}', 'label': f'Cutting data preset “{name}”',
            'before': 'as before' if name in old_sets and name in new_sets
                      else 'present' if name in old_sets else 'not there',
            'after': 'edited' if name in old_sets and name in new_sets
                     else 'present' if name in new_sets else 'removed'})
    return lines
