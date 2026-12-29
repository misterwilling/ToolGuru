"""Work out what changed between two fingerprints of one program.

Pure Python: takes the dicts that `read_cam` and `read_design` build, and
gives one dict that both the palette and the report show.

Every change has an id that stays the same when the comparison is run again,
so a note written on it can be found later.

Three kinds of line are kept apart:
- `changes`: what somebody edited (its typed entry or formula is different);
- `follows`: values that moved although their formula is the same;
- toolpath figures, which always follow from the rest.
"""

from __future__ import annotations

import math

from camchanges_lib import matching, summary, tools, values

_TOOLPATH_SMALL = 0.005   # half a percent: recalculation noise, not a change


def compare(before: dict, after: dict) -> dict:
    unit = after.get('unit') or 'mm'
    context = _Context(before, after, unit)
    setups = _setups(context)
    sections = setups + [s for s in (
        _tools_section(context), _dimensions(context), _features(context),
        _bodies(context), _parts(context)) if s['entries']]
    comparison = {
        'job': after['file']['name'],
        'before': before['file'],
        'base': before['content'],
        'after': after['file'],
        'warnings': _warnings(context),
        'sections': [s for s in sections if s['entries']],
        'counts': _counts(sections),
    }
    comparison['summary'] = summary.build(before, after, comparison, unit, context.angle,
                                          context.setup_pairs, context.op_pairs)
    return comparison


class _Context:
    def __init__(self, before: dict, after: dict, unit: str) -> None:
        self.before, self.after, self.unit = before, after, unit
        self.angle_before = values.angle_factor(_all_settings(before))
        self.angle_after = values.angle_factor(_all_settings(after))
        # What Fusion measures angles in does not depend on the file.
        self.angle = self.angle_after or self.angle_before
        self.tool_pairs: dict[tuple[str, str], list[str]] = {}
        self.matched_by_name: list[str] = []
        self.setup_pairs: list[tuple[int, int]] = []
        self.op_pairs: list[tuple[str, str]] = []

    def tool(self, side: dict, operation: dict) -> dict | None:
        return side['tools'].get(operation.get('tool') or '')


def _all_settings(snapshot: dict) -> list[dict]:
    found = []
    for setup in snapshot['setups']:
        found.extend(setup['settings'].values())
        for operation in setup['operations']:
            found.extend(operation['settings'].values())
    return found


# --- One entry's lines ----------------------------------------------------------

def _line(owner: str, key: str, label: str, before: str, after: str) -> dict:
    return {'id': f'{owner}/{key}', 'key': key, 'label': label,
            'before': before, 'after': after}


def _entry(id_: str, title: str, kind: str = 'changed', detail: str = '') -> dict:
    return {'id': id_, 'title': title, 'kind': kind, 'detail': detail,
            'changes': [], 'follows': []}


def _settings(context: _Context, entry: dict, before: dict, after: dict,
              tool_changed: bool) -> None:
    """Sort the settings that differ into edits and what followed from them.
    A setting Fusion hides or greys out has no effect, so it is left out."""
    for name, new in after.items():
        old = before.get(name)
        if not new.get('s'):
            continue
        if 'sel' in new:
            if old is not None:
                _selection(context, entry, name, old, new)
            continue
        if old is None or not old.get('s'):
            # It applies now and did not before: say what it is set to.
            if old is None or not values.same(old, new):
                entry['changes'].append(_line(
                    entry['id'], name, new['t'], 'not used',
                    values.text(new, context.unit, context.angle)))
            elif not _is_switch_off(new):
                entry['follows'].append(_line(
                    entry['id'], name, new['t'], 'not used',
                    values.text(new, context.unit, context.angle, formula=False)))
            continue
        if values.same(old, new):
            continue
        follows = (old.get('e') == new.get('e') or not new.get('w', True)
                   or (tool_changed and _describes_tool(name)))
        shown = values.pair(old, new, context.unit, context.angle, formula=not follows)
        line = _line(entry['id'], name, new['t'], *shown)
        entry['follows' if follows else 'changes'].append(line)


