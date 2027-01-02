"""What replaced what, and what the short report says about it. The programs
are made up; each has one trap that a comparison by id or name falls into."""

import pytest

from camchanges_lib import areas, compare, report, summary

IN = 2.54
UP, DOWN = [0, 0, 1], [0, 0, -1]
PART = [0, 0, 0, 10, 10, 2]
HOLE, SLOT = [1, 1, 0, 1.5, 1.5, 2], [4, 4, 1, 6, 6, 1]


def cutter(number, kind, size, radius=0, **more):
    return {'type': kind, 'unit': 'inches', 'description': f'{size} {kind}',
            'geometry': {'DC': size, 'RE': radius, 'LB': 1.0}, 'holder': {'description': 'H'},
            'post-process': {'number': number}, **more}


TOOLS = {str(t['post-process']['number']): t for t in (
    cutter(1, 'flat end mill', 0.5), cutter(2, 'flat end mill', 0.25), cutter(3, 'drill', 0.2),
    cutter(4, 'spot drill', 0.25), cutter(5, 'chamfer mill', 0.25), cutter(6, 'reamer', 0.2))}


def op(id_, name, strategy, tool, place=None, *, axis=UP, time=60.0, feed=20.0, **lengths):
    settings = {'tool_feedCutting': {'t': 'Cutting Feedrate', 's': True, 'v': feed * 25.4, 'k': 3,
                                     'e': f'{feed} in/min', 'w': True}}
    for key, value in lengths.items():
        settings[key] = {'t': key, 's': True, 'v': value * IN, 'k': 1, 'e': f'{value} in', 'w': True}
    if 'stockToLeave' in lengths:
        settings['useStockToLeave'] = {'t': 'Stock to Leave', 's': True, 'v': True, 'e': 'true', 'w': True}
    if place:
        settings[{'drill': 'holeFaces'}.get(strategy, 'contours')] = {
            't': 'Geometry', 's': True, 'sel': [{'kind': 'face', 'box': b} for b in place]}
    return {'id': str(id_), 'name': name, 'strategy': strategy, 'tool': str(tool), 'axis': axis,
            'settings': settings, 'toolpath': {'state': 'valid', 'time': time}}


def program(*operations, bodies=()):
    return {
        'file': {'id': 'j', 'name': 'Job', 'label': 'V', 'saved_by': '', 'saved_on': ''},
        'unit': 'in', 'content': 'c', 'problems': [], 'tools': TOOLS,
        'setups': [{'id': 's', 'name': 'Setup1', 'settings': {}, 'machine': '', 'part': PART,
                    'wcs': None, 'operations': list(operations)}],
        'design': {'history': True, 'features': [], 'dimensions': [], 'links': [], 'bodies': list(bodies)}}


def summed(before, after):
    return compare.compare(program(*before), program(*after))['summary']


def told(result):
    return [line['text'] for line in result['check']]


def table(result):
    return {a['title']: (a['status'], [s['method'] for s in a['before']], [s['method'] for s in a['now']])
            for a in result['areas']}


def test_a_drill_turned_into_the_spot_of_a_new_drill_is_one_hole():
    result = summed([op(7, '5mm drill', 'drill', 3, [HOLE])],
                    [op(7, 'SPOT 5mm drill', 'drill', 4, [HOLE]), op(46, '5mm drill (2)', 'drill', 3, [HOLE]),
                     op(47, '5mm ream', 'drill', 6, [HOLE])])
    assert table(result) == {'5 mm hole': ('replaced', ['Drill'], ['Spot', 'Drill', 'Ream'])}
    assert ('Holes', '5 mm hole: now drilled, then reamed (was drilled).') in summary.headlines(result)


def test_a_milled_hole_is_as_wide_as_its_picked_geometry_and_stock():
    result = summed([op(7, '5mm drill', 'drill', 3, [HOLE])],
                    [op(7, '5mm drill', 'drill', 3, [HOLE]), op(8, '5mm mill', 'bore', 2, [HOLE], stockToLeave=-0.01)])
    [area] = result['areas']
    assert [round(s['hole']['hole'], 3) for s in area['now']] == [5.08, 5.508]
    assert area['now'][1]['sides'] == ['+Z']


