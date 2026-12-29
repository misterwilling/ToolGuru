"""The report as one self-contained web page, ready to be printed to PDF.

Written for the programmer who gets it. Page 1 stands alone: every area in
one table, and what to check. The cards after it show each area with the
toolpaths and steps before and now. At most four pages; the Fusion file has
the details.
"""

from __future__ import annotations

import base64
from html import escape
from pathlib import Path

from camchanges_lib import views
from camchanges_lib.summary import headlines

MAX_PAGES = 4
GENERAL = 'general'      # the id of the note about the whole job
# How much goes in, from the usual to the shortest: a shorter one is used when
# the printed report has more than MAX_PAGES pages. `pictures` counts areas,
# `size` is the width of a picture in mm.
_LEVELS = ({'cards': 16, 'pictures': 10, 'size': 60, 'steps': 6, 'also': 4, 'names': 2, 'tools': True},
           {'cards': 16, 'pictures': 10, 'size': 52, 'steps': 6, 'also': 3, 'names': 1, 'tools': True},
           {'cards': 16, 'pictures': 10, 'size': 48, 'steps': 5, 'also': 2, 'names': 0, 'tools': True},
           {'cards': 14, 'pictures': 7, 'size': 48, 'steps': 5, 'also': 2, 'names': 0, 'tools': False},
           {'cards': 14, 'pictures': 5, 'size': 44, 'steps': 4, 'also': 1, 'names': 0, 'tools': False},
           {'cards': 12, 'pictures': 3, 'size': 44, 'steps': 3, 'also': 1, 'names': 0, 'tools': False},
           {'cards': 9, 'pictures': 0, 'size': 0, 'steps': 2, 'also': 1, 'names': 0, 'tools': False})
LEVELS = len(_LEVELS)
_MOST_ROWS = 34          # in the table on page 1
_TAGS = {'new': 'New', 'changed': 'Edited', 'gone': 'Gone'}   # replaced is the usual
_IN_A_ROW = {'third': 3, 'full': 1}

