"""Show the palette in a browser, filled with made-up data. No Fusion needed.

    cd webapp && npm run build && cd ..
    python tools/demo_preview.py

serves the built palette at http://localhost:5198/ with a stand-in for
Fusion's bridge, so the screens can be looked at, and the README's
screenshots remade, without Fusion. Clicking a line opens its detail,
"Similar…" opens that screen and the unit switch works; every other button
just redraws. Add ?theme=dark or ?theme=light to the address.

Every tool, program and machine it shows is invented here. Nothing is read
from the user's data folder. Standard library only.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import random
import re
import shutil
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'code'))

from toolguru_tests.mock_adsk import setup_adsk_modules  # noqa: E402

setup_adsk_modules()

from toolguru_commands.commandPalette import actions  # noqa: E402
from toolguru_commands.commandPalette.state import AppState  # noqa: E402
from toolguru_lib.store import Store, data_path  # noqa: E402
from toolguru_tests.factories import (  # noqa: E402
    make_document, make_harvest_operation, make_harvest_record, make_holder,
    make_observation, make_tool)

COLLET = make_holder(**{'description': 'ER32 collet chuck', 'product-id': 'ER32-100'})
SHRINK = make_holder(**{'description': 'Shrink fit 1/2', 'product-id': 'SF-500',
                        'segments': [{'height': 2.5, 'lower-diameter': 0.9, 'upper-diameter': 1.1}]})
HYDRAULIC = make_holder(**{'description': 'Hydraulic chuck 3/4', 'product-id': 'HC-750',
                           'segments': [{'height': 3.0, 'lower-diameter': 1.6, 'upper-diameter': 1.6}]})
ROUGHING = {'name': 'Aluminum - roughing', 'n': 12000, 'v_f': 120.0, 'f_z': 0.0033,
            'v_c': 1570.0, 'v_f_plunge': 40.0, 'v_f_ramp': 80.0, 'n_ramp': 12000, 'guid': 'a'}
FINISHING = dict(ROUGHING, name='Aluminum - finishing', n=14000, v_f=70.0, guid='b')


def _tool(kind: str, description: str, diameter: float, flutes: int, flute_length: float,
          overall: float, number: int, holder: dict, stickout: float, **geometry: float) -> dict:
    shape = {'DC': diameter, 'NOF': flutes, 'LCF': flute_length, 'shoulder-length': flute_length,
             'OAL': overall, 'SFDM': diameter, 'LB': stickout, 'tip-diameter': diameter}
    shape.update(geometry)
    tool = make_tool(type=kind, description=description, geometry=shape, holder=holder)
    tool['post-process'] = {'number': number}
    tool['start-values'] = {'presets': [ROUGHING, FINISHING]}
    return tool


TOOLS = [
    _tool('flat end mill', '1/2 3FL carbide end mill', 0.5, 3, 1.25, 3.0, 1, SHRINK, 1.5),
    _tool('flat end mill', '1/2 3FL carbide end mill, long', 0.5, 3, 1.25, 4.0, 1, SHRINK, 2.25),
    _tool('flat end mill', '3/8 3FL carbide end mill', 0.375, 3, 1.0, 2.5, 2, COLLET, 1.25),
    _tool('flat end mill', '1/4 3FL carbide end mill', 0.25, 3, 0.75, 2.5, 3, COLLET, 1.0),
    _tool('flat end mill', '1/8 2FL carbide end mill', 0.125, 2, 0.375, 1.5, 4, COLLET, 0.6),
    _tool('bull nose end mill', '1/2 R.030 bull nose', 0.5, 4, 1.25, 3.0, 5, HYDRAULIC, 1.6,
          RE=0.03, **{'tip-diameter': 0.44}),
    _tool('ball end mill', '1/4 ball end mill', 0.25, 2, 0.5, 2.5, 6, COLLET, 1.1,
          RE=0.125, **{'tip-diameter': 0}),
    _tool('chamfer mill', '1/4 90 deg chamfer mill', 0.25, 2, 0.11, 2.5, 7, COLLET, 1.0,
          TA=45, **{'tip-diameter': 0.02}),
    _tool('spot drill', '1/2 90 deg spot drill', 0.5, 2, 0.5, 3.0, 8, COLLET, 1.4,
          SIG=90, **{'tip-diameter': 0}),
    _tool('drill', '#7 drill (0.201)', 0.201, 2, 2.0, 3.6, 9, COLLET, 2.3, SIG=118, **{'tip-diameter': 0}),
    _tool('drill', '5 mm drill', 0.19685, 2, 1.8, 3.4, 10, COLLET, 2.1, SIG=118, **{'tip-diameter': 0}),
    _tool('tap right hand', '1/4-20 spiral point tap', 0.25, 3, 0.6, 2.5, 11, COLLET, 1.3,
          TP=0.05, **{'tip-diameter': 0}),
    _tool('face mill', '2 in face mill', 2.0, 5, 0.4, 2.0, 12, HYDRAULIC, 1.9),
    _tool('thread mill', '1/4-20 thread mill', 0.18, 3, 0.5, 2.5, 13, COLLET, 1.2, TP=0.05),
]
PROGRAMS = [('Bracket', 0), ('Housing', 40), ('Fixture plate', 95),
            ('Manifold block', 150), ('Cover', 210), ('Motor mount', 260)]
MACHINES = ['Example VMC', 'Example 5-axis']
DAY = 86400
START = 1_735_000_000


def fill(base: Path, seed: int = 7) -> None:
    """Put made-up programs in the data file under `base`: six Fusion ones and
    two Mastercam ones, one merge and a few cutters ticked for the library."""
    random.seed(seed)
    store = Store(data_path(base))
    for name, offset in PROGRAMS:
        observations = []
        for tool in random.sample(TOOLS, k=random.randint(6, 11)):
            for _ in range(random.randint(1, 5)):
                observations.append(make_observation(
                    name, tool=tool, machine=random.choice(MACHINES),
                    operation_name=f'Op {len(observations) + 1}',
                    cutting_time_s=random.choice([None, 45.0, 95.0, 180.0, 410.0, 660.0, 1200.0]),
                    spindle_rpm=random.choice([8000.0, 10000.0, 12000.0]),
                    feed_mm_min=random.choice([762.0, 1524.0, 3048.0])))
        document = replace(
            make_document(name, date_created=START + offset * DAY,
                          date_modified=START + (offset + 20) * DAY),
            name=name, project='Demo')
        store.replace_document(document, observations)

    drill = {'type': 'Drill', 'name': '5MM DRILL', 'number': 9, 'slot': 4, 'diameter': 0.19685,
             'flute_length': 1.8, 'shoulder_length': 1.8, 'shank_diameter': 0.19685,
             'flute_count': 2, 'tip_angle': 118, 'material': 'HSS'}
    records = []
    for part in ('Clamp', 'Spacer'):
        operations = [make_harvest_operation(n + 1, seconds=random.choice([60.0, 240.0, 480.0]))
                      for n in range(4)]
        operations += [make_harvest_operation(n + 5, slot=4, seconds=120.0, tool=drill)
                       for n in range(2)]
        records.append(make_harvest_record(operations, path=rf'C:\Parts\Demo\{part}.mcam'))
    harvest = base / 'harvest.jsonl'
    harvest.write_text(''.join(json.dumps(record) + '\n' for record in records), encoding='utf-8')
    actions.import_scan_file(AppState(), harvest, base)

    keys = [make_observation('x', tool=tool).cutter_key for tool in TOOLS]
    actions.merge_cutters(AppState(), keys[:2], base)
    actions.pick_many_for_library(
        AppState(), [{'cutterKey': key, 'assemblyKey': None} for key in keys[2:8]], True, base)


def page(dist: Path, out: Path, base: Path) -> None:
    """Copy the built palette to `out` with a stand-in for Fusion's bridge
    that answers from views worked out here."""
    state = AppState()
    view = actions.view(state, base)
    view['notice'] = ''
    details = {}
    for row in view['tally']:
        actions.show_cutter(state, row['cutter_key'])
        details[row['cutter_key']] = actions.view(state, base)
    state = AppState()
    actions.open_similar(state)
    similar = actions.view(state, base)

    shutil.copytree(dist, out, dirs_exist_ok=True)
    bridge = f"""
