"""Time a refresh of the palette against made-up data of a chosen size.

    python tools/time_refresh.py --operations 6000

Every palette action rebuilds the whole view on Fusion's main thread, so the
time printed here is how long Fusion freezes per click. Run it before and
after a change to `actions.view()` or anything it calls, with the amount of
data a real user has (thousands of operations), and compare.

The data is invented, in a temporary folder; the user's data is never read.
The times are for plain Python on this computer. Inside Fusion they have
been within a few per cent of these. Standard library only.
"""

from __future__ import annotations

import argparse
import random
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'code'))

from toolguru_tests.mock_adsk import setup_adsk_modules  # noqa: E402

setup_adsk_modules()

from toolguru_commands.commandPalette import actions  # noqa: E402
from toolguru_commands.commandPalette.state import AppState  # noqa: E402
from toolguru_lib import settings as user_settings  # noqa: E402
from toolguru_lib.store import Store, data_path  # noqa: E402
from toolguru_tests.factories import (  # noqa: E402
    make_document, make_holder, make_observation, make_tool)

KINDS = ['flat end mill', 'ball end mill', 'bull nose end mill', 'chamfer mill',
         'drill', 'spot drill', 'tap right hand', 'thread mill']
PRESETS = [{'name': f'Material {n}', 'n': 8000 + 500 * n, 'v_f': 40.0 + n, 'guid': f'preset-{n}'}
           for n in range(6)]


def fill(base: Path, operations: int, cutters: int, programs: int, ticked: float) -> None:
    """Made-up scans: `cutters` different tools used `operations` times over
    `programs` programs, with a share of the cutters ticked for the library."""
    random.seed(11)
    holders = [make_holder(**{'description': f'Holder {n}', 'product-id': f'H-{n}'}) for n in range(12)]
    tools = []
    for n in range(cutters):
        tool = make_tool(
            type=KINDS[n % len(KINDS)], description=f'Tool {n}',
            geometry={'DC': 0.05 + 0.01 * n, 'LCF': 0.5 + 0.001 * n, 'LB': 1.0 + 0.25 * (n % 4)},
            holder=holders[n % len(holders)])
        tool['post-process'] = {'number': n % 30 + 1}
        # Real tools carry several presets; they are most of a tool record's size.
        tool['start-values'] = {'presets': PRESETS}
        tools.append(tool)
    store = Store(data_path(base))
    per_program = max(1, operations // programs)
    for p in range(programs):
        observations = [make_observation(f'program-{p}', tool=random.choice(tools),
                                         operation_name=f'Op {n}', cutting_time_s=60.0 + n)
                        for n in range(per_program)]
        store.replace_document(replace(make_document(f'program-{p}'), name=f'Program {p}'), observations)
    keys = sorted({row['cutter_key'] for row in store.observation_rows(tools=False)})
    picked = keys[:int(len(keys) * ticked)]
    if picked:
        store.pick_for_library(picked, None)


def fastest(state: AppState, base: Path, repeats: int) -> tuple[float, dict]:
    best, view = float('inf'), {}
    for _ in range(repeats):
        started = time.perf_counter()
        view = actions.view(state, base)
        best = min(best, time.perf_counter() - started)
    return best * 1000, view


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--operations', type=int, default=6000)
    parser.add_argument('--cutters', type=int, default=400)
    parser.add_argument('--programs', type=int, default=180)
    parser.add_argument('--ticked', type=float, default=0.6,
                        help='share of the cutters ticked for the library, 0 to 1')
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        fill(base, args.operations, args.cutters, args.programs, args.ticked)
        store = Store(data_path(base))
        print(f'{store.counts()}, {len(store.library_picks())} ticked')
        for count_by in user_settings.COUNT_BY:
            user_settings.save(replace(user_settings.load(base), count_by=count_by), base)
            ms, view = fastest(AppState(), base, args.repeats)
            print(f'  list, by {count_by:8s} {ms:7.0f} ms   ({len(view["tally"])} lines)')
            state = AppState()
            actions.show_cutter(state, view['tally'][0]['cutter_key'])
            print(f'    with a cutter open   {fastest(state, base, args.repeats)[0]:7.0f} ms')
            state = AppState()
            actions.open_similar(state)
            print(f'    with similar open    {fastest(state, base, args.repeats)[0]:7.0f} ms')


if __name__ == '__main__':
    main()