_STYLE = """
@page { size: letter; margin: 11mm 12mm 12mm;
  @bottom-left { content: "Program changes"; font: 7.5pt Arial, sans-serif; color: #555; }
  @bottom-right { content: counter(page) " / " counter(pages); font: 7.5pt Arial, sans-serif; color: #555; } }
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font: 9pt/1.3 Arial, Helvetica, sans-serif; color: #15181d; margin: 0; }
p, h1, h2, h3, figure { margin: 0; }
h1 { font-size: 18pt; line-height: 1.1; overflow-wrap: anywhere; }
h2 { font-size: 11.5pt; margin: 9pt 0 4pt; break-after: avoid; }
.quiet { color: #555c67; font-weight: normal; }
.small { font-size: 8pt; color: #3c424c; margin-top: 3pt; overflow-wrap: anywhere; }
.top { display: flex; justify-content: space-between; align-items: flex-end; gap: 12pt; border-bottom: 2.5pt solid #15181d; padding-bottom: 4pt; }
.top p { font-size: 8.5pt; text-align: right; white-space: nowrap; }
.strip { display: grid; grid-template-columns: repeat(4, 1fr); margin: 6pt 0 8pt; }
.strip div { padding: 0 8pt; border-left: .75pt solid #aab0ba; } .strip div:first-child { padding-left: 0; border: 0; }
.strip b { display: block; font-size: 14pt; line-height: 1.2; }
.shop, .warn { border: 1.5pt solid #15181d; padding: 5pt 8pt; margin: 0 0 6pt; font-size: 10pt; white-space: pre-wrap; }
.warn { border-style: dashed; border-width: 1pt; font-size: 9pt; }
.points { display: grid; grid-template-columns: max-content 1fr; gap: 3pt 10pt; border-top: .75pt solid #aab0ba; padding-top: 5pt; }
.watch { border: 1.25pt solid #15181d; border-left-width: 7pt; padding: 5pt 9pt; margin-top: 9pt; break-inside: avoid; }
.watch h2 { margin: 0 0 3pt; } .watch ul { margin: 0; padding-left: 11pt; } .watch li { margin-bottom: 2.5pt; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
thead { display: table-header-group; } tr { break-inside: avoid; }
th { font-size: 7.5pt; text-align: left; color: #555c67; font-weight: normal; padding: 0 6pt 2pt 0; border-bottom: 1pt solid #15181d; }
td { padding: 2.5pt 6pt 2.5pt 0; border-bottom: .5pt solid #cfd3d9; vertical-align: top; overflow-wrap: anywhere; }
.number { display: inline-block; min-width: 13pt; height: 13pt; line-height: 13pt; border-radius: 7pt; background: #15181d; color: #fff; font-weight: bold; font-size: 8pt; text-align: center; }
.times { display: flex; justify-content: space-between; font-size: 7.5pt; }
.bar { display: block; height: 3.6pt; margin: 1.5pt 0; border: .75pt solid #15181d; min-width: 1.5pt; } .bar.now { background: #15181d; }
.tag { font-size: 7pt; font-weight: bold; text-transform: uppercase; padding: .5pt 3.5pt; border: 1pt solid #15181d; white-space: nowrap; }
.tag.new { background: #15181d; color: #fff; } .tag.gone { border-style: dashed; }
.row { display: grid; gap: 12pt; break-inside: avoid; } .lead { break-inside: avoid; }
.row.third { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.row.third.n2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.card { break-inside: avoid; border-top: 1.5pt solid #15181d; padding: 4pt 0 6pt; }
.title { display: flex; gap: 6pt; align-items: baseline; margin-bottom: 4pt; }
.title h3 { font-size: 11pt; } .title .sum { flex: 1; text-align: right; font-size: 8.5pt; }
.row .title { flex-wrap: wrap; gap: 1pt 6pt; } .row .title .sum { flex: 0 0 100%; text-align: left; }
.sides { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9pt; }
.row .sides { gap: 7pt; } .row.third.n3 .sides { grid-template-columns: 1fr; gap: 3pt; }
.drawn { display: grid; grid-template-columns: var(--size) var(--size) minmax(0, 1fr); gap: 6pt; align-items: start; }
.drawn .side { margin-bottom: 4pt; }
.shot, .empty { aspect-ratio: 4 / 3; border: .75pt solid #8b919b; position: relative; overflow: hidden; }
.shot img { width: 100%; height: 100%; object-fit: cover; display: block; filter: url(#ink); }
.now .shot { border: 1.75pt solid #15181d; }
.label { font-size: 7pt; font-weight: bold; text-transform: uppercase; color: #555c67; } .now .label { color: #15181d; }
.shot .label { position: absolute; left: 0; top: 0; background: #fff; padding: 1pt 3pt; border: solid #8b919b; border-width: 0 .75pt .75pt 0; }
.now .shot .label { background: #15181d; color: #fff; }
.empty { border-style: dashed; color: #555c67; font-size: 8pt; display: flex; align-items: center; justify-content: center; text-align: center; padding: 6pt; }
.none { color: #555c67; font-size: 8.5pt; }
.step { margin-bottom: 2.5pt; padding-left: 9pt; position: relative; line-height: 1.2; }
.step b { font-weight: normal; }
.step.added::before { position: absolute; left: 0; content: "+"; font-weight: bold; font-size: 11pt; top: -1.6pt; } .step.added b { font-weight: bold; }
.step span { display: block; font-size: 8pt; color: #3c424c; } .step span em { font-style: normal; font-weight: bold; color: #15181d; }
.why { border-left: 3pt solid #15181d; padding: 1pt 0 1pt 6pt; margin-top: 3pt; font-size: 9.5pt; white-space: pre-wrap; overflow-wrap: anywhere; }
.cad { display: grid; grid-template-columns: 50mm 50mm; gap: 8pt; break-inside: avoid; margin: 6pt 0 0; }
.tools { font-size: 8.3pt; } .tools td { padding: 2.2pt 4pt 2.2pt 0; line-height: 1.2; } .tools .gap { border: 0; }
.end { font-size: 7.5pt; color: #3c424c; border-top: .75pt solid #8b919b; margin-top: 8pt; padding-top: 3pt; break-inside: avoid; }
"""


