import importlib
import ScalingTool.core.mayaUtilities
import ScalingTool.core.mayaWidget

importlib.reload(ScalingTool.core.mayaUtilities)
importlib.reload(ScalingTool.core.mayaWidget)

from ScalingTool.core.mayaWidget import QMayaWidget, GetMayaMainWindow
from ScalingTool.core.mayaUtilities import (DISPLAY_UNITS, GetSelectedMeshes, MeasureInCm, DescribeSize, ResizeToCm, IsRotated,
                                            UndoDisabled, UndoChunk, CreateBoundingBoxCurve, UpdateBoundingBoxCurve,
                                            CreateCornerHandle, ResizeAxisToCm, GetSceneUnitInCm, REAL_WORLD_OBJECTS)
from functools import partial
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QComboBox, QFrame, QScrollArea,
                               QMessageBox, QGroupBox, QDoubleSpinBox, QWidget)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

import maya.cmds as mc

HANDLES_NAME = "scaleObject_handles"  # group holding the bounding box and arrows
BOX_NAME = "scaleObject_boundingBox"
HANDLE_NAME = "scaleObject_cornerHandle"
HUD_NAME = "scaleObjectHUD"
MIN_SIZE_CM = 0.01  # smallest size a side can be dragged down to
WIDGET_HASH = "5c2e8a1f7b3d9e40a6c8f2b1d7e3a9c5f0b4d8e2a6c1f9b3e7d5a0c4f8b2e6d1"


class ScaleObjectException(Exception):
    pass


