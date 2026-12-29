"""FUSION: read a program's setups, operations, settings and tools.

Only reads. Nothing here changes, regenerates or saves anything.
"""

from __future__ import annotations

import json
from typing import Any

import adsk.cam
import adsk.core

from camchanges_lib import tools, values
from camchanges_lib.guarded import Reader, items, quiet, short_type, words

# getMachiningTime needs a feed scale (%), a rapid rate (cm/s) and a tool
# change time (s). Only distances and feed time are used, which do not depend
# on the last two.
_FEED_SCALE, _RAPID, _TOOL_CHANGE = 100.0, 10.0, 0.0

# Fusion titles the settings of every height just "From" and "Offset".
_HEIGHTS = {'clearanceHeight': 'Clearance height', 'retractHeight': 'Retract height',
            'feedHeight': 'Feed height', 'topHeight': 'Top height',
            'bottomHeight': 'Bottom height'}


class NoProgram(Exception):
    """The document holds no CAM data. The message is written for the user."""


def cam_product(doc: adsk.core.Document) -> adsk.cam.CAM:
    try:
        product = doc.products.itemByProductType('CAMProductType')
    except RuntimeError:   # raised when the file was never opened in Manufacture
        product = None
    cam = adsk.cam.CAM.cast(product)
    if cam is None or cam.setups.count == 0:
        raise NoProgram('has no Manufacturing setups')
    return cam


def read(cam: adsk.cam.CAM, reader: Reader) -> tuple[list[dict], dict[str, dict]]:
    """The setups, and the tools their operations use by content key."""
    tool_table: dict[str, dict] = {}
    titles: dict[tuple[str, str], str] = {}
    setups = []
    for setup in items(cam.setups):
        machine = reader.get('machine', lambda: setup.machine)
        operations: list[dict] = []
        _walk(cam, reader, setup.children, [], operations, tool_table, titles)
        for k, operation in enumerate(operations):
            operation['previous'] = operations[k - 1]['name'] if k else ''
        setups.append({
            **_base(reader, setup, 'setup', titles),
            'part': _part_box(reader, setup),
            'machine': ' '.join(p for p in (machine.vendor, machine.model) if p) if machine else '',
            'wcs': reader.get('work coordinate system',
                              lambda: [round(v, 7) for v in setup.workCoordinateSystem.asArray()]),
            'operations': operations,
        })
    return setups, tool_table


def _part_box(reader: Reader, setup: adsk.cam.Setup) -> list[float] | None:
    """Around what the setup machines, without its fixture. None when nothing
    was picked, which to Fusion means everything."""
    models = items(reader.get('setup model', lambda: setup.models))
    boxes = [box for box in (_place(model).get('box') for model in models) if box]
    if not boxes:
        return None
    return ([min(b[k] for b in boxes) for k in range(3)]
            + [max(b[k + 3] for b in boxes) for k in range(3)])


def _walk(cam: adsk.cam.CAM, reader: Reader, children: Any, path: list[str],
          out: list[dict], tool_table: dict[str, dict], titles: dict) -> None:
    """Every operation, folder and pattern, in the order of the browser."""
    for child in items(children):
        kind = short_type(child)
        if kind in ('CAMFolder', 'CAMPattern'):
            strategy = 'folder' if kind == 'CAMFolder' else 'pattern'
            entry = _base(reader, child, strategy, titles)
            # A folder without settings of its own only matters as a place.
            if entry['settings']:
                out.append({**entry, 'folder': ' / '.join(path)})
            _walk(cam, reader, child.children, path + [child.name], out, tool_table, titles)
            continue
        operation = adsk.cam.Operation.cast(child)
        strategy = reader.get('operation type', lambda: child.strategy, '') or kind
        entry = {**_base(reader, child, strategy, titles), 'folder': ' / '.join(path)}
        if operation is not None:
            entry['tool'] = _tool(reader, operation, tool_table)
            preset = reader.get('cutting data preset', lambda: operation.toolPreset)
            entry['preset'] = preset.name if preset else ''
            entry['toolpath'] = _toolpath(cam, operation)
        out.append(entry)


def _base(reader: Reader, item: Any, strategy: str, titles: dict) -> dict:
    return {
        'id': str(item.operationId),
        'name': item.name,
        'strategy': strategy,
        'suppressed': reader.get('suppressed', lambda: item.isSuppressed, False),
        'optional': reader.get('optional', lambda: item.isOptional, False),
        'protected': reader.get('protected', lambda: item.isProtected, False),
        'notes': reader.get('notes', lambda: item.notes, '') or '',
        'settings': _settings(reader, item, strategy, titles),
    }


