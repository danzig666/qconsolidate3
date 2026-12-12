"""Small host adapter for the bundled BSD-licensed reader."""

from qgis.core import Qgis, QgsMessageLog


def plugin_version():
    return "6.2.3"


def version_tuple(version):
    try:
        return tuple(map(int, version.split(".")))
    except ValueError:
        return ()


def log(message):
    QgsMessageLog.logMessage(message, "QConsolidate3", Qgis.MessageLevel.Info)


def log_warning(message):
    QgsMessageLog.logMessage(message, "QConsolidate3", Qgis.MessageLevel.Warning)
