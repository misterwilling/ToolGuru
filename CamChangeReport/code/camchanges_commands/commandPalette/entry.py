"""Where the palette meets Fusion: the button, the palette, its messages."""

from __future__ import annotations

import datetime
import json
import os
import shutil
import traceback
from pathlib import Path

import adsk.core

from camchanges_lib import pdf, report, theme, versions
from camchanges_lib.fusion360utils import event_utils as futil
from camchanges_lib.fusion360utils import general_utils as gutil

from ..ids import (
    CMD_DESC, CMD_ID, CMD_NAME, PALETTE_HEIGHT, PALETTE_ID, PALETTE_NAME,
    PALETTE_WIDTH, REPORT_EVENT_ID, STEP_EVENT_ID,
)
from . import actions
from .comparing import Comparing
from .state import state

_HERE = Path(__file__).resolve().parent
_local_handlers: list = []
_events: list[str] = []
_comparing: Comparing | None = None


def start(panel: adsk.core.ToolbarPanel) -> None:
    app = adsk.core.Application.get()
    ui = app.userInterface
    existing = ui.commandDefinitions.itemById(CMD_ID)
    if existing:
        existing.deleteMe()
    definition = ui.commandDefinitions.addButtonDefinition(
        CMD_ID, CMD_NAME, CMD_DESC, str(_HERE / 'resources'))
    futil.add_handler(definition.commandCreated, _on_command_created)
    control = panel.controls.addCommand(definition)
    control.isPromoted = True

    for event_id, handler in ((STEP_EVENT_ID, _on_step), (REPORT_EVENT_ID, _on_make_report)):
        app.unregisterCustomEvent(event_id)   # left by a load that never stopped
        futil.add_handler(app.registerCustomEvent(event_id), handler)
        _events.append(event_id)


def stop() -> None:
    global _comparing
    app = adsk.core.Application.get()
    if _comparing:
        _comparing.clean_up()
        _comparing = None
    while _events:
        app.unregisterCustomEvent(_events.pop())
    for item in (app.userInterface.commandDefinitions.itemById(CMD_ID),
                 app.userInterface.palettes.itemById(PALETTE_ID)):
        if item:
            item.deleteMe()
    _local_handlers.clear()


def _on_command_created(args: adsk.core.CommandCreatedEventArgs) -> None:
    _show_palette(adsk.core.Application.get().userInterface)
    args.command.isAutoExecute = True   # no command dialog, only the palette


def _show_palette(ui: adsk.core.UserInterface) -> None:
    """One palette is made per load and reused: every new one costs Fusion a
    browser process it never gives back (learned in ToolGuru)."""
    palette = ui.palettes.itemById(PALETTE_ID)
    if palette is not None and _local_handlers:
        palette.isVisible = True
        if not _comparing:
            actions.begin(state)
            _read_job()
        _push()
        return
    if palette is not None:
        palette.deleteMe()   # nothing is listening to it any more
    page = _HERE.parents[2] / 'webapp' / 'dist' / 'index.html'
    palette = ui.palettes.add(PALETTE_ID, PALETTE_NAME, page.as_uri(), True, True, True,
                              PALETTE_WIDTH, PALETTE_HEIGHT, True)
    futil.add_handler(palette.incomingFromHTML, _on_html_event, local_handlers=_local_handlers)


def _on_html_event(args: adsk.core.HTMLEventArgs) -> None:
    try:
        if args.action == 'response':   # the echo of our own push (API-6)
            args.returnData = '{}'
            return
        handler = _handlers.get(args.action)
        if handler is None:
            args.returnData = json.dumps({'error': f'Unknown action: {args.action}'})
            return
        if not _comparing:   # while comparing, clicks only refresh the view
            if args.action not in ('set_note', 'set_hidden'):   # typing keeps what was said
                actions.begin(state)
            handler(json.loads(args.data or '{}'))
        args.returnData = json.dumps(_view())
    except Exception:
        _log_failure('palette action')
        args.returnData = json.dumps({'error': 'Internal error'})


def _view() -> dict:
    preferences = adsk.core.Application.get().preferences.generalPreferences
    return {**actions.view(state),
            'theme': theme.palette_theme(preferences.activeUserInterfaceTheme)}


def _push() -> None:
    palette = adsk.core.Application.get().userInterface.palettes.itemById(PALETTE_ID)
    if palette and palette.isVisible:
        palette.sendInfoToHTML('state', json.dumps(_view()))


