"""Small drawings of how a hole is made, one per step. Pure Python.

A toolpath in a hole is one thin line in Fusion, whatever makes it, so these say
more: the tool, and in orange what the step removes. Widths are to scale among the
steps of one hole; depths are not.
"""

from __future__ import annotations

import math

WIDTH, HEIGHT = 160, 120
_TOP, _BOTTOM = 48, 100              # of the block
_MIDDLE = WIDTH / 2
_WIDEST = 74                         # the widest hole or cutter of all the steps
_BLOCK, _LINE, _CUT, _TOOL = '#d5dae1', '#6b7480', '#f5a742', '#46505e'


def steps(found: list[dict], widest: float) -> list[str]:
    """One SVG for each step, in order: each starts from the hole the last one left."""
    out, hole = [], (0.0, 0.0, 0.0)
    for n, step in enumerate(found):
        size = step['hole'] or 0
        # A later step that cuts a smaller hole shows that this one does not go through.
        short = any(0 < (s['hole'] or 0) < size - 0.02 for s in found[n + 1:]) or step.get('partWay', False)
        cut = (size, size if step.get('partWay') else 0.0 if short else size, size if step.get('both') or not short else 0.0)
        new = tuple(max(a, b) for a, b in zip(hole, cut))
        words = (', both ends' if step.get('both') else ', not through') if short else (
            ', the rest' if size and hole[0] > size + 0.02 else '')
        if step.get('partWay'):
            words = ', not through'
        elif step.get('through') and not short:
            words = ', through'
        out.append(_draw(step, hole, new, _WIDEST / widest if widest else 0, words))
        hole = new
    return out


def widest(found: list[dict]) -> float:
    """In mm. The spotting tool only shows its tip, so it does not count."""
    return max((v for s in found for v in (s['hole'] or 0, 0 if s['hole'] is None else s['tool'] or 0)),
               default=0) or max((s['tool'] or 0 for s in found), default=0)


def _draw(step: dict, before: tuple, after: tuple, scale: float, words: str) -> str:
    """`before` and `after` are how wide the hole is at the top, middle and bottom."""
    old = before[0] * scale
    tool = (step['tool'] or 0) * scale
    block = (f'<rect x="8" y="{_TOP}" width="{WIDTH - 16}" height="{_BOTTOM - _TOP}" fill="{_BLOCK}" '
             f'stroke="{_LINE}" stroke-width="1"/>')
    if step['hole'] is None:
        parts = _pointed(step, old, tool)
        text = 'countersink' if step['method'] == 'Countersink' else 'spot'
        if step.get('spot'):
            text += f' Ø {_plain(step["spot"], 2)} mm ({_plain(step["spot"] / 25.4, 3)} in)'
        if not step['tool'] or step['method'] not in ('Spot', 'Countersink'):
            text = 'hole size not known'
    else:
        parts = _zones(after, scale, _CUT) + _zones(before, scale, '#fff')
        parts += _milling(step, step['hole'] * scale, tool, after[1] < after[0] == step['hole']) if step['method'] not in _ROUND else _turning(step, tool)
        text = f'Ø {_plain(step["hole"], 2)} mm ({_plain(step["hole"] / 25.4, 3)} in){words}'
        half = step['hole'] * scale / 2
        parts += (f'<path d="M{_MIDDLE - half:.1f} {_BOTTOM + 1}v5M{_MIDDLE + half:.1f} {_BOTTOM + 1}v5'
                  f'M{_MIDDLE - half:.1f} {_BOTTOM + 4}h{2 * half:.1f}" stroke="#15181d" stroke-width=".9"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}">'
            f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#fff"/>{block}{parts}'
            f'<text x="{_MIDDLE}" y="{HEIGHT - 4}" font-family="Arial, sans-serif" font-size="10" '
            f'text-anchor="middle" fill="#15181d">{text}</text></svg>')


_ROUND = ('Drill', 'Ream', 'Tap')    # as wide as the hole


def _plain(value: float, digits: int) -> str:
    return f'{value:.{digits}f}'.rstrip('0').rstrip('.')


def _zones(sizes: tuple, scale: float, fill: str) -> str:
    """The hole, in one piece where it is as wide all the way."""
    if sizes[0] == sizes[1] == sizes[2]:
        return _slot(sizes[0] * scale, fill) if sizes[0] else ''
    tops = (_TOP, _TOP + 16, _BOTTOM - 16, _BOTTOM)
    return ''.join(
        f'<rect x="{_MIDDLE - v * scale / 2:.1f}" y="{tops[n]}" width="{v * scale:.1f}" '
        f'height="{tops[n + 1] - tops[n]}" fill="{fill}" stroke="{_LINE}" stroke-width=".7"/>'
        for n, v in enumerate(sizes) if v)