# Fusion's light blue is as bright as the grey part in a black and white print, so the
# more a colour leans to blue, the darker it is made. Greys stay as they are. Its
# lines are one pixel, so on white paper they are also made a little wider.
_WIDER = 0.3             # on each side, in CSS pixels
_INK = ('<svg width="0" height="0" style="position:absolute"><filter id="ink" color-interpolation-filters="sRGB">'
        '<feColorMatrix values="1.5 0 -.5 0 0  .5 1 -.5 0 0  .5 0 .5 0 0  0 0 0 1 0" result="dark"/>'
        '<feFlood flood-color="#fff"/><feComposite in="dark" operator="over"/>'
        f'<feMorphology operator="erode" radius="{_WIDER}"/></filter></svg>')


def build(comparison: dict, notes: dict[str, dict], pictures: list[dict], level: int = 0) -> str:
    """`notes` maps an area's id, or GENERAL, to {'text', 'hidden'}. `pictures` are
    {'id', 'before', 'after'}: an area's id or views.CAD, and for each side a path, the
    reason there is none, or None."""
    summary, caps = comparison['summary'], _LEVELS[level]
    hidden = {id_ for id_, note in notes.items() if note.get('hidden')}
    areas = [{**a, 'number': n, 'why': _text(notes, a['id'])} for n, a in enumerate(
        (a for a in summary['areas'] if a['id'] not in hidden), 1)]
    shots = {p['id']: p for p in pictures} if caps['pictures'] else {}
    parts = [
        _head(comparison), _strip(summary), _warnings(comparison), _shop_note(notes),
        _points(summary, hidden), _cad_pictures(shots.get(views.CAD)), _table(areas),
        _check(summary), _cards(areas, shots, summary, caps), _tools(summary, areas, caps),
        _end(summary, areas, bool(shots)),
    ]
    title = escape(f"Program changes: {comparison['job']}")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'<style>{_STYLE}</style></head><body>{_INK}{"".join(parts)}</body></html>')


# --- Page 1 -----------------------------------------------------------------------

def _head(comparison: dict) -> str:
    lines = []
    for label, side in (('<span class="quiet">Before</span>', 'before'), ('<b>Now</b>', 'after')):
        file = comparison[side]
        text = ', '.join(p for p in (file.get('saved_by'), file.get('saved_on')) if p) or file['label']
        if file.get('unsaved'):
            text += ', plus unsaved edits'
        lines.append(f'{label} {escape(text)}')
    return (f'<div class="top"><h1>What changed: {escape(comparison["job"])}</h1>'
            f'<p>{"<br>".join(lines)}</p></div>')


def minutes(seconds: float | None) -> str:
    if seconds is None:
        return 'not known'
    whole = int(round(seconds))
    if whole >= 3600:
        return f'{whole // 3600} h {whole % 3600 // 60:02d} min'
    return f'{whole // 60}:{whole % 60:02d}'


def _strip(summary: dict) -> str:
    facts = summary['facts']
    cells = [(name, *facts[key]) for name, key in (
        ('Operations', 'operations'), ('Tools', 'tools'), ('Setups in Fusion', 'setups'))]
    cells.append(('Cutting time*, min:s', *(minutes(t) for t in facts['time'])))
    return '<div class="strip">' + ''.join(
        f'<div><span class="quiet">{name}</span>'
        f'<b>{a if a == b else f"<span class=quiet>{a} →</span> {b}"}</b></div>'
        for name, a, b in cells) + '</div>'


