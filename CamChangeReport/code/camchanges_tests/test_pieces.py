import datetime
import math
import types
from pathlib import Path

import pytest

from camchanges_commands.commandPalette import actions
from camchanges_commands.commandPalette.comparing import Comparing
from camchanges_commands.commandPalette.state import State
from camchanges_lib import matching, pdf, pictures, report, store, tools, values, versions, views
from camchanges_lib.guarded import unversioned, words
from camchanges_tests import fake_fusion as f
from camchanges_tests.samples import adaptive, history, tool


# --- values ---------------------------------------------------------------------

@pytest.mark.parametrize('setting, shown', [
    ({'v': 0.635, 'k': 1, 'e': '0.25 in'}, '0.25 in'),
    ({'v': 1016.0, 'k': 3, 'e': '40 in/min'}, '40 in/min'),
    ({'v': 8000.0, 'k': 4, 'e': '8000'}, '8000 rpm'),
    ({'v': True, 'e': 'true'}, 'On'),
    ({'v': 'both ways', 'e': "'both ways'"}, 'both ways'),
    ({'v': 'level10', 'n': '100%', 'e': "'level10'"}, '100%'),
    ({'v': 5.0, 'k': 1, 'e': 'tool_diameter * 2'}, '1.9685 in  (formula: tool_diameter * 2)'),
])
def test_setting_text(setting, shown):
    assert values.text(setting, 'in', None) == shown


def test_same_size_typed_in_another_unit_is_the_same():
    assert values.same({'v': 0.635, 'e': '0.25 in'}, {'v': 0.6350000001, 'e': '6.35 mm'})
    assert not values.same({'v': 0.635, 'e': '0.25 in'}, {'v': 0.64, 'e': '0.25 in'})


def test_a_change_smaller_than_the_usual_rounding_still_shows():
    a, b = values.pair({'v': 2.54, 'k': 1, 'e': '1 in'}, {'v': 2.5400127, 'k': 1, 'e': '1.000005 in'},
                       'in', None)
    assert (a, b) == ('1 in', '1.000005 in')


@pytest.mark.parametrize('held, factor', [(math.pi / 4, 180 / math.pi), (45.0, 1.0)])
def test_angle_unit_is_read_from_the_file(held, factor):
    typed = {'v': held, 'k': 2, 'e': '45 deg'}
    assert values.angle_factor([typed]) == pytest.approx(factor)
    assert values.text({'v': held * 2, 'k': 2, 'e': 'a * 2'}, 'in',
                       values.angle_factor([typed])) == '90°  (formula: a * 2)'


def test_a_worked_out_angle_is_not_guessed():
    assert values.text({'v': 1.57, 'k': 2, 'e': 'a * 2'}, 'in', None) == 'a * 2'


# --- tools, matching, names -------------------------------------------------------

def test_tool_sizes_compare_across_units():
    metric = tool(unit='millimeters')
    metric['geometry'] = {'DC': 12.7, 'NOF': 3, 'LCF': 31.75, 'LB': 38.1, 'OAL': 76.2}
    metric['holder'] = tool()['holder']
    assert tools.differences(tool(), metric) == []


def test_edited_preset_is_named():
    preset = lambda feed: {'start-values': {'presets': [{'name': 'Alu', 'guid': feed, 'v_f': feed}]}}
    [line] = tools.differences(tool(**preset(10)), tool(**preset(20)))
    assert (line['label'], line['after']) == ('Cutting data preset “Alu”', 'edited')


def test_another_tools_presets_are_one_line():
    preset = lambda *names: {'start-values': {'presets': [{'name': n} for n in names]}}
    lines = tools.differences(tool(**preset('Alu')), tool(diameter=0.25, **preset('Steel', 'Brass')))
    assert [l['after'] for l in lines if 'preset' in l['key']] == ['cutting presets differ']


def test_items_sharing_a_key_are_not_paired_by_it():
    twins = [{'n': 'a'}, {'n': 'a'}]
    assert matching.pair_up(twins, [{'n': 'a'}], [lambda i: i['n']]) == []


def test_moved_finds_the_fewest():
    assert matching.moved([1, 2, 3, 0]) == {3}
    assert matching.moved([0, 1, 2]) == set()


def test_linked_part_names_lose_only_their_version():
    assert unversioned('Vise v3:1+Jaw v12:2') == 'Vise:1+Jaw:2'
    assert unversioned('Bracket v7') == 'Bracket'
    assert unversioned('Lever valve') == 'Lever valve'


def test_type_names_read_as_words():
    assert words('RectangularPatternFeature') == 'Rectangular pattern feature'


