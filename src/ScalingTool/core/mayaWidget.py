from PySide6.QtWidgets import QMainWindow, QWidget
from PySide6.QtCore import Qt

import maya.OpenMayaUI as omui
from shiboken6 import wrapInstance


def GetMayaMainWindow() -> QMainWindow:
    # get Maya's main window so our widgets can live inside of Maya
    mayaMainWindow = omui.MQtUtil.mainWindow()
    return wrapInstance(int(mayaMainWindow), QMainWindow)


def RemoveWidgetWithHash(hashName):
    # delete any old copy of the widget so only one window is open at a time
    for widget in GetMayaMainWindow().findChildren(QWidget, hashName):
        widget.deleteLater()


class QMayaWidget(QWidget):
    def __init__(self):
        super().__init__(parent=GetMayaMainWindow())

        RemoveWidgetWithHash(self.GetWidgetHash())

        self.setObjectName(self.GetWidgetHash())
        self.setWindowFlags(Qt.WindowType.Window)

    def GetWidgetHash(self):
        # each tool overrides this with its own unique name
        return "9f1c4b7e2a6d8e03c5b1f7a29d4e6c8b0a3f5d7e9c1b2a4f6e8d0c2b4a6f8e1d"
