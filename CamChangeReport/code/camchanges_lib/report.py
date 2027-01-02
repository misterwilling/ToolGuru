"""The report as one self-contained web page, ready to be printed to PDF.

Written for the programmer who gets it. Page 1 stands alone: every area in
one table, and what to check. After it each part of the program has its own
color, and each area shows its steps before and now as pictures in a row. At
most six pages; the Fusion file has the details.
"""

from __future__ import annotations

import base64
import re
from html import escape
from pathlib import Path

from camchanges_lib import drawings, views
from camchanges_lib.summary import headlines

MAX_PAGES = 6
GENERAL = 'general'      # the id of the note about the whole job
# How much goes in, from the usual to the shortest: a shorter one is used when
# the printed report has more than MAX_PAGES pages. `size` is the widest a picture
# gets in mm, `steps` how many are shown on each side, `cards` how many areas.
_LEVELS = ({'cards': 24, 'size': 46, 'steps': 8, 'also': 4, 'names': 3},
           {'cards': 24, 'size': 40, 'steps': 8, 'also': 3, 'names': 1},
           {'cards': 24, 'size': 37, 'steps': 8, 'also': 2, 'names': 0},
           {'cards': 24, 'size': 35, 'steps': 8, 'also': 2, 'names': 0},
           {'cards': 20, 'size': 29, 'steps': 6, 'also': 2, 'names': 0},
           {'cards': 14, 'size': 26, 'steps': 5, 'also': 1, 'names': 0},
           {'cards': 9, 'size': 24, 'steps': 4, 'also': 1, 'names': 0},
           {'cards': 5, 'size': 24, 'steps': 4, 'also': 1, 'names': 0})
LEVELS = len(_LEVELS)
_MOST_ROWS = 34          # in the table on page 1
_FEW = 16                # areas that leave room for the check box below them on page 1
_NAMED = 6               # areas of one tool that are told by name
_ACROSS = 190.0          # mm between the margins
_SMALLEST = 34.0         # mm, a picture that still reads; more of them take two rows
_TAGS = {'new': 'New', 'changed': 'Edited', 'gone': 'Gone'}   # replaced is the usual
_GROUPS = {'rough': 'Roughing', 'finish': 'Finishing', 'edge': 'Edges', 'hole': 'Holes'}