class ScaleObject:
    def __init__(self):
        # list of (meshName, (width, height, length) in cm, original size in cm or None when not changing size)
        self.measurements = []

        # filled in while "Change Size" is active
        self.editMeshes = []  # list of dicts: mesh, name, originalScale, originalTranslate, originalSizeCm
        self.handlesGrp = None
        self.boxes = []
        self.arrows = []        # per mesh: (offsetGrp, cornerHandle)
        self.scriptJobs = []
        self.updating = False
        self.targetSizeCm = None  # (width, height, length)
        self.onArrowSizeChanged = None  # the window sets this so it can update when an arrow is dragged
        self.onSceneCleared = None  # the window sets this so it can leave Change Size when the scene is closed

    def IsEditing(self):
        return bool(self.editMeshes)

    def CollectSelectionAsMeshes(self):
        meshes = GetSelectedMeshes()
        if not meshes:
            self.measurements = []
            raise ScaleObjectException("No mesh selected, please select a mesh in the viewport")

        self.measurements = [(mesh.split("|")[-1], MeasureInCm(mesh), None) for mesh in meshes]

    def RemeasureEditMeshes(self, showOriginal=True):
        self.measurements = [(info["name"], MeasureInCm(info["mesh"]), info["originalSizeCm"] if showOriginal else None)
                             for info in self.editMeshes if self.Resolve(info)]

    # ---------------- Change Size ----------------
    def StartEdit(self):
        if self.IsEditing():
            raise ScaleObjectException("Already changing size - press Apply or Cancel first")
        self.boxes, self.arrows, self.scriptJobs = [], [], []

        meshes = GetSelectedMeshes()
        if not meshes:
            raise ScaleObjectException("No mesh selected, please select a mesh in the viewport")
        # if a mesh and its parent are both selected, only resize the parent (the child follows it),
        # otherwise the child gets scaled twice
        meshes = [mesh for mesh in meshes if not any(mesh.startswith(other + "|") for other in meshes)]

        editMeshes = []
        with UndoDisabled():
            for mesh in meshes:
                originalScale = mc.getAttr(f"{mesh}.scale")[0]
                originalTranslate = mc.getAttr(f"{mesh}.translate")[0]
                try:
                    # setting the same values tells us early if scale/translate is locked or driven by something
                    mc.setAttr(f"{mesh}.scale", *originalScale, type="double3")
                    mc.setAttr(f"{mesh}.translate", *originalTranslate, type="double3")
                except RuntimeError:
                    raise ScaleObjectException(f"Can't change the size of {mesh.split('|')[-1]}, "
                                               "its scale or translate is locked or connected")
                editMeshes.append({"mesh": mesh, "name": mesh.split("|")[-1], "uuid": mc.ls(mesh, uuid=True)[0],
                                   "originalScale": originalScale,
                                   "originalTranslate": originalTranslate, "originalSizeCm": MeasureInCm(mesh)})

        self.editMeshes = editMeshes
        try:
            with UndoDisabled():
                # full paths (|group|child) are used everywhere so same-named nodes in the scene can't get mixed up
                self.handlesGrp = FullPath(mc.group(empty=True, n=HANDLES_NAME))
                for info in editMeshes:
                    self.boxes.append(FullPath(mc.parent(CreateBoundingBoxCurve(info["mesh"], BOX_NAME), self.handlesGrp)[0]))
                    self.arrows.append(self.CreateArrows(info))
                self.UpdateArrows()

            # watch the corner handle: when it is dragged along X, Y or Z, resize the mesh along that axis
            for meshIndex, (offsetGrp, handle) in enumerate(self.arrows):
                for axis in range(3):
                    job = mc.scriptJob(attributeChange=[f"{handle}.translate{'XYZ'[axis]}",
                                                        partial(self.OnArrowMoved, meshIndex, axis)],
                                       killWithScene=True)
                    if job is not None:  # scriptJobs don't exist when Maya runs without a window
                        self.scriptJobs.append(job)

            # File > New / Open: stop changing size before the scene goes away
            job = mc.scriptJob(event=["deleteAll", self.OnSceneCleared], runOnce=True)
            if job is not None:
                self.scriptJobs.append(job)
        except Exception as e:
            # don't leave a half-built box/handle behind (or get stuck "changing size")
            with UndoDisabled():
                self.CleanUpEdit()
            raise ScaleObjectException(f"Could not start Change Size: {e}")

        # select the corner handle and switch to the move tool so you can start dragging right away
        mc.select(self.arrows[0][1])
        if not mc.about(batch=True):
            mc.setToolTo("moveSuperContext")

        self.targetSizeCm = editMeshes[0]["originalSizeCm"]
        self.RemeasureEditMeshes()

    @staticmethod
    def Resolve(info):
        # find the mesh by its UUID, which stays the same when the mesh is renamed or re-parented while
        # changing size (its path doesn't). Updates info["mesh"] / info["name"]; False if the mesh was deleted.
        found = mc.ls(info["uuid"], long=True)
        if not found:
            return False
        info["mesh"] = found[0]
        info["name"] = found[0].split("|")[-1]
        return True

    def GetFlatAxes(self):
        # sides of the first mesh that have no thickness (like a plane's height) - they can't be resized
        if not self.editMeshes:
            return set()
        return {axis for axis, size in enumerate(self.editMeshes[0]["originalSizeCm"]) if size <= 0.0001}

    def CreateArrows(self, info):
        # one corner handle (with a red, green and blue arrow) at the top corner of the bounding box,
        # inside an offset group so the handle's own translate only holds how far it was dragged
        arrowLength = max(max(info["originalSizeCm"]) / GetSceneUnitInCm(), 0.001) * 0.3

        offsetGrp = FullPath(mc.group(empty=True, n=HANDLE_NAME + "_grp", parent=self.handlesGrp))
        handle = FullPath(mc.parent(CreateCornerHandle(HANDLE_NAME, arrowLength), offsetGrp, relative=True)[0])

        # a flat side can't be resized, so don't let the handle move that way
        for axis, size in enumerate(info["originalSizeCm"]):
            if size <= 0.0001:
                mc.setAttr(f"{handle}.t{'xyz'[axis]}", lock=True)
        return offsetGrp, handle

    @staticmethod
    def UpdateBox(box, mesh):
        # the box can be deleted by hand while changing size - then there's nothing to update
        if mc.objExists(box):
            UpdateBoundingBoxCurve(box, mesh)

    def UpdateArrows(self, skip=None):
        # put every corner handle back on the top corner of its mesh's bounding box
        # (skip is the index of the mesh whose handle is being dragged right now)
        for meshIndex, (info, (offsetGrp, handle)) in enumerate(zip(self.editMeshes, self.arrows)):
            if meshIndex == skip or not self.Resolve(info):
                continue
            if not (mc.objExists(offsetGrp) and mc.objExists(handle)):
                continue  # the handle was deleted (e.g. Delete pressed while it was selected)
            corner = mc.exactWorldBoundingBox(info["mesh"])[3:]
            local = mc.getAttr(f"{handle}.translate")[0]
            mc.setAttr(f"{offsetGrp}.translate", *[corner[i] - local[i] for i in range(3)], type="double3")

    def OnArrowMoved(self, meshIndex, axis):
        # the handle was dragged along an axis: the new size is from the low side of the box up to the handle
        if self.updating or not self.IsEditing():
            return
        self.updating = True
        try:
            if not self.Resolve(self.editMeshes[meshIndex]):
                return  # the mesh was deleted
            mesh = self.editMeshes[meshIndex]["mesh"]
            handle = self.arrows[meshIndex][1]
            arrowPos = mc.xform(handle, q=True, ws=True, t=True)[axis]
            boxMin = mc.exactWorldBoundingBox(mesh)[axis]
            # don't let the mesh get squashed to nothing when the handle is dragged past the other side,
            # otherwise it counts as "flat" and can't be resized back
            newSizeCm = max((arrowPos - boxMin) * GetSceneUnitInCm(), MIN_SIZE_CM)

            with UndoDisabled():
                for info, box in zip(self.editMeshes, self.boxes):
                    if self.Resolve(info):
                        ResizeAxisToCm(info["mesh"], axis, newSizeCm)
                        self.UpdateBox(box, info["mesh"])
                self.UpdateArrows(skip=meshIndex)

            targetSize = list(self.targetSizeCm)
            targetSize[axis] = newSizeCm
            self.targetSizeCm = tuple(targetSize)
            self.RemeasureEditMeshes()
            if self.onArrowSizeChanged:
                self.onArrowSizeChanged()
        except Exception as e:
            mc.warning(f"Scale Object: {e}")
        finally:
            self.updating = False

    def OnSceneCleared(self):
        # the scene is being closed (File > New / Open) while changing size: forget the meshes, so Cancel or
        # closing the window can't reset objects in the next scene that happen to have the same names
        if not self.IsEditing():
            return
        self.scriptJobs = []  # the arrow jobs die with the scene and this one only runs once
        self.editMeshes, self.boxes, self.arrows, self.handlesGrp = [], [], [], None
        self.measurements = []
        if self.onSceneCleared:
            self.onSceneCleared()

    def PreviewSize(self, widthCm, heightCm, lengthCm):
        # resize the meshes live while the numbers change (not added to undo)
        self.targetSizeCm = (widthCm, heightCm, lengthCm)
        flatAxes = self.GetFlatAxes()
        self.updating = True
        try:
            with UndoDisabled():
                for info, box in zip(self.editMeshes, self.boxes):
                    if self.Resolve(info):
                        # a side that is flat on the first mesh has no size box, so the other meshes keep
                        # their own size on that side (instead of being squashed to the box's minimum)
                        targetSize = list(self.targetSizeCm)
                        currentSize = MeasureInCm(info["mesh"])
                        for axis in flatAxes:
                            targetSize[axis] = currentSize[axis]
                        ResizeToCm(info["mesh"], *targetSize)
                        self.UpdateBox(box, info["mesh"])
                self.UpdateArrows()
        finally:
            self.updating = False
        self.RemeasureEditMeshes()

    def PreviewRealWorldObject(self, objectSizeCm):
        # scale each mesh evenly (keeping its proportions) so its longest side matches the real world object
        def ScaledSize(originalSizeCm):
            longest = max(originalSizeCm)
            factor = objectSizeCm / longest if longest > 0.0001 else 1.0
            return tuple(size * factor for size in originalSizeCm)

        self.updating = True
        try:
            with UndoDisabled():
                for info, box in zip(self.editMeshes, self.boxes):
                    if self.Resolve(info):
                        ResizeToCm(info["mesh"], *ScaledSize(info["originalSizeCm"]))
                        self.UpdateBox(box, info["mesh"])
                self.UpdateArrows()
        finally:
            self.updating = False
        self.targetSizeCm = ScaledSize(self.editMeshes[0]["originalSizeCm"])
        self.RemeasureEditMeshes()

    def RestoreOriginals(self):
        for info in self.editMeshes:
            if self.Resolve(info):
                mc.setAttr(f"{info['mesh']}.scale", *info["originalScale"], type="double3")
                mc.setAttr(f"{info['mesh']}.translate", *info["originalTranslate"], type="double3")

    def CancelEdit(self):
        with UndoDisabled():
            self.RestoreOriginals()
            self.CleanUpEdit()

    def ApplyEdit(self):
        # remember the new size, put the meshes back, then set the new size once
        # inside an undo chunk so a single Ctrl+Z undoes it
        finals = []
        for info in self.editMeshes:
            if self.Resolve(info):
                finals.append((info, mc.getAttr(f"{info['mesh']}.scale")[0], mc.getAttr(f"{info['mesh']}.translate")[0]))

        self.KillScriptJobs()  # stop listening before anything else changes
        with UndoDisabled():
            self.RestoreOriginals()

        rotatedMeshes = []
        with UndoChunk("ScaleObjectChangeSize"):
            for info, scale, translate in finals:
                mc.setAttr(f"{info['mesh']}.scale", *scale, type="double3")
                mc.setAttr(f"{info['mesh']}.translate", *translate, type="double3")
                if IsRotated(info["mesh"]):
                    rotatedMeshes.append(info["name"])

        self.RemeasureEditMeshes(showOriginal=False)  # after Apply, show the plain new size
        with UndoDisabled():
            self.CleanUpEdit()
        return rotatedMeshes

    def KillScriptJobs(self):
        for job in self.scriptJobs:
            if mc.scriptJob(exists=job):
                mc.scriptJob(kill=job, force=True)
        self.scriptJobs = []

    def CleanUpEdit(self):
        self.KillScriptJobs()
        meshes = [info["mesh"] for info in self.editMeshes if self.Resolve(info)]
        if self.handlesGrp and mc.objExists(self.handlesGrp):
            mc.delete(self.handlesGrp)
        self.handlesGrp = None
        self.boxes = []
        self.arrows = []
        self.editMeshes = []
        if meshes:
            mc.select(meshes)  # give the mesh selection back

    # ---------------- Text ----------------
    def GetResultsText(self, unitLabel):
        unitAbbr, cmPerUnit = DISPLAY_UNITS[unitLabel]

        lines = []
        for meshName, (width, height, length), originalSize in self.measurements:
            dims = (("Height", height, 1), ("Width", width, 0), ("Length", length, 2))

            if originalSize:
                lines.append(f"{meshName}  (changing size)")
                for label, size, axis in dims:
                    lines.append(f"    {label + ':':<7} {originalSize[axis] / cmPerUnit:.2f} -> {size / cmPerUnit:.2f} {unitAbbr}")
            else:
                lines.append(meshName)
                for label, size, axis in dims:
                    lines.append(f"    {label + ':':<7} {size / cmPerUnit:.2f} {unitAbbr}")

            lines.append("")
            lines.append("  Real-World Comparison")
            for label, size, axis in dims:
                lines.append(f"    {label + ':':<7} {DescribeSize(size, unitAbbr, cmPerUnit)}")
            lines.append("")

        return "\n".join(lines).rstrip()

    def GetHudText(self, unitLabel):
        if not self.measurements:
            return ""
        unitAbbr, cmPerUnit = DISPLAY_UNITS[unitLabel]
        width, height, length = self.measurements[0][1]
        return f"New size   H: {height / cmPerUnit:.2f}   W: {width / cmPerUnit:.2f}   L: {length / cmPerUnit:.2f} {unitAbbr}"


