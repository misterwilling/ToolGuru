"""Every UI and event id, in one place (PY-3: they are global in Fusion)."""

_PREFIX = 'CapitalCNC_CamChangeReport'

WORKSPACE_ID = 'CAMEnvironment'
TAB_ID = f'{_PREFIX}_tab'
TAB_NAME = 'Change Report'
PANEL_ID = f'{_PREFIX}_panel'
PANEL_NAME = 'Report'

CMD_ID = f'{_PREFIX}_commandPalette'
CMD_NAME = 'CAM Change Report'
CMD_DESC = 'Compare this program with an earlier saved version and write a PDF of what changed.'

PALETTE_ID = f'{_PREFIX}_palette'
PALETTE_NAME = CMD_NAME
PALETTE_WIDTH = 820
PALETTE_HEIGHT = 720

# Comparing runs one step per firing, so the palette can show progress.
STEP_EVENT_ID = f'{_PREFIX}_compareStep'
# Fusion's file dialog blocks, so it is never opened from the palette's event.
REPORT_EVENT_ID = f'{_PREFIX}_makeReport'