_STYLE = """
@page { size: letter; margin: 11mm 13mm 12mm;
  @bottom-left { content: "Program changes"; font: 7.5pt Arial, sans-serif; color: #555; }
  @bottom-right { content: counter(page) " / " counter(pages); font: 7.5pt Arial, sans-serif; color: #555; } }
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
:root { --main: #1d3550; --soft: #e9eef4; --old: #8a6d3b; --old-soft: #f7f2e8; --new: #0f6b5c; --new-soft: #e6f3f0; }
.rough { --main: #b4500f; --soft: #fbeee5; } .finish { --main: #1f5fa8; --soft: #e8f0fa; }
.edge { --main: #74409a; --soft: #f2eaf8; } .hole { --main: #2c7540; --soft: #e8f4eb; }
body { font: 9pt/1.3 Arial, Helvetica, sans-serif; color: #15181d; margin: 0; }
p, h1, h2, h3, figure { margin: 0; }
h1 { font-size: 18pt; line-height: 1.1; overflow-wrap: anywhere; }
.quiet { color: #555c67; font-weight: normal; }
.small { font-size: 8pt; color: #3c424c; margin-top: 3pt; overflow-wrap: anywhere; }
.top { display: flex; justify-content: space-between; align-items: center; gap: 12pt; background: #1d3550; color: #fff; padding: 8pt 10pt; }
.top p { font-size: 8.5pt; text-align: right; white-space: nowrap; }
.strip { display: grid; grid-template-columns: repeat(4, 1fr); background: #e9eef4; padding: 5pt 10pt; margin: 0 0 7pt; }
.strip b { display: block; font-size: 14pt; line-height: 1.2; }
.shop, .warn { border: 1.5pt solid #1d3550; padding: 5pt 8pt; margin: 0 0 6pt; font-size: 10pt; white-space: pre-wrap; }
.warn { border-style: dashed; border-width: 1pt; font-size: 9pt; }
.points { display: grid; grid-template-columns: max-content 1fr; gap: 3pt 10pt; }
.points b { color: #1d3550; }
.band { display: flex; justify-content: space-between; align-items: baseline; background: var(--main); color: #fff; padding: 3pt 8pt; margin: 9pt 0 5pt; break-after: avoid; }
.band h2 { font-size: 12pt; } .band span { font-size: 8.5pt; }
.watch { border: 1.25pt solid #c0261c; border-left-width: 7pt; background: #fdf1f0; padding: 5pt 9pt; margin-top: 8pt; break-inside: avoid; }
.watch h2 { font-size: 11.5pt; margin: 0 0 3pt; color: #a01d15; } .watch ul { margin: 0; padding-left: 11pt; } .watch li { margin-bottom: 1.5pt; } .watch { font-size: 8.7pt; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
thead { display: table-header-group; } tr { break-inside: avoid; }
th { font-size: 7.5pt; text-align: left; color: #555c67; font-weight: normal; padding: 0 6pt 2pt 4pt; border-bottom: 1pt solid #1d3550; }
td { padding: 1.5pt 6pt 1.5pt 4pt; border-bottom: .5pt solid #cfd3d9; vertical-align: top; overflow-wrap: anywhere; }
.glance td:first-child { background: var(--soft); border-left: 4pt solid var(--main); }
.number { display: inline-block; min-width: 13pt; height: 13pt; line-height: 13pt; border-radius: 7pt; background: var(--main); color: #fff; font-weight: bold; font-size: 8pt; text-align: center; }
.times { display: flex; justify-content: space-between; font-size: 7.5pt; }
.bar { display: block; height: 3pt; margin: .75pt 0; border: .75pt solid var(--main); min-width: 1.5pt; } .bar.now { background: var(--main); }
.tag { font-size: 7pt; font-weight: bold; text-transform: uppercase; padding: .5pt 3.5pt; border: 1pt solid #15181d; white-space: nowrap; }
.tag.new { background: #0f6b5c; border-color: #0f6b5c; color: #fff; } .tag.gone { border-style: dashed; }
.row { display: flex; gap: 8pt; align-items: stretch; break-inside: avoid; margin-bottom: 7pt; }
.lead { break-inside: avoid; }
.card { flex: 1 1 auto; break-inside: avoid; border: .75pt solid var(--main); border-top-width: 2.5pt; padding: 3pt 4pt 4pt; }
/* Text wraps to the width that the pictures give the card. */
.card > .why, .card > .small { width: 0; min-width: 100%; }
.title { display: flex; gap: 2pt 6pt; align-items: baseline; flex-wrap: wrap; margin-bottom: 3pt; }
.title h3 { font-size: 11pt; } .title .sum { margin-left: auto; font-size: 8.5pt; }
.sides { display: flex; gap: 4pt; flex-wrap: wrap; }
.side { background: var(--old-soft); border-top: 1.5pt solid var(--old); padding: 1.5pt 3pt 3pt; }
.side { outline: .75pt dashed var(--old); outline-offset: -.75pt; }
.side.now { flex: 1 1 auto; background: var(--new-soft); border-color: var(--new); outline: .75pt solid var(--new); }
.label { font-size: 7.5pt; font-weight: bold; text-transform: uppercase; color: var(--old); margin-bottom: 1.5pt; } .now > .label { color: var(--new); }
.from { background: #ffe9a8; color: #15181d; padding: 0 3pt; text-transform: none; }
.steps { display: flex; gap: 4pt; flex-wrap: wrap; }
.step { width: var(--size); line-height: 1.2; }
.shot { position: relative; aspect-ratio: 4 / 3; border: .75pt solid #8b919b; background: #fff; overflow: hidden; }
.shot img { width: 100%; height: 100%; object-fit: cover; display: block; } .shot img.path { filter: url(#ink); }
.shot svg { position: absolute; inset: 0; width: 100%; height: 100%; }
.key { display: inline-block; width: 14pt; height: 0; border-top: 2pt solid; vertical-align: middle; margin: 0 2pt 0 5pt; }
.shot i { z-index: 1; position: absolute; left: 0; top: 0; background: var(--old); color: #fff; font: bold 7.5pt/11pt Arial, sans-serif; min-width: 11pt; text-align: center; }
.now .shot i { background: var(--new); }
.empty { display: flex; align-items: center; justify-content: center; text-align: center; color: #555c67; font-size: 7.5pt; padding: 12pt 4pt 4pt; }
.step b, .step span { display: block; } .step b { font-size: 8.3pt; margin-top: 2pt; } .step span { font-size: 7.6pt; color: #3c424c; }
.step .tell { display: inline; font-size: 7pt; color: var(--new); text-transform: uppercase; } .step .tell.old { color: var(--old); }
.step u { text-decoration: none; font-size: 7pt; font-weight: bold; color: var(--new); text-transform: uppercase; }
.step em { font-style: normal; font-weight: bold; color: #15181d; background: #ffe9a8; text-decoration: underline; }
.why { border-left: 3pt solid var(--main); background: var(--soft); padding: 2pt 4pt 2pt 6pt; margin-top: 4pt; font-size: 9.5pt; white-space: pre-wrap; overflow-wrap: anywhere; }
.maps { display: flex; gap: 8pt; align-items: center; break-inside: avoid; margin-bottom: 7pt; }
.map { position: relative; width: 78mm; aspect-ratio: 4 / 3; border: .75pt solid #8b919b; flex: none; overflow: hidden; }
.maps.many { flex-wrap: wrap; } .maps.many .map { width: 57mm; }
.map img { width: 100%; height: 100%; display: block; } .map p { position: absolute; left: 0; top: 0; background: var(--main); color: #fff; font-size: 8pt; font-weight: bold; padding: 1pt 5pt; } .map svg { position: absolute; inset: 0; width: 100%; height: 100%; }
.cad { display: flex; gap: 8pt; --size: 60mm; break-inside: avoid; margin: 6pt 0 0; }
.cutter { white-space: nowrap; } .run { margin-top: 2pt; font-size: 8.5pt; line-height: 1.7; break-inside: avoid; } .run .number, .watch .number { min-width: 11pt; height: 11pt; line-height: 11pt; font-size: 7pt; }
.tools td { padding: 2.2pt 6pt 2.5pt 4pt; } .tools tr:nth-child(even) td { background: #f3f6f9; }
.tools .number { min-width: 11pt; height: 11pt; line-height: 11pt; font-size: 7pt; } .tools span.use { display: inline-block; max-width: 100%; margin-right: 5pt; }
.last { break-inside: avoid; }
.end { font-size: 7.5pt; color: #3c424c; border-top: .75pt solid #8b919b; margin-top: 8pt; padding-top: 3pt; break-inside: avoid; }
"""