# --- versions and the whole run ------------------------------------------------------

def test_the_last_version_by_someone_else_is_suggested():
    files: list = []
    for number, who in ((1, 'Programmer'), (2, 'Programmer'), (3, 'Me'), (4, 'Me')):
        f.DataFile(number, files, who)
    listed = versions.numbered(files[3], 'Me')
    assert [(v['version'], v['suggested']) for v in listed] == [(3, False), (2, True), (1, False)]


def test_a_time_from_history_becomes_the_end_of_that_second_in_utc():
    local = datetime.datetime(2026, 1, 31, 2, 5, 9,
                              tzinfo=datetime.timezone(datetime.timedelta(hours=-6)))
    assert versions.utc_stamp(local) == '2026-01-31T08:05:09.999Z'
    assert versions.date_text(local) == 'Jan 31, 2026, 2:05:09 AM'


class Viewport:
    camera = property(lambda self: types.SimpleNamespace(setExtents=lambda w, h: None),
                      lambda self, camera: None)

    def refresh(self):
        pass

    def saveAsImageFile(self, path, width, height):
        Path(path).write_bytes(b'png')
        return True


def make_app(old, now, documents=None, front=None):
    spaces = {n: types.SimpleNamespace(activate=lambda: None)
              for n in ('CAMEnvironment', 'FusionSolidEnvironment')}
    for doc in (old, now):
        doc.activate = lambda: None
    return types.SimpleNamespace(
        documents=documents or f.Documents([now], {old.dataFile.versionNumber: old}),
        activeDocument=front or now,
        activeViewport=Viewport(),
        userInterface=types.SimpleNamespace(
            activeWorkspace=types.SimpleNamespace(id='CAMEnvironment'),
            workspaces=types.SimpleNamespace(itemById=spaces.get)))


def finish(app, source):
    run = Comparing(app, source)
    while run.step(app):
        pass
    return run


# Version 2 of the samples, as History shows it: two seconds after Fusion's own time.
SAVED = datetime.datetime(2026, 1, 31, 2, 5, 9)
AT = {'kind': 'time', 'time': SAVED.isoformat(), 'who': 'Programmer'}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'data_dir', lambda: tmp_path)
    return tmp_path


def documents():
    files = history()
    old = f.Document(files[1], [f.setup(1, 'S', [adaptive(10, 'A')])],
                     bodies=[f.body('Body1', (0, 0, 0, 5, 5, 2))])
    now = f.Document(files[2], [f.setup(1, 'S', [adaptive(10, 'A', stepdown=0.25)])],
                     bodies=[f.body('Body1', (0, 0, 0, 5, 5, 2))])
    return old, now


def test_a_whole_run_at_a_time_from_history(home):
    old, now = documents()
    app = make_app(old, now)
    run = finish(app, AT)
    assert run.comparison['counts']['operationsChanged'] == 1
    assert run.comparison['before']['saved_on'] == versions.date_text(SAVED)
    assert run.comparison['before']['saved_by'] == 'Programmer'
    assert run.comparison['after']['saved_on'] == 'Feb 1, 2026, 2:05:07 AM'
    # Sketches are hidden for the pictures, never in the user's own document.
    assert old.root.isSketchFolderLightBulbOn is False
    assert now.root.isSketchFolderLightBulbOn is True
    assert old.closed_with is False      # closed, and never saved
    assert now.closed_with is None       # the user's own document stays open
    [pair] = run.result_pictures()
    assert Path(pair['before']).exists() and Path(pair['after']).exists()
    log = (home / 'last-run.txt').read_text(encoding='utf-8')
    assert 'operation ids in both: 1, only older: 0' in log


def test_hiding_sketches_leaves_linked_designs_alone(home):
    old, now = documents()
    # The user has the vise open too; the older version is linked to the same one.
    vise = f.Document(f.DataFile(1, []), [])
    old = f.Document(old.dataFile, [f.setup(1, 'S', [adaptive(10, 'A')])],
                     bodies=[f.body('Body1', (0, 0, 0, 5, 5, 2))], linked=[vise.root])
    finish(make_app(old, now), AT)
    assert old.root.isSketchFolderLightBulbOn is False
    assert vise.root.isSketchFolderLightBulbOn is True


def test_an_older_one_the_user_opened_is_used_and_left_open(home):
    old, now = documents()
    # They just opened the older one, so that is the one in front.
    app = make_app(old, now, f.Documents([now, old], {}), front=old)
    run = finish(app, {'kind': 'open'})
    assert old.root.isSketchFolderLightBulbOn is True
    [entry] = [e for s in run.comparison['sections'] for e in s['entries']]
    assert (entry['changes'][0]['before'], entry['changes'][0]['after']) == ('0.5 in', '0.25 in')
    assert old.closed_with is None and now.closed_with is None


