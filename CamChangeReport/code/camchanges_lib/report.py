"""The report as one self-contained web page, ready to be printed to PDF.

Written for the programmer who gets it: what changed, area by area, on at
most four pages. The Fusion file has the details.
"""

from __future__ import annotations

import base64
from html import escape
from pathlib import Path

from camchanges_lib.summary import headlines

MAX_PAGES = 4
GENERAL = 'general'      # the id of the note about the whole job
# How much goes in, from the usual to the shortest. A shorter one is used
# when the printed report has more than MAX_PAGES pages.
_LEVELS = ({'areas': 16, 'steps': 6, 'also': 4, 'names': 4, 'tools': 20, 'pictures': 2},
           {'areas': 13, 'steps': 5, 'also': 2, 'names': 2, 'tools': 12, 'pictures': 1},
           {'areas': 13, 'steps': 5, 'also': 1, 'names': 1, 'tools': 0, 'pictures': 1},
           {'areas': 9, 'steps': 3, 'also': 0, 'names': 0, 'tools': 0, 'pictures': 0})
LEVELS = len(_LEVELS)
_TAGS = {'new': 'New', 'replaced': 'Replaced', 'changed': 'Edited', 'gone': 'Gone'}

_STYLE = """
@page { size: letter; margin: 13mm 13mm 14mm;
  @bottom-right { content: counter(page) " / " counter(pages); font: 8pt Arial, sans-serif; color: #555; } }
* { box-sizing: border-box; }
body { font: 9.5pt/1.35 Arial, Helvetica, sans-serif; color: #1c1f24; margin: 0; }
h1 { font-size: 17pt; margin: 0 0 2pt; }
h2 { font-size: 12.5pt; margin: 14pt 0 5pt; padding-bottom: 2pt; border-bottom: 1.5pt solid #1c1f24; break-after: avoid; }
p { margin: 0 0 4pt; }
.quiet { color: #555c67; }
.strip { display: grid; grid-template-columns: repeat(4, 1fr); border: .75pt solid #8b919b; margin: 8pt 0; }
.strip div { padding: 4pt 8pt; border-left: .75pt solid #c9cdd4; } .strip div:first-child { border-left: none; }
.strip b { display: block; font-size: 12pt; }
.warn, .shop { border: .75pt solid #8b919b; padding: 5pt 8pt; margin: 6pt 0; }
.shop { border-left: 4pt solid #1c1f24; white-space: pre-wrap; }
ul { margin: 0; padding-left: 13pt; } li { margin-bottom: 3pt; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
th, td { text-align: left; vertical-align: top; padding: 3pt 6pt 3pt 0; overflow-wrap: anywhere; }
th { font-size: 8.5pt; color: #555c67; border-bottom: .75pt solid #8b919b; }
tbody { break-inside: avoid; border-bottom: .5pt solid #c9cdd4; }
thead { display: table-header-group; }
.areas .what { width: 25%; } .areas .old { width: 33%; }
.areas p { margin: 0 0 2pt; } .areas td.now p { font-weight: bold; } .areas td p span { font-weight: normal; }
.under { font-size: 8.5pt; color: #3c424c; }
.areas td.under { padding: 0 6pt 4pt 0; }
.why { border-left: 3pt solid #1c1f24; padding: 1pt 0 1pt 6pt; margin: 0 0 4pt; font-size: 9.5pt; font-style: italic; color: #1c1f24; white-space: pre-wrap; }
.tag { display: inline-block; font-size: 7.5pt; font-weight: bold; text-transform: uppercase; padding: 0 3pt; border: 1pt solid #1c1f24; margin-bottom: 1pt;
  print-color-adjust: exact; -webkit-print-color-adjust: exact; }
.tag.replaced { background: #1c1f24; color: #fff; } .tag.new { border-width: 2pt; } .tag.gone { border-style: dashed; }
.pictures { display: grid; grid-template-columns: 1fr 1fr; gap: 8pt; break-inside: avoid; margin: 5pt 0; }
.pictures figure { margin: 0; } .pictures img { width: 100%; max-height: 62mm; object-fit: cover; border: .5pt solid #c9cdd4; display: block; }
figcaption { font-size: 8.5pt; color: #555c67; margin-top: 2pt; }
.leaves { margin-top: 10pt; border-top: .75pt solid #8b919b; padding-top: 4pt; font-size: 8.5pt; color: #3c424c; break-inside: avoid; }
"""


