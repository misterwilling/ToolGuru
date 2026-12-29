"""From fake Fusion documents through the readers to the comparison."""

import pytest

from camchanges_lib import compare, versions
from camchanges_tests import fake_fusion as f
from camchanges_tests.samples import IN, adaptive, history, tool


def read(doc, which):
    return versions.fingerprint(doc, versions.describe(doc), which)


def run(old_setups, new_setups, old=None, new=None):
    files = history()
    before = read(f.Document(files[1], old_setups, **(old or {})), 'older')
    after = read(f.Document(files[2], new_setups, **(new or {})), 'current')
    return compare.compare(before, after)


def one_setup(*operations, **more):
    return [f.setup(1, 'Op 10', operations, **more)]


def entries(result, section=None):
    return [e for s in result['sections'] if section in (None, s['id']) for e in s['entries']]


def lines(entry, group='changes'):
    return {l['label']: (l['before'], l['after']) for l in entry[group]}


def test_reading_the_same_program_twice_reports_nothing():
    build = lambda: one_setup(adaptive(10, 'Rough', time=61.0), adaptive(11, 'Rough 2'))
    result = run(build(), build())
    assert result['sections'] == []
    assert result['warnings'] == ['The model has no feature history, so only its size and shape '
                                  'could be compared.']


def test_an_edited_setting_is_shown_in_the_documents_unit():
    result = run(one_setup(adaptive(10, 'Rough', stepdown=0.5, feed=100)),
                 one_setup(adaptive(10, 'Rough', stepdown=0.25, feed=80)))
    [entry] = entries(result)
    assert lines(entry) == {'Maximum Roughing Stepdown': ('0.5 in', '0.25 in'),
                            'Cutting Feedrate': ('100 in/min', '80 in/min')}
    assert result['counts']['operationsChanged'] == 1


def test_a_hidden_setting_is_left_out():
    result = run(one_setup(adaptive(10, 'Rough', stepdown=0.5)),
                 one_setup(adaptive(10, 'Rough', stepdown=0.25)))
    assert 'Hidden' not in lines(entries(result)[0])


def test_what_a_new_tool_moved_is_kept_apart_from_the_edit():
    result = run(one_setup(adaptive(10, 'Rough')),
                 one_setup(adaptive(10, 'Rough', the_tool=tool(12, 0.375))))
    [entry] = entries(result, 'setup:1')
    assert lines(entry) == {'Tool': ('T7 0.5 flat end mill', 'T12 0.375 flat end mill')}
    follows = lines(entry, 'follows')
    assert follows['Diameter'] == ('0.5 in', '0.375 in')
    assert follows['Optimal Load'] == ('0.05 in', '0.0375 in')   # no formula: nobody edited it


def test_an_edit_keeps_its_formula():
    load = lambda e, v: f.parameter('stepover', 'Stepover', e, v * IN, 1)
    result = run(one_setup(adaptive(10, 'Rough', extra=[load('0.4 * tool_diameter', 0.2)])),
                 one_setup(adaptive(10, 'Rough', extra=[load('0.1 in', 0.1)])))
    assert lines(entries(result)[0]) == {
        'Stepover': ('0.2 in  (formula: 0.4 * tool_diameter)', '0.1 in')}


def test_a_height_says_which_one_and_a_choice_reads_as_in_fusion():
    height = lambda mode, offset: [
        f.parameter('topHeight_mode', 'From', f"'{mode}'", mode),
        f.parameter('topHeight_offset', 'Offset', f'{offset} in', offset * IN, 1)]
    result = run(one_setup(adaptive(10, 'Rough', extra=height('from point', 0))),
                 one_setup(adaptive(10, 'Rough', extra=height('from top', 0.1))))
    assert lines(entries(result)[0]) == {
        'Top height: From': ('from point in words', 'from top in words'),
        'Top height: Offset': ('0 in', '0.1 in')}


def test_a_tool_change_is_told_once_with_the_operations_it_touches():
    long = tool(stickout=2.0)
    result = run(one_setup(adaptive(10, 'A'), adaptive(11, 'B')),
                 one_setup(adaptive(10, 'A', the_tool=long), adaptive(11, 'B', the_tool=long)))
    [entry] = entries(result, 'tools')
    assert entry['detail'] == 'Used in: A, B'
    assert lines(entry) == {'Stickout (length below holder)': ('1.5 in', '2 in')}


def test_a_new_copy_of_the_same_tool_is_no_change():
    result = run(one_setup(adaptive(10, 'A')),
                 one_setup(adaptive(10, 'A', the_tool={**tool(), 'guid': 'another'})))
    assert result['sections'] == []