def test_notes_are_found_however_the_older_one_was_opened(home):
    old, now = documents()
    first = finish(make_app(old, now), AT)
    second = finish(make_app(old, now), {'kind': 'version', 'version': 2})
    assert first.comparison['base'] == second.comparison['base']


def test_getting_the_same_state_twice_is_pointed_out(home):
    old, now = documents()
    same = f.Document(old.dataFile, [f.setup(1, 'S', [adaptive(10, 'A', stepdown=0.25)])],
                      bodies=[f.body('Body1', (0, 0, 0, 5, 5, 2))])
    run = finish(make_app(same, now), AT)
    assert run.comparison['warnings'][0].startswith('Both versions hold the same program.')


def test_fusion_handing_back_the_users_own_document_is_refused(home):
    old, now = documents()
    class Same(f.Documents):
        def openUsingContext(self, data_file, context, visible):
            return now
    app = make_app(old, now, Same([now], {}))
    with pytest.raises(versions.CannotCompare, match='did not open the older version'):
        Comparing(app, AT).step(app)
    assert now.closed_with is None


def test_a_time_between_saves_opens_the_one_before_and_says_which(home):
    old, now = documents()
    later = (SAVED + datetime.timedelta(hours=5)).isoformat()
    run = finish(make_app(old, now), {**AT, 'time': later})
    assert run.comparison['before']['saved_on'] == versions.date_text(
        SAVED - datetime.timedelta(seconds=2))


@pytest.mark.parametrize('days, message', [(-9, 'lists no version saved by'),
                                           (9, 'already saved by that time')])
def test_a_time_without_an_older_version_is_refused(home, days, message):
    old, now = documents()
    when = (SAVED + datetime.timedelta(days=days)).isoformat()
    with pytest.raises(versions.CannotCompare, match=message):
        Comparing(make_app(old, now), {**AT, 'time': when}).step(make_app(old, now))
    assert now.closed_with is None


def test_fusion_opening_the_wrong_number_is_refused(home):
    old, now = documents()
    wrong = f.Document(now.dataFile, [])
    app = make_app(old, now, f.Documents([now], {2: wrong}))
    with pytest.raises(versions.CannotCompare, match='opened version 3 instead of version 2'):
        Comparing(app, {'kind': 'version', 'version': 2}).step(app)
    assert wrong.closed_with is False and now.closed_with is None


def test_failed_pictures_do_not_stop_the_report(home, monkeypatch):
    def refuse(*args):
        raise RuntimeError('no view')
    monkeypatch.setattr(pictures, 'take', refuse)
    old, now = documents()
    run = finish(make_app(old, now), AT)
    assert run.result_pictures() == []
    assert any('did not give every picture' in w for w in run.comparison['warnings'])
    assert old.closed_with is False


# --- pictures plan ------------------------------------------------------------------

def _side(**boxes):
    return {'design': {'bodies': [{'key': k, 'box': b, 'visible': True} for k, b in boxes.items()]}}


def test_both_sides_share_one_camera_and_only_smaller_changed_bodies_get_their_own():
    before = _side(plate=[0, 0, 0, 10, 10, 1], pin=[1, 1, 1, 2, 2, 2])
    after = _side(plate=[0, 0, 0, 10, 10, 1], pin=[1, 1, 1, 2, 2, 4])
    comparison = {'sections': [{'id': 'bodies', 'entries': [
        {'id': 'body:pin', 'title': 'Pin'}, {'id': 'body:plate', 'title': 'Plate'}]}]}
    plan = views.plan(before, after, comparison)
    assert [p['title'] for p in plan] == ['Whole part', 'Pin']
    assert plan[1]['camera']['target'] == [1.5, 1.5, 2.5]


def test_the_whole_part_is_what_the_setups_machine_not_the_fixture():
    side = _side(pallet=[-50, -50, -50, 50, 50, 0], vise=[-5, -5, 0, 5, 5, 4])
    side['setups'] = [{'part': [0, 0, 4, 2, 2, 5]}]
    comparison = {'sections': [{'id': 'bodies', 'entries': [{'id': 'body:vise', 'title': 'Vise'}]}]}
    plan = views.plan(side, side, comparison)
    assert plan[0]['camera']['target'] == [1, 1, 4.5]
    assert [p['title'] for p in plan] == ['Whole part', 'Vise']


# --- notes, names, report -----------------------------------------------------------

