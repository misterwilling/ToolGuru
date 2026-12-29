"""FUSION: compare the open program with an older state, a step at a time.

Each step returns to Fusion before the next one starts, so the palette can
show what is happening. An older state opened here is closed without saving.
"""

from __future__ import annotations

import datetime
import time

import adsk.core

from camchanges_lib import compare, pictures, read_cam, store, versions, views


_STEPS = 5


class Comparing:
    """`source` is what the palette sent: {'kind': 'open'}, {'kind': 'time',
    'time': '2026-01-31T14:05:09'} or {'kind': 'version', 'version': 3}, with
    'who' for the person if one was typed."""

    def __init__(self, app: adsk.core.Application, source: dict) -> None:
        self.source = source
        self.now, self.already_open = versions.current_and_older(app)
        self.folder = store.job_dir(self.now.dataFile.id)
        self.old: adsk.core.Document | None = None
        self.opened_here = False
        self.copy: adsk.core.Document | None = None   # only for pictures
        self.old_file = self._describe_old(app)
        self.before: dict = {}
        self.after: dict = {}
        self.comparison: dict = {}
        self.plan: list[dict] = []
        self.taken: dict[str, dict[int, str]] = {'before': {}, 'after': {}}
        self.log: list[str] = [f"source: {source['kind']}"]
        self.steps = [
            ('opening the older version…', self._open),
            ('reading the older version…', self._read_before),
            ('reading your version…', self._read_after),
            ('taking pictures of the older version…', self._pictures_before),
            ('taking pictures of your version…', self._pictures_after),
        ]

    @property
    def next_label(self) -> str:
        number = _STEPS - len(self.steps) + 1
        return f'Step {number} of {_STEPS}: {self.steps[0][0]}' if self.steps else ''

    def step(self, app: adsk.core.Application) -> bool:
        """Run one step. True while there are more."""
        label, run = self.steps.pop(0)
        started = time.monotonic()
        run(app)
        self.log.append(f'{label} {time.monotonic() - started:.1f} s')
        if not self.steps:
            self.write_log()
        return bool(self.steps)

    def result_pictures(self) -> list[dict]:
        """For each side a file, or in words why there is none."""
        return [{'id': pair['id'], **{side: self.taken[side].get(n) or pair['missing'].get(side)
                                      for side in ('before', 'after')}}
                for n, pair in enumerate(self.plan)
                if n in self.taken['before'] or n in self.taken['after']]

    def clean_up(self) -> None:
        """Close what was opened for this. Never saves."""
        opened = [self.copy] + ([self.old] if self.opened_here else [])
        self.copy, self.opened_here = None, False
        for doc in opened:
            if doc is not None and doc.isValid:
                doc.close(False)
        if self.now.isValid and not self.now.isActive:
            self.now.activate()

    def write_log(self) -> None:
        """What happened, for finding out why something went wrong. Stays on
        this PC."""
        folder = store.data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'last-run.txt').write_text('\n'.join(self.log), encoding='utf-8')

    def _when(self) -> datetime.datetime:
        return datetime.datetime.fromisoformat(self.source['time'])

    def _describe_old(self, app: adsk.core.Application) -> dict:
        file = self.now.dataFile
        found = {'id': file.id, 'name': file.name, 'label': 'Older version',
                 'saved_by': str(self.source.get('who') or ''), 'saved_on': '', 'unsaved': False}
        if self.source['kind'] == 'version':
            number = int(self.source['version'])
            listed = next((v for v in versions.numbered(file, '') if v['version'] == number), {})
            found.update(label=f'Version {number}', saved_by=found['saved_by'] or listed.get('saved_by', ''),
                         saved_on=listed.get('saved_on', ''))
        elif self.source.get('time'):
            found['saved_on'] = versions.date_text(self._when())
        return found

    def _open(self, app: adsk.core.Application) -> None:
        kind = self.source['kind']
        if kind == 'open':
            if len(self.already_open) != 1:
                raise versions.CannotCompare(
                    'Have exactly two versions of this program open: yours and the older one.')
            self.old = self.already_open[0]
            return
        if kind == 'time':
            self.old = versions.open_at_time(app, self.now, self._when())
            saved = datetime.datetime.fromtimestamp(self.old.dataFile.dateCreated)
            # History can be a few seconds off, but anything more is another save.
            if (self._when() - saved).total_seconds() > 60:
                self.old_file['saved_on'] = versions.date_text(saved)
        else:
            self.old = versions.open_numbered(app, self.now, int(self.source['version']))
        self.opened_here = True

    def _read_before(self, app: adsk.core.Application) -> None:
        self.before = self._read(self.old, self.old_file, 'older')

    def _read_after(self, app: adsk.core.Application) -> None:
        self.after = self._read(self.now, versions.describe(self.now), 'current')
        self.comparison = compare.compare(self.before, self.after)
        if self.before['content'] == self.after['content']:
            self.comparison['warnings'].insert(0, (
                'Both versions hold the same program. If you expected changes, Fusion may have '
                'opened the wrong one. ' + versions.BY_HAND))
        self.plan = views.plan(self.before, self.after, self.comparison)
        old_ids = {o['id'] for s in self.before['setups'] for o in s['operations']}
        new_ids = {o['id'] for s in self.after['setups'] for o in s['operations']}
        self.log.append(f'operation ids in both: {len(old_ids & new_ids)}, only older: '
                        f'{len(old_ids - new_ids)}, only current: {len(new_ids - old_ids)}')
        self.log.append(f'counts: {self.comparison["counts"]}')

    def _read(self, doc: adsk.core.Document, file: dict, which: str) -> dict:
        if not doc.isValid:
            raise versions.CannotCompare(f'The {which} version was closed while it was compared. '
                                         'Try again.')
        snapshot = versions.fingerprint(doc, file, which)
        store.save_fingerprint(self.folder, snapshot)
        operations = [o for s in snapshot['setups'] for o in s['operations']]
        design = snapshot['design']
        states = [(o.get('toolpath') or {}).get('state') for o in operations]
        self.log.append(
            f"{which}: content {snapshot['content']}, behind latest: {versions.is_behind(doc)}, "
            f"{len(snapshot['setups'])} setups, {len(operations)} operations, "
            f"{sum(len(o['settings']) for o in operations)} settings, "
            f"{len(snapshot['tools'])} tools, {len(design['features'])} features, "
            f"{len(design['dimensions'])} dimensions, {len(design['bodies'])} bodies, "
            f"toolpaths {({s: states.count(s) for s in set(states)})}, "
            f"refused: {snapshot['problems']}")
        return snapshot

    def _pictures_before(self, app: adsk.core.Application) -> None:
        self.taken['before'] = self._pictures(app, self.old, 'before')
        self.clean_up()

    def _pictures_after(self, app: adsk.core.Application) -> None:
        self.taken['after'] = self._pictures(app, self.now, 'after')
        self.clean_up()
        if self.plan and self.now.isModified:
            self.comparison['warnings'].append(
                'The pictures of your version show it as last saved, without your unsaved edits.')

    def _pictures(self, app: adsk.core.Application, doc: adsk.core.Document, side: str
                  ) -> dict[int, str]:
        """A report without pictures is still worth having, so a failure here
        is told and does not stop the comparison."""
        due = [p for p in self.plan if p['operations'][side] or not p['toolpaths']]
        if not due:
            return {}
        folder = self.folder / 'pictures'
        folder.mkdir(exist_ok=True)
        try:
            taken = pictures.take(app, self._own_copy(app, doc), side, self.plan, folder)
        except (RuntimeError, versions.CannotCompare, read_cam.NoProgram) as error:
            self.log.append(f'pictures {side} failed: {error}')
            taken = {}
        self.log.append(f'pictures {side}: {len(taken)} of {len(due)}')
        if len(taken) < len(due):
            name = 'older' if side == 'before' else 'current'
            self.comparison['warnings'].append(
                f'Fusion did not give every picture of the {name} version.')
        return taken

    def _own_copy(self, app: adsk.core.Application, doc: adsk.core.Document
                  ) -> adsk.core.Document:
        """Showing toolpaths marks a document as modified, so the user's own are
        never used: the same version is opened once more."""
        if doc == self.old and self.opened_here:
            return doc
        number = doc.dataFile.versionNumber
        if doc == self.old and number == self.now.dataFile.versionNumber:
            raise versions.CannotCompare('the older one has no version number of its own')
        self.copy = versions.open_numbered(app, self.now, number)
        return self.copy
