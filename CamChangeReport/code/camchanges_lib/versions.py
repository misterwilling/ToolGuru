"""FUSION: find the older state of a program, open it, and read either one.

Fusion's hubs now keep every save in the file's History without making it a
numbered version, and the add-in API has no list of those saves. So the older
state can be named in three ways:

- `open`: the user opened it from History; it is another open document of the
  same file;
- `time`: a date and time from History, which Fusion can open the file at;
- `version`: a numbered version, in files that have them.
"""

from __future__ import annotations

import datetime
import hashlib
import json
from collections.abc import Callable
from typing import Any

import adsk.core

from camchanges_lib import read_cam, read_design
from camchanges_lib.guarded import Reader, items, quiet

FORMAT = 1   # of the fingerprint file


class CannotCompare(Exception):
    """The message is written for the user."""


def date_text(when: datetime.datetime) -> str:
    """The way Fusion's History shows it: 'Sep 20, 2026, 2:31:41 AM'."""
    clock = f'{when:%I:%M:%S %p}'.lstrip('0')
    return f'{when:%b} {when.day}, {when.year}, {clock}'


def current_and_older(app: adsk.core.Application
                      ) -> tuple[adsk.core.Document, list[adsk.core.Document]]:
    """The newest open document of the program in front, and other open
    documents of the same file. The user may have just opened the older one,
    which then is the one in front."""
    front = app.activeDocument
    file = front.dataFile if front else None
    if file is None:
        raise CannotCompare('Open a program that is saved in your hub, then try again.')
    others = [d for d in items(app.documents)
              if d != front and d.dataFile and d.dataFile.id == file.id]
    if others and is_behind(front):
        newest = [d for d in others if not is_behind(d)]
        if len(newest) == 1:
            others = [front] + [d for d in others if d != newest[0]]
            front = newest[0]
    return front, others


def is_behind(doc: adsk.core.Document) -> bool:
    """Whether Fusion knows of later changes than this document shows."""
    return bool(quiet(lambda: doc.canAdvanceToLatest))


def describe(doc: adsk.core.Document) -> dict:
    """The newest state of a program."""
    file = doc.dataFile
    user = quiet(lambda: file.lastUpdatedBy)
    return {
        'id': file.id, 'name': file.name,
        'label': 'Your version',
        'saved_by': user.displayName if user else '',
        'saved_on': date_text(datetime.datetime.fromtimestamp(file.dateModified)),
        'unsaved': bool(doc.isModified),
    }


def numbered(file: adsk.core.DataFile, me: str) -> list[dict]:
    """Numbered versions before this one, newest first. The newest one saved
    by somebody else is marked: most likely the programmer's last."""
    found = []
    for version in items(file.versions):
        if version.versionNumber >= file.versionNumber:
            continue
        user = quiet(lambda: version.lastUpdatedBy)
        found.append({
            'version': version.versionNumber,
            'saved_by': user.displayName if user else '',
            # For one version, `dateCreated` is when that version was saved.
            'saved_on': date_text(datetime.datetime.fromtimestamp(version.dateCreated)),
            'comment': quiet(lambda: version.description) or '',
        })
    found.sort(key=lambda v: v['version'], reverse=True)
    other = next((v for v in found if v['saved_by'] and v['saved_by'] != me), None)
    for version in found:
        version['suggested'] = version is other
    return found


def utc_stamp(local: datetime.datetime) -> str:
    """The end of that second in UTC. History shows whole seconds, and a save
    made within the second must be included."""
    return f'{local.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%M:%S}.999Z'


def open_at_time(app: adsk.core.Application, now: adsk.core.Document,
                 local: datetime.datetime) -> adsk.core.Document:
    context = adsk.core.FileOpenContext.create()
    context.timestamp = utc_stamp(local)
    return _open(app, lambda: app.documents.openUsingContext(now.dataFile, context, True))


def open_numbered(app: adsk.core.Application, now: adsk.core.Document, number: int
                  ) -> adsk.core.Document:
    wanted = next((v for v in items(now.dataFile.versions) if v.versionNumber == number), None)
    if wanted is None:
        raise CannotCompare(f'Version {number} is no longer in the file\'s history.')
    doc = _open(app, lambda: app.documents.open(wanted, True))
    got = doc.dataFile.versionNumber if doc.dataFile else None
    if got != number:   # the wrong version would give a wrong report
        doc.close(False)
        raise CannotCompare(f'Fusion opened version {got} instead of version {number}. '
                            + BY_HAND)
    return doc


BY_HAND = ('Open the older one yourself from Fusion\'s History (More, then Open), come back '
           'here, and compare with the open one.')


def _open(app: adsk.core.Application, opening: Callable[[], Any]) -> adsk.core.Document:
    """Open a document that was not open before. If Fusion only hands back
    one that was, it is the user's own and must not be read as the older one,
    or closed."""
    count = app.documents.count
    try:
        doc = opening()
    except RuntimeError as error:
        raise CannotCompare(f'Fusion could not open the older version ({error}). {BY_HAND}'
                            ) from None
    if doc is None or app.documents.count <= count:
        raise CannotCompare(f'Fusion did not open the older version. {BY_HAND}')
    return doc


def fingerprint(doc: adsk.core.Document, file: dict, which: str) -> dict:
    reader = Reader()
    try:
        cam = read_cam.cam_product(doc)
    except read_cam.NoProgram as error:
        raise CannotCompare(f'The {which} version {error}.') from None
    setups, tools = read_cam.read(cam, reader)
    design, unit = read_design.read(doc, cam, reader)
    return {
        'format': FORMAT, 'file': file, 'unit': unit, 'setups': setups, 'tools': tools,
        'design': design, 'problems': reader.problems(),
        'content': content_id(setups, design),
    }


def content_id(setups: list[dict], design: dict) -> str:
    """The same whenever the same state is read, however it was opened.
    Toolpaths are left out: opening an old state can make them out of date."""
    without = [{**s, 'operations': [{k: v for k, v in o.items() if k != 'toolpath'}
                                    for o in s['operations']]} for s in setups]
    text = json.dumps([without, design['dimensions'], design['features']], sort_keys=True)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]
