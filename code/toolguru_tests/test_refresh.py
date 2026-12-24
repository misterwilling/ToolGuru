"""A refresh of the palette does only the work it needs.

Every click redraws the whole palette on Fusion's main thread, so the cost
of a refresh is how long Fusion freezes per click. A refresh must not build
the library's tools or load every scanned tool's full record.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from toolguru_tests.mock_adsk import setup_adsk_modules

setup_adsk_modules()

from toolguru_commands.commandPalette import actions
from toolguru_commands.commandPalette.state import AppState
from toolguru_lib import holding, similar
from toolguru_lib import settings as user_settings
from toolguru_lib.store import Store, data_path
from toolguru_tests.factories import (
    make_document, make_harvest_record, make_holder, make_observation, make_tool)

OTHER_HOLDER = make_holder(**{
    'product-id': 'TH-200', 'description': 'Other Holder',
    'segments': [{'height': 4.0, 'lower-diameter': 2.0, 'upper-diameter': 2.0}]})
DRILL = make_tool(type='drill', description='Drill')
SHORT = make_tool(geometry={'LCF': 0.75}, description='1/2 short flute')


def key(tool: dict) -> str:
    return make_observation('x', tool=tool).cutter_key


def scan(tmp_path, file_id: str, *tools: dict) -> None:
    Store(data_path(tmp_path)).replace_document(
        make_document(file_id), [make_observation(file_id, tool=t) for t in tools])


def break_tools(tmp_path, cutter_key: str | None = None) -> None:
    """Make stored tool records unreadable, so anything that parses one fails."""
    where, values = ('', ()) if cutter_key is None else (' WHERE cutter_key = ?', (cutter_key,))
    with closing(sqlite3.connect(data_path(tmp_path))) as conn, conn:
        conn.execute("UPDATE observations SET tool_json = 'not a tool'" + where, values)


class TestChosen:
    """`chosen` must name exactly the lines and assemblies `entries` writes."""

    def both(self, tmp_path) -> tuple[dict, dict]:
        store = Store(data_path(tmp_path))
        rows = similar.apply_merges(store.observation_rows(), store.merged_cutters())
        picks = store.library_picks()
        written = holding.entries(rows, picks, 0.5)
        return (holding.chosen(rows, picks, 0.5),
                {line: entry['assembly_key'] for line, entry in written.items()})

    def test_nothing_ticked(self, tmp_path):
        scan(tmp_path, 'a', make_tool())
        assert self.both(tmp_path) == ({}, {})

    def test_a_ticked_cutter_in_its_usual_assembly(self, tmp_path):
        scan(tmp_path, 'a', make_tool(), DRILL)
        actions.pick_for_library(AppState(), key(make_tool()), True, None, tmp_path)
        chosen, written = self.both(tmp_path)
        assert chosen == written
        assert list(chosen) == [key(make_tool())]
        assert chosen[key(make_tool())].startswith(key(make_tool()) + '|')

    def test_a_cutter_ticked_in_a_chosen_assembly(self, tmp_path):
        scan(tmp_path, 'a', make_tool())
        scan(tmp_path, 'b', make_tool())
        scan(tmp_path, 'c', make_tool(holder=OTHER_HOLDER))
        store = Store(data_path(tmp_path))
        other = next(k for k in holding.assembly_keys(
            store.observation_rows(), key(make_tool()), 0.5)
            if k != holding.assembly_for(store.observation_rows(), None, 0.5))
        actions.pick_for_library(AppState(), key(make_tool()), True, other, tmp_path)
        chosen, written = self.both(tmp_path)
        assert chosen == written == {key(make_tool()): other}

    def test_merged_cutters_are_one_line(self, tmp_path):
        scan(tmp_path, 'a', make_tool(), make_tool())
        scan(tmp_path, 'b', SHORT)
        state = AppState()
        actions.merge_cutters(state, [key(make_tool()), key(SHORT)], tmp_path)
        actions.pick_for_library(state, key(make_tool()), True, None, tmp_path)
        chosen, written = self.both(tmp_path)
        assert chosen == written
        assert list(chosen) == [key(make_tool())]

    def test_a_cutter_with_no_fusion_scan_is_left_out_of_both(self, tmp_path):
        path = tmp_path / 'harvest.jsonl'
        path.write_text(json.dumps(make_harvest_record()) + '\n', encoding='utf-8')
        actions.import_scan_file(AppState(), path, tmp_path)
        store = Store(data_path(tmp_path))
        mastercam_key = store.observation_rows()[0]['cutter_key']
        store.pick_for_library([mastercam_key], None)
        assert self.both(tmp_path) == ({}, {})

    def test_assembly_for_says_none_without_a_fusion_scan(self, tmp_path):
        path = tmp_path / 'harvest.jsonl'
        path.write_text(json.dumps(make_harvest_record()) + '\n', encoding='utf-8')
        actions.import_scan_file(AppState(), path, tmp_path)
        rows = Store(data_path(tmp_path)).observation_rows()
        assert holding.assembly_for(rows, None, 0.5) is None


class TestARefreshDoesNotBuildTools:
    def test_the_list_shows_its_ticks_without_reading_a_tool_record(self, tmp_path):
        scan(tmp_path, 'a', make_tool(), DRILL)
        actions.pick_for_library(AppState(), key(make_tool()), True, None, tmp_path)
        break_tools(tmp_path)

        view = actions.view(AppState(), tmp_path)

        ticked = {line['cutter_key']: line['in_library'] for line in view['tally']}
        assert ticked == {key(make_tool()): True, key(DRILL): False}
        assert view['libraryCount'] == 1

    def test_counting_by_assembly_ticks_only_the_assembly_that_is_written(self, tmp_path):
        scan(tmp_path, 'a', make_tool())
        scan(tmp_path, 'b', make_tool())
        scan(tmp_path, 'c', make_tool(holder=OTHER_HOLDER))
        actions.pick_for_library(AppState(), key(make_tool()), True, None, tmp_path)
        user_settings.save(
            replace(user_settings.load(tmp_path), count_by='assembly'), tmp_path)
        break_tools(tmp_path)

        tally = actions.view(AppState(), tmp_path)['tally']

        assert {line['holder']: line['in_library'] for line in tally} == {
            'Test Holder': True, 'Other Holder': False}

    def test_the_similar_screen_opens_without_reading_a_tool_record(self, tmp_path):
        scan(tmp_path, 'a', make_tool(), SHORT)
        break_tools(tmp_path)
        state = AppState()
        actions.open_similar(state)
        assert len(actions.view(state, tmp_path)['similar']['suggestions']) == 1

    def test_ticking_does_not_read_a_tool_record(self, tmp_path):
        scan(tmp_path, 'a', make_tool(), DRILL)
        break_tools(tmp_path)
        state = AppState()
        actions.pick_for_library(state, key(make_tool()), True, None, tmp_path)
        actions.pick_many_for_library(
            state, [{'cutterKey': key(DRILL), 'assemblyKey': None}], True, tmp_path)
        assert state.error == ''
        assert set(Store(data_path(tmp_path)).library_picks()) == {key(make_tool()), key(DRILL)}

    def test_an_open_cutter_reads_only_its_own_tool_records(self, tmp_path):
        preset = {'name': 'Roughing', 'n': 8000, 'v_f': 40.0}
        with_preset = make_tool(**{'start-values': {'presets': [preset]}})
        scan(tmp_path, 'a', with_preset, DRILL)
        break_tools(tmp_path, key(DRILL))   # another cutter's record: must not matter
        state = AppState()
        actions.show_cutter(state, key(with_preset))

        detail = actions.view(state, tmp_path)['detail']

        assert detail['cutter_key'] == key(with_preset)
        assert detail['library'] == {
            'picked': False, 'choice': None, 'writable': True,
            'assembly_key': holding.assembly_for(
                [r for r in Store(data_path(tmp_path)).observation_rows(tools=False)
                 if r['cutter_key'] == key(with_preset)], None, 0.5)}

    def test_the_open_cutters_cutting_data_still_comes_from_its_tool_record(self, tmp_path):
        preset = {'name': 'Roughing', 'n': 8000, 'v_f': 40.0}
        scan(tmp_path, 'a', make_tool(**{'start-values': {'presets': [preset]}}))
        Store(data_path(tmp_path))   # make sure the file exists before editing it
        with closing(sqlite3.connect(data_path(tmp_path))) as conn, conn:
            conn.execute("UPDATE observations SET preset = 'Roughing'")
        state = AppState()
        actions.show_cutter(state, key(make_tool()))
        presets = actions.view(state, tmp_path)['detail']['presets']
        assert [(p['name'], p['spindle_rpm']) for p in presets] == [('Roughing', 8000)]

    def test_writing_the_library_does_read_the_tool_records(self, tmp_path):
        scan(tmp_path, 'a', make_tool())
        actions.pick_for_library(AppState(), key(make_tool()), True, None, tmp_path)
        (tool,) = actions.library_tools(tmp_path)
        assert json.loads(tool)['description'] == '1/2 flat end mill'
        break_tools(tmp_path)
        with pytest.raises(ValueError):
            actions.library_tools(tmp_path)


class TestRowsWithoutTools:
    def test_the_rows_are_the_same_apart_from_the_tool_record(self, tmp_path):
        scan(tmp_path, 'a', make_tool(), DRILL)
        store = Store(data_path(tmp_path))
        full, light = store.observation_rows(), store.observation_rows(tools=False)
        assert [set(row) - set(slim) for row, slim in zip(full, light)] == [{'tool_json'}] * 2
        assert light == [{k: v for k, v in row.items() if k != 'tool_json'} for row in full]

    def test_a_file_from_an_older_toolguru_reads_the_same_way(self, tmp_path):
        """An upgraded file has its newer columns at the end of the table."""
        scan(tmp_path, 'a', make_tool())
        store = Store(data_path(tmp_path))
        with closing(sqlite3.connect(store.path)) as conn, conn:
            for column in ('spindle_rpm', 'feed_mm_min'):
                conn.execute(f'ALTER TABLE observations DROP COLUMN {column}')
        reopened = Store(store.path)
        (full,), (light,) = reopened.observation_rows(), reopened.observation_rows(tools=False)
        assert light == {k: v for k, v in full.items() if k != 'tool_json'}

    def test_tool_records_are_put_back_on_the_rows_asked_for(self, tmp_path):
        scan(tmp_path, 'a', make_tool(), DRILL)
        store = Store(data_path(tmp_path))
        light = store.observation_rows(tools=False)
        drill_row = dict(light[1], note='kept')

        (restored,) = store.with_tools([drill_row])

        assert json.loads(restored['tool_json'])['type'] == 'drill'
        assert restored['note'] == 'kept'
        assert 'tool_json' not in drill_row   # the row handed in is not altered
        assert store.with_tools(light) == store.observation_rows()

    def test_more_rows_than_one_query_can_name(self, tmp_path):
        document = make_document('a')
        Store(data_path(tmp_path)).replace_document(
            document, [make_observation('a', operation_name=f'Op {i}') for i in range(1203)])
        store = Store(data_path(tmp_path))
        light = store.observation_rows(tools=False)
        restored = store.with_tools(list(reversed(light)))
        assert [row['operation_name'] for row in restored] == [f'Op {i}' for i in reversed(range(1203))]
        assert all(json.loads(row['tool_json'])['type'] == 'flat end mill' for row in restored)

    def test_no_rows(self, tmp_path):
        assert Store(data_path(tmp_path)).with_tools([]) == []