def test_a_pointed_tool_after_the_drill_is_an_edge_break():
    hole = [op(1, 'Drill', 'drill', 3, [HOLE])]
    result = summed(hole + [op(2, 'Csk', 'drill', 4, [HOLE])], hole + [op(3, 'Edge', 'contour2d', 5, [HOLE])])
    assert table(result) == {'Chamfers and deburring': ('replaced', ['Countersink'], ['Chamfer'])}


def test_an_operation_that_changed_sides_is_told_by_what_it_cuts_now():
    result = summed([op(4, 'Flat A', 'flat', 2, axis=DOWN), op(10, 'Flat B', 'flat', 2)],
                    [op(4, 'Flat A', 'flat', 1), op(82, 'Flat A (2)', 'flat', 1, axis=DOWN)])
    assert {a['title']: a['names'] for a in result['areas']} == {
        'Flats (+Z side)': ['Flat A'], 'Flats (−Z side)': ['Flat A (2)']}
    assert told(result) == ['Kept the name but cuts another side now (−Z → +Z): “Flat A”.']


def test_milling_replaces_a_drill_only_with_a_reason_to_think_so():
    bigger = [0.9, 0.9, 0, 1.55, 1.55, 2]
    drilled = [op(1, 'Clearance holes', 'drill', 3, [HOLE])]
    [area] = summed(drilled, [op(2, 'Mill clearance hole', 'contour2d', 2, [bigger])])['areas']
    assert (area['title'], area['status'], area['sure']) == ('Clearance holes', 'replaced', False)
    # A pocket around the hole is as near, but nothing ties the two together.
    apart = summed(drilled, [op(2, 'Counterbore wall', 'contour2d', 2, [bigger])])
    assert sorted(a['status'] for a in apart['areas']) == ['gone', 'new']


def test_roughing_is_told_by_side_with_all_its_steps():
    result = summed([op(1, 'Rough', 'adaptive', 2, maximumStepdown=0.7)],
                    [op(5, 'Main', 'adaptive', 1, maximumStepdown=0.5), op(1, 'Rough', 'adaptive', 2, maximumStepdown=0.3)])
    [area] = result['areas']
    assert (area['title'], area['status']) == ('Roughing', 'replaced')
    assert [s['figures'] for s in area['now']] == ['0.5 deep · F20', '0.3 deep · F20']
    assert summary.headlines(result)[-1] == ('Roughing', 'Now uses 1/2 in flat and 1/4 in flat (was 1/4 in flat).')


def test_one_edit_is_one_line_and_not_a_trend():
    result = summed([op(1, 'Slot wall', 'contour2d', 2, [SLOT], tolerance=0.001)],
                    [op(1, 'Slot wall', 'contour2d', 2, [SLOT], tolerance=0.0005)])
    [area] = result['areas']
    assert (area['title'], area['status'], area['also']) == ('Slot wall', 'changed', ['tolerance 0.001 in → 0.0005 in'])
    assert [lead for lead, _ in summary.headlines(result)] == ['Part']


def test_the_same_program_has_no_areas():
    same = [op(1, 'Rough', 'adaptive', 1, stockToLeave=-0.01), op(2, '4mm drill', 'drill', 3, [HOLE])]
    result = summed(same, same)
    assert (result['areas'], told(result)) == ([], [])   # odd, but as it was


def test_work_that_nothing_replaces_is_named():
    result = summed([op(1, 'Rough', 'adaptive', 1), op(2, 'Slot wall', 'contour2d', 2, [SLOT])],
                    [op(1, 'Rough', 'adaptive', 1)])
    assert table(result) == {'Slot wall': ('gone', ['Contour'], [])}
    assert summary.headlines(result)[-1][1].startswith('Slot wall: no operation was found')
    [area] = result['areas']
    assert [lead for lead, _ in summary.headlines(result, {area['id']})] == ['Part']


def test_every_operation_is_in_one_area():
    before = [op(1, 'A', 'adaptive', 1), op(2, 'B', 'contour2d', 2, [SLOT]), op(3, 'C', 'drill', 3, [HOLE]),
              op(4, 'D', 'chamfer2d', 5, [SLOT])]
    after = [op(9, 'E', 'ramp', 2, [SLOT]), op(3, 'C', 'drill', 4, [HOLE]), op(8, 'F', 'bore', 2, [HOLE])]
    records = areas.number_operations(program(*before), program(*after), [(0, 0)], [('3', '3')])
    placed = [r['order'] for g in areas.sort(records) for r in g['before'] + g['after']]
    assert sorted(placed) == list(range(7))


