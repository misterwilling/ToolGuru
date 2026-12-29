"""The report as one self-contained web page, ready to be printed to PDF."""

from __future__ import annotations

import base64
from html import escape
from pathlib import Path

_KINDS = {'added': 'Added', 'removed': 'Removed'}

_STYLE = """
@page { size: letter; margin: 14mm 13mm 16mm;
  @bottom-right { content: counter(page) " / " counter(pages); font: 8pt Arial, sans-serif; color: #666; } }
* { box-sizing: border-box; }
body { font: 9.5pt/1.4 Arial, Helvetica, sans-serif; color: #1c1f24; margin: 0; }
h1 { font-size: 18pt; margin: 0 0 2pt; }
h2 { font-size: 13pt; margin: 18pt 0 6pt; padding-bottom: 3pt; border-bottom: 1.5pt solid #1c1f24; break-after: avoid; }
h3 { font-size: 10.5pt; margin: 0; }
.quiet { color: #5d6470; }
.versions { display: grid; grid-template-columns: 1fr 1fr; gap: 10pt; margin: 10pt 0; }
.versions div, .warn { border: .75pt solid #c9cdd4; border-radius: 3pt; padding: 6pt 8pt; }
.versions b { display: block; }
.warn { background: #fdf6e3; border-color: #dcc68a; margin: 6pt 0; }
.warn p { margin: 0 0 3pt; } .warn p:last-child { margin: 0; }
.entry { margin: 0 0 11pt; }
.head { display: flex; gap: 6pt; align-items: baseline; flex-wrap: wrap; margin-bottom: 3pt; break-after: avoid; }
.tag { font-size: 8pt; font-weight: bold; padding: 0 4pt; border: .75pt solid currentColor; border-radius: 2pt; }
.added { color: #17643a; } .removed { color: #a3261d; }
table { width: 100%; border-collapse: collapse; table-layout: fixed; }
th, td { text-align: left; vertical-align: top; padding: 2.5pt 5pt; border-bottom: .5pt solid #d9dce1; overflow-wrap: anywhere; }
th { font-size: 8pt; color: #5d6470; }
tr { break-inside: avoid; }
col.what { width: 34%; }
td.new { font-weight: bold; }
.note { margin: 2pt 0; padding: 3pt 6pt; border-left: 2.5pt solid #2b5fb3; background: #eef3fb; white-space: pre-wrap; }
td.why { padding-top: 0; }
.follows { margin-top: 4pt; font-size: 8.5pt; color: #4b515b; }
.follows p { margin: 0 0 1pt; font-weight: bold; break-after: avoid; }
.pictures { display: grid; grid-template-columns: 1fr 1fr; gap: 8pt; break-inside: avoid; margin: 6pt 0 10pt; }
.pictures figure { margin: 0; } .pictures img { width: 100%; border: .5pt solid #c9cdd4; display: block; }
figcaption { font-size: 8pt; color: #5d6470; margin-top: 2pt; }
"""


def build(comparison: dict, notes: dict[str, dict], pictures: list[dict]) -> str:
    """`notes` maps a change's id to {'text', 'hidden'}. `pictures` are
    {'title', 'before', 'after'} with a path or None for each side."""
    parts = [_head(comparison), _warnings(comparison), _summary(comparison)]
    parts.append(_repeated(comparison, notes))
    parts.append(_pictures(pictures))
    for section in comparison['sections']:
        entries = [html for html in (_entry(e, notes) for e in section['entries']) if html]
        if entries:
            title = section['title'] if section['kind'] != 'setup' else f"Setup: {section['title']}"
            parts.append(f'<section><h2>{escape(title)}</h2>{"".join(entries)}</section>')
    if len([p for p in parts[3:] if p]) == 0:
        parts.append('<p>No changes to report.</p>')
    title = escape(f"Program changes: {comparison['job']}")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'<style>{_STYLE}</style></head><body>{"".join(parts)}</body></html>')


def version_text(file: dict) -> str:
    return f"{file['label']} plus unsaved edits" if file.get('unsaved') else file['label']


def _head(comparison: dict) -> str:
    boxes = ''
    for label, side in (('Before', 'before'), ('After', 'after')):
        file = comparison[side]
        who = ' · '.join(part for part in (file.get('saved_by'), file.get('saved_on')) if part)
        name = version_text(file).replace('Your version', 'Current version')
        boxes += (f'<div><span class="quiet">{label}</span><b>{escape(name)}</b>'
                  f'{escape(who)}</div>')
    return (f'<h1>Program changes</h1><div>{escape(comparison["job"])}</div>'
            f'<div class="versions">{boxes}</div>')


def _warnings(comparison: dict) -> str:
    if not comparison['warnings']:
        return ''
    return '<div class="warn">' + ''.join(
        f'<p>{escape(text)}</p>' for text in comparison['warnings']) + '</div>'