def build(comparison: dict, notes: dict[str, dict], pictures: list[dict], level: int = 0) -> str:
    """`notes` maps an area's id, or GENERAL, to {'text', 'hidden'}. `pictures` are
    {'title', 'before', 'after'} with a path or None for each side."""
    summary, caps = comparison['summary'], _LEVELS[level]
    hidden = {id_ for id_, note in notes.items() if note.get('hidden')}
    areas = [a for a in summary['areas'] if a['id'] not in hidden]
    parts = [
        _head(comparison), _strip(summary), _warnings(comparison), _shop_note(notes),
        _points(summary, hidden), _check(summary), _areas(areas, notes, summary, caps),
        _tools(summary, areas, caps), _cad(summary), _pictures(pictures[:caps['pictures']]),
        _leaves_out(summary, areas),
    ]
    title = escape(f"Program changes: {comparison['job']}")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'<style>{_STYLE}</style></head><body>{"".join(parts)}</body></html>')


def _head(comparison: dict) -> str:
    lines = ''
    for label, side in (('Before', 'before'), ('Now', 'after')):
        file = comparison[side]
        text = ', '.join(p for p in (file.get('saved_by'), file.get('saved_on')) if p) or file['label']
        if file.get('unsaved'):
            text += ', plus unsaved edits'
        lines += f'<span class="quiet">{label}:</span> {escape(text)} &nbsp; '
    return f'<h1>Program changes: {escape(comparison["job"])}</h1><p>{lines}</p>'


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
        f'<div><span class="quiet">{name}</span><b>{a if a == b else f"{a} → {b}"}</b></div>'
        for name, a, b in cells) + '</div>'


def _warnings(comparison: dict) -> str:
    return ('<div class="warn">' + ''.join(f'<p>{escape(text)}</p>' for text in comparison['warnings'])
            + '</div>') if comparison['warnings'] else ''


def _text(notes: dict[str, dict], id_: str) -> str:
    return (notes.get(id_) or {}).get('text', '').strip()


def _shop_note(notes: dict[str, dict]) -> str:
    text = _text(notes, GENERAL)
    return f'<div class="shop"><b>From the shop:</b> {escape(text)}</div>' if text else ''


def _bullets(items: list[str]) -> str:
    return '<ul>' + ''.join(f'<li>{item}</li>' for item in items) + '</ul>'


def _points(summary: dict, hidden: set[str]) -> str:
    points = headlines(summary, hidden)
    if not summary['areas'] and not summary['setup']:
        points = [*points, ('Program', 'No change was found in the setups and operations.')]
    return '<h2>Main changes</h2>' + _bullets(
        [f'<b>{escape(lead)}.</b> {escape(text)}' for lead, text in points]) if points else ''


def _check(summary: dict) -> str:
    return ('<h2>Check before you reuse these</h2>' + _bullets([escape(t) for t in summary['check']])
            ) if summary['check'] else ''


def _weight(area: dict, notes: dict[str, dict]) -> tuple:
    """What stays when not everything fits. An area with a reason always does."""
    return (bool(_text(notes, area['id'])), area['status'] != 'changed',
            abs((area['timeNow'] or 0) - (area['timeBefore'] or 0)))


def _more(n: int, one: str, many: str) -> str:
    return f'and {n} more {one if n == 1 else many}'


def _steps(steps: list[dict], most: int, empty: str) -> str:
    lines = [f'<p>{f"{s["times"]} × " if s["times"] > 1 else ""}{escape(s["method"])}, {escape(s["tool"])}'
             f'<br><span class="under">{escape(s["figures"])}</span></p>' for s in steps[:most]]
    if len(steps) > most:
        lines.append(f'<p><span>{_more(len(steps) - most, "step", "steps")}</span></p>')
    return ''.join(lines) or f'<p><span class="quiet">{empty}</span></p>'