def test_what_could_scrap_a_part_is_always_told():
    old = op(1, 'Boss', 'contour2d', 2, [SLOT])
    new = op(1, 'Boss', 'contour2d', 2, [SLOT], stockToLeave=-0.002)
    for each, value, shown in ((old, 'wear', 'Wear'), (new, 'computer', 'In computer')):
        each['settings']['compensationType'] = {'t': 'Compensation Type', 's': True, 'v': value,
                                                'n': shown, 'e': f"'{value}'", 'w': True}
    comparison = compare.compare(program(old), program(new, op(2, '4mm drill', 'drill', 3, [HOLE])))
    page = report.build(comparison, {}, {}, report.LEVELS - 1)
    assert '“Boss”: cutter compensation Wear → In computer.' in page
    assert '“Boss” −0.002 radial' in page
    assert '“4mm drill” uses a 0.2 in drill (5.08 mm).' in page


def test_a_changed_fixture_is_not_a_changed_part():
    body = lambda key, box, volume: {'key': key, 'name': key, 'where': '', 'box': box, 'volume': volume,
                                     'area': 1.0, 'faces': 6, 'material': '', 'visible': True}
    vise = [-5, -5, -5, 15, 15, 0]
    old = [body('Part', PART, 5.0), body('Vise', vise, 9.0)]
    fixture = compare.compare(program(bodies=old), program(bodies=[old[0], body('Vise', vise, 8.0)]))['summary']
    assert (fixture['cad']['part'], fixture['cad']['other']) == ([], ['Vise'])
    part = compare.compare(program(bodies=old), program(bodies=[body('Part', PART, 4.0), old[1]]))['summary']
    assert summary.headlines(part)[0] == ('Part', 'The part model changed: Part.')


def test_a_long_program_is_cut_short_openly_and_never_a_reason():
    spots = [[n, 0, 0, n + 0.4, 0.4, 1] for n in range(40)]
    before = [op(n, f'Wall{chr(97 + n % 26) * (n // 26 + 3)}', 'contour2d', 1, [s]) for n, s in enumerate(spots)]
    after = [op(n, b['name'], 'contour2d', 2, [s], time=60 + n) for n, (b, s) in enumerate(zip(before, spots))]
    comparison = compare.compare(program(*before), program(*after))
    assert len(comparison['summary']['areas']) == 40
    least = comparison['summary']['areas'][0]
    page = report.build(comparison, {least['id']: {'text': 'broke'}}, {}, report.LEVELS - 1)
    assert page.count('class="card"') == 5   # the cap of the shortest report
    assert '<b>Why:</b> broke' in page and 'Only in the table on page 1:' in page


def test_reused_ids_do_not_chain_places_together():
    places = [[n * 2, 0, 1, n * 2 + 1, 1, 1] for n in range(4)]
    names = [f'Pocket {c}' for c in ('alpha', 'beta', 'gamma', 'delta')]
    result = summed([op(n, names[n], 'contour2d', 2, [places[n]]) for n in range(3)],
                    [op(n, names[n + 1], 'contour2d', 2, [places[n + 1]]) for n in range(3)])
    assert sorted(a['status'] for a in result['areas'] if a['status'] != 'changed') == ['gone', 'new']


def test_a_front_and_a_back_pocket_of_one_outline_stay_apart():
    front, back = [4, 4, 1.8, 6, 6, 2], [4, 4, 0, 6, 6, 0.2]
    old = [op(1, 'Front', 'contour2d', 2, [front]), op(2, 'Back', 'contour2d', 2, [back], axis=DOWN)]
    result = summed(old, [op(1, 'Front', 'contour2d', 1, [front]), old[1]])
    assert table(result) == {'Front': ('replaced', ['Contour'], ['Contour'])}


def test_rebuilt_setups_with_one_more_are_not_all_new():
    before = program(op(1, 'Rough', 'adaptive', 1))
    after = program(op(9, 'Rough', 'adaptive', 1))
    after['setups'][0].update(id='x', name='Op1')
    after['setups'].append({**after['setups'][0], 'id': 'y', 'name': 'Op2',
                            'operations': [op(10, 'Slot wall', 'contour2d', 2, [SLOT])]})
    areas_ = compare.compare(before, after)['summary']['areas']
    assert [(a['title'], a['status']) for a in areas_] == [('Slot wall', 'new')]