# Fusion's light blue is as bright as the grey part in a black and white print, so the
# more a colour leans to blue, the darker it is made. Greys stay as they are.
_INK = ('<svg width="0" height="0" style="position:absolute"><filter id="ink" color-interpolation-filters="sRGB">'
        '<feColorMatrix values="1.5 0 -.5 0 0  .5 1 -.5 0 0  .5 0 .5 0 0  0 0 0 1 0"/></filter></svg>')


def build(comparison: dict, notes: dict[str, dict], pictures: dict[str, dict], level: int = 0) -> str:
    """`notes` maps an area's id, or GENERAL, to {'text', 'hidden'}. `pictures` maps the id
    of a shot in views.plan to {'path', 'missing', 'marks'}."""
    summary, caps = comparison['summary'], _LEVELS[level]
    hidden = {id_ for id_, note in notes.items() if note.get('hidden')}
    areas = [{**a, 'number': n, 'why': _text(notes, a['id'])} for n, a in enumerate(
        (a for a in summary['areas'] if a['id'] not in hidden), 1)]
    parts = [
        _head(comparison), _strip(summary), _warnings(comparison), _shop_note(notes),
        _points(summary, hidden), _cad_pictures(pictures),
        # A note or a long table can fill page 1, and then what to check goes above the table.
        *((_check(summary, areas), _table(areas)) if len(areas) > _FEW or _text(notes, GENERAL) else (_table(areas), _check(summary, areas))),
        _cards(areas, pictures, summary, caps), _order(summary, areas), _tools(summary, areas),
        _end(summary, areas, bool(pictures)),
    ]
    title = escape(f"Program changes: {comparison['job']}")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'<style>{_STYLE}</style></head><body>{_INK}{"".join(parts)}</body></html>')


# --- Page 1 -----------------------------------------------------------------------

def _head(comparison: dict) -> str:
    lines = []
    for label, side in (('Before:', 'before'), ('Now:', 'after')):
        file = comparison[side]
        text = ', '.join(p for p in (file.get('saved_by'), file.get('saved_on')) if p) or file['label']
        if file.get('unsaved'):
            text += ', plus unsaved edits'
        lines.append(f'{label} <b>{escape(text)}</b>')
    return (f'<div class="top"><h1>What changed: {escape(comparison["job"])}</h1>'
            f'<p>{"<br>".join(lines)}</p></div>')


def minutes(seconds: float | None) -> str:
    if seconds is None:
        return 'not known'
    whole = int(round(seconds))
    if whole >= 3600:
        return f'{whole // 3600}h{whole % 3600 // 60:02d}m'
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
              if lead in ('Part', 'Setup', 'Sides', 'Tools', 'Names')]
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
    elif not summary['areas'] and summary['edits'] > len(summary['renamed']):
        points.append(('Program', 'Only small settings differ, none that changes how it cuts.'))
    return '<div class="points">' + ''.join(
        f'<b>{escape(lead)}</b><span>{escape(text.strip())}</span>' for lead, text in points) + '</div>' if points else ''


def _band(title: str, more: str = '') -> str:
    return f'<div class="band"><h2>{escape(title)}</h2><span>{escape(more)}</span></div>'


