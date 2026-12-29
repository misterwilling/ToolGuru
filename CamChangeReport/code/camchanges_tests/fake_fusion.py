"""A small stand-in for the parts of Fusion the add-in reads.

Plain classes, not Mocks: asking for something that Fusion does not document
fails the test instead of quietly returning another Mock.
"""

from __future__ import annotations

import copy
import datetime
import sys
import types


class Collection:
    def __init__(self, items=()):
        self._items = list(items)

    @property
    def count(self):
        return len(self._items)

    def item(self, i):
        return self._items[i]


class Thing:
    def __init__(self, type_name, **fields):
        self.objectType = type_name
        self.__dict__.update(fields)


class Refuses:
    """An attribute that makes Fusion raise, as some do."""
    def __init__(self, name):
        self._name = name

    def __get__(self, obj, owner=None):
        raise RuntimeError(f'3 : {self._name}')


def _cast_by_type(*endings):
    return staticmethod(lambda obj: obj if obj is not None
                        and obj.objectType.rsplit('::', 1)[-1] in endings else None)


def install():
    """Put the fake `adsk` in place. Call before importing the add-in."""
    if isinstance(sys.modules.get('adsk'), types.ModuleType) and hasattr(sys.modules['adsk'], 'FAKE'):
        return sys.modules['adsk']
    adsk = types.ModuleType('adsk')
    adsk.FAKE = True
    adsk.doEvents = lambda: None
    core, cam, fusion = (types.ModuleType(f'adsk.{n}') for n in ('core', 'cam', 'fusion'))
    cam.CAM = type('CAM', (), {'cast': _cast_by_type('CAM')})
    cam.Operation = type('Operation', (), {'cast': _cast_by_type('Operation')})
    fusion.Design = type('Design', (), {'cast': _cast_by_type('Design')})
    fusion.TimelineGroup = type('TimelineGroup', (), {'cast': _cast_by_type('TimelineGroup')})
    fusion.ModelParameter = type('ModelParameter', (), {'cast': _cast_by_type('ModelParameter')})
    fusion.DesignTypes = types.SimpleNamespace(DirectDesignType=0, ParametricDesignType=1)
    core.LogLevels = types.SimpleNamespace(InfoLogLevel=0, ErrorLogLevel=2)
    core.LogTypes = types.SimpleNamespace(FileLogType=0, ConsoleLogType=1)
    core.SaveImageFileOptions = types.SimpleNamespace(
        create=lambda path: types.SimpleNamespace(filename=path))
    core.CameraTypes = types.SimpleNamespace(OrthographicCameraType=0)
    core.FileOpenContext = types.SimpleNamespace(create=lambda: types.SimpleNamespace(timestamp=''))
    core.Point3D = types.SimpleNamespace(create=lambda x, y, z: (x, y, z))
    core.Vector3D = types.SimpleNamespace(create=lambda x, y, z: (x, y, z))
    adsk.core, adsk.cam, adsk.fusion = core, cam, fusion
    sys.modules.update({'adsk': adsk, 'adsk.core': core, 'adsk.cam': cam, 'adsk.fusion': fusion})
    return adsk


def parameter(name, title, expression, value=None, kind=None, *, shown=True, editable=True,
              default=None):
    """A CAM setting. `kind` is a FloatParameterValueTypes number for a float."""
    if isinstance(value, bool):
        held = Thing('adsk::cam::BooleanParameterValue', value=value)
    elif isinstance(value, str):
        # As Fusion gives them: the names, and the values written as expressions.
        held = Thing('adsk::cam::ChoiceParameterValue', value=value,
                     getChoices=lambda: (True, [f'{value} in words'], [f"'{value}'"]))
    elif isinstance(value, list):
        held = Thing('adsk::cam::CadObjectParameterValue', value=value)
    else:
        held = Thing('adsk::cam::FloatParameterValue', value=value, type=kind or 0)
    return Thing('adsk::cam::CAMParameter', name=name, title=title, expression=expression,
                 value=held, isVisible=shown, isEnabled=True, isEditable=editable,
                 systemDefaultExpression=expression if default is None else default)


def box(*six):
    point = lambda x, y, z: types.SimpleNamespace(x=x, y=y, z=z)
    return types.SimpleNamespace(minPoint=point(*six[:3]), maxPoint=point(*six[3:]))


def operation(id_, name, parameters, tool=None, *, strategy='adaptive', suppressed=False,
              time=60.0, feed=500.0, valid=True, type_name='adsk::cam::Operation'):
    import json
    return Thing(
        type_name, operationId=id_, name=name, strategy=strategy, isSuppressed=suppressed,
        isOptional=False, isProtected=False, notes='', parameters=Collection(parameters),
        tool=types.SimpleNamespace(toJson=lambda: json.dumps(tool)) if tool else None,
        isLightBulbOn=True, toolPreset=None, hasToolpath=True, isToolpathValid=valid,
        machining=types.SimpleNamespace(totalFeedTime=time, feedDistance=feed, rapidDistance=80.0))