def test_operations_are_followed_by_id_through_a_rename():
    result = run(one_setup(adaptive(10, 'Adaptive1')), one_setup(adaptive(10, 'Rough pocket')))
    [entry] = entries(result)
    assert (entry['kind'], lines(entry)) == ('changed', {'Name': ('Adaptive1', 'Rough pocket')})


def test_operations_with_new_ids_are_matched_by_name_and_said_so():
    result = run(one_setup(adaptive(10, 'Rough', stepdown=0.5)),
                 one_setup(adaptive(99, 'Rough', stepdown=0.25)))
    assert entries(result)[0]['kind'] == 'changed'
    assert any('matched by name' in w and 'Rough' in w for w in result['warnings'])


def test_an_id_reused_by_another_kind_of_operation_is_not_a_match():
    result = run(one_setup(adaptive(10, 'Rough')),
                 one_setup(adaptive(10, 'Drill holes', strategy='drill')))
    assert sorted((e['kind'], e['title']) for e in entries(result, 'setup:1')) == [
        ('added', 'Drill holes'), ('removed', 'Rough')]


def test_an_added_operation_lists_what_is_not_default():
    result = run(one_setup(adaptive(10, 'Rough')),
                 one_setup(adaptive(10, 'Rough'), adaptive(11, 'Finish')))
    [entry] = entries(result)
    assert entry['kind'] == 'added'
    assert [l['label'] for l in entry['follows']] == ['Maximum Roughing Stepdown']


def test_only_the_operation_that_moved_is_reported_as_moved():
    a, b, c = (lambda: adaptive(10, 'A')), (lambda: adaptive(11, 'B')), (lambda: adaptive(12, 'C'))
    result = run(one_setup(a(), b(), c()), one_setup(c(), a(), b()))
    [entry] = entries(result)
    assert entry['title'] == 'C'
    assert lines(entry) == {'Order in the program': ('after “B”', 'first')}


def test_suppressing_an_operation_is_a_change():
    result = run(one_setup(adaptive(10, 'A')), one_setup(adaptive(10, 'A', suppressed=True)))
    assert lines(entries(result)[0]) == {'Suppressed': ('Off', 'On')}


def test_operations_inside_a_folder_are_read():
    folder = f.Thing('adsk::cam::CAMFolder', operationId=50, name='Roughing', isSuppressed=False,
                     isOptional=False, isProtected=False, notes='', parameters=f.Collection(),
                     children=f.Collection([adaptive(10, 'A', stepdown=0.25)]))
    result = run(one_setup(adaptive(10, 'A')), one_setup(folder))
    assert lines(entries(result)[0]) == {
        'Folder': ('none', 'Roughing'), 'Maximum Roughing Stepdown': ('0.5 in', '0.25 in')}


def test_the_same_edit_on_three_operations_is_summed_up():
    old = [adaptive(n, f'R{n}') for n in (10, 11, 12)]
    new = [adaptive(n, f'R{n}', stepdown=0.25) for n in (10, 11, 12)]
    [group] = run(one_setup(*old), one_setup(*new))['repeated']
    assert (group['before'], group['after'], group['operations']) == (
        '0.5 in', '0.25 in', ['R10', 'R11', 'R12'])


def test_a_switched_on_group_shows_the_values_that_now_apply():
    def op(on):
        return adaptive(10, 'A', extra=[
            f.parameter('doStock', 'Stock to Leave', 'true' if on else 'false', on),
            f.parameter('stock', 'Radial Stock to Leave', '0.02 in', 0.02 * IN, 1, shown=on)])
    [entry] = entries(run(one_setup(op(False)), one_setup(op(True))))
    assert lines(entry) == {'Stock to Leave': ('Off', 'On')}
    assert lines(entry, 'follows') == {'Radial Stock to Leave': ('not used', '0.02 in')}


def test_small_toolpath_noise_is_ignored_and_a_real_difference_is_not():
    noise = run(one_setup(adaptive(10, 'A', time=600.0)), one_setup(adaptive(10, 'A', time=601.0)))
    assert noise['sections'] == []
    real = run(one_setup(adaptive(10, 'A', time=600.0)), one_setup(adaptive(10, 'A', time=450.0)))
    assert lines(entries(real)[0], 'follows') == {
        'Cutting time': ('10 min 00 s', '7 min 30 s (-25%)')}
    assert real['counts']['operationsFollowed'] == 1


def test_an_out_of_date_toolpath_is_warned_about_not_compared():
    result = run(one_setup(adaptive(10, 'A', time=600.0)),
                 one_setup(adaptive(10, 'A', time=1.0, valid=False)))
    assert lines(entries(result)[0], 'follows') == {'Toolpath': ('valid', 'out of date')}
    assert any('out of date' in w and 'A' in w for w in result['warnings'])


