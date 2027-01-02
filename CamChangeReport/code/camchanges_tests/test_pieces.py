import datetime
import math
import types
from pathlib import Path

import pytest

from camchanges_commands.commandPalette import actions
from camchanges_commands.commandPalette.comparing import Comparing
from camchanges_commands.commandPalette.state import State
from camchanges_lib import drawings, matching, pdf, pictures, read_cam, report, store, tools, values, versions, views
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

def test_the_list_names_nobody_because_fusion_names_the_last_person_for_all():
    files: list = []
    for number in (1, 2, 3, 4):
        f.DataFile(number, files, 'Last one to save')
    listed = versions.numbered(files[3])
    assert [v['version'] for v in listed] == [3, 2, 1] and 'Last one to save' not in str(listed)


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

    def __init__(self, documents):
        self._documents = documents

    def saveAsImageFileWithOptions(self, options):
        """The picture is which operations show in the document opened last."""
        shown = [o.name for o in self._documents._items[-1].operations if o.isLightBulbOn]
        Path(options.filename).write_text(f'png {shown}')
        return True


def make_app(old, now, documents=None, front=None):
    documents = documents or f.Documents([now], {old.dataFile.versionNumber: old,
                                                 now.dataFile.versionNumber: now})
    checkbox = types.SimpleNamespace(isChecked=True)
    spaces = {n: types.SimpleNamespace(activate=lambda: None)
              for n in ('CAMEnvironment', 'FusionSolidEnvironment')}
    return types.SimpleNamespace(
        documents=documents, checkbox=checkbox,
        activeDocument=front or now,
        activeViewport=Viewport(documents),
        userInterface=types.SimpleNamespace(
            activeWorkspace=types.SimpleNamespace(id='CAMEnvironment'),
            activeSelections=types.SimpleNamespace(clear=lambda: None),
            commandDefinitions=types.SimpleNamespace(
                itemById=lambda id_: types.SimpleNamespace(controlDefinition=checkbox)),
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
    monkeypatch.setattr(pictures.time, 'sleep', lambda seconds: None)
    return tmp_path


def documents():
    files = history()
    old = f.Document(files[1], [f.setup(1, 'S', [adaptive(10, 'A')])],
                     bodies=[f.body('Body1', (0, 0, 0, 5, 5, 2))])
    now = f.Document(files[2], [f.setup(1, 'S', [adaptive(10, 'A', stepdown=0.25)])],
                     bodies=[f.body('Body1', (0, 0, 0, 5, 5, 2), volume=11)])
    return old, now


def test_a_whole_run_at_a_time_from_history(home):
    old, now = documents()
    app = make_app(old, now)
    run = finish(app, AT)
    assert run.comparison['counts']['operationsChanged'] == 1
    assert run.comparison['before']['saved_on'] == versions.date_text(SAVED)
    assert run.comparison['before']['saved_by'] == 'Programmer'
    assert run.comparison['after']['saved_on'] == 'Feb 1, 2026, 2:05:07 AM'
    # Display is changed for the pictures, never in the user's own document.
    assert old.root.isSketchFolderLightBulbOn is False
    assert now.root.isSketchFolderLightBulbOn is True
    assert [o.isLightBulbOn for o in now.operations] == [True]
    assert app.checkbox.isChecked is True
    copy = app.documents._items[-1]
    assert copy not in (old, now) and copy.closed_with is False
    assert old.closed_with is False      # closed, and never saved
    assert now.closed_with is None       # the user's own document stays open
    assert {id_: Path(shot['path']).read_text() for id_, shot in run.result_pictures().items()} == {
        'cad|before': 'png []', 'cad|now': 'png []',
        'area:rough:10|now|0': "png ['A']"}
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
    app = make_app(old, now, f.Documents([now, old], {2: old, 3: now}), front=old)
    run = finish(app, {'kind': 'open'})
    assert all(shot['path'] for shot in run.result_pictures().values())   # taken in copies
    assert old.root.isSketchFolderLightBulbOn is True
    [entry] = [e for s in run.comparison['sections'] if s['kind'] == 'setup' for e in s['entries']]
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
    assert not any(shot['path'] for shot in run.result_pictures().values())
    assert any('did not give every picture' in w for w in run.comparison['warnings'])
    assert old.closed_with is False


# --- pictures plan ------------------------------------------------------------------

def _step(id_, box, axis=(0, 0, 1), state='valid', **more):
    return {'method': 'Contour', 'tool': '1/2 in flat', 'figures': 'F100', 'times': 1, 'sides': ['+Z'], 'cutters': ['T1'],
            'paths': [{'id': id_, 'setup': 'Setup1', 'axis': list(axis), 'state': state, 'boxes': [box]}], **more}


def _plan(*areas, part=(), **setup):
    side = {'design': {'bodies': []}, 'setups': [{'part': [0, 0, 0, 10, 10, 2], **setup}]}
    return views.plan(side, side, {'summary': {'cad': {'part': part}, 'areas': areas}})


def test_each_step_is_a_picture_from_one_camera_around_what_either_version_cuts():
    area = an_area(kind='local', group='finish', before=[_step('1', [1, 1, 0, 2, 2, 1])],
                   now=[_step('2', [1, 1, 0, 6, 2, 1]), _step('3', [1, 1, 0, 2, 2, 1])])
    *whole, one, two, three = _plan(area, part=['Part'])
    assert [(s['id'], s['toolpaths'], s['camera']['target']) for s in whole] == [
        ('cad|before', False, [5, 5, 1]), ('cad|now', False, [5, 5, 1])]
    assert [(s['id'], s['side'], s['operations']) for s in (one, two, three)] == [
        ('area:rough:1|before|0', 'before', ['1']), ('area:rough:1|now|0', 'after', ['2']),
        ('area:rough:1|now|1', 'after', ['3'])]
    assert one['camera'] == two['camera'] == three['camera'] and one['camera']['target'] == [3.5, 1.5, 0.5]
    eye = [e - t for e, t in zip(one['camera']['eye'], one['camera']['target'])]
    assert eye[2] > 2 * abs(eye[0]) and eye[2] > 2 * abs(eye[1])   # from the tool's side


def test_a_toolpath_out_of_date_gives_words_instead_of_an_old_picture():
    box = [1, 1, 0, 2, 2, 1]
    [old] = _plan(an_area(before=[_step('1', box)], now=[_step('2', box, state='out of date')]))
    assert old['operations'] == []
    page = report.build(COMPARISON, {}, {old['id']: {'path': '', 'missing': old['missing'], 'marks': []}})
    assert 'toolpath out of date or missing' in page


def test_a_job_with_very_many_steps_takes_whole_areas_only():
    areas_ = [an_area(id=f'area:local:{n}', before=[], now=[_step(str(n), [1, 1, 0, 2, 2, 1])] * 5) for n in range(20)]
    shots = _plan(*areas_)
    assert len(shots) == 45 and len({s['id'].split('|')[0] for s in shots}) == 9


def test_holes_are_shown_on_one_picture_of_the_part_where_they_are():
    hole = an_area(kind='hole', group='hole', before=[_step('1', [1, 1, 0, 2, 2, 2])],
                   now=[_step('2', [1, 1, 0, 2, 2, 2]), _step('3', [1, 1, 0, 2, 2, 2])])
    middle = an_area(id='area:hole:9', kind='hole', group='hole', before=[], now=[_step('9', [4, 4, 0, 6, 6, 2])])
    [shot] = _plan(hole, middle)
    assert (shot['side'], shot['toolpaths'], shot['seen']) == ('after', False, '+Z')
    corner, center = shot['marks']   # one mark for a place, however many steps cut it
    assert center['area'] == 'area:hole:9'
    assert corner['x'] < 0.5 < corner['y']   # left and below, as the hole is in the part
    # On the end that the tool goes in, not the middle of the hole's depth.
    assert (center['x'], center['y']) == views._seen(shot['camera'], [5, 5, 2])
    assert (center['beside'], shot['lines']) == (False, [])


def test_a_hole_beside_the_part_is_shown_in_the_stock_around_it():
    hole = an_area(kind='hole', group='hole', before=[], now=[_step('1', [-3, 1, 0, -2, 2, 2])])
    [shot] = _plan(hole, stock=[-4, 0, 0, 10, 10, 2])
    assert shot['marks'][0]['beside'] is True and len(shot['lines']) == 12
    ends = [v for line in shot['lines'] for v in line]
    assert 0 < min(ends) and max(ends) < 1   # all of the stock is in the picture
    assert _plan(hole)[0]['lines'] == []     # nothing to draw when no body was picked as stock


def test_a_small_feature_inside_the_part_is_cut_open():
    def shot(box):
        return _plan(an_area(kind='local', group='finish', before=[], now=[_step('1', box)]))[0]
    cut = shot([4, 4, 1, 6, 6, 2])['cut']
    assert (cut['at'], cut['axis'], cut['camera']['up']) == ([5, 5, 1.5], [0, 0, 1], [0, 0, 1])
    # Looked at from the side that is taken away.
    assert (cut['camera']['eye'][1] - 5) * cut['normal'][1] > 5 * abs(cut['camera']['eye'][0] - 5)
    assert shot([0, 4, 1, 2, 6, 2])['cut'] is None      # open at the edge of the part
    assert shot([1, 1, 1, 9, 9, 2])['cut'] is None      # big enough as it is


def test_a_part_that_cannot_be_cut_is_shown_whole():
    light, copy = types.SimpleNamespace(isLightBulbOn=True), object()
    own = types.SimpleNamespace(parentDesign=types.SimpleNamespace(parentDocument=copy))
    opened = pictures._Opened(copy, [(types.SimpleNamespace(parentComponent=own), light)])
    cut = views._cut(an_area(group='finish', before=[], now=[_step('1', [4, 4, 1, 6, 6, 2])]),
                     [4, 4, 1, 6, 6, 2], [0, 0, 0, 10, 10, 2])
    assert opened.show(cut) is False and light.isLightBulbOn is True
    assert opened.show(None) is True


def test_many_holes_get_one_number_for_each_area():
    marks = [{'area': a, 'x': .1 + n / 30, 'y': y, 'r': .02} for a, y in (('a', .2), ('b', .8)) for n in range(20)]
    svg = report._marks(marks, {'a': 7, 'b': 8})
    assert (svg.count('#c0261c" stroke-width="2.5"'), svg.count('>7</text>'), svg.count('>8</text>')) == (40, 1, 1)
    assert report._marks(marks[:5], {'a': 7}).count('>7</text>') == 5


def test_small_edge_cuts_get_a_ring():
    area = an_area(kind='edge', group='edge', before=[], now=[
        _step('1', [0, 0, 0, 10, 10, 1]), _step('2', [4, 4, 0, 5, 5, 1])])
    outline, small = _plan(area)
    assert outline['marks'] == [] and len(small['marks']) == 1
    page = report.build(COMPARISON, {}, {})
    assert report._rings(small['marks']).count('<circle') == 1 and '<circle' not in page


def test_a_part_inside_an_occurrence_stays_visible():
    # As in Fusion: the path in a setup starts with names the root does not have.
    part = f.body('Part', (0, 0, 0, 1, 1, 1))
    holder, vise = (types.SimpleNamespace(name=n, isLightBulbOn=True) for n in ('Part:1', 'Vise:1'))
    inside = types.SimpleNamespace(id='own', bRepBodies=f.Collection([part]))
    model = types.SimpleNamespace(objectType='adsk::fusion::Occurrence', component=inside,
                                  fullPathName='CAM Component:1+Job v2:1+Part:1')
    doc = f.Document(f.DataFile(1, []), [f.setup(1, 'S', [adaptive(10, 'A')], models=[model])],
                     occurrences=[holder, vise])
    inside.parentDesign, part.parentComponent = doc.root.parentDesign, inside
    pictures._show_only_the_part(types.SimpleNamespace(materialLibraries=None), doc,
                                 doc.products.itemByProductType('CAMProductType'))
    assert (holder.isLightBulbOn, vise.isLightBulbOn, part.isLightBulbOn) == (True, False, True)
    assert part.isSelectable is False


def test_a_picture_fusion_did_not_redraw_is_left_out(monkeypatch, tmp_path):
    monkeypatch.setattr(pictures, '_WAIT_S', 0.3)
    stuck = types.SimpleNamespace(saveAsImageFileWithOptions=lambda options: bool(
        Path(options.filename).write_text('png of something else')))
    [operation] = [adaptive(10, 'A')]
    assert pictures._draw(stuck, pictures._Bulbs([operation]), ['10'], tmp_path / 'p.png') is False


def test_only_the_part_is_shown_and_linked_designs_are_left_alone():
    part, stock = f.body('Part', (0, 0, 0, 1, 1, 1)), f.body('Stock', (0, 0, 0, 2, 2, 1))
    vise = types.SimpleNamespace(name='Vise:1', isLightBulbOn=True)
    jaw = f.body('Jaw', (0, 0, 0, 1, 1, 1))
    linked = f.Document(f.DataFile(1, []), [], bodies=[jaw])
    doc = f.Document(f.DataFile(1, []), [f.setup(1, 'S', [adaptive(10, 'A')], models=[part, jaw])],
                     bodies=[part, stock], occurrences=[vise], linked=[linked.root])
    part.parentComponent, jaw.parentComponent = doc.root, linked.root
    part.assemblyContext = jaw.assemblyContext = None
    light = object()
    library = types.SimpleNamespace(appearances=types.SimpleNamespace(itemByName=lambda name: light))
    app = types.SimpleNamespace(materialLibraries=types.SimpleNamespace(itemByName=lambda name: library))
    pictures._show_only_the_part(app, doc, doc.products.itemByProductType('CAMProductType'))
    assert (part.isLightBulbOn, stock.isLightBulbOn, vise.isLightBulbOn) == (True, False, False)
    assert part.appearance is light and not hasattr(jaw, 'appearance')


# --- drawings of holes ---------------------------------------------------------------

def _made(method, tool, hole):
    return {'method': method, 'tool': tool, 'hole': hole, 'radius': 0, 'tip': None}


def test_a_trimmed_toolpath_is_switched_with_what_fusion_keeps_below_it():
    made, trim, sub, other = (adaptive(n, 'A') for n in (4, 59, 60, 5))
    made.parent, trim.parent, sub.parent = f.setup(2, 'S', []), made, trim
    trim.isLightBulbOn = False
    trim.strategy = 'toolpath_trim'   # switched on it would draw its box
    bulbs = pictures._Bulbs([made, trim, sub, other])
    assert sorted(bulbs.groups) == ['4', '5']
    bulbs.switch(['4'], True)
    assert [o.isLightBulbOn for o in (made, trim, sub, other)] == [True, False, True, False]


def test_a_hole_is_drawn_as_wide_as_each_step_leaves_it():
    found = [_made('Spot', 6.35, None), _made('Drill', 2.0, 2.0), _made('Bore', 1.5875, 4.0)]
    spot, drill, bore = drawings.steps(found, drawings.widest(found))
    assert 'spot</text>' in spot
    assert 'Ø 2 mm (0.079 in)' in drill and 'width="37.0"' in drill   # half of the bore
    assert 'width="74.0"' in bore and 'width="37.0"' in bore          # what was there, and what is new


def test_a_wide_step_before_a_narrow_one_does_not_go_through():
    wide = {**_made('Contour', 3, 8.0), 'both': True}
    first, rest = drawings.steps([wide, _made('Contour', 3, 6.0)], 8.0)
    assert 'both ends</text>' in first and 'the rest</text>' in rest
    [top] = drawings.steps([{**wide, 'both': False}, _made('Drill', 6, 6.0)], 8.0)[:1]
    assert 'not through</text>' in top


def test_a_drilled_hole_says_whether_it_goes_through():
    drill = _made('Drill', 5, 5.0)
    assert 'not through</text>' in drawings.steps([{**drill, 'partWay': True}], 5.0)[0]
    assert '(0.197 in), through</text>' in drawings.steps([{**drill, 'through': True}], 5.0)[0]
    assert 'through' not in drawings.steps([drill], 5.0)[0]


def test_a_hole_whose_size_is_not_known_says_so():
    [svg] = drawings.steps([_made('Contour', 6.35, None)], 6.35)
    assert 'hole size not known' in svg


# --- notes, names, report -----------------------------------------------------------

def an_area(**more):
    step = {'method': 'Rough', 'tool': '1/2 in bull', 'figures': 'F100', 'times': 1, 'sides': [], 'paths': [], 'cutters': ['T1']}
    return {'id': 'area:rough:1', 'title': 'Roughing', 'kind': 'rough', 'group': 'rough', 'status': 'changed',
            'sure': True, 'before': [step], 'now': [{**step, 'figures': 'F80'}], 'also': [],
            'edits': 1, 'switched': '', 'names': ['Rough <1>'],
            'paths': {'before': [], 'after': []}, 'timeBefore': 60, 'timeNow': 90,
            'facts': {w: {'cutters': [], 'numbered': [], 'sizes': {}, 'methods': [], 'steps': 1, 'drillSpeed': None,
                          'setups': []} for w in ('before', 'now')}, **more}


def comparison_of(*areas, **more):
    return {
        'job': 'Bracket <A/B>', 'warnings': [], 'base': 'abc',
        'before': {'id': 'x', 'label': 'Older version', 'saved_by': 'P', 'saved_on': ''},
        'after': {'id': 'x', 'label': 'Your version', 'saved_by': 'M', 'saved_on': '', 'unsaved': True},
        'summary': {
            'unit': 'in', 'facts': dict(operations=[1, 1], tools=[1, 1], setups=[1, 1], time=[60, 90]),
            'setup': [], 'areas': list(areas), 'check': [], 'renamed': [], 'order': [], 'axes': '', 'tools': {'now': [], 'gone': []},
            'cad': dict(known=True, part=[], other=[], dimensions=[], features={}, reshaped=0),
            'edits': 1, 'edited': 1, **more},
    }


COMPARISON = comparison_of(an_area())


def test_notes_are_kept_for_the_next_time(home):
    first = State()
    actions.show_comparison(first, COMPARISON, {})
    actions.set_note(first, 'area:rough:1', ' chatter ')
    again = State()
    actions.show_comparison(again, COMPARISON, {})
    assert again.notes == {'area:rough:1': {'text': 'chatter'}}
    actions.set_note(again, 'area:rough:1', '')
    assert again.notes == {}


def test_notes_survive_an_update_that_reads_more(home):
    first = State()
    actions.show_comparison(first, COMPARISON, {})
    actions.set_note(first, 'area:rough:1', 'chatter')
    again = State()
    actions.show_comparison(again, {**COMPARISON, 'base': 'read-differently'}, {})
    assert again.notes == {'area:rough:1': {'text': 'chatter'}}


def test_report_name_is_one_windows_accepts():
    assert actions.report_name(COMPARISON, datetime.date(2026, 1, 31)) == (
        'Bracket -A-B- changes 2026-01-31.pdf')


def test_report_escapes_names_and_carries_notes():
    page = report.build(COMPARISON, {'area:rough:1': {'text': 'a < b'}, 'general': {'text': 'x & y'}}, {})
    assert 'Bracket &lt;A/B&gt;' in page and '<A/B>' not in page
    assert '<b>Why:</b> a &lt; b' in page
    assert '“Rough &lt;1&gt;”' in page and '<b>From the shop:</b> x &amp; y' in page
    assert 'M, plus unsaved edits' in page


def test_an_area_left_out_is_not_in_the_report():
    page = report.build(COMPARISON, {'area:rough:1': {'hidden': True}}, {})
    assert 'Rough' not in page.split('</style>')[1]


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


def test_pages_are_counted_from_the_pdf(tmp_path):
    target = tmp_path / 'a.pdf'
    target.write_bytes(b'<</Type /Pages /Count 2>> <</Type /Page\n/Parent 1 0 R>> <</Type/Page>>')
    assert pdf.pages(target) == 2


# --- where an operation cuts, as Fusion tells it ---------------------------------------

def _hole_face(owner, x, radius=0.1, depth=1.0, outward=-1):
    point = types.SimpleNamespace(x=x + radius, y=0.0, z=0.0)
    way = types.SimpleNamespace(x=0.0, y=0.0, z=1.0, isParallelTo=lambda other: True)
    face = f.Thing(
        'adsk::fusion::BRepFace', pointOnFace=point, body=owner,
        geometry=f.Thing('adsk::core::Cylinder', radius=radius, axis=way,
                         origin=types.SimpleNamespace(x=x, y=0.0, z=0.0)),
        boundingBox=f.box(x - radius, -radius, 0, x + radius, radius, depth),
        evaluator=types.SimpleNamespace(getNormalAtPoint=lambda p: (
            True, types.SimpleNamespace(x=float(outward), y=0.0, z=0.0))))
    owner.faces._items.append(face)
    return face


@pytest.mark.parametrize('settings, expected', [
    ({'selectSameDiameter': True}, [2, 6]),
    ({'selectSameDiameter': True, 'selectSameDepth': True}, [2]),
    ({'selectSameDiameter': False}, []),
])
def test_holes_that_fusion_adds_to_the_picked_one_are_read(settings, expected):
    owner = types.SimpleNamespace(faces=f.Collection([]))
    picked = _hole_face(owner, 0)
    _hole_face(owner, 0)                       # the other half of the picked hole
    _hole_face(owner, 2)
    _hole_face(owner, 4, outward=1)            # a pin
    _hole_face(owner, 6, depth=3.0)
    _hole_face(owner, 8, radius=0.2)
    byName = {n: f.parameter(n, n, '', v) for n, v in settings.items()}
    item = types.SimpleNamespace(parameters=types.SimpleNamespace(itemByName=byName.get))
    found = read_cam._alike_holes(item, [picked])
    assert [round((b[0] + b[3]) / 2, 3) for b in found] == expected


def _oriented(picked, flip=False, own=True):
    held = {'overrideToolView': own, 'view_orientation_mode': 'axesZX',
            'view_orientation_axisZ': picked, 'view_orientation_flipZ': flip}
    values_ = {k: types.SimpleNamespace(value=types.SimpleNamespace(value=v)) for k, v in held.items()}
    return types.SimpleNamespace(parameters=types.SimpleNamespace(itemByName=values_.get))


def test_the_tool_comes_from_where_the_picked_face_looks():
    normal = types.SimpleNamespace(x=0.0, y=-1.0, z=0.0)
    face = f.Thing('adsk::fusion::BRepFace', pointOnFace=None,
                   evaluator=types.SimpleNamespace(getNormalAtPoint=lambda p: (True, normal)))
    assert read_cam._axis(_oriented([face])) == [0, -1, 0]
    assert read_cam._axis(_oriented([face], flip=True)) == [0, 1, 0]
    assert read_cam._axis(_oriented([])) == 'setup'
    assert read_cam._axis(_oriented([face], own=False)) == 'setup'
    # An edge does not say which of its two ways is up, so nothing is claimed.
    assert read_cam._axis(_oriented([f.Thing('adsk::fusion::BRepEdge')])) is None


def test_a_sketch_curve_is_placed_in_the_model_not_in_its_sketch():
    points = [types.SimpleNamespace(x=x, y=7.0, z=z) for x, z in ((1, 2), (3, -4))]
    evaluator = types.SimpleNamespace(getParameterExtents=lambda: (True, 0, 1),
                                      getStrokes=lambda a, b, tolerance: (True, points))
    curve = f.Thing('adsk::fusion::SketchArc', parentSketch=object(), boundingBox=f.box(0, 0, 0, 0, 0, 0),
                    worldGeometry=types.SimpleNamespace(evaluator=evaluator))
    assert read_cam._place(curve)['box'] == [1, 7, -4, 3, 7, 2]
