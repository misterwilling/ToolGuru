"""FUSION: take the planned pictures of the open document."""

from __future__ import annotations

from pathlib import Path

import adsk
import adsk.core

from camchanges_lib import read_design
from camchanges_lib.guarded import items

_WIDTH, _HEIGHT = 1100, 800
_DESIGN_WORKSPACE = 'FusionSolidEnvironment'


def take(app: adsk.core.Application, doc: adsk.core.Document, side: str,
         plan: list[dict], folder: Path, hide_sketches: bool) -> dict[int, str]:
    """Pictures by their place in the plan. The model is shown in the Design workspace, without
    toolpaths over it, and the view and workspace are put back. `hide_sketches` switches them
    off in the document for good, so only for one that is closed without saving."""
    if not doc.isActive:
        doc.activate()
    workspaces = app.userInterface.workspaces
    came_from = app.userInterface.activeWorkspace.id
    if came_from != _DESIGN_WORKSPACE:
        workspaces.itemById(_DESIGN_WORKSPACE).activate()
    if hide_sketches:
        _hide_sketches(doc)
    viewport = app.activeViewport
    original = viewport.camera
    taken = {}
    try:
        for number, pair in enumerate(plan):
            if side not in pair['sides']:
                continue
            _aim(viewport, pair['camera'])
            adsk.doEvents()   # let Fusion draw the model before the picture
            path = folder / f'{side}-{number}.png'
            path.unlink(missing_ok=True)
            if viewport.saveAsImageFile(str(path), _WIDTH, _HEIGHT) and path.exists():
                taken[number] = str(path)
    finally:
        original.isSmoothTransition = False
        viewport.camera = original
        if came_from != _DESIGN_WORKSPACE:
            workspaces.itemById(came_from).activate()
    return taken


def _hide_sketches(doc: adsk.core.Document) -> None:
    """Only in the document itself. A linked design is shared with every other
    document that uses it, so changing it here changes it for the user."""
    design = read_design.design_of(doc)
    for component in items(design.allComponents if design else None):
        if component.parentDesign.parentDocument == doc:
            component.isSketchFolderLightBulbOn = False


def _aim(viewport: adsk.core.Viewport, view: dict) -> None:
    camera = viewport.camera
    camera.isSmoothTransition = False
    camera.isFitView = False
    camera.cameraType = adsk.core.CameraTypes.OrthographicCameraType
    camera.target = adsk.core.Point3D.create(*view['target'])
    camera.eye = adsk.core.Point3D.create(*view['eye'])
    camera.upVector = adsk.core.Vector3D.create(0, 0, 1)
    camera.setExtents(view['extent'], view['extent'])
    viewport.camera = camera
    viewport.refresh()
