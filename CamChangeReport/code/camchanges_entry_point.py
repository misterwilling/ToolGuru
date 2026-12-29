from camchanges_lib.fusion360utils import event_utils as futil
from camchanges_lib.fusion360utils import general_utils as gutil
from camchanges_commands import start as commands_start, stop as commands_stop


def run(context):
    commands_start()
    gutil.log('CAM Change Report started.', force_console=True)


def stop(context):
    futil.clear_handlers()
    commands_stop()
    gutil.log('CAM Change Report stopped.', force_console=True)