COMPARISON = {
    'job': 'Bracket <A/B>', 'warnings': [], 'repeated': [],
    'base': 'abc',
    'before': {'id': 'x', 'label': 'Older version', 'saved_by': 'P', 'saved_on': ''},
    'after': {'id': 'x', 'label': 'Your version', 'saved_by': 'M', 'saved_on': '', 'unsaved': True},
    'counts': dict(operationsChanged=1, operationsFollowed=0, operationsAdded=0,
                   operationsRemoved=0, tools=0, cad=0),
    'sections': [{'id': 's', 'kind': 'setup', 'title': 'Op 10', 'entries': [{
        'id': 'op:1', 'title': 'Rough', 'kind': 'changed', 'detail': 'T7',
        'changes': [{'id': 'op:1/f', 'key': 'f', 'label': 'Feed', 'before': '100', 'after': '80'}],
        'follows': []}]}],
}


def test_notes_are_kept_for_the_next_time(home):
    first = State()
    actions.show_comparison(first, COMPARISON, [])
    actions.set_note(first, 'op:1/f', ' chatter ')
    again = State()
    actions.show_comparison(again, COMPARISON, [])
    assert again.notes == {'op:1/f': {'text': 'chatter'}}
    actions.set_note(again, 'op:1/f', '')
    assert again.notes == {}


def test_report_name_is_one_windows_accepts():
    assert actions.report_name(COMPARISON, datetime.date(2026, 1, 31)) == (
        'Bracket -A-B- changes 2026-01-31.pdf')


def test_report_escapes_names_and_carries_notes():
    page = report.build(COMPARISON, {'op:1/f': {'text': 'a < b'}}, [])
    assert 'Bracket &lt;A/B&gt;' in page and '<A/B>' not in page
    assert '<b>Why:</b> a &lt; b' in page
    assert 'Current version plus unsaved edits' in page


def test_leaving_out_the_only_edit_leaves_out_its_operation():
    page = report.build(COMPARISON, {'op:1/f': {'hidden': True}}, [])
    assert 'Rough' not in page


def test_a_failed_browser_is_reported_not_raised(tmp_path):
    page = tmp_path / 'p.html'
    page.write_text('x')
    assert pdf.print_page(tmp_path / 'missing.exe', page, tmp_path / 'out.pdf') is False


def test_a_pdf_that_edge_finishes_after_returning_counts(tmp_path, monkeypatch):
    target = tmp_path / 'out.pdf'
    page = tmp_path / 'page.html'
    page.write_text('x')
    monkeypatch.setattr(pdf.subprocess, 'run',
                        lambda *a, **k: types.SimpleNamespace(returncode=0))
    writes = iter([b'%PDF half', b'%PDF whole %%EOF\n'])
    monkeypatch.setattr(pdf.time, 'sleep', lambda s: target.write_bytes(next(writes)))
    assert pdf.print_page(tmp_path / 'edge.exe', page, target) is True


def test_surface_speed_reads_as_a_speed():
    setting = {'v': 60960.0, 'k': values.SURFACE_SPEED, 'e': '200 ft/min'}
    assert values.text(setting, 'in', None) == '200 ft/min'
    assert values.text(setting, 'mm', None) == '61 m/min'


def test_a_height_setting_names_its_height():
    from camchanges_lib import read_cam
    from camchanges_lib.guarded import Reader
    item = f.operation(1, 'A', [f.parameter('topHeight_offset', 'Offset', '1 in', 2.54, 1),
                                f.parameter('tool_surfaceSpeed', 'Surface Speed',
                                            '200 ft/min', 60960.0, 1)])
    found = read_cam._settings(Reader(), item, 'adaptive', {})
    assert found['topHeight_offset']['t'] == 'Top height: Offset'
    assert found['tool_surfaceSpeed']['k'] == values.SURFACE_SPEED


def test_a_tip_diameter_fusion_fills_in_later_is_no_change():
    before, after = tool(), tool()
    after['geometry']['tip-diameter'] = 0.5
    assert tools.differences(before, after) == []
    assert len(tools.differences({**before, 'type': 'chamfer mill'},
                                 {**after, 'type': 'chamfer mill'})) == 1


def test_copies_in_the_same_place_share_one_picture():
    side = _side(Whole=[0, 0, 0, 10, 10, 10], One=[0, 0, 0, 1, 1, 1], Two=[0, 0, 0, 1, 1, 1])
    entries = [{'id': 'body:One', 'title': 'One'}, {'id': 'body:Two', 'title': 'Two'}]
    plan = views.plan(side, side, {'sections': [{'id': 'bodies', 'entries': entries}]})
    assert [p['title'] for p in plan] == ['Whole part', 'One']