def _warnings(comparison: dict) -> str:
    return ''.join(f'<div class="warn">{escape(text)}</div>' for text in comparison['warnings'])


def _text(notes: dict[str, dict], id_: str) -> str:
    return (notes.get(id_) or {}).get('text', '').strip()


def _shop_note(notes: dict[str, dict]) -> str:
    text = _text(notes, GENERAL)
    return f'<div class="shop"><b>From the shop:</b> {escape(text)}</div>' if text else ''


def _points(summary: dict, hidden: set[str]) -> str:
    """What the table of areas does not show by itself."""
    points = [(lead, text) for lead, text in headlines(summary, hidden)
              if lead in ('Part', 'Setup', 'Finishing', 'Holes')]
    cad = summary['cad']
    around = ', '.join(cad['other'][:4]) + (', and more' if len(cad['other']) > 4 else '')
    sizes = '; '.join(f'{d["label"].split(" (")[0]} {d["before"]} → {d["after"]}'
                      for d in cad['dimensions'][:4])
    more = ((f' Changed: {around}.' if around else '')
            + (f' Dimensions: {sizes}{", and more" if len(cad["dimensions"]) > 4 else ""}.' if sizes else ''))
    if more and not any(lead == 'Part' for lead, _ in points):
        points.insert(0, ('CAD', ''))
    points = [(lead, text + more if lead in ('Part', 'CAD') else text) for lead, text in points]
    if not summary['areas'] and not summary['setup'] and not summary['edits']:
        points.append(('Program', 'No change was found in the setups and operations.'))
    elif not summary['areas'] and summary['edits']:
        points.append(('Program', 'Only small settings differ, none that changes how it cuts.'))
    return '<div class="points">' + ''.join(
        f'<b>{escape(lead)}</b><span>{escape(text.strip())}</span>' for lead, text in points) + '</div>' if points else ''


def _tag(area: dict) -> str:
    if area['switched']:
        return f' <span class="tag gone">Switched {area["switched"]}</span>'
    name = _TAGS.get(area['status'])
    return f' <span class="tag {area["status"]}">{name}</span>' if name else ''


def _cutters(steps: list[dict]) -> list[str]:
    return list(dict.fromkeys(s['tool'] for s in steps))


def _count(steps: list[dict]) -> int:
    return sum(s['times'] for s in steps)


def _table(areas: list[dict]) -> str:
    """Every area in one line, so the programmer sees where the changes are."""
    if not areas:
        return ''
    longest = max(a[k] or 0 for a in areas for k in ('timeBefore', 'timeNow')) or 1

    def bar(seconds: float | None, kind: str) -> str:
        return (f'<span class="bar {kind}" style="width:{seconds / longest * 100:.1f}%"></span>'
                if seconds else '')

    def time(area: dict, side: str, key: str) -> str:
        return ('?' if area[key] is None else minutes(area[key])) if area[side] else '–'
    rows = ''
    for a in areas[:_MOST_ROWS]:
        old, new = _count(a['before']), _count(a['now'])
        rows += (
            f'<tr><td><span class="number">{a["number"]}</span></td><td><b>{escape(a["title"])}</b>{_tag(a)}</td>'
            f'<td>{escape(" + ".join(_cutters(a["before"]))) or "<span class=quiet>not cut before</span>"}</td>'
            f'<td><b>{escape(" + ".join(_cutters(a["now"]))) or "not cut now"}</b></td>'
            f'<td>{old if old == new else f"{old} → <b>{new}</b>"}</td>'
            f'<td><div class="times"><span>{time(a, "before", "timeBefore")}</span><b>{time(a, "now", "timeNow")}</b></div>'
            f'{bar(a["timeBefore"], "before")}{bar(a["timeNow"], "now")}</td></tr>')
    rest = areas[_MOST_ROWS:]
    more = f'<p class="small">Also changed: {escape(", ".join(a["title"] for a in rest))}.</p>' if rest else ''
    widths = ''.join(f'<col style="width:{w}%">' for w in (4, 19, 26, 29, 7, 15))
    return (f'<h2>At a glance</h2><table><colgroup>{widths}</colgroup><thead><tr><th></th><th>Area of the part</th>'
            '<th>Cutters before</th><th>Cutters now</th><th>Steps</th><th>Time before, now (black)</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>{more}')