def setup(id_, name, children, parameters=(), origin=(0, 0, 0), models=()):
    x, y, z = (v * 10 for v in origin)   # given in cm; Fusion has it in mm here
    matrix = [1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1]
    return Thing(
        'adsk::cam::Setup', operationId=id_, name=name, isSuppressed=False, isOptional=False,
        isProtected=False, notes='', parameters=Collection(parameters),
        machine=types.SimpleNamespace(vendor='Example', model='Mill 5'),
        workCoordinateSystem=types.SimpleNamespace(asArray=lambda: matrix),
        children=Collection(children), models=Collection(models))


def body(name, bounds, volume=10.0, area=30.0, faces=6):
    return Thing('adsk::fusion::BRepBody', name=name, boundingBox=box(*bounds), volume=volume,
                 area=area, faces=Collection([None] * faces), isVisible=True, isLightBulbOn=True,
                 material=types.SimpleNamespace(name='Aluminum'))


def feature(name, type_name='ExtrudeFeature', suppressed=False):
    entity = Thing(f'adsk::fusion::{type_name}', name=name)
    return Thing('adsk::fusion::TimelineObject', name=name, entity=entity, isGroup=False,
                 parentGroup=None, isSuppressed=suppressed)


def dimension(name, expression, value, owner, component='Job v3', role='Depth'):
    return Thing('adsk::fusion::ModelParameter', name=name, expression=expression, value=value,
                 unit='in', createdBy=owner, role=role,
                 component=types.SimpleNamespace(name=component))


# The second version is saved at 2:05:07 on Jan 31, 2026, the others days apart.
_SECOND_SAVE = datetime.datetime(2026, 1, 31, 2, 5, 7).timestamp()


class DataFile:
    def __init__(self, number, history, saver='Programmer'):
        self.id, self.name, self.versionNumber = 'urn:job', 'Bracket', number
        self.dateCreated = _SECOND_SAVE + (number - 2) * 86400
        self.dateModified = self.dateCreated + 90 * 86400   # moves without a save
        self.lastUpdatedBy = types.SimpleNamespace(displayName=saver)
        self.description = ''
        self._history = history
        history.append(self)

    @property
    def latestVersionNumber(self):
        return self._history[-1].versionNumber

    @property
    def versions(self):
        return Collection(self._history)


class Document:
    def __init__(self, data_file, setups, bodies=(), features=(), dimensions=(), links=(),
                 linked=(), occurrences=()):
        self._made_of = copy.deepcopy((setups, bodies, features, dimensions))
        self.dataFile, self.isModified, self.isActive = data_file, False, False
        self.isValid, self.canAdvanceToLatest = True, False
        self.closed_with = None
        self.operations = [o for s in setups for o in s.children._items]
        cam = Thing('adsk::cam::CAM', setups=Collection(setups), manufacturingModels=Collection(),
                    allOperations=Collection(self.operations),
                    getMachiningTime=lambda op, scale, rapid, change: op.machining)
        root = Thing('adsk::fusion::Component', name=f'Job v{data_file.versionNumber}',
                     id=f'c{id(self)}', bRepBodies=Collection(bodies), allOccurrences=Collection(),
                     occurrences=Collection(occurrences),
                     isSketchFolderLightBulbOn=True)
        self.root = root
        design = Thing(
            'adsk::fusion::Design', designType=1, rootComponent=root,
            allComponents=Collection([root, *linked]),
            timeline=Collection(features), allParameters=Collection(dimensions),
            unitsManager=types.SimpleNamespace(
                defaultLengthUnits='in',
                formatInternalValue=lambda v, unit, show: f'{v / 2.54:.3f} in'))
        root.parentDesign = types.SimpleNamespace(parentDocument=self)
        products = {'CAMProductType': cam, 'DesignProductType': design}
        self.products = types.SimpleNamespace(itemByProductType=products.get)
        self.documentReferences = Collection(links)

    def again(self):
        """The same version opened once more: another document with things of its own."""
        return Document(self.dataFile, *self._made_of)

    def activate(self):
        pass

    def close(self, save):
        self.closed_with = save


class Documents(Collection):
    """As seen in Fusion: the time in the context does not choose the version, but
    without one the newest document that is already open comes back."""
    def __init__(self, open_, by_version):
        super().__init__(open_)
        self._by_version = by_version

    def openUsingContext(self, data_file, context, visible):
        if not context.timestamp:
            return self._items[0]
        doc = self._by_version[data_file.versionNumber]
        if doc in self._items:
            doc = doc.again()
        self._items.append(doc)
        return doc