def _is_switch_off(setting: dict) -> bool:
    return setting.get('v') is False


# Settings that only repeat what the tool is. Speeds, feeds and coolant also
# start with "tool_" but belong to the operation.
_OPERATION_WORDS = ('feed', 'speed', 'spindle', 'coolant', 'ramp', 'plunge', 'clockwise')


def _describes_tool(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith('tool_') and not any(
        word in lowered for word in _OPERATION_WORDS)


def _selection(context: _Context, entry: dict, name: str, old: dict, new: dict) -> None:
    a, b = list(old.get('sel') or []), list(new.get('sel') or [])
    if _selection_key(a) == _selection_key(b):
        return
    before, after = _selection_text(a), _selection_text(b)
    if before == after:
        before, after = before, f'{after}, but different ones or in a different place'
    entry['changes'].append(_line(entry['id'], name, new['t'], before, after))


def _selection_key(items: list[dict]) -> list[str]:
    return sorted(f"{i['kind']}{i.get('box')}" for i in items)


def _selection_text(items: list[dict]) -> str:
    if not items:
        return 'nothing selected'
    counts: dict[str, int] = {}
    for item in items:
        counts[item['kind']] = counts.get(item['kind'], 0) + 1
    return ', '.join(f'{n} {kind}{_plural(kind) if n != 1 else ""}'
                     for kind, n in counts.items())


def _plural(word: str) -> str:
    return 'ies' if word.endswith('y') else 's'


# --- Setups and operations --------------------------------------------------------

def _setups(context: _Context) -> list[dict]:
    old, new = context.before['setups'], context.after['setups']
    setup_pairs = matching.pair_up(
        old, new, [lambda s: s['id'], lambda s: s['name']],
        lambda a, b: True)
    left = [i for i in range(len(old)) if i not in {p[0] for p in setup_pairs}]
    right = [j for j in range(len(new)) if j not in {p[1] for p in setup_pairs}]
    setup_pairs += [(i, j, 2) for i, j in zip(left, right)]   # rebuilt: by their order
    partner = {j: i for i, j, _ in setup_pairs}
    old_ops = [{**op, 'setup': i} for i, s in enumerate(old) for op in s['operations']]
    new_ops = [{**op, 'setup': j} for j, s in enumerate(new) for op in s['operations']]
    op_pairs = _pair_operations(context, old_ops, new_ops)
    context.setup_pairs = [(i, j) for i, j, _ in setup_pairs]
    context.op_pairs = [(old_ops[i]['id'], new_ops[j]['id']) for i, j, _ in op_pairs]
    setup_moves = _moves([(i, j) for i, j, _ in setup_pairs])
    op_moves = _moves([(i, j) for i, j, _ in op_pairs])

    sections = []
    for j, setup in enumerate(new):
        i = partner.get(j)
        section = {'id': f"setup:{setup['id']}", 'kind': 'setup',
                   'title': setup['name'], 'entries': []}
        own = _entry(section['id'], 'Setup', 'added' if i is None else 'changed',
                     setup.get('machine', ''))
        if i is None:
            section['entries'].append(own)
        else:
            _setup_changes(context, own, old[i], setup, j in setup_moves)
            if own['changes'] or own['follows']:
                section['entries'].append(own)
        entries = []
        for a, b, _ in op_pairs:
            if new_ops[b]['setup'] == j:
                entry = _operation(context, old_ops[a], new_ops[b], b in op_moves,
                                   old[old_ops[a]['setup']]['name']
                                   if partner.get(j) != old_ops[a]['setup'] else '')
                if entry['changes'] or entry['follows']:
                    entries.append(entry)
        paired_new = {b for _, b, _ in op_pairs}
        paired_old = {a for a, _, _ in op_pairs}
        entries += [_whole(context, context.after, op, 'added')
                    for n, op in enumerate(new_ops) if op['setup'] == j and n not in paired_new]
        entries += [_whole(context, context.before, op, 'removed')
                    for n, op in enumerate(old_ops)
                    if i is not None and op['setup'] == i and n not in paired_old]
        section['entries'] += sorted(entries, key=_size, reverse=True)
        sections.append(section)

    paired = {i for i, _, _ in setup_pairs}
    paired_old = {a for a, _, _ in op_pairs}
    for i, setup in enumerate(old):
        if i in paired:
            continue
        id_ = f"setup:removed:{setup['id']}"
        entry = _entry(id_, 'Setup', 'removed', setup.get('machine', ''))
        lost = [_whole(context, context.before, op, 'removed')
                for n, op in enumerate(old_ops) if op['setup'] == i and n not in paired_old]
        sections.append({'id': id_, 'kind': 'setup', 'title': setup['name'],
                         'entries': [entry] + lost})
    return sections


def _pair_operations(context: _Context, old: list[dict], new: list[dict]
                     ) -> list[tuple[int, int, int]]:
    def tool_name(side: dict, op: dict) -> str:
        return tools.label(side['tools'].get(op.get('tool') or ''))

    old = [{**op, 'tool_name': tool_name(context.before, op)} for op in old]
    new = [{**op, 'tool_name': tool_name(context.after, op)} for op in new]
    pairs = matching.pair_up(
        old, new,
        [lambda o: o['id'],
         lambda o: (o['name'], o['strategy'], o['tool_name']),
         lambda o: (o['name'], o['strategy'])],
        # The kind of operation never changes, so an id that now belongs to
        # another kind was reused.
        lambda a, b: a['strategy'] == b['strategy'])
    context.matched_by_name = [new[j]['name'] for _, j, rank in pairs if rank > 0]
    return pairs


def _moves(pairs: list[tuple[int, int]]) -> set[int]:
    """Which new positions hold something that was moved."""
    in_order = sorted(pairs, key=lambda p: p[1])
    return {in_order[k][1] for k in matching.moved([i for i, _ in in_order])}


def _common(entry: dict, old: dict, new: dict) -> None:
    owner = entry['id']
    if old['name'] != new['name']:
        entry['changes'].append(_line(owner, 'name', 'Name', old['name'], new['name']))
    for key, label in (('suppressed', 'Suppressed'), ('optional', 'Optional'),
                       ('protected', 'Protected')):
        if bool(old.get(key)) != bool(new.get(key)):
            entry['changes'].append(_line(
                owner, key, label, 'On' if old.get(key) else 'Off',
                'On' if new.get(key) else 'Off'))
    if (old.get('notes') or '') != (new.get('notes') or ''):
        entry['changes'].append(_line(owner, 'notes', 'Notes in Fusion',
                                      old.get('notes') or 'none', new.get('notes') or 'none'))


def _setup_changes(context: _Context, entry: dict, old: dict, new: dict, moved: bool) -> None:
    _common(entry, old, new)
    if moved:
        entry['changes'].append(_line(entry['id'], 'order', 'Order', 'earlier place',
                                      'moved among the setups'))
    if old.get('machine') != new.get('machine'):
        entry['changes'].append(_line(entry['id'], 'machine', 'Machine',
                                      old.get('machine') or 'none', new.get('machine') or 'none'))
    _settings(context, entry, old['settings'], new['settings'], False)
    _origin(context, entry, old.get('wcs'), new.get('wcs'))


def _origin(context: _Context, entry: dict, old: list | None, new: list | None) -> None:
    """The work coordinate system, from Fusion's 4x4 matrix (row by row, cm)."""
    if not old or not new:
        return
    shift = [new[k] - old[k] for k in (3, 7, 11)]
    if any(abs(d) > 1e-4 for d in shift):
        text = ', '.join(f'{axis} {values.length_text(d, context.unit)}'
                         for axis, d in zip('XYZ', shift) if abs(d) > 1e-4)
        entry['follows'].append(_line(entry['id'], 'origin', 'Work origin in the model',
                                      'as before', f'moved by {text}'))
    if any(abs(new[k] - old[k]) > 1e-6 for k in (0, 1, 2, 4, 5, 6, 8, 9, 10)):
        entry['follows'].append(_line(entry['id'], 'orientation', 'Work axis directions',
                                      'as before', _turn(old, new)))


def _turn(old: list, new: list) -> str:
    """'work axes turned 180° about Z', where it is about one of the model's axes."""
    # Both are rotations, so new x old^T is the turn from one to the other.
    turn = [[sum(new[4 * i + k] * old[4 * j + k] for k in range(3)) for j in range(3)] for i in range(3)]
    angle = math.degrees(math.acos(max(-1.0, min(1.0, (sum(turn[k][k] for k in range(3)) - 1) / 2))))
    about = [k for k in range(3) if abs(turn[k][k] - 1) < 1e-6]
    return f'work axes turned {angle:.0f}° about the model\'s {"XYZ"[about[0]]}' if len(about) == 1 else 'turned'


def _operation(context: _Context, old: dict, new: dict, moved: bool, from_setup: str) -> dict:
    entry = _entry(f"op:{new['id']}", new['name'], 'changed',
                   tools.label(context.tool(context.after, new)) if new.get('tool') else '')
    _common(entry, old, new)
    if from_setup:
        entry['changes'].append(_line(entry['id'], 'setup', 'Setup', from_setup, 'moved here'))
    elif old.get('folder', '') != new.get('folder', ''):
        entry['changes'].append(_line(entry['id'], 'folder', 'Folder',
                                      old.get('folder') or 'none', new.get('folder') or 'none'))
    elif moved:
        entry['changes'].append(_line(entry['id'], 'order', 'Order in the program',
                                      f"after “{old['previous']}”" if old.get('previous') else 'first',
                                      f"after “{new['previous']}”" if new.get('previous') else 'first'))
    tool_a, tool_b = context.tool(context.before, old), context.tool(context.after, new)
    tool_changed = False
    if tool_a or tool_b:
        key_a = tools.content_key(tool_a) if tool_a else ''
        key_b = tools.content_key(tool_b) if tool_b else ''
        tool_changed = key_a != key_b
        if tool_changed:
            context.tool_pairs.setdefault((old.get('tool') or '', new.get('tool') or ''),
                                          []).append(new['name'])
            name_a, name_b = tools.label(tool_a), tools.label(tool_b)
            if name_a == name_b:
                name_b = f'{name_b}, edited (see Tools)'
            entry['changes'].append(_line(entry['id'], 'tool', 'Tool', name_a, name_b))
    if (old.get('preset') or '') != (new.get('preset') or ''):
        entry['changes'].append(_line(entry['id'], 'preset', 'Cutting data preset',
                                      old.get('preset') or 'none', new.get('preset') or 'none'))
    _settings(context, entry, old['settings'], new['settings'], tool_changed)
    _toolpath(context, entry, old.get('toolpath') or {}, new.get('toolpath') or {})
    return entry


def _toolpath(context: _Context, entry: dict, old: dict, new: dict) -> None:
    owner = entry['id']
    # Opening an older version can leave its toolpaths or in-process stock
    # needing a regenerate. That is Fusion's doing, not an edit.
    if old.get('state') != new.get('state') and old.get('state') != 'out of date':
        entry['follows'].append(_line(owner, 'toolpath', 'Toolpath',
                                      old.get('state') or 'none', new.get('state') or 'none'))
    for key, label in (('time', 'Cutting time'), ('feed', 'Cutting distance'),
                       ('rapid', 'Rapid distance')):
        a, b = old.get(key), new.get(key)
        if a is None or b is None or math.isclose(a, b, rel_tol=_TOOLPATH_SMALL, abs_tol=0.05):
            continue
        percent = f' ({(b - a) / a * 100:+.0f}%)' if a else ''
        show = _duration if key == 'time' else (
            lambda cm: values.length_text(cm, context.unit, 1))
        entry['follows'].append(_line(owner, f'toolpath.{key}', label, show(a), show(b) + percent))


def _duration(seconds: float) -> str:
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f'{hours} h {minutes:02d} min'
    return f'{minutes} min {secs:02d} s' if minutes else f'{secs} s'


def _whole(context: _Context, side: dict, op: dict, kind: str) -> dict:
    """An operation that is only in one of the versions."""
    entry = _entry(f"op:{kind}:{op['id']}", op['name'], kind,
                   tools.label(context.tool(side, op)) if op.get('tool') else '')
    if kind == 'added':
        # What the programmer needs to know about something new to them:
        # everything that is set to other than Fusion's own default.
        for name, setting in op['settings'].items():
            if setting.get('s') and setting.get('d') is False and 'sel' not in setting:
                entry['follows'].append(_line(
                    entry['id'], name, setting['t'], '',
                    values.text(setting, context.unit, context.angle)))
    return entry


def _size(entry: dict) -> int:
    """How big a change is, to list the biggest first."""
    if entry['kind'] != 'changed':
        return 1000
    keys = {line['key'] for line in entry['changes']}
    return (100 * ('tool' in keys) + 80 * ('suppressed' in keys)
            + 5 * len(entry['changes']) + min(len(entry['follows']), 4))


# --- Tools ------------------------------------------------------------------------

def _tools_section(context: _Context) -> dict:
    entries = []
    for (old_key, new_key), names in context.tool_pairs.items():
        old, new = context.before['tools'].get(old_key), context.after['tools'].get(new_key)
        if not old or not new:
            continue
        lines = tools.differences(old, new)
        id_ = f'tool:{tools.content_key(old)}:{tools.content_key(new)}'
        entry = _entry(id_, f'{tools.label(old)} → {tools.label(new)}'
                       if tools.label(old) != tools.label(new) else tools.label(new),
                       'changed', f'Used in: {", ".join(names)}')
        entry['changes'] = [_line(id_, l['key'], l['label'], l['before'], l['after'])
                            for l in lines]
        entries.append((len(names), entry))
    entries.sort(key=lambda e: e[0], reverse=True)
    return {'id': 'tools', 'kind': 'tools', 'title': 'Tools and holders',
            'entries': [e for _, e in entries]}


# --- CAD ---------------------------------------------------------------------------

def _dimensions(context: _Context) -> dict:
    old = {(p['component'], p['name']): p for p in context.before['design']['dimensions']}
    new = {(p['component'], p['name']): p for p in context.after['design']['dimensions']}
    edited, followed = _entry('dims', 'Dimensions and parameters'), []
    for key, b in new.items():
        a = old.get(key)
        # A new or deleted feature brings its dimensions with it; those are
        # told by the feature. User parameters have no feature.
        if a is None:
            if b['user']:
                edited['changes'].append(_line('dims', f'{key[0]}.{key[1]}', _dimension_label(b),
                                               'not there', _dimension_text(b)))
            continue
        if a['value'] is not None and b['value'] is not None:
            equal = math.isclose(a['value'], b['value'], rel_tol=1e-6, abs_tol=1e-7)
        else:
            equal = a['expression'] == b['expression']
        if equal:
            continue
        follows = a['expression'] == b['expression']
        line = _line('dims', f'{key[0]}.{key[1]}', _dimension_label(b),
                     _dimension_text(a, not follows), _dimension_text(b, not follows))
        (followed if follows else edited['changes']).append(line)
    for key, a in old.items():
        if key not in new and a['user']:
            edited['changes'].append(_line('dims', f'{key[0]}.{key[1]}', _dimension_label(a),
                                           _dimension_text(a), 'removed'))
    edited['follows'] = followed
    return {'id': 'dims', 'kind': 'cad', 'title': 'CAD: dimensions',
            'entries': [edited] if edited['changes'] or followed else []}


def _dimension_label(p: dict) -> str:
    owner = ' '.join(part for part in (p.get('owner'), p.get('role')) if part)
    return f"{p['name']} ({owner})" if owner else p['name']


def _dimension_text(p: dict, formula: bool = True) -> str:
    if formula and p.get('text') and not values.is_literal(p['expression']):
        return f"{p['text']}  (formula: {p['expression']})"
    return p.get('text') or p['expression']


def _counted(features: list[dict]) -> list[dict]:
    """Components repeat names such as 'Sketch1'; those are told apart by order."""
    seen: dict[tuple[str, str], int] = {}
    found = []
    for f in features:
        key = (f['name'], f['type'])
        seen[key] = seen.get(key, 0) + 1
        found.append({**f, 'nth': seen[key]})
    return found


def _feature_id(f: dict) -> str:
    return f['name'] if f['nth'] == 1 else f"{f['name']}#{f['nth']}"


def _features(context: _Context) -> dict:
    old = _counted(context.before['design']['features'])
    new = _counted(context.after['design']['features'])
    pairs = matching.pair_up(old, new, [
        lambda f: (f['name'], f['type'], f['nth']),
        # Renamed: the names of its dimensions stay.
        lambda f: (f['type'], tuple(f['dimensions'])) if f['dimensions'] else None])
    moves = _moves([(i, j) for i, j, _ in pairs])
    entries = []
    for i, j, _ in pairs:
        a, b = old[i], new[j]
        entry = _entry(f"feature:{b['type']}:{_feature_id(b)}", b['name'], 'changed', b['type'])
        if a['name'] != b['name']:
            entry['changes'].append(_line(entry['id'], 'name', 'Name', a['name'], b['name']))
        if a['suppressed'] != b['suppressed']:
            entry['changes'].append(_line(entry['id'], 'suppressed', 'Suppressed',
                                          'On' if a['suppressed'] else 'Off',
                                          'On' if b['suppressed'] else 'Off'))
        if j in moves:
            entry['changes'].append(_line(entry['id'], 'order', 'Order in the timeline',
                                          f'step {i + 1}', f'step {j + 1}'))
        if entry['changes']:
            entries.append(entry)
    seen_old, seen_new = {i for i, _, _ in pairs}, {j for _, j, _ in pairs}
    entries += [_entry(f"feature:added:{f['type']}:{_feature_id(f)}", f['name'], 'added', f['type'])
                for j, f in enumerate(new) if j not in seen_new]
    entries += [_entry(f"feature:removed:{f['type']}:{_feature_id(f)}", f['name'], 'removed', f['type'])
                for i, f in enumerate(old) if i not in seen_old]
    return {'id': 'features', 'kind': 'cad', 'title': 'CAD: features',
            'entries': sorted(entries, key=lambda e: e['kind'] == 'changed')}


def _bodies(context: _Context) -> dict:
    old = {b['key']: b for b in context.before['design']['bodies']}
    new = {b['key']: b for b in context.after['design']['bodies']}
    entries = []
    for key, b in new.items():
        a = old.get(key)
        if a is None:
            entries.append(_entry(f'body:{key}', b['name'], 'added', b['where']))
            continue
        entry = _entry(f'body:{key}', b['name'], 'changed', b['where'])
        unit = context.unit if context.unit in ('in', 'mm') else 'mm'
        cm = values._CM_PER[unit]
        for field, label, power, sign in (('volume', 'Volume', 3, '³'), ('area', 'Surface area', 2, '²')):
            if a[field] is None or b[field] is None or math.isclose(
                    a[field], b[field], rel_tol=1e-5, abs_tol=1e-6):
                continue
            entry['changes'].append(_line(
                entry['id'], field, label,
                *(f'{values.number_text(side[field] / cm ** power, 5)} {unit}{sign}'
                  for side in (a, b))))
        if a['faces'] != b['faces']:
            entry['changes'].append(_line(entry['id'], 'faces', 'Number of faces',
                                          str(a['faces']), str(b['faces'])))
        if a.get('material') != b.get('material'):
            entry['changes'].append(_line(entry['id'], 'material', 'Material',
                                          a.get('material') or 'none', b.get('material') or 'none'))
        if a['box'] and b['box']:
            size_a, size_b = _box_size(a['box']), _box_size(b['box'])
            if any(abs(x - y) > 1e-4 for x, y in zip(size_a, size_b)):
                entry['changes'].append(_line(
                    entry['id'], 'size', 'Overall size (X × Y × Z)',
                    *(' × '.join(values.length_text(s, context.unit) for s in size)
                      for size in (size_a, size_b))))
            elif any(abs(x - y) > 1e-4 for x, y in zip(a['box'], b['box'])):
                entry['changes'].append(_line(entry['id'], 'place', 'Position',
                                              'as before', 'moved'))
        if entry['changes']:
            entries.append(entry)
    entries += [_entry(f'body:{key}', a['name'], 'removed', a['where'])
                for key, a in old.items() if key not in new]
    return {'id': 'bodies', 'kind': 'cad', 'title': 'CAD: shape and size', 'entries': entries}


def _box_size(box: list[float]) -> list[float]:
    return [box[k + 3] - box[k] for k in range(3)]


def _parts(context: _Context) -> dict:
    """Linked designs: which version of each the program uses."""
    old = {p['id']: p for p in context.before['design']['links']}
    new = {p['id']: p for p in context.after['design']['links']}
    entry = _entry('links', 'Linked designs')
    for id_ in list(new) + [i for i in old if i not in new]:
        a, b = old.get(id_), new.get(id_)
        texts = [f"version {side['version']}" if side else 'not linked' for side in (a, b)]
        if texts[0] != texts[1]:
            entry['changes'].append(_line('links', id_, (b or a)['name'], *texts))
    return {'id': 'links', 'kind': 'cad', 'title': 'CAD: linked designs',
            'entries': [entry] if entry['changes'] else []}


# --- Overview ---------------------------------------------------------------------

def _counts(sections: list[dict]) -> dict:
    operations = [e for s in sections if s['kind'] == 'setup' for e in s['entries']
                  if e['id'].startswith('op:')]
    return {
        'operationsChanged': sum(1 for e in operations if e['kind'] == 'changed' and e['changes']),
        'operationsFollowed': sum(1 for e in operations if e['kind'] == 'changed' and not e['changes']),
        'operationsAdded': sum(1 for e in operations if e['kind'] == 'added'),
        'operationsRemoved': sum(1 for e in operations if e['kind'] == 'removed'),
        'tools': sum(len(s['entries']) for s in sections if s['kind'] == 'tools'),
        'cad': sum(len(e['changes']) or 1 for s in sections if s['kind'] == 'cad'
                   for e in s['entries']),
    }


def _warnings(context: _Context) -> list[str]:
    found = []
    if context.after['file'].get('unsaved'):
        found.append('The current version had unsaved edits when it was read. '
                     'They are included in this report.')
    if context.matched_by_name:
        found.append('These operations were matched by name because Fusion gave them a new '
                     'identity: ' + ', '.join(context.matched_by_name) + '.')
    older = sum(1 for s in context.before['setups'] for op in s['operations']
                if (op.get('toolpath') or {}).get('state') == 'out of date')
    if older:
        found.append(f'{older} toolpath{"" if older == 1 else "s"} in the older version needed '
                     'regenerating, so time and distance are not compared for '
                     f'{"it" if older == 1 else "them"}.')
    stale = [op['name'] for s in context.after['setups'] for op in s['operations']
             if (op.get('toolpath') or {}).get('state') == 'out of date']
    if stale:
        found.append('These toolpaths in the current version are out of date, so their time and distance are not '
                     'compared: ' + ', '.join(stale) + '.')
    if not context.after['design']['history'] or not context.before['design']['history']:
        found.append('The model has no feature history, so only its size and shape could be '
                     'compared.')
    for label, side in (('before', context.before), ('after', context.after)):
        if side['problems']:
            found.append(f'Fusion would not give some details of the “{label}” version: '
                         + '; '.join(side['problems']) + '.')
    return found