def _tag(area: dict) -> str:
    if area['switched']:
        return f' <span class="tag gone">Switched {area["switched"]}</span>'
    name = _TAGS.get(area['status'])
    return f' <span class="tag {area["status"]}">{name}</span>' if name else ''


def _cutters(steps: list[dict]) -> list[str]:
    return list(dict.fromkeys(s['tool'] for s in steps))


def _names(steps: list[dict]) -> str:
    return ' + '.join(f'<span class="cutter">{escape(c)}</span>' for c in _cutters(steps))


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
            f'<tr class="{a["group"]}"><td><span class="number">{a["number"]}</span></td><td><b>{escape(a["title"])}</b>{_tag(a)}</td>'
            f'<td>{_names(a["before"]) or "<span class=quiet>no separate step</span>"}</td>'
            f'<td><b>{_names(a["now"]) or "not cut now"}</b></td>'
            f'<td style="white-space:nowrap">{old if old == new else f"{old} → <b>{new}</b>"}</td>'
            f'<td><div class="times"><span>{time(a, "before", "timeBefore")}</span><b>{time(a, "now", "timeNow")}</b></div>'
            f'{bar(a["timeBefore"], "before")}{bar(a["timeNow"], "now")}</td></tr>')
    rest = areas[_MOST_ROWS:]
    more = f'<p class="small">Also changed: {escape(", ".join(a["title"] for a in rest))}.</p>' if rest else ''
    widths = ''.join(f'<col style="width:{w}%">' for w in (5, 27, 19, 29, 8, 12))
    return (f'{_band("At a glance")}<table class="glance"><colgroup>{widths}</colgroup><thead><tr><th></th><th>Area of the part</th>'
            '<th>Cutters before</th><th>Cutters now</th><th title="Operations">Ops</th><th>Time (now solid)</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>{more}')


def _badge(area: dict) -> str:
    return f'<span class="{area["group"]}"><span class="number">{area["number"]}</span></span>'


def _check(summary: dict, areas: list[dict]) -> str:
    by_id, found = {a['id']: a for a in areas}, ''
    for line in summary['check']:
        badges = ' '.join(_badge(by_id[i]) for i in line['areas'] if i in by_id)
        found += f'<li>{badges} {escape(line["text"])}</li>'
    return f'<div class="watch"><h2>Check before you reuse these</h2><ul>{found}</ul></div>' if found else ''


def _order(summary: dict, areas: list[dict]) -> str:
    """The numbers in the order that the program runs now."""
    by_id, lines = {a['id']: a for a in areas}, []
    for setup in summary['order']:
        run = [by_id.get(i) for i in setup['areas']]
        run = [a for n, a in enumerate(run) if not n or a is not run[n - 1]]
        if any(run):
            name = f'{escape(setup["setup"])}: ' if len(summary['order']) > 1 else ''
            lines.append(name + ' '.join(_badge(a) if a else '<span class="quiet">·</span>' for a in run))
    if not lines or sum(len(o['areas']) for o in summary['order']) > _MOST_ROWS * 2:
        return ''
    same = any('' in o['areas'] for o in summary['order'])
    more = 'by area; operations in a row in one area have one number' + (', · is unchanged work' if same else '')
    return (f'<section class="last">{_band("Running order now", more)}'
            + ''.join(f'<p class="run">{line}</p>' for line in lines) + '</section>')


# --- Area by area -----------------------------------------------------------------

def _weight(area: dict) -> tuple:
    """What stays when not everything fits. An area with a reason always does."""
    return (bool(area['why']), area['status'] != 'changed',
            abs((area['timeNow'] or 0) - (area['timeBefore'] or 0)))


def _cards(areas: list[dict], pictures: dict[str, dict], summary: dict, caps: dict) -> str:
    if not areas:
        return ''
    most = max(caps['cards'], sum(bool(a['why']) for a in areas))
    keep = {a['id'] for a in sorted(areas, key=_weight, reverse=True)[:most]}
    out = ''
    for group, name in _GROUPS.items():
        inside = [a for a in areas if a['group'] == group and a['id'] in keep]
        if not inside:
            continue
        rows = _rows(inside, pictures, caps)
        first = _intro(summary['unit'], any(views.pairs(a) for a in areas if a['id'] in keep)) if not out else ''
        if group == 'hole':
            rows.insert(0, _maps(inside, pictures))
        out += (f'<section class="{group}"><div class="lead">{first}{_band(name, _group_sum([a for a in areas if a['group'] == group]))}{rows[0]}</div>'
                f'{"".join(rows[1:])}</section>')
    dropped = [f'{a["number"]} {a["title"]}' for a in areas if a['id'] not in keep]
    return out + (f'<p class="small"><b>Only in the table on page 1:</b> {escape(", ".join(dropped))}.</p>'
                  if dropped else '')


