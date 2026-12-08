import math
from contextlib import contextmanager

import maya.cmds as mc

# How many centimeters are in one of each Maya linear unit.
CM_PER_UNIT = {
    "mm": 0.1,
    "cm": 1.0,
    "m": 100.0,
    "km": 100000.0,
    "in": 2.54,
    "ft": 30.48,
    "yd": 91.44,
    "mi": 160934.4,
}

# Units shown in the dropdown: label -> (abbreviation, cm per unit)
DISPLAY_UNITS = {
    "Centimeters": ("cm", 1.0),
    "Inches": ("in", 2.54),
    "Feet": ("ft", 30.48),
}

# Well-known objects and their approximate size in centimeters.
# Add your own here - the closest one is picked automatically.
REAL_WORLD_OBJECTS = [
    ("a grain of sand", 0.05),
    ("an ant", 0.5),
    ("a ladybug", 0.8),
    ("a honeybee", 1.5),
    ("a grape", 2.0),
    ("a strawberry", 3.5),
    ("a golf ball", 4.3),
    ("an egg", 6.0),
    ("an apple", 8.0),
    ("a smartphone", 15.0),
    ("a banana", 20.0),
    ("a pineapple", 30.0),
    ("a house cat", 46.0),
    ("a golden retriever", 60.0),
    ("a fire hydrant", 75.0),
    ("an acoustic guitar", 100.0),
    ("a refrigerator", 140.0),
    ("an adult human", 170.0),
    ("a door", 203.0),
    ("a one-story building", 300.0),
    ("a car", 450.0),
    ("a giraffe", 550.0),
    ("a two-story house", 750.0),
    ("a three-story building", 1000.0),
    ("a school bus", 1200.0),
    ("a semi truck", 2000.0),
    ("a blue whale", 2500.0),
    ("a ten-story building", 3000.0),
    ("the Statue of Liberty", 9300.0),
    ("a football field", 10970.0),
    ("the Eiffel Tower", 33000.0),
    ("the Burj Khalifa", 82800.0),
]


def GetSelectedMeshes():
    # returns the transforms of the selected meshes (works with faces/verts selected too)
    meshes = []
    for obj in mc.ls(sl=True, o=True, long=True) or []:
        if mc.objectType(obj) == "mesh":
            obj = mc.listRelatives(obj, p=True, fullPath=True)[0]
        if mc.listRelatives(obj, shapes=True, type="mesh", fullPath=True):
            if obj not in meshes:
                meshes.append(obj)
    return meshes


def MeasureInCm(obj):
    # returns (width, height, length) of the object in centimeters
    xMin, yMin, zMin, xMax, yMax, zMax = mc.exactWorldBoundingBox(obj)

    # exactWorldBoundingBox gives values in the scene's current unit, so convert to cm
    sceneUnit = mc.currentUnit(q=True, linear=True)
    toCm = CM_PER_UNIT.get(sceneUnit, 1.0)

    return (xMax - xMin) * toCm, (yMax - yMin) * toCm, (zMax - zMin) * toCm


def IsRotated(obj):
    # True if the object (or one of its parents) is rotated in the world
    rotation = mc.xform(obj, q=True, ws=True, ro=True)
    return any(abs(angle) > 0.001 for angle in rotation)


def ResizeToCm(obj, widthCm, heightCm, lengthCm):
    # scales the object so its width (X), height (Y) and length (Z) match the given sizes in cm
    # the object is scaled from its pivot, so it stays in place
    currentSizes = MeasureInCm(obj)
    targetSizes = (widthCm, heightCm, lengthCm)

    factors = []
    for current, target in zip(currentSizes, targetSizes):
        if current <= 0.0001:
            factors.append(1.0)  # flat side (like a plane) - nothing to scale
        else:
            factors.append(target / current)

    sx, sy, sz = mc.getAttr(f"{obj}.scale")[0]
    mc.setAttr(f"{obj}.scale", sx * factors[0], sy * factors[1], sz * factors[2], type="double3")


def ResizeAxisToCm(obj, axis, sizeCm):
    # changes the size along one axis only (0 = width X, 1 = height Y, 2 = length Z)
    # the low side of the box stays where it is, so the mesh grows toward the side you pull
    current = MeasureInCm(obj)[axis]
    if current <= 0.0001:
        return  # flat side (like a plane) - nothing to scale

    oldMin = mc.exactWorldBoundingBox(obj)[axis]
    scaleAttr = f"{obj}.scale{'XYZ'[axis]}"
    mc.setAttr(scaleAttr, mc.getAttr(scaleAttr) * sizeCm / current)

    offset = [0.0, 0.0, 0.0]
    offset[axis] = oldMin - mc.exactWorldBoundingBox(obj)[axis]
    mc.move(offset[0], offset[1], offset[2], obj, relative=True, worldSpace=True)


def GetSceneUnitInCm():
    return CM_PER_UNIT.get(mc.currentUnit(q=True, linear=True), 1.0)


@contextmanager
def UndoDisabled():
    # turn off undo for a moment (used for previews, so they don't fill up the undo queue)
    wasOn = mc.undoInfo(q=True, state=True)
    mc.undoInfo(stateWithoutFlush=False)
    try:
        yield
    finally:
        if wasOn:
            mc.undoInfo(stateWithoutFlush=True)


@contextmanager
def UndoChunk(name):
    # everything inside is undone with a single Ctrl+Z
    mc.undoInfo(openChunk=True, chunkName=name)
    try:
        yield
    finally:
        mc.undoInfo(closeChunk=True)