def test_an_operation_dragged_to_another_setup_was_moved():
    def two(first, second):
        made = program(*first)
        made['setups'].append({**made['setups'][0], 'id': 't', 'name': 'Setup2', 'operations': second})
        return made
    slot, rough = op(1, 'Slot wall', 'contour2d', 2, [SLOT]), op(2, 'Rough', 'adaptive', 1)
    [area] = compare.compare(two([slot], [rough]), two([], [rough, slot]))['summary']['areas']
    assert (area['title'], area['status']) == ('Slot wall', 'changed')
    assert area['also'][0] == 'Moved from setup “Setup1” to “Setup2”'


def test_switched_on_is_not_new_and_switched_off_is_not_gone():
    slot = op(1, 'Slot wall', 'contour2d', 2, [SLOT])
    off = {**slot, 'suppressed': True}
    on = summed([off], [slot])
    assert summary.headlines(on)[-1] == ('Switched on', 'Slot wall: it was in the older version, but suppressed.')
    assert told(on) == ['Switched on again: Slot wall.']
    assert summary.headlines(summed([slot], [off]))[-1][0] == 'Switched off'


def test_a_deeper_cut_is_told_beside_a_new_tool():
    old, new = (op(1, 'Slot wall', 'contour2d', t, [SLOT], bottomHeight_offset=d) for t, d in ((1, 0), (2, -0.1)))
    [area] = (result := summed([old], [new]))['areas']
    assert area['status'] == 'replaced' and area['also'] == ['bottomHeight_offset 0 in → −0.1 in']
    assert told(result) == ['“Slot wall”: bottomHeight_offset 0 in → −0.1 in.']


def test_an_edited_pattern_is_told():
    def pattern(count):
        return {**op(5, 'Six up', 'pattern', ''), 'settings': {
            'n': {'t': 'Instances', 's': True, 'v': count, 'e': str(count), 'w': True}}}
    assert told(summed([pattern(4)], [pattern(6)])) == ['Pattern “Six up”: instances 4 → 6.']


def test_a_renumbered_tool_is_not_no_change(monkeypatch):
    monkeypatch.setitem(TOOLS, '77', cutter(77, 'flat end mill', 0.25))
    [area] = summed([op(1, 'Slot wall', 'contour2d', 2, [SLOT])], [op(1, 'Slot wall', 'contour2d', 77, [SLOT])])['areas']
    assert area['also'][0].startswith('tool T2 ')


def test_milling_a_bigger_hole_is_no_warning():
    assert told(summed([], [op(1, '20mm hole', 'bore', 2, [HOLE])])) == []


@pytest.mark.parametrize('size, unit, shown', [
    (0.5, 'inches', '1/2 in'), (0.0313, 'inches', '1/32 in'), (0.02, 'inches', '0.02 in'),
    (1.25, 'inches', '1-1/4 in'), (1.0, 'inches', '1 in'), (4, 'millimeters', '4 mm')])
def test_cutter_sizes_read_as_on_the_tool(size, unit, shown):
    assert summary.size_text(size, unit) == shown


def test_a_hole_area_counts_the_holes_it_stands_for():
    drill = op(7, '5mm drill', 'drill', 3, [HOLE])
    more = op(7, '5mm drill', 'drill', 6, [HOLE])
    for one in (drill, more):
        one['settings']['holeFaces']['alike'] = [[v + 3 for v in HOLE]]
    [area] = summed([drill], [more])['areas']
    assert area['title'] == '5 mm holes (2)'
    assert len(area['now'][0]['paths'][0]['boxes']) == 2


def height(top, bottom, offset, **more):
    made = op(1, 'Slot wall', 'contour2d', 1, [SLOT], bottomHeight_offset=offset, **more)
    for name, v in (('topHeight_value', top), ('bottomHeight_value', bottom)):
        made['settings'][name] = {'t': name, 's': False, 'v': v * IN, 'e': ''}
    return made


def test_depth_is_told_by_where_it_ends_not_by_the_offset():
    # The offset reads as deeper, but what it is measured from moved up more.
    result = summed([height(0, -0.03, 0)], [height(0, -0.02, -0.01)])
    assert told(result) == ['“Slot wall”: stops 0.01 in higher than before.']
    assert result['areas'][0]['also'] == ['stops 0.01 in higher than before']
    assert told(summed([height(0, -0.03, 0)], [height(0, -0.05, 0.1)])) == ['“Slot wall”: cuts 0.02 in deeper than before.']
    assert told(summed([height(0, -0.03, 0)], [height(0, -0.03, 0.1)])) == []