def _check(summary: dict) -> str:
    return ('<div class="watch"><h2>Check before you reuse these</h2><ul>'
            + ''.join(f'<li>{escape(t)}</li>' for t in summary['check']) + '</ul></div>'
            ) if summary['check'] else ''


# --- Area by area -----------------------------------------------------------------

def _weight(area: dict) -> tuple:
    """What stays when not everything fits. An area with a reason always does."""
    return (bool(area['why']), area['status'] != 'changed',
            abs((area['timeNow'] or 0) - (area['timeBefore'] or 0)))


def _cards(areas: list[dict], shots: dict[str, dict], summary: dict, caps: dict) -> str:
    if not areas:
        return ''
    most = max(caps['cards'], sum(bool(a['why']) for a in areas))
    keep = {a['id'] for a in sorted(areas, key=_weight, reverse=True)[:most]}
    drawn = {a['id'] for a in views.ranked(areas)[:caps['pictures']]}
    cards = []
    for area in areas:
        if area['id'] in keep:
            shot = shots.get(area['id']) if area['id'] in drawn else None
            cards.append(('full' if shot else 'third', _card(area, shot, caps)))
    rows = _rows(cards)
    dropped = [f'{a["number"]} {a["title"]}' for a in areas if a['id'] not in keep]
    rest = (f'<p class="small"><b>Only in the table on page 1:</b> {escape(", ".join(dropped))}.</p>'
            if dropped else '')
    unit = summary['unit']
    intro = ('The steps under Now replace the steps under Before, unless an area is marked otherwise. '
             '<b>+</b> is a new step or cutter; without it the step stayed, and its <b>bold figures</b> changed. '
             f'Lengths in {"inches" if unit == "in" else "mm"}, feeds in {unit}/min. Deep: maximum stepdown. '
             'Wide: optimal load. Stock: left on. Sides follow the axes of the model.'
             + (' In the pictures, <b>blue</b> lines cut, green lead in and out, pink ramp down.' if drawn & shots.keys() else ''))
    return (f'<div class="lead"><h2>Area by area</h2><p class="small" style="margin:0 0 5pt">{intro}</p>'
            f'{rows[0]}</div>{"".join(rows[1:])}{rest}')


def _rows(cards: list[tuple[str, str]]) -> list[str]:
    """Neighbours of one small size share a row. The order never changes."""
    rows: list[str] = []
    while cards:
        size = cards[0][0]
        n = 1
        while n < min(_IN_A_ROW[size], len(cards)) and cards[n][0] == size:
            n += 1
        inside = ''.join(card for _, card in cards[:n])
        rows.append(inside if n == 1 else f'<div class="row {size} n{n}">{inside}</div>')
        cards = cards[n:]
    return rows