# a 1x1x1 cube made out of one curve, centered at the origin
BOX_CURVE_POINTS = [
    (0.5, 0.5, -0.5), (0.5, -0.5, -0.5), (-0.5, -0.5, -0.5), (-0.5, 0.5, -0.5),
    (0.5, 0.5, -0.5), (0.5, 0.5, 0.5), (0.5, -0.5, 0.5), (0.5, -0.5, -0.5),
    (0.5, -0.5, 0.5), (-0.5, -0.5, 0.5), (-0.5, 0.5, 0.5), (0.5, 0.5, 0.5),
    (-0.5, 0.5, 0.5), (-0.5, 0.5, -0.5), (-0.5, -0.5, -0.5), (-0.5, -0.5, 0.5),
]


def CreateBoundingBoxCurve(obj, name):
    # draws a bright, unselectable box around the object's bounding box
    box = mc.curve(n=name, d=1, p=BOX_CURVE_POINTS)
    shape = mc.listRelatives(box, shapes=True, fullPath=True)[0]
    mc.setAttr(f"{shape}.overrideEnabled", True)
    mc.setAttr(f"{shape}.overrideRGBColors", True)
    mc.setAttr(f"{shape}.overrideColorRGB", 0.0, 1.0, 1.0, type="double3")  # cyan
    mc.setAttr(f"{shape}.lineWidth", 2.0)
    mc.setAttr(f"{box}.overrideEnabled", True)
    mc.setAttr(f"{box}.overrideDisplayType", 2)  # reference = can't be clicked on by accident
    UpdateBoundingBoxCurve(box, obj)
    return box


def UpdateBoundingBoxCurve(box, obj):
    # moves and scales the box so it wraps the object's current bounding box
    xMin, yMin, zMin, xMax, yMax, zMax = mc.exactWorldBoundingBox(obj)
    mc.setAttr(f"{box}.translate", (xMin + xMax) / 2, (yMin + yMax) / 2, (zMin + zMax) / 2, type="double3")
    mc.setAttr(f"{box}.scale", max(xMax - xMin, 0.001), max(yMax - yMin, 0.001), max(zMax - zMin, 0.001), type="double3")


# an arrow pointing down +X: a line with a 4 sided arrow head so it is visible from any angle
ARROW_CURVE_POINTS = [
    (0, 0, 0), (1, 0, 0), (0.75, 0.1, 0), (1, 0, 0), (0.75, -0.1, 0),
    (1, 0, 0), (0.75, 0, 0.1), (1, 0, 0), (0.75, 0, -0.1),
]

# red = width (X), green = height (Y), blue = length (Z), the same as Maya's move tool
AXIS_COLORS = [(1.0, 0.2, 0.2), (0.3, 1.0, 0.3), (0.3, 0.5, 1.0)]


def CreateCornerHandle(name, length):
    # makes one handle with three colored arrows (+X red, +Y green, +Z blue).
    # When it is selected, the Move tool's red/green/blue handles line up with the arrows,
    # so dragging along X changes width, Y changes height and Z changes length.
    handle = mc.group(empty=True, n=name)
    for axis in range(3):
        points = []
        for x, y, z in ARROW_CURVE_POINTS:
            point = [y * length, z * length]
            point.insert(axis, x * length)  # put the "forward" value on the arrow's axis
            points.append(tuple(point))
        tempCurve = mc.curve(d=1, p=points)
        shape = mc.listRelatives(tempCurve, shapes=True, fullPath=True)[0]
        mc.setAttr(f"{shape}.overrideEnabled", True)
        mc.setAttr(f"{shape}.overrideRGBColors", True)
        mc.setAttr(f"{shape}.overrideColorRGB", *AXIS_COLORS[axis], type="double3")
        mc.setAttr(f"{shape}.lineWidth", 3.0)
        shape = mc.parent(shape, handle, relative=True, shape=True)[0]
        mc.rename(shape, f"{name}_{'XYZ'[axis]}Shape")
        mc.delete(tempCurve)

    # it can only be moved, not rotated or scaled
    for attr in ("rx", "ry", "rz", "sx", "sy", "sz", "v"):
        mc.setAttr(f"{handle}.{attr}", lock=True, keyable=False, channelBox=False)
    return handle


def GetClosestRealWorldObject(sizeCm):
    # returns (name, sizeCm, howMany) for the real world object closest to sizeCm
    name, refCm = min(REAL_WORLD_OBJECTS, key=lambda item: abs(math.log(sizeCm / item[1])))

    ratio = sizeCm / refCm
    if ratio >= 1.5:
        howMany = math.floor(ratio + 0.5)  # round half up (Python's round() turns 2.5 into 2)
    elif ratio <= 1 / 1.5:
        # keep 2 significant digits so very small things don't round to "0.0 of a grain of sand"
        howMany = float(f"{ratio:.2g}")
    else:
        howMany = 1

    return name, refCm, howMany


def DescribeSize(sizeCm, unitAbbr, cmPerUnit):
    # returns a phrase like "about the size of a banana (~7.87 in)"
    if sizeCm <= 0.0001:
        return "flat - no thickness"

    name, refCm, howMany = GetClosestRealWorldObject(sizeCm)
    ref = f"{name} (~{refCm / cmPerUnit:.2f} {unitAbbr})"

    if howMany == 1:
        return "about the size of " + ref
    if howMany > 1:
        return f"about {howMany} x {ref}"
    return f"about {howMany} of {ref}"