def summary_lines(counts: dict) -> list[str]:
    def line(n: int, one: str, many: str) -> str:
        return f'{n} {one if n == 1 else many}'
    lines = []
    if counts['operationsChanged']:
        lines.append(line(counts['operationsChanged'], 'operation edited', 'operations edited'))
    if counts['operationsAdded']:
        lines.append(line(counts['operationsAdded'], 'operation added', 'operations added'))
    if counts['operationsRemoved']:
        lines.append(line(counts['operationsRemoved'], 'operation removed', 'operations removed'))
    if counts['operationsFollowed']:
        lines.append(line(counts['operationsFollowed'], 'operation changed only as a result',
                          'operations changed only as a result'))
    if counts['tools']:
        lines.append(line(counts['tools'], 'tool changed', 'tools changed'))
    if counts['cad']:
        lines.append(line(counts['cad'], 'CAD change', 'CAD changes'))
    return lines


def _summary(comparison: dict) -> str:
    lines = summary_lines(comparison['counts'])
    return f'<p><b>{escape(" · ".join(lines))}</b></p>' if lines else ''


def _note(notes: dict[str, dict], id_: str) -> str:
    text = (notes.get(id_) or {}).get('text', '').strip()
    return f'<div class="note"><b>Why:</b> {escape(text)}</div>' if text else ''


def _hidden(notes: dict[str, dict], id_: str) -> bool:
    return bool((notes.get(id_) or {}).get('hidden'))


def _row(label: str, before: str, after: str, note: str = '', extra: str = '') -> str:
    row = (f'<tr><td>{escape(label)}{extra}</td><td>{escape(before)}</td>'
           f'<td class="new">{escape(after)}</td></tr>')
    return row + (f'<tr><td class="why" colspan="3">{note}</td></tr>' if note else '')


def _table(rows: str) -> str:
    return ('<table><colgroup><col class="what"><col><col></colgroup><thead><tr><th>What</th>'
            f'<th>Before</th><th>After</th></tr></thead><tbody>{rows}</tbody></table>')


def _repeated(comparison: dict, notes: dict[str, dict]) -> str:
    rows = ''
    for group in comparison['repeated']:
        if _hidden(notes, group['id']):
            continue
        names = escape(', '.join(group['operations']))
        extra = f'<br><span class="quiet">{len(group["operations"])} operations: {names}</span>'
        rows += _row(group['label'], group['before'], group['after'],
                     _note(notes, group['id']), extra)
    if not rows:
        return ''
    return f'<section><h2>Same edit on several operations</h2>{_table(rows)}</section>'


def _entry(entry: dict, notes: dict[str, dict]) -> str:
    if _hidden(notes, entry['id']):
        return ''
    lines = [line for line in entry['changes'] if not _hidden(notes, line['id'])]
    if entry['kind'] == 'changed' and entry['changes'] and not lines:
        return ''   # every edit in it was hidden, so what followed goes too
    tag = _KINDS.get(entry['kind'], '')
    head = f'<h3>{escape(entry["title"])}</h3>'
    if tag:
        head += f'<span class="tag {entry["kind"]}">{tag}</span>'
    if entry['detail']:
        head += f'<span class="quiet">{escape(entry["detail"])}</span>'
    body = _note(notes, entry['id'])
    if lines:
        body += _table(''.join(_row(l['label'], l['before'], l['after'], _note(notes, l['id']))
                               for l in lines))
    if entry['follows']:
        if entry['kind'] == 'added':
            text = '; '.join(f"{l['label']}: {l['after']}" for l in entry['follows'])
            body += f'<div class="follows"><p>Settings that are not Fusion\'s defaults</p>{escape(text)}</div>'
        else:
            text = '; '.join(f"{l['label']}: {l['before']} → {l['after']}" for l in entry['follows'])
            body += f'<div class="follows"><p>Changed as a result</p>{escape(text)}</div>'
    return f'<div class="entry"><div class="head">{head}</div>{body}</div>'


def _pictures(pictures: list[dict]) -> str:
    blocks = ''
    for pair in pictures:
        figures = ''
        for side, label in (('before', 'Before'), ('after', 'After')):
            path = pair.get(side)
            if path and Path(path).exists():
                data = base64.b64encode(Path(path).read_bytes()).decode('ascii')
                figures += (f'<figure><img alt="{label}" src="data:image/png;base64,{data}">'
                            f'<figcaption>{label}</figcaption></figure>')
            else:
                figures += f'<figure><figcaption>{label}: not in this version</figcaption></figure>'
        blocks += f'<h3>{escape(pair["title"])}</h3><div class="pictures">{figures}</div>'
    return f'<section><h2>Before and after</h2>{blocks}</section>' if blocks else ''