def _intro(unit: str, edited: bool) -> str:
    edited = ' In an area marked Edited, one picture shows how it is cut now.' if edited else ''
    return ('<p class="small" style="margin:8pt 0 0">Each picture is one step, numbered in the order it runs; “2 ×” means two operations alike. The steps under '
            f'Now replace the ones under Before.{edited} <em style="font-style:normal;font-weight:bold;background:#ffe9a8">Marked figures</em> '
            f'changed in a step that uses the same cutter as before. Lengths in {"inches" if unit == "in" else "mm"}, feeds in {unit}/min. Deep: maximum '
            'stepdown. Wide: optimal load. Stock: left on. Sides follow the axes of the model. '
            'Red rings mark cuts too small to see.<br><b>Toolpath colors:</b><i class="key" style="color:#2f55c8"></i>cutting'
            '<i class="key" style="color:#2c8f3c"></i>lead in and out<i class="key" style="color:#d64fb0"></i>ramping down</p>')


def _group_sum(areas: list[dict]) -> str:
    times = [[a[k] if a[side] else 0 for a in areas] for side, k in (('before', 'timeBefore'), ('now', 'timeNow'))]
    if any(None in found for found in times):
        return ''
    return f'Cutting time {minutes(sum(times[0]))} → {minutes(sum(times[1]))}'


def _rows(areas: list[dict], pictures: dict[str, dict], caps: dict) -> list[str]:
    """Neighbours share a row while their pictures stay big enough."""
    rows: list[list[dict]] = []
    for area in areas:
        if rows and _size([*rows[-1], area], caps) >= min(_SMALLEST, caps['size']):
            rows[-1].append(area)
        else:
            rows.append([area])
    out = []
    for row in rows:
        size = _size(row, caps)
        if size < min(_SMALLEST, caps['size']):   # its two sides go below each other
            most = max(_shown(row[0], side, caps) for side in ('before', 'now'))
            size = min((_ACROSS - 7 - most * 1.5) / most, caps['size'])
        out.append('<div class="row">' + ''.join(_card(a, pictures, caps, size) for a in row) + '</div>')
    return out


def _edited(pairs: list[tuple[dict, dict]], area: dict, pictures: dict[str, dict], caps: dict) -> str:
    out, axes = '', {x for _, step in pairs for x in step['sides']}
    for n, (old, new) in enumerate(pairs[:caps['steps']]):
        swap = [' + '.join(s.get('numbers') or []) for s in (old, new)]
        tool = f' <em>{escape(swap[0])} → {escape(swap[1])}</em>' if swap[0] != swap[1] else ''
        was, now = (s['figures'].split(' · ') for s in (old, new))
        lines = (f'<span>{_differ(was, now)}</span><span><b class="tell">Now</b> {_differ(now, was)}</span>'
                 if was != now else f'<span>{escape(new["figures"])}</span>')
        if was != now:
            lines = lines.replace('<span>', '<span><b class="tell old">Before</b> ', 1)
        where = f'<span>from {escape(" and ".join(new["sides"]))}</span>' if len(axes) > 1 and new['sides'] else ''
        times = f'{new["times"]} × ' if new['times'] > 1 else ''
        out += (f'<div class="step">{_picture(pictures.get(views.shot_id(area["id"], "now", area["now"].index(new))), n + 1)}'
                f'<b>{times}{escape(new["method"])}, {escape(new["tool"])}{tool}</b>{lines}{where}</div>')
    left = len(pairs) - caps['steps']
    more = f'<p class="small">and {left} more step{"" if left == 1 else "s"}</p>' if left > 0 else ''
    return f'<div class="side now"><div class="steps">{out}</div>{more}</div>'


def _differ(these: list[str], those: list[str]) -> str:
    known = {word for p in those for word in p.split()}

    def marked(part: str) -> str:
        if part in those:
            return escape(part)
        if re.match(r'S\d+ F', part):   # one of the two can be as it was
            return '\u00a0'.join(escape(w) if w in known else f'<em>{escape(w)}</em>' for w in part.split())
        return f'<em>{escape(part)}</em>'
    return ' · '.join(marked(p) for p in these)


def _shown(area: dict, side: str, caps: dict) -> int:
    if side == 'before' and views.pairs(area):
        return 0
    return min(len(area[side]), caps['steps'])


def _size(row: list[dict], caps: dict) -> float:
    """How wide a picture can be for all steps of these areas side by side, in mm."""
    steps = sum(_shown(a, side, caps) or (0 if views.pairs(a) else 0.6) for a in row for side in ('before', 'now'))
    # Around a card, between its sides, and between steps.
    used = len(row) * (3.4 + 1.5 + 4.4) + (len(row) - 1) * 2.9 + steps * 1.5
    return min((_ACROSS - used) / steps, caps['size'])


