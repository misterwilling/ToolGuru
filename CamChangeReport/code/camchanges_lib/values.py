"""Turn a setting as Fusion holds it into text a programmer reads.

Fusion gives lengths in cm and linear speeds in mm/min whatever the document
uses, so they are converted to the document's own unit.
"""

from __future__ import annotations

import math
import re

# adsk.cam.FloatParameterValueTypes
LENGTH, ANGLE, VELOCITY, RPM, TIME = 1, 2, 3, 4, 5
SURFACE_SPEED = 100   # ours: Fusion calls it a length, but gives mm/min
_SUFFIX = {RPM: 'rpm', TIME: 's', 6: 'kg', 7: 'W', 8: 'l/min', 9: 'cm²',
           10: 'cm³', 11: '°C'}
_CM_PER = {'mm': 0.1, 'cm': 1.0, 'm': 100.0, 'in': 2.54, 'ft': 30.48}

_LITERAL = re.compile(r"^\s*(?:'[^']*'|true|false|[-+]?(?:\d+\.?\d*|\.\d+)\s*[a-zA-Z/%°\"]*)\s*$")
_DEGREES = re.compile(r'^\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*deg\s*$')


def is_literal(expression: str) -> bool:
    """A typed value, as opposed to a formula."""
    return bool(_LITERAL.match(expression))


def number_text(value: float, places: int = 4) -> str:
    text = f'{value:.{places}f}'.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def length_text(cm: float, unit: str, places: int | None = None) -> str:
    if places is None:
        places = 4 if unit in ('in', 'ft') else 3
    return f'{number_text(cm / _CM_PER.get(unit, 0.1), places)} {unit if unit in _CM_PER else "mm"}'


def angle_factor(settings: list[dict]) -> float | None:
    """Degrees per unit of an angle value, worked out from angles that were
    typed in degrees. Autodesk's own pages disagree on whether Fusion returns
    degrees or radians here, so the file is asked. None when it holds no
    typed angle."""
    for setting in settings:
        typed = _DEGREES.match(setting.get('e', ''))
        value = setting.get('v')
        if (setting.get('k') == ANGLE and typed and isinstance(value, (int, float))
                and value and float(typed[1])):
            ratio = float(typed[1]) / value
            if math.isclose(ratio, 1.0, rel_tol=1e-4):
                return 1.0
            if math.isclose(ratio, 180 / math.pi, rel_tol=1e-4):
                return 180 / math.pi
    return None


def same(a: dict, b: dict) -> bool:
    """Whether two readings of a setting come to the same thing. A formula
    replaced by the number it already gave is not a change."""
    x, y = a.get('v'), b.get('v')
    if x is None or y is None:
        return a.get('e') == b.get('e')
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        return math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-7)
    return x == y


def text(setting: dict, unit: str, angle: float | None, places: int | None = None,
         formula: bool = True) -> str:
    value, kind = setting.get('v'), setting.get('k')
    expression = setting.get('e', '')
    if isinstance(value, bool):
        return 'On' if value else 'Off'
    if isinstance(value, (int, float)):
        if kind == LENGTH:
            shown = length_text(value, unit, places)
        elif kind == VELOCITY:
            velocity_unit = unit if unit in ('in', 'mm') else 'mm'
            shown = f'{length_text(value / 10, velocity_unit, places or 2)}/min'
        elif kind == SURFACE_SPEED:
            shown = (f'{number_text(value / 304.8, places or 1)} ft/min' if unit in ('in', 'ft')
                     else f'{number_text(value / 1000, places or 1)} m/min')
        elif kind == ANGLE:
            if angle is None:
                return expression
            shown = f'{number_text(value * angle, places or 3)}°'
        elif kind in _SUFFIX:
            shown = f'{number_text(value, places or 2)} {_SUFFIX[kind]}'
        else:
            shown = number_text(value, places or 4)
    elif isinstance(value, str):
        shown = setting.get('n') or value or '(empty)'
    else:
        return expression.strip("'") or '(empty)'
    if not formula or isinstance(value, str) or not expression or is_literal(expression):
        return shown
    return f'{shown}  (formula: {expression})'


def pair(a: dict, b: dict, unit: str, angle: float | None, formula: bool = True
         ) -> tuple[str, str]:
    """Both sides as text, with more decimals when rounding hides the change."""
    before, after = (text(s, unit, angle, None, formula) for s in (a, b))
    if before == after:
        before, after = (text(s, unit, angle, 7, formula) for s in (a, b))
    return before, after
