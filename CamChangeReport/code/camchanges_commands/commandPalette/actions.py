"""What each palette action does. No Fusion imports, so all of it is tested."""

from __future__ import annotations

import datetime
import re
from pathlib import Path
from urllib.parse import quote

from camchanges_lib import store
from camchanges_lib.report import drawn, summary_lines
from camchanges_lib.summary import headlines
from camchanges_lib.views import MAP

from .state import State


def view(state: State) -> dict:
    return {
        'job': state.job,
        'versions': state.versions,
        'olderOpen': state.older_open,
        'progress': state.progress,
        'error': state.error,
        'notice': state.notice,
        'comparison': _shown(state.comparison) if state.comparison else None,
        'summary': summary_lines(state.comparison) if state.comparison else [],
        'headlines': headlines(state.comparison['summary'], {
            id_ for id_, note in state.notes.items() if note.get('hidden')})
        if state.comparison else [],
        'pictures': _addresses(state) if state.comparison else {},
        # Around cuts that are too small to see in a picture, as in the report.
        'rings': {id_: [[m['x'], m['y'], m['r']] for m in shot['marks']] for id_, shot in state.pictures.items()
                  if shot['marks'] and '|' in id_ and not id_.startswith(MAP)} if state.comparison else {},
        'cut': sorted({id_.rsplit('|', 2)[0] for id_, shot in state.pictures.items() if shot.get('cut')}),
        'notes': state.notes,
    }


def _addresses(state: State) -> dict[str, str]:
    """By the id of the shot. The drawings of the holes are sent as they are."""
    found = {id_: address for id_, shot in state.pictures.items() if (address := _address(shot['path']))}
    for area in state.comparison['summary']['areas']:
        found.update({id_: f'data:image/svg+xml,{quote(svg)}' for id_, svg in drawn(area).items()})
    return found


def _address(shot: str) -> str:
    """For the page to show it. The files keep their names, so the time tells a new one."""
    path = Path(shot) if shot else None
    if not path or not path.exists():
        return ''
    return f'{path.as_uri()}?{path.stat().st_mtime_ns}'


def _shown(comparison: dict) -> dict:
    """What the palette lists: the same areas as the report."""
    summary = comparison['summary']
    return {**{k: comparison[k] for k in ('job', 'before', 'after', 'warnings')},
            'areas': [{k: v for k, v in a.items() if k != 'facts'} for a in summary['areas']],
            'check': [line['text'] for line in summary['check']]}


def begin(state: State) -> None:
    """A message is about the last thing done, so each action clears it."""
    state.error = state.notice = ''


def show_job(state: State, job: dict | None, versions: list[dict], older_open: int,
             error: str = '') -> None:
    """The program that is open now. A comparison of another one is put away."""
    if state.comparison and (job is None or job['id'] != state.comparison['after']['id']):
        close_comparison(state)
    state.job, state.versions, state.error = job, versions, error
    state.older_open = older_open


def show_comparison(state: State, comparison: dict, pictures: dict[str, dict]) -> None:
    folder = store.job_dir(comparison['after']['id'])
    state.folder = folder
    state.notes = store.load_notes(folder, comparison['base'])
    state.comparison, state.pictures = comparison, pictures


def close_comparison(state: State) -> None:
    state.comparison, state.pictures, state.notes, state.folder = None, {}, {}, None


def set_note(state: State, id_: str, text: str) -> None:
    _mark(state, id_, 'text', text.strip())


def set_hidden(state: State, id_: str, hidden: bool) -> None:
    _mark(state, id_, 'hidden', hidden)


def _mark(state: State, id_: str, key: str, value: str | bool) -> None:
    if not state.comparison or not state.folder or not id_:
        return
    note = {**state.notes.get(id_, {}), key: value}
    note = {k: v for k, v in note.items() if v}
    if note:
        state.notes[id_] = note
    else:
        state.notes.pop(id_, None)
    store.save_notes(state.folder, state.comparison['base'], state.notes)


def report_name(comparison: dict, today: datetime.date) -> str:
    """A file name Windows accepts: 'Bracket changes 2026-01-31.pdf'."""
    job = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', comparison['job']).strip(' .') or 'Program'
    return f'{job} changes {today:%Y-%m-%d}.pdf'