def _log_failure(what: str) -> None:
    gutil.log(f'{what} failed:\n{traceback.format_exc()}', force_console=True)


# --- Actions ---------------------------------------------------------------------

def _read_job(data: dict | None = None) -> None:
    app = adsk.core.Application.get()
    try:
        now, older = versions.current_and_older(app)
        me = app.currentUser.displayName if app.currentUser else ''
        actions.show_job(state, versions.describe(now), versions.numbered(now.dataFile, me),
                         len(older))
        if versions.is_behind(now):
            state.notice = ('Fusion has later changes to this program than the one that is open. '
                            'Open the newest one too if you want to compare with that.')
    except versions.CannotCompare as error:
        actions.show_job(state, None, [], 0, str(error))


def _compare(data: dict) -> None:
    global _comparing
    app = adsk.core.Application.get()
    shown = state.job['id'] if state.job else None
    _read_job()   # documents may have been opened or closed since
    if not state.job or state.job['id'] != shown:
        state.notice = 'Another program is in front now. Check it, then compare again.'
        return
    actions.begin(state)
    actions.close_comparison(state)
    _comparing = Comparing(app, data)
    state.progress = _comparing.next_label
    app.fireCustomEvent(STEP_EVENT_ID, '')


def _on_step(args: adsk.core.CustomEventArgs) -> None:
    global _comparing
    app = adsk.core.Application.get()
    running = _comparing
    if running is None:
        return
    try:
        more = running.step(app)
        if more:
            state.progress = running.next_label
        else:
            actions.show_comparison(state, running.comparison, running.result_pictures())
    except Exception as error:
        more = False
        running.log.append(traceback.format_exc())
        running.write_log()
        _log_failure('comparing')
        state.error = str(error) if isinstance(error, versions.CannotCompare) else (
            'The comparison stopped because of an error. The details are in '
            '.camchangereport\\last-run.txt in your user folder.')
        running.clean_up()
    if not more:
        state.progress, _comparing = '', None
    _push()
    if more:
        app.fireCustomEvent(STEP_EVENT_ID, '')


def _make_report(data: dict) -> None:
    if state.comparison and not state.progress:
        state.progress = 'Making the PDF. Fusion will not respond for a moment.'
        adsk.core.Application.get().fireCustomEvent(REPORT_EVENT_ID, '')


def _on_make_report(args: adsk.core.CustomEventArgs) -> None:
    try:
        dialog = adsk.core.Application.get().userInterface.createFileDialog()
        dialog.title = 'Save the change report'
        dialog.filter = 'PDF (*.pdf)'
        dialog.initialFilename = actions.report_name(
            state.comparison, datetime.date.today())
        if dialog.showSave() != adsk.core.DialogResults.DialogOK:
            return
        target = Path(dialog.filename)
        page, made = state.folder / 'report.html', state.folder / 'report.pdf'
        browser = pdf.find_browser()
        printed = False
        for level in range(report.LEVELS):
            page.write_text(report.build(state.comparison, state.notes, state.pictures, level),
                            encoding='utf-8')
            printed = bool(browser) and pdf.print_page(browser, page, made)
            if not printed or pdf.pages(made) <= report.MAX_PAGES:
                break
        if printed:
            # Only now, so that a failure leaves an earlier report of that name alone.
            shutil.copyfile(made, target)
            state.notice = f'Saved {target.name}.'
            if pdf.pages(made) > report.MAX_PAGES:
                state.notice += (f' It is longer than {report.MAX_PAGES} pages: leave areas out or '
                                 'shorten the reasons to bring it down.')
            os.startfile(target)
        else:
            os.startfile(page)
            state.error = ('The PDF could not be made. The report was opened as a web page '
                           'instead: print it with Ctrl+P and choose “Save as PDF”.')
    except Exception:
        _log_failure('making the report')
        state.error = ('The report could not be saved. If a PDF of that name is open, '
                       'close it and try again.')
    finally:
        state.progress = ''
        _push()


_handlers = {
    'get_state': _read_job,
    'compare': _compare,
    'close_comparison': lambda data: actions.close_comparison(state),
    'set_note': lambda data: actions.set_note(state, str(data['id']), str(data['text'])),
    'set_hidden': lambda data: actions.set_hidden(state, str(data['id']), bool(data['hidden'])),
    'make_report': _make_report,
}
