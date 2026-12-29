"""FUSION: read the CAD side of a program: features, dimensions, bodies, links."""

from __future__ import annotations

from typing import Any

import adsk.cam
import adsk.core
import adsk.fusion

from camchanges_lib.guarded import Reader, items, quiet, short_type, unversioned, words


def design_of(doc: adsk.core.Document) -> adsk.fusion.Design | None:
    try:
        product = doc.products.itemByProductType('DesignProductType')
    except RuntimeError:
        product = None
    return adsk.fusion.Design.cast(product)


def read(doc: adsk.core.Document, cam: adsk.cam.CAM, reader: Reader) -> tuple[dict, str]:
    """The design, and the document's length unit."""
    design = design_of(doc)
    if design is None:
        return ({'history': False, 'features': [], 'dimensions': [], 'bodies': [], 'links': []},
                'mm')
    history = design.designType == adsk.fusion.DesignTypes.ParametricDesignType
    dimensions = _dimensions(design, reader)
    bodies = _bodies(design.rootComponent, '', reader)
    for model in items(reader.get('manufacturing models', lambda: cam.manufacturingModels)):
        occurrence = reader.get('manufacturing model', lambda: model.occurrence)
        if occurrence is not None:
            bodies += _bodies(occurrence, f'{model.name}: ', reader)
    return ({
        'history': history and design.timeline.count > 0,
        'features': _features(design, dimensions, reader) if history else [],
        'dimensions': dimensions,
        'bodies': _numbered(bodies),
        'links': _links(doc, reader),
    }, design.unitsManager.defaultLengthUnits)


def _features(design: adsk.fusion.Design, dimensions: list[dict], reader: Reader) -> list[dict]:
    by_owner: dict[str, list[str]] = {}
    for dimension in dimensions:
        by_owner.setdefault(dimension['owner'], []).append(dimension['name'])
    found = []
    for step in _steps(design.timeline):
        entity = quiet(lambda: step.entity)   # none for steps with no single object
        found.append({
            'name': step.name,
            'type': words(short_type(entity)) if entity else 'Timeline step',
            'suppressed': reader.get('feature state', lambda: step.isSuppressed, False),
            'dimensions': sorted(by_owner.get(step.name, [])),
        })
    return found


def _steps(timeline: adsk.fusion.Timeline) -> list:
    """The timeline without its groups. An open group's steps are also listed
    beside it, so they are taken from the group only."""
    steps = []
    for step in items(timeline):
        if step.isGroup:
            steps += items(adsk.fusion.TimelineGroup.cast(step))
        elif step.parentGroup is None:
            steps.append(step)
    return steps


def _dimensions(design: adsk.fusion.Design, reader: Reader) -> list[dict]:
    units = design.unitsManager
    found = []
    for parameter in items(design.allParameters):
        model = adsk.fusion.ModelParameter.cast(parameter)
        value = quiet(lambda: parameter.value)
        text = '' if value is None else reader.get(
            'dimension', lambda: units.formatInternalValue(value, parameter.unit, True), '')
        owner = quiet(lambda: model.createdBy) if model else None
        found.append({
            'name': parameter.name,
            'expression': parameter.expression,
            'value': value,
            'text': text,
            'user': model is None,
            'component': unversioned(quiet(lambda: model.component.name) or '') if model else '',
            'role': (quiet(lambda: model.role) or '') if model else '',
            'owner': _owner_name(owner) if owner else '',
        })
    return found


def _owner_name(owner: Any) -> str:
    """The feature's name, or the sketch's for a sketch dimension."""
    name = quiet(lambda: owner.name)
    if name:
        return name
    sketch = quiet(lambda: owner.parentSketch)
    return sketch.name if sketch else ''


def _bodies(top: Any, prefix: str, reader: Reader) -> list[dict]:
    """Bodies of a component or occurrence and all below it, each where it
    sits in the assembly."""
    if short_type(top) == 'Component':
        found = [_body(b, '', prefix, reader) for b in items(top.bRepBodies)]
        for occurrence in items(top.allOccurrences):
            found += [_body(b, occurrence.fullPathName, prefix, reader)
                      for b in items(occurrence.bRepBodies)]
        return found
    found = [_body(b, top.name, prefix, reader) for b in items(top.bRepBodies)]
    for child in items(top.childOccurrences):
        found += _bodies(child, prefix, reader)
    return found


def _body(body: adsk.fusion.BRepBody, path: str, prefix: str, reader: Reader) -> dict:
    path = unversioned(path)
    box = reader.get('body size', lambda: body.boundingBox)
    return {
        'name': body.name,
        'where': f'{prefix}{path.replace("+", " / ")}'.strip(': '),
        'path': f'{prefix}{path}/{body.name}',
        'volume': reader.get('body volume', lambda: body.volume),
        'area': reader.get('body area', lambda: body.area),
        'faces': reader.get('body faces', lambda: body.faces.count),
        'material': quiet(lambda: body.material.name) or '',
        'visible': bool(quiet(lambda: body.isVisible)),
        'box': [v for p in (box.minPoint, box.maxPoint) for v in (p.x, p.y, p.z)] if box else None,
    }


def _numbered(bodies: list[dict]) -> list[dict]:
    """Give each body a key; bodies that share a name are told apart by order."""
    seen: dict[str, int] = {}
    for body in bodies:
        path = body.pop('path')
        seen[path] = seen.get(path, 0) + 1
        body['key'] = path if seen[path] == 1 else f'{path}#{seen[path]}'
    return bodies


def _links(doc: adsk.core.Document, reader: Reader) -> list[dict]:
    found = []
    for reference in items(reader.get('linked designs', lambda: doc.documentReferences)):
        file = reader.get('linked design', lambda: reference.dataFile)
        if file is not None:
            found.append({'id': file.id, 'name': file.name, 'version': reference.version})
    return found