class ScaleObjectWidget(QMayaWidget):
    def __init__(self):
        CancelOldWidgets()  # must happen before QMayaWidget removes the old window
        super().__init__()
        self.setWindowTitle("Scale Object")
        self.resize(460, 660)

        self.scaler = ScaleObject()
        self.scaler.onArrowSizeChanged = self.ArrowSizeChanged
        self.scaler.onSceneCleared = self.SceneCleared
        RemoveLeftoverEditObjects()

        masterLayout = QVBoxLayout()
        self.setLayout(masterLayout)

        # "Scale Object" label with the button next to it
        titleLayout = QHBoxLayout()
        masterLayout.addLayout(titleLayout)
        titleLabel = QLabel("Scale Object")
        titleFont = titleLabel.font()
        titleFont.setBold(True)
        titleFont.setPointSize(titleFont.pointSize() + 2)
        titleLabel.setFont(titleFont)
        titleLayout.addWidget(titleLabel)
        titleLayout.addStretch()
        self.measureBtn = QPushButton("Measure")
        self.measureBtn.clicked.connect(self.MeasureBtnClicked)
        titleLayout.addWidget(self.measureBtn)

        unitLayout = QHBoxLayout()
        masterLayout.addLayout(unitLayout)
        unitLayout.addWidget(QLabel("Units: "))
        self.unitComboBox = QComboBox()
        self.unitComboBox.addItems(list(DISPLAY_UNITS.keys()))
        self.unitComboBox.currentTextChanged.connect(self.UnitChanged)
        unitLayout.addWidget(self.unitComboBox)
        unitLayout.addStretch()

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        masterLayout.addWidget(line)

        # results show up below the "Scale Object" line and the button
        self.resultsLabel = QLabel("Select a mesh and press Measure.")
        self.resultsLabel.setFont(QFont("Consolas", 9))
        self.resultsLabel.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.resultsLabel.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        scrollArea = QScrollArea()
        scrollArea.setWidgetResizable(True)
        scrollArea.setWidget(self.resultsLabel)
        masterLayout.addWidget(scrollArea)

        # Change Size: shows the bounding box and lets you type a new height, width and length
        changeSizeGroup = QGroupBox("Change Size")
        masterLayout.addWidget(changeSizeGroup)
        changeSizeLayout = QGridLayout()
        changeSizeGroup.setLayout(changeSizeLayout)

        self.changeSizeBtn = QPushButton("Change Size")
        self.changeSizeBtn.clicked.connect(self.ChangeSizeBtnClicked)
        changeSizeLayout.addWidget(self.changeSizeBtn, 0, 0, 1, 2)

        self.arrowHintLabel = QLabel('Drag the Move tool arrows on the box corner: <span style="color:#ff5555">red = width</span>, '
                                     '<span style="color:#55ff55">green = height</span>, '
                                     '<span style="color:#7799ff">blue = length</span>')
        self.arrowHintLabel.setWordWrap(True)
        changeSizeLayout.addWidget(self.arrowHintLabel, 1, 0, 1, 2)

        self.heightSpinBox = self.MakeSizeSpinBox()
        self.widthSpinBox = self.MakeSizeSpinBox()
        self.lengthSpinBox = self.MakeSizeSpinBox()
        for row, (label, spinBox) in enumerate((("Height:", self.heightSpinBox),
                                                ("Width:", self.widthSpinBox),
                                                ("Length:", self.lengthSpinBox)), start=2):
            changeSizeLayout.addWidget(QLabel(label), row, 0)
            changeSizeLayout.addWidget(spinBox, row, 1)

        buttonLayout = QHBoxLayout()
        changeSizeLayout.addLayout(buttonLayout, 5, 0, 1, 2)
        self.cancelBtn = QPushButton("Cancel")
        self.cancelBtn.clicked.connect(self.CancelBtnClicked)
        buttonLayout.addWidget(self.cancelBtn)
        self.applyBtn = QPushButton("Apply")
        self.applyBtn.clicked.connect(self.ApplyBtnClicked)
        buttonLayout.addWidget(self.applyBtn)

        # Real World Object Measurements (under Apply/Cancel): resize the mesh to an object from REAL_WORLD_OBJECTS
        realWorldLayout = QHBoxLayout()
        changeSizeLayout.addLayout(realWorldLayout, 6, 0, 1, 2)
        self.realWorldBtn = QPushButton("Real World Object Measurements")
        self.realWorldBtn.clicked.connect(self.RealWorldBtnClicked)
        realWorldLayout.addWidget(self.realWorldBtn)
        self.realWorldComboBox = QComboBox()
        realWorldLayout.addWidget(self.realWorldComboBox, 1)

        self.applyRealWorldBtn = QPushButton("Apply Real World Measurements")
        self.applyRealWorldBtn.clicked.connect(self.ApplyRealWorldBtnClicked)
        changeSizeLayout.addWidget(self.applyRealWorldBtn, 7, 0, 1, 2)

        self.currentUnitLabel = self.unitComboBox.currentText()
        self.UpdateSpinBoxSuffix()
        self.FillRealWorldComboBox()
        self.SetEditMode(False)

    # ---------------- helpers ----------------
    def FillRealWorldComboBox(self):
        # list every real world object with its size in the current unit (the size in cm is stored as item data)
        unitAbbr, cmPerUnit = DISPLAY_UNITS[self.unitComboBox.currentText()]
        index = max(self.realWorldComboBox.currentIndex(), 0)
        self.realWorldComboBox.blockSignals(True)
        self.realWorldComboBox.clear()
        for name, sizeCm in REAL_WORLD_OBJECTS:
            self.realWorldComboBox.addItem(f"{name} ({sizeCm / cmPerUnit:.2f} {unitAbbr})", sizeCm)
        self.realWorldComboBox.setCurrentIndex(index)
        self.realWorldComboBox.blockSignals(False)

    def MakeSizeSpinBox(self):
        spinBox = QDoubleSpinBox()
        spinBox.setDecimals(2)
        spinBox.setRange(0.01, 10000000.0)
        spinBox.setValue(1.0)
        spinBox.setKeyboardTracking(False)  # preview when you press Enter / click away, not on every key
        spinBox.valueChanged.connect(self.SizeValueChanged)
        return spinBox

    def GetSizeSpinBoxes(self):
        return self.heightSpinBox, self.widthSpinBox, self.lengthSpinBox

    def UpdateSpinBoxSuffix(self):
        unitAbbr, _ = DISPLAY_UNITS[self.unitComboBox.currentText()]
        for spinBox in self.GetSizeSpinBoxes():
            spinBox.setSuffix(f" {unitAbbr}")

    def SetSpinBoxValuesCm(self, widthCm, heightCm, lengthCm):
        # set the boxes without triggering a preview
        _, cmPerUnit = DISPLAY_UNITS[self.unitComboBox.currentText()]
        for spinBox, sizeCm in zip(self.GetSizeSpinBoxes(), (heightCm, widthCm, lengthCm)):
            spinBox.blockSignals(True)
            spinBox.setValue(sizeCm / cmPerUnit)
            spinBox.blockSignals(False)

    def SetEditMode(self, editing):
        self.changeSizeBtn.setEnabled(not editing)
        self.measureBtn.setEnabled(not editing)

        # a flat side (like a plane's height) can't be resized, so its box is greyed out and says "flat"
        flatAxes = self.scaler.GetFlatAxes() if editing else set()
        for axis, spinBox in zip((1, 0, 2), self.GetSizeSpinBoxes()):
            isFlat = axis in flatAxes
            spinBox.setEnabled(editing and not isFlat)
            spinBox.setSpecialValueText("flat" if isFlat else "")
        self.cancelBtn.setEnabled(editing)
        self.applyBtn.setEnabled(editing)
        self.arrowHintLabel.setVisible(editing)

        if editing:
            self.ShowHud()
        else:
            RemoveHud()

    def ShowHud(self):
        # shows the new size at the top of the viewport while changing size
        RemoveHud()
        mc.headsUpDisplay(HUD_NAME, section=2, block=mc.headsUpDisplay(nextFreeBlock=2),
                          blockSize="medium", labelFontSize="large", attachToRefresh=True,
                          command=lambda: self.scaler.GetHudText(self.unitComboBox.currentText()))

    def UpdateResults(self):
        self.resultsLabel.setText(self.scaler.GetResultsText(self.unitComboBox.currentText()))

    # ---------------- buttons ----------------
    def MeasureBtnClicked(self):
        try:
            self.scaler.CollectSelectionAsMeshes()
            self.UpdateResults()
        except ScaleObjectException as e:
            self.resultsLabel.setText("Select a mesh and press Measure.")
            QMessageBox.warning(self, "Failed to measure mesh", f"{e}")

    def ChangeSizeBtnClicked(self):
        try:
            self.scaler.StartEdit()
        except ScaleObjectException as e:
            QMessageBox.warning(self, "Failed to change size", f"{e}")
            return

        self.SetSpinBoxValuesCm(*self.scaler.targetSizeCm)
        self.SetEditMode(True)
        self.UpdateResults()
        self.heightSpinBox.setFocus()

    def PreviewRealWorldSelection(self):
        # starts Change Size if it isn't already on, then previews the chosen object's size
        # returns False if Change Size couldn't start (nothing selected, locked scale, ...)
        if not self.scaler.IsEditing():
            try:
                self.scaler.StartEdit()
            except ScaleObjectException as e:
                QMessageBox.warning(self, "Failed to change size", f"{e}")
                return False
            self.SetEditMode(True)

        self.scaler.PreviewRealWorldObject(self.realWorldComboBox.currentData())
        self.SetSpinBoxValuesCm(*self.scaler.targetSizeCm)
        self.UpdateResults()
        mc.refresh()
        return True

    def RealWorldBtnClicked(self):
        # preview only - press Apply / Cancel (or Apply Real World Measurements) afterwards
        self.PreviewRealWorldSelection()

    def ApplyRealWorldBtnClicked(self):
        # resize to the chosen object and keep it in one click (a single Ctrl+Z undoes it)
        if self.PreviewRealWorldSelection():
            self.ApplyBtnClicked()

    def SizeValueChanged(self, *args):
        if not self.scaler.IsEditing():
            return
        # only change the side whose box was edited; the other sides keep their exact size
        # (re-reading every box would round them to 2 decimals and slowly change them)
        _, cmPerUnit = DISPLAY_UNITS[self.unitComboBox.currentText()]
        axisOfSpinBox = {self.widthSpinBox: 0, self.heightSpinBox: 1, self.lengthSpinBox: 2}
        targetSize = list(self.scaler.targetSizeCm)
        axis = axisOfSpinBox.get(self.sender())
        if axis is None:
            return
        targetSize[axis] = self.sender().value() * cmPerUnit
        self.scaler.PreviewSize(*targetSize)
        self.UpdateResults()
        mc.refresh()

    def ArrowSizeChanged(self):
        # an arrow was dragged in the viewport: show the new size in the boxes and results
        self.SetSpinBoxValuesCm(*self.scaler.targetSizeCm)
        self.UpdateResults()

    def SceneCleared(self):
        self.SetEditMode(False)
        self.resultsLabel.setText("The scene was closed, so Change Size was stopped.")

    def CancelBtnClicked(self):
        self.scaler.CancelEdit()
        self.SetEditMode(False)
        self.scaler.measurements = []
        self.resultsLabel.setText("Size change canceled - the mesh is back to its original size.")

    def ApplyBtnClicked(self):
        rotatedMeshes = self.scaler.ApplyEdit()
        self.SetEditMode(False)
        self.UpdateResults()

        if rotatedMeshes:
            QMessageBox.information(self, "Rotated mesh",
                                    f"{', '.join(rotatedMeshes)} is rotated, so its new size may not match exactly.\n"
                                    "Height/Width/Length are measured along the world Y/X/Z axes.")

    def UnitChanged(self, *args):
        # convert the numbers in the size boxes to the new unit
        if self.scaler.IsEditing():
            self.SetSpinBoxValuesCm(*self.scaler.targetSizeCm)  # from the exact size, not the rounded box values
        else:
            _, oldCmPerUnit = DISPLAY_UNITS[self.currentUnitLabel]
            _, newCmPerUnit = DISPLAY_UNITS[self.unitComboBox.currentText()]
            for spinBox in self.GetSizeSpinBoxes():
                spinBox.blockSignals(True)
                spinBox.setValue(spinBox.value() * oldCmPerUnit / newCmPerUnit)
                spinBox.blockSignals(False)
        self.currentUnitLabel = self.unitComboBox.currentText()
        self.UpdateSpinBoxSuffix()
        self.FillRealWorldComboBox()

        if self.scaler.measurements:
            self.UpdateResults()
        mc.refresh()

    def closeEvent(self, event):
        # closing the window in the middle of changing size works like Cancel
        if self.scaler.IsEditing():
            self.scaler.CancelEdit()
        RemoveHud()
        super().closeEvent(event)

    def GetWidgetHash(self):
        return WIDGET_HASH


def CancelOldWidgets():
    # if the tool is opened again while an older window is in the middle of changing size,
    # cancel that change first so the mesh goes back to its original size
    for oldWidget in GetMayaMainWindow().findChildren(QWidget, WIDGET_HASH):
        oldScaler = getattr(oldWidget, "scaler", None)
        if oldScaler and oldScaler.IsEditing():
            oldScaler.CancelEdit()


def FullPath(node):
    return mc.ls(node, long=True)[0]


def RemoveHud():
    if mc.headsUpDisplay(HUD_NAME, exists=True):
        mc.headsUpDisplay(HUD_NAME, remove=True)


def RemoveLeftoverEditObjects():
    # if the tool was reopened in the middle of changing size, clean up the old box, arrows and HUD
    RemoveHud()
    leftovers = mc.ls(HANDLES_NAME + "*", BOX_NAME + "*", type="transform")
    if leftovers:
        with UndoDisabled():
            mc.delete(leftovers)


ScaleObjectWidget().show()