def _card(area: dict, pictures: dict[str, dict], caps: dict, size: float) -> str:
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
    if any(id_.startswith(f'{area["id"]}|') and shot.get('cut') for id_, shot in pictures.items()):
        likely += f'<span class="quiet">{"cut open" if views.pairs(area) else "the part is shown cut open through the middle"}</span>'
    draw = drawn(area)
    pairs = views.pairs(area)
    sides = _edited(pairs, area, pictures, caps) if pairs else ''.join(
        _side(area, side, pictures, draw, caps) for side in ('before', 'now'))
    return (f'<div class="card" style="--size:{size:.1f}mm"><div class="title"><span class="number">{area["number"]}</span>'
            f'<h3>{escape(area["title"])}</h3>{_tag(area)}{likely}<span class="sum">{escape(_sum(area))}</span></div>'
            f'<div class="sides">{sides}</div>'
            + (f'<div class="why"><b>Why:</b> {escape(area["why"])}</div>' if area['why'] else '')
            + (f'<p class="small">{foot}</p>' if foot else '') + '</div>')


def _sum(area: dict) -> str:
    """'3 → 5 operations · 0:25 → 6:00'"""
    old, new = area['before'], area['now']
    times = area['timeBefore'], area['timeNow']
    if not old or not new:
        time = times[1] if new else times[0]
        return minutes(time) if time is not None else ''
    found = [f'{_count(old)} → {_count(new)} operations'] if _count(old) != _count(new) else []
    if None not in times and minutes(times[0]) != minutes(times[1]):
        found.append(f'{minutes(times[0])} → {minutes(times[1])}')
    return ' · '.join(found)


def drawn(area: dict) -> dict[str, str]:
    """The drawings of a hole's steps by the id a picture of the step would have."""
    if area['group'] != 'hole':
        return {}
    widest = drawings.widest([s['hole'] for side in ('before', 'now') for s in area[side] if s.get('hole')])
    return {views.shot_id(area['id'], side, n): svg for side in ('before', 'now')
            if all(s.get('hole') for s in area[side])
            for n, svg in enumerate(drawings.steps([{**s['hole'], 'both': _both_ends(s)} for s in area[side]], widest))}


def _both_ends(step: dict) -> bool:
    return any({f'+{k}', f'−{k}'} <= set(step['sides']) for k in 'XYZ')


def _side(area: dict, side: str, pictures: dict[str, dict], draw: dict[str, str], caps: dict) -> str:
    now, steps = side == 'now', area[side]
    label = 'Now' if now else 'Before'
    if not steps:
        return (f'<div class="side{" now" if now else ""}"><div class="label">{label}</div>'
                f'<div class="step empty" style="width:calc(var(--size) * .6)">{_nothing(area, now)}</div></div>')
    first = steps[0]['paths'][0]['setup'] if steps[0]['paths'] else ''
    kept = [_same(step, area['before']) for step in steps] if now else []
    axes = list(dict.fromkeys(axis for s in steps for axis in s['sides']))
    if len(axes) == 1 and len({axis for s in area['before'] + area['now'] for axis in s['sides']}) > 1:
        label += f' <span class="from">from the {escape(axes[0])} side</span>'
    out = ''
    for n, step in enumerate(steps[:caps['steps']]):
        id_ = views.shot_id(area['id'], side, n)
        picture = _image(draw[id_], n + 1) if id_ in draw else _picture(pictures.get(id_), n + 1)
        # Said only where it tells steps apart.
        mark = '<u>same cutter</u> ' if now and kept[n] and not all(kept) else ''
        times = f'{step["times"]} × ' if step['times'] > 1 else ''
        method = escape(step['method'])
        if now and kept[n] and step['method'] not in [s['method'] for s in kept[n]]:
            method = f'<em>{method}</em>'
        where = f'<span>from {escape(" and ".join(step["sides"]))}</span>' if len(axes) > 1 and step['sides'] else ''
        away = [x for x in dict.fromkeys(p['setup'] for p in step['paths']) if x != first] if now else []
        if away:
            where += f'<span>in {escape(", ".join(away))}</span>'
        out += (f'<div class="step">{picture}<b>{mark}{times}{method}, {escape(step["tool"])}</b>'
                f'<span>{_figures(step, kept[n] if now else [])}</span>{where}</div>')
    left = len(steps) - caps['steps']
    more = f' <span class="small">and {left} more step{"" if left == 1 else "s"}</span>' if left > 0 else ''
    return (f'<div class="side{" now" if now else ""}"><div class="label">{label}{more}</div>'
            f'<div class="steps">{out}</div></div>')