def _settings(reader: Reader, item: Any, strategy: str, titles: dict) -> dict[str, dict]:
    parameters = reader.get('settings', lambda: item.parameters)
    found = {}
    for parameter in items(parameters):
        name = parameter.name
        key = (strategy, name)
        if key not in titles:   # the same for every operation of a kind
            title = reader.get('setting title', lambda: parameter.title, '') or name
            height = _HEIGHTS.get(name.split('_')[0])
            titles[key] = f'{height}: {title}' if height else title
        shown = bool(parameter.isVisible and parameter.isEnabled)
        entry: dict = {'t': titles[key], 's': shown}
        value = reader.get(f'value of “{titles[key]}”', lambda: parameter.value) if shown \
            else quiet(lambda: parameter.value)
        kind = short_type(value) if value is not None else ''
        if kind == 'CadContours2dParameterValue':
            entry['sel'] = _curves(reader, value) if shown else []
        elif kind == 'CadObjectParameterValue':
            entry['sel'] = _objects(reader, value) if shown else []
        else:
            entry['e'] = parameter.expression
            if kind in ('FloatParameterValue', 'IntegerParameterValue', 'BooleanParameterValue',
                        'StringParameterValue', 'ChoiceParameterValue'):
                entry['v'] = quiet(lambda: value.value)
            if kind == 'ChoiceParameterValue' and shown:
                entry['n'] = _choice_name(value)
            if kind == 'FloatParameterValue':
                entry['k'] = (values.SURFACE_SPEED if name == 'tool_surfaceSpeed'
                              else int(value.type))
            if shown:
                entry['w'] = bool(parameter.isEditable)
                entry['d'] = entry['e'] == quiet(lambda: parameter.systemDefaultExpression)
        found[name] = entry
    return found


def _choice_name(value: Any) -> str:
    """What Fusion's own dialog calls a choice: '100%' for 'level10'."""
    listed = quiet(value.getChoices)
    if not listed:
        return ''
    names, held = listed[-2:]   # the held ones are written as expressions
    return dict(zip(held, names)).get(f"'{value.value}'", '')


def _objects(reader: Reader, value: Any) -> list[dict]:
    chosen = reader.get('selected geometry', lambda: value.value) or []
    return [_place(entity) for entity in chosen]


def _curves(reader: Reader, value: Any) -> list[dict]:
    found = []
    for selection in items(reader.get('selected contours', value.getCurveSelections)):
        kind = words(short_type(selection)).replace(' selection', '').lower()
        geometry = reader.get('selected contours', lambda: selection.inputGeometry) or []
        boxes = [_place(entity).get('box') for entity in geometry]
        found.append({'kind': kind, 'box': sorted(b for b in boxes if b)})
    return found


def _place(entity: Any) -> dict:
    """What a selected thing is and where, to 0.01 mm."""
    kind = words(short_type(entity).replace('BRep', '')).lower()
    box = quiet(lambda: entity.boundingBox)
    if box is None:
        return {'kind': kind}
    return {'kind': kind, 'box': [round(v, 3) + 0.0 for p in (box.minPoint, box.maxPoint)
                                  for v in (p.x, p.y, p.z)]}


def _tool(reader: Reader, operation: adsk.cam.Operation, table: dict[str, dict]) -> str:
    tool = reader.get('tool', lambda: operation.tool)
    if tool is None:
        return ''
    data = json.loads(tool.toJson())
    key = tools.content_key(data)
    table.setdefault(key, data)
    return key


def _toolpath(cam: adsk.cam.CAM, operation: adsk.cam.Operation) -> dict:
    if not operation.hasToolpath:
        return {'state': 'none'}
    if not operation.isToolpathValid:
        return {'state': 'out of date'}
    # Fusion raises for some operations even when the toolpath is valid.
    time = quiet(lambda: cam.getMachiningTime(operation, _FEED_SCALE, _RAPID, _TOOL_CHANGE))
    if time is None:
        return {'state': 'valid'}
    return {'state': 'valid', 'time': time.totalFeedTime, 'feed': time.feedDistance,
            'rapid': time.rapidDistance}
