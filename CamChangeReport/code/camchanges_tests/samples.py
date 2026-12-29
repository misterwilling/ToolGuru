"""Made-up programs. Nothing here comes from a real job."""

from __future__ import annotations

from camchanges_tests import fake_fusion as f

IN = 2.54


def tool(number=7, diameter=0.5, stickout=1.5, **more) -> dict:
    return {
        'type': 'flat end mill', 'unit': 'inches', 'BMC': 'carbide', 'guid': f'g{number}-{stickout}',
        'description': f'{diameter} flat end mill', 'product-id': 'EX-1', 'vendor': 'Example',
        'geometry': {'DC': diameter, 'NOF': 3, 'LCF': 1.25, 'LB': stickout, 'OAL': 3.0},
        'holder': {'description': 'Test holder', 'unit': 'inches',
                   'segments': [{'height': 1.0, 'lower-diameter': 1.0, 'upper-diameter': 1.25}]},
        'post-process': {'number': number}, **more}


def adaptive(id_, name, *, stepdown=0.5, feed=100, the_tool=None, time=60.0, extra=(), **more):
    the_tool = the_tool or tool()
    diameter = the_tool['geometry']['DC']
    return f.operation(id_, name, [
        f.parameter('tool_diameter', 'Diameter', f'{diameter} in', diameter * IN, 1, editable=False),
        f.parameter('tool_feedCutting', 'Cutting Feedrate', f'{feed} in/min', feed * 25.4, 3),
        f.parameter('maximumStepdown', 'Maximum Roughing Stepdown', f'{stepdown} in',
                    stepdown * IN, 1, default='1 in'),
        f.parameter('optimalLoad', 'Optimal Load', '0.1 * tool_diameter', diameter * IN * 0.1, 1),
        f.parameter('hiddenThing', 'Hidden', f'{stepdown}', stepdown, 0, shown=False),
        *extra], the_tool, time=time, **more)


def history(count=3):
    versions: list = []
    for number in range(1, count + 1):
        f.DataFile(number, versions, 'Programmer' if number < count else 'Me')
    return versions