def _card(area: dict, shot: dict | None, caps: dict) -> str:
    names = ', '.join(f'“{n}”' for n in area['names'][:caps['names']])
    if names and len(area['names']) > caps['names']:
        names += f' and {len(area["names"]) - caps["names"]} more'
    also = area['also'][:caps['also']]
    if also and len(area['also']) > len(also):
        also.append(f'and {len(area["also"]) - len(also)} more')
    foot = ' '.join(p for p in (
        f'<b>Also:</b> {escape("; ".join(also))}.' if also else '',
        f'<span class="quiet">In Fusion: {escape(names)}</span>' if names else '') if p)
    likely = '' if area['sure'] else '<span class="quiet">likely match</span>'
    before, now = (_side(area, side, caps) for side in ('before', 'now'))
    sides = f'<div class="sides">{before}{now}</div>' if not shot else (
        f'<div class="drawn">{_picture(shot.get("before"), "Before", area)}'
        f'<div class="now">{_picture(shot.get("after"), "Now", area)}</div><div>{before if area["before"] else ""}{now if area["now"] else ""}</div></div>')
    return (f'<div class="card" style="--size:{caps["size"]}mm"><div class="title"><span class="number">{area["number"]}</span>'
            f'<h3>{escape(area["title"])}</h3>{_tag(area)}{likely}<span class="sum">{escape(_sum(area))}</span></div>'
            f'{sides}'
            + (f'<div class="why"><b>Why:</b> {escape(area["why"])}</div>' if area['why'] else '')
            + (f'<p class="small">{foot}</p>' if foot else '') + '</div>')


def _sum(area: dict) -> str:
    """'3 → 5 steps · 1 → 4 cutters · 0:25 → 6:00'"""
    old, new = area['before'], area['now']
    times = area['timeBefore'], area['timeNow']
    if not old or not new:
        time = times[1] if new else times[0]
        return minutes(time) if time is not None else ''
    found = []
    if _count(old) != _count(new):
        found.append(f'{_count(old)} → {_count(new)} steps')
    a, b = _cutters(old), _cutters(new)
    if len(a) != len(b):
        found.append(f'{len(a)} → {len(b)} cutters')
    elif a != b and len(a) == 1:
        found.append(f'{a[0]} → {b[0]}')
    if None not in times and minutes(times[0]) != minutes(times[1]):
        found.append(f'{minutes(times[0])} → {minutes(times[1])}')
    return ' · '.join(found)


def _side(area: dict, side: str, caps: dict) -> str:
    now, steps = side == 'now', area[side]
    label = 'Now' if now else 'Before'
    if not steps:
        return f'<div class="none">{_nothing(area, label)}</div>'
    lines = _steps(steps, area['before'] if now else None, caps['steps'])
    return f'<div class="side{" now" if now else ""}"><div class="label">{label}</div>{lines}</div>'


def _nothing(area: dict, label: str) -> str:
    if area['switched']:
        return f'{label}: suppressed'
    return 'Now: no operation cuts this' if label == 'Now' else 'Before: not cut'


def _steps(steps: list[dict], before: list[dict] | None, most: int) -> str:
    """`before` is given for the steps now, to mark what is new in them."""
    out = ''
    for step in steps[:most]:
        same = [s for s in before or [] if (s['method'].split(',')[0], s['tool'])
                == (step['method'].split(',')[0], step['tool'])]
        known = {part for s in same for part in s['figures'].split(' · ')}
        figures = ' · '.join(f'<em>{escape(p)}</em>' if same and p not in known else escape(p)
                             for p in step['figures'].split(' · '))
        added = before is not None and not same
        times = f'{step["times"]} × ' if step['times'] > 1 else ''
        out += (f'<div class="step{" added" if added else ""}"><b>{times}{escape(step["method"])}, '
                f'{escape(step["tool"])}</b><span>{figures}</span></div>')
    left = len(steps) - most
    return out + (f'<div class="step"><span>and {left} more step{"" if left == 1 else "s"}</span></div>' if left > 0 else '')


def _picture(shot: str | None, label: str, area: dict | None = None) -> str:
    path = Path(shot) if shot else None
    if path and path.suffix == '.png' and path.exists():
        data = base64.b64encode(path.read_bytes()).decode('ascii')
        return (f'<figure class="shot"><img alt="{label}" src="data:image/png;base64,{data}">'
                f'<figcaption class="label">{label}</figcaption></figure>')
    if area and not area['now' if label == 'Now' else 'before']:
        return f'<div class="empty">{_nothing(area, label)}</div>'
    return f'<div class="empty">{label}: no picture{f", {escape(shot)}" if shot and path.suffix != ".png" else ""}</div>'