<script>
const base = {json.dumps(view)}
const details = {json.dumps(details)}
const similar = {json.dumps(similar)}
const asked = new URLSearchParams(location.search)
const theme = asked.get('theme') || undefined
let open = asked.get('open') ? base.tally[Number(asked.get('open'))].cutter_key : null
let similarOpen = asked.get('similar') === '1', unit = 'in'
window.adsk = {{ fusionSendData: async (action, data) => {{
  const sent = JSON.parse(data || '{{}}')
  if (action === 'show_cutter' && details[sent.cutterKey]) open = sent.cutterKey
  if (action === 'close_cutter') open = null
  if (action === 'open_similar') similarOpen = true
  if (action === 'close_similar') similarOpen = false
  if (action === 'set_display_unit') unit = sent.unit
  const shown = similarOpen ? similar : open ? details[open] : base
  return JSON.stringify(Object.assign({{}}, shown, {{ theme, displayUnit: unit }}))
}} }}
</script>
"""
    index = out / 'index.html'
    html = index.read_text(encoding='utf-8')
    changed, count = re.subn(r'(<script type="module")', lambda m: bridge + m.group(1), html, count=1)
    if count != 1:
        raise SystemExit('The built palette has no module script to put the stand-in before.')
    index.write_text(changed, encoding='utf-8')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--port', type=int, default=5198)
    parser.add_argument('--out', type=Path, help='write the page here and stop, without serving it')
    args = parser.parse_args()

    dist = REPO / 'webapp' / 'dist'
    if not (dist / 'index.html').exists():
        raise SystemExit('The palette is not built. Run:  cd webapp && npm ci && npm run build')
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder) / 'data'
        fill(base)
        out = args.out or Path(folder) / 'page'
        page(dist, out, base)
        if args.out:
            print(f'Written to {out}')
            return
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
        with http.server.ThreadingHTTPServer(('127.0.0.1', args.port), handler) as server:
            print(f'http://localhost:{args.port}/   (Ctrl+C to stop)')
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == '__main__':
    main()
