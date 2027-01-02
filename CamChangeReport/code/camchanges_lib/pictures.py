"""FUSION: take the planned pictures in a copy that is closed without saving.

Which toolpaths show is part of a document, so nothing here may run in one that
the user has open.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import adsk
import adsk.cam
import adsk.core
import adsk.fusion

from camchanges_lib import read_cam, read_design
from camchanges_lib.guarded import items, quiet, short_type

# Lines are always one pixel wide, so a small picture has the thicker ones.
_WIDTH, _HEIGHT = 560, 420
_WAIT_S = 4.0            # for Fusion to draw; it usually takes half a second
_SETTLE_S = 0.8          # after a toolpath is switched off Fusion still gives the old picture for half of it
_WORKSPACE = 'CAMEnvironment'
# Checkboxes in Fusion itself, not in a document, so they are always put back.
_RAPIDS = ('IronShowHideToolpathMovesLinks', 'IronShowHideToolpathMovesConnection')
_LEADS = 'IronShowHideToolpathMovesLeads'   # also the ramps into the material


def take(app: adsk.core.Application, copy: adsk.core.Document, shots: list[dict],
         folder: Path) -> dict[str, str]:
    """Files by the id of the shot. One that Fusion did not draw is left out."""
    ui = app.userInterface
    copy.activate()
    came_from = ui.activeWorkspace.id
    boxes = {k: definition.controlDefinition for k in (*_RAPIDS, _LEADS)
             if (definition := ui.commandDefinitions.itemById(k))}
    was = {k: box.isChecked for k, box in boxes.items()}
    taken = {}
    try:
        if came_from != _WORKSPACE:
            ui.workspaces.itemById(_WORKSPACE).activate()
        ui.activeSelections.clear()
        cam = read_cam.cam_product(copy)
        opened = _Opened(copy, _show_only_the_part(app, copy, cam))
        bulbs = _Bulbs(items(cam.allOperations))
        # Every write to a checkbox while drawn bodies show, even of the same value, leaves a
        # grey veil over the pictures that follow. So few writes, and none while they show.
        for number, shot in sorted(enumerate(shots), key=lambda s: s[1]['leads']):
            wanted = shot['operations']
            if any(id_ not in bulbs.groups for id_ in wanted):
                continue
            path = folder / f'{shot["side"]}-{number}.png'
            path.unlink(missing_ok=True)
            other = [box for k, box in boxes.items() if box.isChecked != (k == _LEADS and shot['leads'])]
            if other:
                opened.hide()
                for box in other:
                    box.isChecked = not box.isChecked
            if not opened.show(shot['cut']):
                shot['cut'] = None
            view = shot['cut']['camera'] if shot['cut'] else shot['camera']
            # A large cutter can run well away from what was picked for it, outside the picture.
            # Then the whole part is shown.
            for camera in (view,) if shot['marks'] or not shot.get('wide') else (view, shot['wide']):
                _aim(app.activeViewport, camera)
                if _draw(app.activeViewport, bulbs, wanted, path):
                    taken[shot['id']] = str(path)
                    break
    finally:
        for k, box in boxes.items():
            box.isChecked = was[k]
        if came_from != _WORKSPACE:
            ui.workspaces.itemById(came_from).activate()
    return taken


class _Bulbs:
    """The toolpaths that show. One that was trimmed, or whose leads were edited, is drawn by
    the operations Fusion keeps below it, and only while all of them are on."""
    def __init__(self, operations: list) -> None:
        self.groups: dict[str, list] = {}
        self._off_at = time.monotonic()
        for operation in operations:
            if operation.strategy == 'toolpath_trim':
                continue   # Fusion draws the box it was trimmed with, and the path shows without it
            owner = operation
            while above := adsk.cam.Operation.cast(quiet(lambda: owner.parent)):
                owner = above
            self.groups.setdefault(str(owner.operationId), []).append(operation)
            if operation.isLightBulbOn:
                operation.isLightBulbOn = False

    def switch(self, wanted: list[str], on: bool) -> None:
        for id_ in wanted:
            for operation in self.groups[id_]:
                operation.isLightBulbOn = on
        if not on:
            self._off_at = time.monotonic()

    def settled(self) -> bool:
        return time.monotonic() - self._off_at > _SETTLE_S


def _draw(viewport: adsk.core.Viewport, bulbs: _Bulbs, wanted: list[str], path: Path) -> bool:
    """Fusion can still show the last picture for a while, which would be a wrong one
    that looks right. So this waits for a steady view without toolpaths, then for
    another steady one with them."""
    while not bulbs.settled():
        adsk.doEvents()
        time.sleep(0.05)
    plain = _steady(viewport, path, None)
    if not wanted:
        return bool(plain)
    bulbs.switch(wanted, True)
    try:
        return bool(plain and _steady(viewport, path, plain))
    finally:
        bulbs.switch(wanted, False)


def _steady(viewport: adsk.core.Viewport, path: Path, other_than: str | None) -> str:
    """Save until the picture stays the same. '' when it does not in time."""
    until, last, same = time.monotonic() + _WAIT_S, '', 0
    while time.monotonic() < until:
        adsk.doEvents()
        time.sleep(0.05)
        now = _save(viewport, path)
        same = same + 1 if now == last else 0
        last = now
        if same >= 2 and now != other_than:
            return now
    return ''


def _save(viewport: adsk.core.Viewport, path: Path) -> str:
    options = adsk.core.SaveImageFileOptions.create(str(path))
    options.width, options.height = _WIDTH, _HEIGHT
    options.isAntiAliased = options.isBackgroundTransparent = True
    if not viewport.saveAsImageFileWithOptions(options):
        raise RuntimeError('Fusion did not save a picture')
    return hashlib.md5(path.read_bytes()).hexdigest()


def _show_only_the_part(app: adsk.core.Application, copy: adsk.core.Document,
                        cam: adsk.cam.CAM) -> list[tuple]:
    """Hide the fixture, the machine and the sketches. A linked design is shared
    with every other document that uses it, so nothing inside one is touched.
    Returns the bodies of the part, each with what hides it."""
    for setup in items(cam.setups):
        manager = quiet(lambda: setup.visibilityManager)
        if manager:
            manager.machineVisible = False
    design = read_design.design_of(copy)
    if design is None:
        return []
    for component in items(design.allComponents):
        if _is_own(component, copy):
            component.isSketchFolderLightBulbOn = False
    models = [m for s in items(cam.setups) for m in items(quiet(lambda: s.models))]
    bodies = [b for m in models for b in (
        items(m.component.bRepBodies) if short_type(m) == 'Occurrence'
        else [m] if short_type(m) == 'BRepBody' else [])]
    root = design.rootComponent
    shown = {name for m in models for name in _path(m)}
    if not (any(o.name in shown for o in items(root.occurrences))
            or any(b.parentComponent.id == root.id for b in bodies)):
        return []   # everything is the part
    for occurrence in items(root.occurrences):
        if occurrence.name not in shown:
            occurrence.isLightBulbOn = False
    light = quiet(lambda: app.materialLibraries.itemByName('Fusion Appearance Library')
                  .appearances.itemByName('Plastic - Matte (White)'))
    for component in [root] + list({b.parentComponent.id: b.parentComponent for b in bodies}.values()):
        if not _is_own(component, copy):
            continue
        parts = {b.name for b in bodies if b.parentComponent.id == component.id}
        for body in items(component.bRepBodies):
            if body.name not in parts:
                body.isLightBulbOn = False
                continue
            body.isSelectable = False   # or the face under the mouse is highlighted in the picture
            if light:
                body.appearance = light   # on the usual dark grey the paths do not show
    return _part_of(root, bodies, shown)


def _part_of(root: adsk.fusion.Component, bodies: list, shown: set[str]) -> list[tuple]:
    names = {}
    for body in bodies:
        names.setdefault(body.parentComponent.id, set()).add(body.name)
    found = [(body, body) for body in items(root.bRepBodies) if body.name in names.get(root.id, ())]
    tops = {o.name: o for o in items(root.occurrences) if o.name in shown}
    for occurrence in items(quiet(lambda: root.allOccurrences)):
        top = tops.get(occurrence.fullPathName.split('+')[0])
        if top:
            found += [(body, top) for body in items(occurrence.bRepBodies)
                      if body.name in names.get(occurrence.component.id, ())]
    return found


class _Opened:
    """Shows the part cut open, or whole where a linked design keeps its own dark color. What
    shows is only drawn: the model is not changed."""
    def __init__(self, copy: adsk.core.Document, part: list[tuple]) -> None:
        self._copy, self._part = copy, part
        self._now: dict | None = None
        self._group: object = None
        self._dark = any(not _is_own(body.parentComponent, copy) for body, _ in part)

    def show(self, cut: dict | None) -> bool:
        """False when it could not be cut; then the whole part shows."""
        if cut == self._now and (self._group or not (cut or self._dark)):
            return True
        self.hide()
        if cut is None and not self._dark:
            return True
        try:
            self._open(cut)
        except Exception:   # noqa: BLE001 - whatever Fusion refuses, the usual picture is there
            self.hide()
            if cut:
                self.show(None)
                return False
            self._dark = False
        self._now = cut
        return True

    def _open(self, cut: dict | None) -> None:
        if not self._part:
            raise RuntimeError('the bodies of the part are not known')
        manager = adsk.fusion.TemporaryBRepManager.get()
        halves = self._halves(manager, cut) if cut else [manager.copy(body) for body, _ in self._part]
        self._group = read_design.design_of(self._copy).rootComponent.customGraphicsGroups.add()
        diffuse, ambient, none = (adsk.core.Color.create(v, v, v, 255) for v in (150, 60, 0))
        for half in halves:
            self._group.addBRepBody(half).color = adsk.fusion.CustomGraphicsBasicMaterialColorEffect.create(
                diffuse, ambient, none, none, 1, 1)
        for _, hides in self._part:
            hides.isLightBulbOn = False

    def _halves(self, manager: object, cut: dict) -> list:
        size, normal, axis = cut['reach'], cut['normal'], cut['axis']
        middle = [a + n * size / 2 for a, n in zip(cut['at'], normal)]
        side = (axis[1] * normal[2] - axis[2] * normal[1], axis[2] * normal[0] - axis[0] * normal[2],
                axis[0] * normal[1] - axis[1] * normal[0])
        halves = []
        for body, _ in self._part:
            half = manager.copy(body)
            block = manager.createBox(adsk.core.OrientedBoundingBox3D.create(
                adsk.core.Point3D.create(*middle), adsk.core.Vector3D.create(*axis),
                adsk.core.Vector3D.create(*side), size, size, size))
            if not manager.booleanOperation(half, block, adsk.fusion.BooleanTypes.DifferenceBooleanType):
                raise RuntimeError('the part was not cut')
            halves.append(half)
        return halves

    def hide(self) -> None:
        if self._group:
            self._group.deleteMe()
            self._group = None
        for _, hides in self._part:
            hides.isLightBulbOn = True
        self._now = None


def _is_own(component: adsk.fusion.Component, copy: adsk.core.Document) -> bool:
    return component.parentDesign.parentDocument == copy


def _path(model: object) -> list[str]:
    """The occurrences that hold it, by name. In a setup the path starts with
    Fusion's own 'CAM Component:1' and the design, not with the one in the root."""
    held = model if short_type(model) == 'Occurrence' else quiet(lambda: model.assemblyContext)
    return held.fullPathName.split('+') if held else []


def _aim(viewport: adsk.core.Viewport, view: dict) -> None:
    camera = viewport.camera
    camera.isSmoothTransition = False
    camera.isFitView = False
    camera.cameraType = adsk.core.CameraTypes.OrthographicCameraType
    camera.target = adsk.core.Point3D.create(*view['target'])
    camera.eye = adsk.core.Point3D.create(*view['eye'])
    camera.upVector = adsk.core.Vector3D.create(*view['up'])
    camera.setExtents(view['extent'], view['extent'])
    viewport.camera = camera
    viewport.refresh()