def _cad_pictures(shot: dict | None) -> str:
    if not shot:
        return ''
    return (f'<div class="cad"><div>{_picture(shot.get("before"), "Before")}</div>'
            f'<div class="now">{_picture(shot.get("after"), "Now")}</div></div>')


# --- Tools and the small print ------------------------------------------------------

def _tools(summary: dict, areas: list[dict], caps: dict) -> str:
    found, numbers = summary['tools'], {a['title']: a['number'] for a in areas}
    rows = [r for r in found['now'] if (r['status'] != 'kept' or r['note'])
            and (not r['used'] or numbers.keys() & set(r['used']))]
    if not rows and not found['gone']:
        return ''

    def cells(row: dict) -> str:
        used = ', '.join(str(numbers[t]) for t in row['used'] if t in numbers)
        note = f'<br><span class="quiet">{escape(row["note"])}</span>' if row['note'] else ''
        return (f'<td><b>{escape(row["number"])}</b> {escape(row["cutter"])}{note}</td>'
                f'<td>{escape(row["holder"])}</td><td>{used}</td>')
    text = ''
    if rows and caps['tools']:
        half = (len(rows) + 1) // 2
        head, widths = '<th>Tool</th><th>Holder, stickout</th><th>Areas</th>', (
            '<col style="width:19%"><col style="width:20%"><col style="width:9.5%">')
        body = ''.join(
            f'<tr>{cells(rows[n])}<td class="gap"></td>'
            f'{cells(rows[n + half]) if n + half < len(rows) else "<td class=gap></td>" * 3}</tr>'
            for n in range(half))
        text = (f'<table class="tools"><colgroup>{widths}<col style="width:3%">{widths}</colgroup><thead><tr>{head}'
                f'<th class="gap"></th>{head}</tr></thead><tbody>{body}</tbody></table>')
    elif rows:
        listed = (f'{r["number"]} {r["cutter"]}{f" ({r["note"]})" if r["note"] else ""}' for r in rows)
        text = f'<p class="small">{escape(", ".join(listed))}.</p>'
    if found['gone']:
        text += f'<p class="small"><b>No longer used:</b> {escape(", ".join(found["gone"]))}.</p>'
    return f'<h2>New and changed tools</h2>{text}'


def _end(summary: dict, areas: list[dict], pictures: bool) -> str:
    text = 'A summary; the Fusion file has the details. '
    if summary['edited']:
        text += (f'{summary["edited"]} operation{" that is" if summary["edited"] == 1 else "s that are"} in both '
                 f'versions differ in {summary["edits"]} setting{"" if summary["edits"] == 1 else "s"} and results '
                 'in all; only the ones that say most are shown. ')
    if any(a['status'] != 'changed' for a in areas):
        text += ('What replaced what was worked out from where the operations cut, as Fusion does not record it; '
                 '“likely match” is less certain. ')
    if pictures:
        text += ('Pictures are Fusion’s own toolpaths, from the same view before and now and without rapids; '
                 'they do not show depth or stock. ')
    text += ('Reasons appear only where somebody typed one. * Time at feed, without rapids and tool changes.')
    return f'<p class="end">{escape(text)}</p>'


def summary_lines(comparison: dict) -> list[str]:
    """For the palette: 'Operations 20 → 38'."""
    facts = comparison['summary']['facts']
    lines = [f'{name} {a}' if a == b else f'{name} {a} → {b}' for name, (a, b) in (
        ('Operations', facts['operations']), ('Tools', facts['tools']), ('Setups', facts['setups']))]
    if None not in facts['time']:
        lines.append(f'Cutting time {" → ".join(dict.fromkeys(minutes(t) for t in facts["time"]))}')
    return lines