def _slot(width: float, fill: str) -> str:
    return (f'<rect x="{_MIDDLE - width / 2:.1f}" y="{_TOP}" width="{width:.1f}" height="{_BOTTOM - _TOP}" '
            f'fill="{fill}" stroke="{_LINE}" stroke-width=".7"/>')


def _body(points: list[tuple[float, float]], extra: str = '') -> str:
    line = ' '.join(f'{x:.1f},{y:.1f}' for x, y in points)
    return f'<polygon points="{line}" fill="{_TOOL}" stroke="#fff" stroke-width=".8"/>{extra}'


def _flutes(left: float, right: float, top: float, bottom: float, straight: bool = False) -> str:
    """Slanted lines, so that a tool reads as one."""
    width, lines = right - left, ''
    if straight:
        lines = f'M{left + width / 3:.1f} {top}V{bottom:.1f}M{left + 2 * width / 3:.1f} {top}V{bottom:.1f}'
    else:
        y = top
        while y + width * .6 < bottom:
            lines += f'M{left:.1f} {y + width * .6:.1f}L{right:.1f} {y:.1f}'
            y += max(width * .7, 5)
    return f'<path d="{lines}" stroke="#aeb7c4" stroke-width="1.1" fill="none"/>' if lines else ''


def _turning(step: dict, tool: float) -> str:
    left, right, end = _MIDDLE - tool / 2, _MIDDLE + tool / 2, _TOP + 14   # part of the way in
    if step['method'] == 'Drill':
        angle = step['tip'] if isinstance(step['tip'], (int, float)) and 60 <= step['tip'] < 180 else 118
        tip = min(tool / 2 / math.tan(math.radians(angle / 2)), 26)
        return _body([(left, 2), (right, 2), (right, end), (_MIDDLE, end + tip), (left, end)],
                     _flutes(left, right, 6, end))
    bevel = min(3.0, tool / 4)
    lines = _flutes(left, right, 14, end - bevel, straight=True)
    if step['method'] == 'Tap':
        lines = ('<path d="' + ''.join(f'M{left:.1f} {y}L{right:.1f} {y - 2}' for y in range(24, int(end), 5))
                 + '" stroke="#aeb7c4" stroke-width="1.1"/>')
    return _body([(left, 2), (right, 2), (right, end - bevel), (right - bevel, end),
                  (left + bevel, end), (left, end - bevel)], lines)


def _milling(step: dict, hole: float, tool: float, short: bool) -> str:
    """A cutter along the wall, and the way it goes round."""
    right, end = _MIDDLE + hole / 2, _TOP + (14 if short else 26)
    left, corner = right - tool, min(step['radius'] / (step['tool'] or 1) * tool, tool / 2)
    around = max((hole - tool) / 2, 0)
    ring = '' if around < 1 else (
        f'<ellipse cx="{_MIDDLE}" cy="{_TOP - 12}" rx="{around + tool / 2 + 5:.1f}" ry="7" fill="none" '
        f'stroke="#1f5fbf" stroke-width="1.6" stroke-dasharray="5 3"/>'
        f'<path d="M{_MIDDLE - 3} {_TOP - 9}l7 4l-7 4z" fill="#1f5fbf"/>')
    body = (f'<path d="M{left:.1f} 2H{right:.1f}V{end - corner:.1f}q0 {corner:.1f} {-corner:.1f} {corner:.1f}'
            f'H{left + corner:.1f}q{-corner:.1f} 0 {-corner:.1f} {-corner:.1f}z" fill="{_TOOL}" '
            f'stroke="#fff" stroke-width=".8"/>')
    return body + _flutes(left, right, 6, end - corner) + ring


def _pointed(step: dict, old: float, tool: float) -> str:
    """A 90° point; how deep it goes is not known, so it is drawn the same each time."""
    half = 17 if step['method'] != 'Countersink' else max(old / 2 + 9, 17)
    wide = min(max(tool, half * 2 + 6), 44) / 2
    cut = (f'<path d="M{_MIDDLE - half:.1f} {_TOP}h{2 * half:.1f}l{-half:.1f} {half:.1f}z" fill="{_CUT}" '
           f'stroke="{_LINE}" stroke-width=".7"/>')
    up = 10 if step['method'] != 'Countersink' else 14
    tip = _TOP + half - up
    return (_slot(old, '#fff') if old else '') + cut + _body(
        [(_MIDDLE - wide, 2), (_MIDDLE + wide, 2), (_MIDDLE + wide, tip - wide),
         (_MIDDLE, tip), (_MIDDLE - wide, tip - wide)] if tip - wide > 4 else
        [(_MIDDLE - tip + 2, 2), (_MIDDLE + tip - 2, 2), (_MIDDLE, tip)])