def test_a_cutter_that_goes_in_as_far_as_it_sticks_out_is_told_once():
    deep = height(0, -1.0, 0)
    assert told(summed([], [deep])) == [
        '“Slot wall” cuts 1 in deep with a tool that sticks out 1 in. Check that the holder clears.']
    assert told(summed([], [height(0, -0.9, 0)])) == []
    assert told(summed([deep], [{**deep, 'name': 'Slot'}])) == []   # as it was


def test_passes_on_one_path_are_one_step():
    first, last = (op(n, f'Wall {n}', 'contour2d', 2, [SLOT], stockToLeave=s) for n, s in ((1, 0.002), (2, -0.0005)))
    [area] = summed([], [first, last])['areas']
    [step] = area['now']
    assert (step['times'], step['figures']) == (2, 'F20 · stock 0.002 radial, then −0.0005 radial')
    assert [p['id'] for p in step['paths']] == ['1', '2']


def test_the_order_names_areas_as_they_run():
    same = op(9, 'Other', 'contour2d', 2, [HOLE])
    result = summed([same], [op(1, 'Slot wall', 'contour2d', 2, [SLOT]), same])
    assert result['order'] == [{'setup': 'Setup1', 'areas': [result['areas'][0]['id'], '']}]


def test_a_holder_of_another_taper_and_an_old_note_are_told(monkeypatch):
    for n, holder in ((81, 'CAT40 ER11'), (82, 'CAT 40 ER16'), (83, 'BT40 - B4C5')):
        monkeypatch.setitem(TOOLS, str(n), cutter(n, 'flat end mill', 0.5, holder={'description': holder}))
    ops = [op(n, f'Pass {n}', 'contour2d', n, [SLOT]) for n in (81, 82, 83)]
    old, new = program(), program(*ops)
    for p in (old, new):
        p['setups'][0]['notes'] = 'Slots are done on the EDM'
    assert told(compare.compare(old, new)['summary']) == [
        'The note of “Setup1” was not changed: “Slots are done on the EDM” Ask the shop where it differs from this report.',
        'T83 is in a BT 40 holder; the others that give a taper are CAT 40.']


def test_a_turned_work_axis_says_how_far():
    flat = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    half = [-1, 0, 0, 0, 0, -1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    assert compare._turn(flat, half) == "work axes turned 180° about the model's Z"


STRAIGHT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 2, 0, 0, 0, 1]      # its origin is on top of PART
TURNED = [1, 0, 0, 0, 0, -1, 0, 0, 0, 0, -1, 2, 0, 0, 0, 1]     # half a turn about X


def in_axes(wcs, *operations):
    return {**(p := program(*operations)), 'setups': [{**p['setups'][0], 'wcs': wcs}]}


def test_a_name_that_fits_the_turned_work_axes_is_no_warning():
    old = in_axes(STRAIGHT, op(1, 'Flat Z+', 'flat', 1, axis=UP), op(2, 'Rough Z-', 'adaptive', 1, axis=DOWN))
    new = in_axes(TURNED, op(1, 'Flat Z+', 'flat', 1, axis=DOWN), op(2, 'Rough Z-', 'adaptive', 2, axis=DOWN))
    result = compare.compare(old, new)['summary']
    assert told(result) == ['Names that no longer fit: “Rough Z-” cuts from work +Z.']
    assert result['axes'] == ('Sides in this report are the model’s. In the work axes now, '
                              'model +Y is work −Y, model +Z is work −Z.')
    assert compare.compare(old, old)['summary']['axes'] == ''


@pytest.mark.parametrize('bottom, past, short', [(-1.0, 0, 0.5), (-2.0, 0, 0), (-2.1, 0.1, 0), (-1.8, 0, 0.1)])
def test_a_drill_that_stops_inside_the_hole_is_not_through(bottom, past, short):
    drill = op(1, 'Hole', 'drill', 3, [HOLE])
    drill['settings'].update({'bottomHeight_value': {'v': bottom}, 'breakThroughDepth': {'v': past},
                              'drillTipThroughBottom': {'v': bool(past)}})
    record = {'op': drill, 'axis': '+Z', 'wcs': STRAIGHT}
    assert summary._short_by(record, HOLE, 2) == pytest.approx(short)


