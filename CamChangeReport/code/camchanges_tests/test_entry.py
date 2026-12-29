"""The palette's messages, from a click to a finished report."""

import json
import types

import pytest

from camchanges_commands.commandPalette import entry
from camchanges_commands.commandPalette.state import State
from camchanges_lib import pdf, pictures, store
from camchanges_tests import fake_fusion as f
from camchanges_tests.test_pieces import AT, documents, make_app


@pytest.fixture
def palette(tmp_path, monkeypatch):
    """Click an action and get the view back; custom events run at once."""
    monkeypatch.setattr(store, 'data_dir', lambda: tmp_path / 'data')
    monkeypatch.setattr(pictures.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(entry, 'state', State())
    monkeypatch.setattr(entry, '_comparing', None)
    old, now = documents()
    app = make_app(old, now)
    fired: list = []
    app.fireCustomEvent = lambda event, info: fired.append(event)
    app.currentUser = types.SimpleNamespace(displayName='Me')
    app.preferences = types.SimpleNamespace(
        generalPreferences=types.SimpleNamespace(activeUserInterfaceTheme=0))
    app.userInterface.palettes = types.SimpleNamespace(itemById=lambda id_: None)
    app.log = lambda *args: None
    monkeypatch.setattr(entry.adsk.core, 'Application', types.SimpleNamespace(get=lambda: app),
                        raising=False)
    monkeypatch.setattr(entry.adsk.core, 'DialogResults', types.SimpleNamespace(DialogOK=0),
                        raising=False)
    run = {entry.STEP_EVENT_ID: entry._on_step, entry.REPORT_EVENT_ID: entry._on_make_report}

    def click(action, **data):
        args = types.SimpleNamespace(action=action, data=json.dumps(data), returnData='')
        entry._on_html_event(args)
        while fired:
            run[fired.pop(0)](None)
        return json.loads(args.returnData), entry._view()
    return types.SimpleNamespace(click=click, app=app, old=old, now=now, folder=tmp_path)


def test_from_opening_to_pdf(palette, monkeypatch):
    _, view = palette.click('get_state')
    assert (view['job']['name'], view['olderOpen'], len(view['versions'])) == ('Bracket', 0, 2)

    answer, view = palette.click('compare', kind='time', time=AT['time'], who='P')
    assert answer['progress'] == 'Step 1 of 5: opening the older version…'
    assert (view['progress'], view['error'], view['headlines']) == ('', '', [
        ('Part', 'The part model changed: Body1.')])
    assert view['summary'] == ['Operations 1', 'Tools 1', 'Setups 1', 'Cutting time 1:00']
    assert [a['status'] for a in view['comparison']['areas']] == ['changed']

    palette.click('set_note', id='area:rough:10', text='chatter')
    target = palette.folder / 'out.pdf'
    palette.app.userInterface.createFileDialog = lambda: types.SimpleNamespace(
        showSave=lambda: 0, filename=str(target))
    printed, opened = [], []
    monkeypatch.setattr(pdf, 'find_browser', lambda: 'edge')
    monkeypatch.setattr(pdf, 'print_page',
                        lambda browser, page, out: printed.append(page.read_text('utf-8')) or bool(
                            out.write_bytes(b'new')))
    sizes = iter([6, 4, 4])   # too long at first, so a shorter one is made
    monkeypatch.setattr(pdf, 'pages', lambda out: next(sizes))
    monkeypatch.setattr(entry.os, 'startfile', opened.append, raising=False)
    _, view = palette.click('make_report')
    assert view['notice'] == 'Saved out.pdf.'
    assert opened == [target] and len(printed) == 2 and target.read_bytes() == b'new'
    assert view['progress'] == ''
    monkeypatch.setattr(pdf, 'print_page', lambda *args: False)
    _, view = palette.click('make_report')
    assert view['error'].startswith('The PDF could not be made')
    assert target.read_bytes() == b'new'   # a failure leaves the last report alone
    assert '<b>Why:</b> chatter' in printed[0] and 'data:image/png;base64' in printed[0]


def test_a_refused_comparison_closes_what_it_opened_and_says_why(palette):
    palette.click('get_state')
    palette.old.products = types.SimpleNamespace(itemByProductType=lambda kind: None)
    _, view = palette.click('compare', kind='time', time=AT['time'])
    assert view['error'] == 'The older version has no Manufacturing setups.'
    assert view['progress'] == '' and view['comparison'] is None
    assert palette.old.closed_with is False


def test_no_program_open(palette):
    palette.app.activeDocument = None
    _, view = palette.click('get_state')
    assert view['job'] is None and view['error'].startswith('Open a program')
