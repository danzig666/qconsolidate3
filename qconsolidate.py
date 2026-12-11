"""Desktop integration for QGIS 3.40 and QGIS 4."""

from pathlib import Path
from qgis.PyQt.QtGui import QIcon

try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

from .dialog import PackageDialog


class QConsolidatePlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None

    def initGui(self):
        if self.action is not None:
            return
        icon = QIcon(str(Path(__file__).parent / "icons" / "qconsolidate.svg"))
        self.action = QAction(icon, "Package project…", self.iface.mainWindow())
        self.action.setObjectName("qconsolidate3_package")
        self.action.setToolTip("QConsolidate · Package this project and its layers")
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu("QConsolidate", self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        if self.dialog is not None:
            self.dialog.reject()
        if self.action is not None:
            self.iface.removePluginMenu("QConsolidate", self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.triggered.disconnect(self.run)
            self.action.deleteLater()
            self.action = None

    def run(self):
        if self.dialog is not None:
            self.dialog.raise_()
            return
        self.dialog = PackageDialog(self.iface)
        try:
            self.dialog.exec()
        finally:
            self.dialog.deleteLater()
            self.dialog = None