def _areas(areas: list[dict], notes: dict[str, dict], summary: dict, caps: dict) -> str:
    if not areas:
        return ''
    ranked = sorted(areas, key=lambda a: _weight(a, notes), reverse=True)
    noted = sum(bool(_text(notes, a['id'])) for a in areas)
    keep = {a['id'] for a in ranked[:max(caps['areas'], noted)]}
    body = ''.join(_area(a, notes, caps) for a in areas if a['id'] in keep)
    dropped = [a['title'] for a in areas if a['id'] not in keep]
    rest = (f'<p class="under">Also changed, without room here: {escape(", ".join(dropped))}.</p>'
            if dropped else '')
    unit = summary['unit']
    long = 'inches' if unit == 'in' else 'mm'
    return (f'<h2>What changed, area by area</h2><p class="under">Lengths in {long}, feeds in {unit}/min. “Deep” is the '
            'maximum stepdown, “wide” the optimal load, “stock” the stock left on. Sides are named by the '
            'axes of the model. Names in quotes are the operations in Fusion now.</p>'
            '<table class="areas"><colgroup><col class="what"><col class="old"><col></colgroup>'
            f'<thead><tr><th>Area</th><th>Before</th><th>Now</th></tr></thead>{body}</table>{rest}')


def _area(area: dict, notes: dict[str, dict], caps: dict) -> str:
    names = ', '.join(f'“{n}”' for n in area['names'][:caps['names']])
    if names and len(area['names']) > caps['names']:
        names += f' {_more(len(area["names"]) - caps["names"], "", "").strip()}'
    likely = '' if area['sure'] else ' <span class="quiet">(likely)</span>'
    time = ''
    if area['timeNow'] is not None and area['timeBefore'] is not None:
        time = f'<br>Cutting time {minutes(area["timeBefore"])} → {minutes(area["timeNow"])}'
    elif area['timeNow'] is not None and not area['before']:
        time = f'<br>Cutting time {minutes(area["timeNow"])}'
    also = area['also'][:caps['also']]
    if also and len(area['also']) > len(also):
        also.append(_more(len(area['also']) - len(also), 'edit', 'edits'))
    under = f'<tr><td class="under" colspan="3">Also: {escape("; ".join(also))}.</td></tr>' if also else ''
    reason = _text(notes, area['id'])
    if reason:
        under += f'<tr><td colspan="3"><div class="why"><b>Why:</b> {escape(reason)}</div></td></tr>'
    return (f'<tbody><tr><td><span class="tag {area["status"]}">{_TAGS[area["status"]]}</span>{likely}<br>'
            f'<b>{escape(area["title"])}</b><div class="under">{escape(names)}{time if names else time.removeprefix("<br>")}</div></td>'
            f'<td>{_steps(area["before"], caps["steps"], "not there before")}</td>'
            f'<td class="now">{_steps(area["now"], caps["steps"], "no operation found")}</td></tr>{under}</tbody>')


def _tools(summary: dict, areas: list[dict], caps: dict) -> str:
    found, shown = summary['tools'], {a['title'] for a in areas}
    rows = [r for r in found['now'] if (r['status'] != 'kept' or r['note'])
            and (not r['used'] or shown & set(r['used']))]
    if not rows and not found['gone']:
        return ''
    body = ''
    for row in rows[:caps['tools']]:
        used = ', '.join(t for t in row['used'] if t in shown)
        state = {'new': 'New', 'changed': 'Changed'}.get(row['status'], 'Renumbered')
        note = f'{state}: {row["note"]}' if row['note'] else state
        body += (f'<tr><td><b>{escape(row["number"])}</b> {escape(row["cutter"])}</td>'
                 f'<td>{escape(row["holder"])}</td><td>{escape(used)}</td><td>{escape(note)}</td></tr>')
    rest = [f'{r["number"]} {r["cutter"]}' for r in rows[caps['tools']:]]
    text = f'<p class="under"><b>{"Also new" if body else "New"} or changed:</b> {escape(", ".join(rest))}.</p>' if rest else ''
    same = sum(r['status'] == 'kept' and not r['note'] for r in found['now'])
    if same:
        text += f'<p class="under">{same} other tool{" is" if same == 1 else "s are"} as before.</p>'
    if found['gone']:
        text += f'<p class="under"><b>No longer used:</b> {escape(", ".join(found["gone"]))}.</p>'
    table = ('<table class="tools"><colgroup><col style="width:26%"><col style="width:23%"><col><col style="width:20%">'
             '</colgroup><thead><tr><th>Tool now</th><th>Holder, stickout</th><th>Used for</th><th>Compared with before</th>'
             f'</tr></thead><tbody style="break-inside:auto">{body}</tbody></table>') if body else ''
    return f'<h2>Tools</h2>{table}{text}'