def test_a_cutter_that_only_got_another_number_says_so_in_both_lists(monkeypatch):
    for n in (91, 92):
        monkeypatch.setitem(TOOLS, str(n), {**cutter(n, 'drill', 0.2), 'product-id': 'D5'})
    result = summed([op(1, 'Hole', 'drill', 91, [HOLE])], [op(1, 'Hole', 'drill', 92, [HOLE])])
    assert [(t['number'], t['now']) for t in result['tools']['gone']] == [('T91', 'T92')]
    assert result['tools']['now'][0]['note'] == 'the same cutter as T91 before'


def test_an_old_note_names_the_work_it_seems_to_be_about():
    old, new = program(), program(op(1, 'Outer profile', 'contour2d', 2, [SLOT]))
    for p in (old, new):
        p['setups'][0]['notes'] = 'Profile is finished on the EDM'
    result = compare.compare(old, new)['summary']
    assert result['check'] == [{'areas': [result['areas'][0]['id']], 'text': (
        'The note of “Setup1” was not changed: “Profile is finished on the EDM” '
        'But this changed: outer profile. Ask the shop which is right.')}]


def test_tapers_that_a_shop_mixes_are_no_warning(monkeypatch):
    for n in range(70, 76):
        monkeypatch.setitem(TOOLS, str(n), cutter(n, 'flat end mill', 0.5, holder={
            'description': 'HSK63' if n % 2 else 'CAT40'}))
    assert told(summed([], [op(n, f'Pass {n}', 'contour2d', n, [SLOT]) for n in range(70, 76)])) == []


def test_what_to_check_stays_on_page_1_when_the_table_or_a_note_fills_it():
    old, new = height(0, -0.03, 0), height(0, -0.05, 0.1)
    comparison = compare.compare(program(old), program(new))

    def first(notes):
        page = report.build(comparison, notes, {})
        return min(('table', page.index('At a glance')), ('check', page.index('Check before')), key=lambda p: p[1])[0]
    assert first({}) == 'table'
    assert first({report.GENERAL: {'text': 'Use the new holders'}}) == 'check'


@pytest.mark.parametrize('moved, found', [(0.5, ['changed']), (6, ['gone', 'new'])])
def test_a_hole_moved_a_little_is_the_same_hole_and_one_far_away_is_not(moved, found):
    there = [HOLE[0] + moved, *HOLE[1:3], HOLE[3] + moved, *HOLE[4:]]
    result = summed([op(1, 'Drill', 'drill', 3, [HOLE])], [op(2, 'Drill again', 'drill', 3, [there])])
    assert sorted(a['status'] for a in result['areas']) == found


def test_a_process_rebuilt_in_another_setup_replaces_the_old_one():
    def two(first, second):
        made = program(*first)
        made['setups'].append({**made['setups'][0], 'id': 't', 'name': 'Setup2', 'operations': second})
        return made
    rough, flat = op(1, 'Rough', 'adaptive', 1), op(2, 'Flat', 'flat', 1)
    before = two([rough, op(3, 'Drill', 'drill', 3, [HOLE])], [flat])
    after = two([rough], [flat, op(7, 'Spot', 'drill', 4, [HOLE]), op(8, 'Hole', 'drill', 6, [HOLE])])
    [area] = compare.compare(before, after)['summary']['areas']
    assert (area['status'], area['also'][0]) == ('replaced', 'Moved from setup “Setup1” to “Setup2”')
    # Drilled in both before: the one in the other setup is gone.
    before['setups'][1]['operations'].append(op(9, 'Drill 2', 'drill', 3, [HOLE]))
    found = compare.compare(before, after)['summary']['areas']
    assert sorted(a['status'] for a in found) == ['gone', 'replaced']


def test_operations_that_were_only_renamed_take_one_line():
    old = [op(n, f'Pass {n}', 'contour2d', 2, [[n, 0, 1, n + 0.5, 1, 1]]) for n in range(1, 6)]
    comparison = compare.compare(program(*old), program(*({**o, 'name': f'Op{o["id"]}'} for o in old)))
    assert comparison['summary']['areas'] == []
    line = '5 operations were only renamed: “Pass 1” → “Op1”, “Pass 2” → “Op2”, “Pass 3” → “Op3” and 2 more.'
    assert ('Names', line) in summary.headlines(comparison['summary'])
    page = report.build(comparison, {}, {})
    assert line in page and 'Only small settings differ' not in page