def _nothing(area: dict, now: bool) -> str:
    if area['switched']:
        return 'suppressed'
    return 'no operation cuts this' if now else 'no separate step'


def _same(step: dict, before: list[dict]) -> list[dict]:
    return [s for s in before if (s['method'].split(',')[0], s['tool'])
            == (step['method'].split(',')[0], step['tool']) and set(s['cutters']) & set(step['cutters'])]


def _figures(step: dict, same: list[dict]) -> str:
    """What is different in a step that was kept is marked."""
    known = {part for s in same for part in s['figures'].split(' · ')}
    return ' · '.join(f'<em>{escape(p)}</em>' if same and p not in known else escape(p)
                      for p in step['figures'].split(' · ')).replace(' F', '\u00a0F')


def _data(path: str) -> str:
    file = Path(path) if path else None
    return base64.b64encode(file.read_bytes()).decode('ascii') if file and file.exists() else ''


def _picture(shot: dict | None, number: int) -> str:
    data = _data(shot['path']) if shot else ''
    if not data:
        return (f'<div class="shot empty"><i>{number}</i>'
                f'{escape(shot["missing"] if shot and shot["missing"] else "no picture")}</div>')
    return f'<div class="shot"><i>{number}</i><img class="path" alt="" src="data:image/png;base64,{data}">{_rings(shot["marks"])}</div>'


def _rings(marks: list[dict]) -> str:
    return ('<svg viewBox="0 0 400 300">' + ''.join(
        f'<circle cx="{m["x"] * 400:.1f}" cy="{m["y"] * 300:.1f}" r="{max(m["r"] * 300 + 11, 20):.1f}" fill="none" '
        'stroke="#c0261c" stroke-width="3.5"/>' for m in marks) + '</svg>') if marks else ''


def _image(svg: str, number: int) -> str:
    data = base64.b64encode(svg.encode('utf-8')).decode('ascii')
    return f'<div class="shot"><i>{number}</i><img alt="" src="data:image/svg+xml;base64,{data}"></div>'


def _maps(areas: list[dict], pictures: dict[str, dict]) -> str:
    """Where the holes are, with the numbers of their areas."""
    numbers, out = {a['id']: a['number'] for a in areas}, ''
    many = sum(id_.startswith(f'{views.MAP}|') for id_ in pictures) > 2
    beside, stock = [], False
    for id_, shot in pictures.items():
        marks = [m for m in shot['marks'] if m['area'] in numbers]
        data = _data(shot['path']) if id_.startswith(f'{views.MAP}|') and marks else ''
        if data:
            beside += [numbers[m['area']] for m in marks if m['beside']]
            stock = stock or bool(shot['lines'])
            out += (f'<div class="map"><img class="path" alt="" src="data:image/png;base64,{data}">'
                    f'<p>Seen from the {escape(shot["seen"])} side</p><svg viewBox="0 0 400 300">{_outline(shot["lines"])}{_marks(marks, numbers)}</svg></div>')
    text = ('In the drawings, <b style="color:#c06a00">orange</b> is what the step removes and the ring is a cutter that goes '
            'round. Widths are to scale within one area; depths and spots are not.')
    if beside:
        text = (f'<b>{" and ".join(str(n) for n in dict.fromkeys(beside))}</b>: in the material around the finished part'
                f'{" (dashed)" if stock else ", which is not drawn"}.<br>{text}')
    return (f'<div class="maps{" many" if many else ""}">{out}<p class="small">{"<b>Where the holes are</b>, by the numbers of the areas below.<br>" if out else ""}'
            f'{text}</p></div>')


def _outline(lines: list[list[float]]) -> str:
    return ''.join(f'<path d="M{a * 400:.1f} {b * 300:.1f}L{c * 400:.1f} {d * 300:.1f}" stroke="#6b7480" '
                   'stroke-width="1.2" stroke-dasharray="6 4"/>' for a, b, c, d in lines)


_CROWDED = 16            # holes in one picture