def test_an_older_version_that_needs_regenerating_is_not_a_change():
    result = run(one_setup(adaptive(10, 'A', valid=False, time=1.0)),
                 one_setup(adaptive(10, 'A', time=600.0)))
    assert result['sections'] == []
    assert any(w.startswith('1 toolpath in the older version needed') for w in result['warnings'])


def test_selected_geometry():
    face = lambda x: f.Thing('adsk::fusion::BRepFace', boundingBox=f.box(x, 0, 0, x + 1, 1, 0))
    def op(*faces):
        return adaptive(10, 'A', extra=[f.parameter('faces', 'Faces', '', list(faces))])
    more = run(one_setup(op(face(0))), one_setup(op(face(0), face(5))))
    assert lines(entries(more)[0]) == {'Faces': ('1 face', '2 faces')}
    other = run(one_setup(op(face(0))), one_setup(op(face(5))))
    assert lines(entries(other)[0])['Faces'][1].startswith('1 face, but different')


def test_the_work_origin():
    result = run([f.setup(1, 'Op 10', [])] , [f.setup(1, 'Op 10', [], origin=(0, 0, 2.54))])
    assert lines(entries(result)[0], 'follows') == {
        'Work origin in the model': ('as before', 'moved by Z 1 in')}


def test_cad_dimension_feature_and_body():
    extrude = f.Thing('adsk::fusion::ExtrudeFeature', name='Extrude1')
    result = run(
        one_setup(adaptive(10, 'A')), one_setup(adaptive(10, 'A')),
        dict(bodies=[f.body('Body1', (0, 0, 0, 5, 5, 2.54), volume=63.5)],
             features=[f.feature('Extrude1')],
             # The root component's name carries the version; it must not
             # keep the dimension from being recognized.
             dimensions=[f.dimension('d1', '1 in', 2.54, extrude, 'Job v2')]),
        dict(bodies=[f.body('Body1', (0, 0, 0, 5, 5, 5.08), volume=127.0)],
             features=[f.feature('Extrude1'), f.feature('Fillet1', 'FilletFeature')],
             dimensions=[f.dimension('d1', '2 in', 5.08, extrude, 'Job v3')]))
    assert lines(entries(result, 'dims')[0]) == {'d1 (Extrude1 Depth)': ('1.000 in', '2.000 in')}
    assert [(e['title'], e['kind'], e['detail']) for e in entries(result, 'features')] == [
        ('Fillet1', 'added', 'Fillet feature')]
    body = lines(entries(result, 'bodies')[0])
    assert body['Volume'] == ('3.87501 in³', '7.75002 in³')
    assert body['Overall size (X × Y × Z)'][1] == '1.9685 in × 1.9685 in × 2 in'


def test_a_renamed_feature_is_not_an_added_one():
    old = f.Thing('adsk::fusion::ExtrudeFeature', name='Extrude1')
    new = f.Thing('adsk::fusion::ExtrudeFeature', name='Pocket')
    ops = lambda: one_setup(adaptive(10, 'A'))
    result = run(ops(), ops(),
                 dict(features=[f.feature('Extrude1')], dimensions=[f.dimension('d1', '1 in', 2.54, old)]),
                 dict(features=[f.feature('Pocket')], dimensions=[f.dimension('d1', '1 in', 2.54, new)]))
    [entry] = entries(result, 'features')
    assert lines(entry) == {'Name': ('Extrude1', 'Pocket')}


def test_what_fusion_refuses_is_reported():
    class NoNotes(f.Thing):
        notes = f.Refuses('notes')
    broken = adaptive(10, 'A')
    fields = {k: v for k, v in broken.__dict__.items() if k not in ('notes', 'objectType')}
    result = run(one_setup(adaptive(10, 'A')),
                 one_setup(NoNotes('adsk::cam::Operation', **fields)))
    assert any('would not give some details' in w and 'notes' in w for w in result['warnings'])


def test_a_program_without_setups_is_refused_in_words():
    files = history()
    with pytest.raises(versions.CannotCompare, match='older version has no Manufacturing setups'):
        read(f.Document(files[1], []), 'older')


def test_components_that_repeat_a_feature_name_are_no_change():
    repeated = {'features': [f.feature('Sketch1', 'Sketch'), f.feature('Sketch1', 'Sketch')]}
    setup = one_setup(adaptive(10, 'A'))
    assert entries(run(setup, setup, repeated, repeated)) == []
    one_more = {'features': repeated['features'] + [f.feature('Sketch1', 'Sketch')]}
    [entry] = entries(run(setup, setup, repeated, one_more))
    assert (entry['kind'], entry['title']) == ('added', 'Sketch1')
