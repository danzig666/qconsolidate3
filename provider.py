"""Processing entry points for the toolbox, models, PyQGIS and qgis_process."""

from pathlib import Path

from qgis.core import (
    Qgis,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingOutputBoolean,
    QgsProcessingOutputFile,
    QgsProcessingOutputFolder,
    QgsProcessingOutputNumber,
    QgsProcessingOutputString,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFile,
    QgsProcessingParameterString,
    QgsProcessingProvider,
    QgsProject,
)
from qgis.PyQt.QtGui import QIcon

from . import bundle


class PackageProvider(QgsProcessingProvider):
    def id(self):
        return "qconsolidate3"

    def name(self):
        return "QConsolidate3"

    def icon(self):
        return QIcon(str(Path(__file__).parent / "icons" / "qconsolidate.svg"))

    def loadAlgorithms(self):
        self.addAlgorithm(PackageProject())


class PackageProject(QgsProcessingAlgorithm):
    FORMATS = (bundle.GPKG, bundle.SHP, bundle.ORIGINAL)

    def name(self):
        return "packageproject"

    def displayName(self):
        return "Package project"

    def tags(self):
        return ["consolidate", "backup", "zip", "offline", "portable", "memory"]

    def shortHelpString(self):
        return (
            "Package a saved QGIS project as a new folder or ZIP. Leave the project file "
            "blank to use the Processing context project, including live scratch layers. "
            "An explicit file loads separately and includes only data available on disk. "
            "Unsaved scratch features cannot be recovered from a project file alone.\n\n"
            "Choose an existing destination directory. The name defaults to the project stem. "
            "Existing packages are never overwritten.\n\n"
            "Keep original formats copies entire datasets, including hidden rows and tables. "
            "Save file edits first. Preserved .mldata needs Memory Layer Saver on restore. "
            "Use GeoPackage for independent vector snapshots.\n\n"
            "Allow linked layers only if the recipient has access. Check font licenses and "
            "enable HTTPS downloads only for trusted projects. Review manifest.json before sharing."
        )

    def flags(self):
        # The context project and its layers belong to the main thread.
        return super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading

    def createInstance(self):
        return PackageProject()

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFile(
                "PROJECT",
                "Project file (leave blank for current project)",
                fileFilter="QGIS projects (*.qgs *.qgz *.QGS *.QGZ)",
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFile(
                "DESTINATION",
                "Existing destination directory",
                behavior=Qgis.ProcessingFileParameterBehavior.Folder,
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                "NAME", "Package name without extension (defaults to project name)", optional=True
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                "FORMAT", "Data format", options=list(self.FORMATS), defaultValue=0
            )
        )
        for key, label, default in (
            ("ARCHIVE", "Create ZIP archive instead of folder", False),
            ("ALLOW_LINKS", "Allow layers that require external sources", False),
            ("INCLUDE_FONTS", "Include local layout fonts", True),
            ("DOWNLOAD_WEB", "Download public HTTPS layout assets", False),
        ):
            self.addParameter(QgsProcessingParameterBoolean(key, label, defaultValue=default))
        for output in (
            QgsProcessingOutputString("OUTPUT", "Package path"),
            QgsProcessingOutputFolder("FOLDER", "Package directory (folder mode)"),
            QgsProcessingOutputFile("ZIP", "Package archive (ZIP mode)"),
            QgsProcessingOutputFile("QGZ", "Packaged project (folder mode)"),
            QgsProcessingOutputFile("MANIFEST", "Manifest file (folder mode)"),
            QgsProcessingOutputNumber("LAYER_COUNT", "Layers in the manifest"),
            QgsProcessingOutputBoolean(
                "REQUIRES_EXTERNAL", "External dependencies or layout warnings"
            ),
            QgsProcessingOutputString("WARNINGS", "Packaging warnings"),
        ):
            self.addOutput(output)

    def processAlgorithm(self, parameters, context, feedback):
        path = self.parameterAsFile(parameters, "PROJECT", context)
        parent = self.parameterAsFile(parameters, "DESTINATION", context)
        name = self.parameterAsString(parameters, "NAME", context)
        fmt = self.FORMATS[self.parameterAsEnum(parameters, "FORMAT", context)]
        archive = self.parameterAsBool(parameters, "ARCHIVE", context)
        project = QgsProject() if path else context.project()
        warnings = []

        def warn(message):
            warnings.append(message)
            feedback.pushWarning(message)

        last = None

        def progress(value, message):
            nonlocal last
            if feedback.isCanceled():
                raise bundle.Cancelled()
            if message != last:
                feedback.setProgressText(message)
                last = message
            feedback.setProgress(value)
            if feedback.isCanceled():
                raise bundle.Cancelled()

        try:
            progress(0, "Checking project")
            if not parent:
                raise bundle.PackageError("Choose an existing destination directory.")
            if path:
                source = Path(path).absolute()
                if (
                    source.suffix.lower() not in (".qgs", ".qgz")
                    or not source.is_file()
                    or not project.read(str(source))
                ):
                    raise bundle.PackageError(f"Cannot read project {source}. {project.error()}")
                if any(layer.providerType() == "memory" for layer in project.mapLayers().values()):
                    warn(
                        "Reading memory layers from disk. Only features saved with Memory Layer Saver can be recovered."
                    )
            if project is None:
                raise bundle.PackageError("Supply PROJECT or run with a current project.")
            src = bundle.project_file(project)
            if fmt == bundle.ORIGINAL:
                warn("Whole datasets include filtered rows and unused tables.")
            report = {}
            target = bundle.export_project(
                project,
                Path(parent).absolute(),
                name or bundle.safe_name(src.stem),
                vector_format=fmt,
                archive=archive,
                allow_links=self.parameterAsBool(parameters, "ALLOW_LINKS", context),
                include_fonts=self.parameterAsBool(parameters, "INCLUDE_FONTS", context),
                download_web=self.parameterAsBool(parameters, "DOWNLOAD_WEB", context),
                progress=progress,
                report=report,
            )
        except bundle.Cancelled:
            return {}
        except Exception as exc:
            raise QgsProcessingException(str(exc)) from exc
        finally:
            if path:
                project.clear()

        for row in report["layers"]:
            message = f"{row['layer']} · {row['action']} · {row['note']}".rstrip(" ·")
            if row["action"] in (bundle.LINK, bundle.SAVED):
                warn(message)
            else:
                feedback.pushInfo(message)
        for warning in report["layout_warnings"]:
            warn(warning)
        feedback.setProgress(100)
        result = {
            "OUTPUT": str(target),
            "LAYER_COUNT": len(report["layers"]),
            "REQUIRES_EXTERNAL": report["requires_external"],
            "WARNINGS": "\n".join(warnings),
        }
        if archive:
            result["ZIP"] = str(target)
        else:
            result.update(
                FOLDER=str(target),
                QGZ=str(target / report["project"]),
                MANIFEST=str(target / "manifest.json"),
            )
        return result