def _marks(marks: list[dict], numbers: dict[str, int]) -> str:
    """A ring on each hole, and its number beside it where no other number is."""
    out, taken, named = '', [], set()
    for mark in marks:
        x, y = mark['x'] * 400, mark['y'] * 300
        ring = (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{max(mark["r"] * 300 + 1.5, 6):.1f}" fill="none" '
                'stroke="#c0261c" stroke-width="2.5"/>')
        if len(marks) > _CROWDED and mark['area'] in named:
            out = ring + out   # one number for each area is enough then
            continue
        named.add(mark['area'])
        for dx, dy in ((26, -20), (-26, -20), (26, 20), (-26, 20), (0, -34), (0, 34), (44, 0), (-44, 0)):
            at = min(max(x + dx, 12), 388), min(max(y + dy, 12), 288)
            if all(abs(at[0] - a) > 24 or abs(at[1] - b) > 22 for a, b in taken):
                break
        taken += [at, (x, y)]
        out += (f'{ring}<path d="M{x:.1f} {y:.1f}L{at[0]:.1f} {at[1]:.1f}" stroke="#c0261c" stroke-width="1.5"/>'
                f'<circle cx="{at[0]:.1f}" cy="{at[1]:.1f}" r="11" fill="#2c7540" stroke="#fff" stroke-width="1.5"/>'
                f'<text x="{at[0]:.1f}" y="{at[1] + 4.5:.1f}" font-family="Arial" font-size="13" font-weight="bold" '
                f'text-anchor="middle" fill="#fff">{numbers[mark["area"]]}</text>')
    return out


def _cad_pictures(pictures: dict[str, dict]) -> str:
    out = ''
    for side, label in (('before', 'Before'), ('now', 'Now')):
        shot = pictures.get(f'{views.CAD}|{side}')
        data = _data(shot['path']) if shot else ''
        if data:
            out += (f'<div class="step{" now" if side == "now" else ""}"><div class="label">Part, {label.lower()}</div>'
                    f'<div class="shot"><img alt="" src="data:image/png;base64,{data}"></div></div>')
    return f'<div class="cad">{out}</div>' if out else ''


# --- Tools and the small print ------------------------------------------------------

def _tools(summary: dict, areas: list[dict]) -> str:
    """One line for each tool, first the ones to add, then the ones to drop."""
    found, by_title = summary['tools'], {a['title']: a for a in areas}

    def used(row: dict) -> str:
        about = [a for t in row['used'] if (a := by_title.get(t))]
        if len(about) > _NAMED:   # the numbers are enough then
            return ' '.join(_badge(a) for a in about)
        return ''.join(f'<span class="use {a["group"]}"><span class="number">{a["number"]}</span> {escape(a["title"])}</span> '
                       for a in about)

    def now_as(r: dict) -> str:
        return (f', <b>now {escape(r["now"])}</b>' if r['now'] else
                f', <b>replaced by {escape(r["by"])}</b>' if r.get('by') else '')

    def compared(note: str) -> str:
        return f'<b>{escape(note[:1].upper() + note[1:])}</b>' if note else 'New'
    rows = [r for r in found['now'] if (r['status'] != 'kept' or r['note'])
            and (not r['used'] or by_title.keys() & set(r['used']))]
    out = ''
    if rows:
        body = ''.join(
            f'<tr><td><b>{escape(r["number"])}</b></td><td><b>{escape(r["cutter"])}</b></td>'
            f'<td>{compared(r["note"])}</td>'
            f'<td>{escape(r["holder"])}</td><td style="white-space:nowrap">{escape(r["reach"])}</td><td>{used(r)}</td></tr>' for r in rows)
        widths = ''.join(f'<col style="width:{w}%">' for w in (7, 17, 17, 14, 10, 35))
        out += (f'{_band("Tools that are new or changed", f"{len(rows)} tools")}<table class="tools"><colgroup>{widths}</colgroup>'
                '<thead><tr><th>Number</th><th>Cutter</th><th>Compared with before</th><th>Holder</th><th>Stickout</th><th>Used for</th>'
                f'</tr></thead><tbody>{body}</tbody></table>')
    gone = [r for r in found['gone'] if not r['used'] or by_title.keys() & set(r['used'])]
    if gone:
        body = ''.join(f'<tr><td><b>{escape(r["number"])}</b></td><td>{escape(r["cutter"])}{now_as(r)}</td><td>{used(r)}</td></tr>'
                       for r in gone)
        widths = ''.join(f'<col style="width:{w}%">' for w in (8, 34, 58))
        out += (f'{_band("Tools no longer used", f"{len(gone)} tools")}<table class="tools"><colgroup>{widths}</colgroup>'
                f'<thead><tr><th>Number</th><th>Cutter</th><th>Was used for</th></tr></thead><tbody>{body}</tbody></table>')
    return f'<section class="last">{out}</section>' if out else ''


def _end(summary: dict, areas: list[dict], pictures: bool) -> str:
    text = 'A summary; the Fusion file has the details. '
    if summary['edited']:
        text += 'Operations that were kept can differ in more settings than are shown here. '
    if any(a['status'] != 'changed' for a in areas):
        text += ('What replaced what was worked out from where the operations cut, as Fusion does not record it; '
                 '“likely match” is less certain. ')
    if pictures:
        text += ('Toolpath pictures are Fusion’s own, without rapids, seen from the side of the tool unless the part is cut open. Drawings of '
                 'holes are made from the tool and hole sizes. ')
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