def test_a_depth_set_by_the_chamfer_is_not_compared_with_a_height():
    def spot(mode, bottom, **more):
        made = op(1, 'Spot', 'drill', 4, [HOLE], **more)
        made['settings'].update(bottomHeight_mode={'t': 'Bottom', 's': True, 'v': mode, 'e': mode, 'w': True},
                                bottomHeight_value={'t': 'b', 's': False, 'v': bottom, 'e': ''})
        return [made, op(2, 'Drill', 'drill', 3, [HOLE])]
    result = summed(spot('from wcs', 3.3), spot('to chamfer diameter', 0, tool_feedPlunge=9))
    assert not [text for text in told(result) if 'deeper' in text or 'higher' in text]
    assert not [text for area in result['areas'] for text in area['also'] if 'deeper' in text]


def test_an_edge_break_gets_no_holder_warning_and_the_others_share_one():
    deep = {'topHeight_value': 5 / IN, 'bottomHeight_value': 0}
    now = [op(1, 'Ribs', 'contour2d', 1, [SLOT], **deep), op(2, 'Web', 'contour2d', 1, [[1, 7, 0, 2, 8, 2]], **deep),
           op(3, 'Edge', 'chamfer2d', 5, [[8, 1, 0, 9, 2, 2]], **deep)]
    assert told(summed([], now)) == ['“Ribs” cuts 1.9685 in deep and “Web” cuts 1.9685 in deep with a tool that '
                                     'sticks out 1 in. Check that the holder clears.']


def test_a_tool_that_took_over_the_same_work_replaces_the_old_one(monkeypatch):
    monkeypatch.setitem(TOOLS, '20', cutter(20, 'flat end mill', 0.25, holder={}))
    TOOLS['20']['geometry']['NOF'] = 3
    monkeypatch.setitem(TOOLS['2']['geometry'], 'NOF', 4)
    places = [[n * 2, 0, 1, n * 2 + 1, 1, 1] for n in range(3)]
    old = [op(n, f'1{n}0  Wall {"abc"[n] * 4}', 'contour2d', 2, [p]) for n, p in enumerate(places)]
    now = [{**o, 'tool': '20'} for o in old]
    comparison = compare.compare(program(*old), program(*now))
    [tool] = comparison['summary']['tools']['now']
    assert tool['note'] == 'replaces T2, 4 → 3 flutes'
    assert [(t['number'], t['by']) for t in comparison['summary']['tools']['gone']] == [('T2', 'T20')]
    assert [a['title'] for a in comparison['summary']['areas']] == ['Wall aaaa', 'Wall bbbb', 'Wall cccc']
    page = report.build(comparison, {}, {})
    assert page.count('<em>T2 → T20</em>') == 3 and 'class="side"' not in page   # one picture for each
    # Still used elsewhere, so it was not replaced.
    kept = compare.compare(program(*old), program(now[0], *old[1:]))['summary']['tools']
    assert [t['note'] for t in kept['now'] if t['number'] == 'T20'] == ['']


def test_two_kinds_of_work_at_one_place_are_both_named():
    wall = [[2, 0, 0, 8, 1, 2]]
    def both(feed):
        return [op(1, '090  Offset pocket Y-', 'pocket2d', 2, wall, feed=feed), op(2, '100 Offset pocket Y+', 'pocket2d', 2, wall, feed=feed),
                op(3, '220 Ball finish steep Y+', 'steep_and_shallow', 1, wall, feed=feed), op(4, '230 Ball finish steep Y-', 'steep_and_shallow', 1, wall, feed=feed)]
    [area] = summed(both(20), both(30))['areas']
    assert area['title'] == 'Offset pocket and ball finish steep'


def test_other_feeds_and_formulas_are_not_told_beside_the_cutting_feed():
    def wall(feed, tolerance):
        made = op(1, 'Wall', 'contour2d', 2, [SLOT], feed=feed)
        made['settings']['tool_feedEntry'] = {**made['settings']['tool_feedCutting'], 't': 'Lead-In Feedrate', 'e': f'{feed} * 2'}
        made['settings']['tolerance'] = {'t': 'Tolerance', 's': True, 'v': tolerance, 'k': 1, 'e': f'tool_x * {tolerance}', 'w': True}
        return [made]
    [area] = summed(wall(20, .01), wall(30, .02))['areas']
    assert len(area['also']) == 1 and area['also'][0].startswith('tolerance ') and 'formula' not in area['also'][0]