def _cad(summary: dict) -> str:
    cad = summary['cad']
    if not (cad['part'] or cad['other'] or cad['dimensions'] or cad['features']):
        return ''
    lines = []
    if cad['part']:
        lines.append(f'<b>The part itself changed:</b> {escape(", ".join(cad["part"][:6]))}.')
    elif cad['known']:
        lines.append('The finished part model has the same size, volume and faces as before.')
    if cad['other']:
        lines.append(f'Changed around the part (fixture, stock or helper geometry): '
                     f'{escape(", ".join(cad["other"][:6]))}.')
    if cad['dimensions']:
        shown = '; '.join(f'{d["label"]} {d["before"]} → {d["after"]}' for d in cad['dimensions'][:6])
        rest = len(cad['dimensions']) - 6
        lines.append(f'Dimensions: {escape(shown)}{f"; {_more(rest, "", "").strip()}" if rest > 0 else ""}.')
    return f'<h2>CAD</h2>{_bullets(lines)}'


def _caption(title: str) -> str:
    return title if title == 'Whole part' else f'Changed CAD body “{title}”'


def _pictures(pictures: list[dict]) -> str:
    blocks = ''
    for pair in pictures:
        figures = ''
        for side, label in (('before', 'before'), ('after', 'now')):
            path = pair.get(side)
            if path and Path(path).exists():
                data = base64.b64encode(Path(path).read_bytes()).decode('ascii')
                figures += (f'<figure><img alt="{label}" src="data:image/png;base64,{data}">'
                            f'<figcaption>{escape(_caption(pair["title"]))}, {label}</figcaption></figure>')
            else:
                figures += f'<figure><figcaption>{escape(pair["title"])}, {label}: no picture</figcaption></figure>'
        blocks += f'<div class="pictures">{figures}</div>'
    return blocks


def _leaves_out(summary: dict, areas: list[dict]) -> str:
    text = ('This is a summary; the Fusion file has the details. ')
    if summary['edited']:
        text += (f'{summary["edited"]} operation{" that is" if summary["edited"] == 1 else "s that are"} in both '
                 f'versions differ in {summary["edits"]} settings and results in all, such as lead-ins and '
                 'clearances, and only the main ones are shown. ')
    if any(a['status'] in ('replaced', 'gone', 'new') for a in areas):
        text += ('Fusion does not record what replaced what: it was worked out from where the operations '
                 'cut, and “likely” marks a less certain match. ')
    text += ('Toolpaths were not compared move by move. Reasons are given only where somebody typed one. '
             '* Fusion\'s cutting time at feed, without rapids and tool changes.')
    return f'<p class="leaves">{escape(text)}</p>'


def summary_lines(comparison: dict) -> list[str]:
    """For the palette: 'Operations 20 → 38'."""
    facts = comparison['summary']['facts']
    lines = [f'{name} {a}' if a == b else f'{name} {a} → {b}' for name, (a, b) in (
        ('Operations', facts['operations']), ('Tools', facts['tools']), ('Setups', facts['setups']))]
    if None not in facts['time']:
        lines.append(f'Cutting time {" → ".join(dict.fromkeys(minutes(t) for t in facts["time"]))}')
    return lines
