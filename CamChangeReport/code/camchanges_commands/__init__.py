"""The toolbar tab, and the one command on it."""

import adsk.core

from .commandPalette import entry as commandPalette
from .ids import PANEL_ID, PANEL_NAME, TAB_ID, TAB_NAME, WORKSPACE_ID


def start() -> None:
    ui = adsk.core.Application.get().userInterface
    workspace = ui.workspaces.itemById(WORKSPACE_ID)
    tab = workspace.toolbarTabs.itemById(TAB_ID) or workspace.toolbarTabs.add(TAB_ID, TAB_NAME)
    panel = tab.toolbarPanels.itemById(PANEL_ID) or tab.toolbarPanels.add(PANEL_ID, PANEL_NAME)
    commandPalette.start(panel)


def stop() -> None:
    commandPalette.stop()
    ui = adsk.core.Application.get().userInterface
    tab = ui.workspaces.itemById(WORKSPACE_ID).toolbarTabs.itemById(TAB_ID)
    if tab:
        panel = tab.toolbarPanels.itemById(PANEL_ID)
        if panel:
            panel.deleteMe()
        tab.deleteMe()
