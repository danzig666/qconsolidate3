"""Manual QGIS 4 portability audit. See docs/layer-coverage.md for fixtures and interpretation."""

import argparse
import importlib.util
import shutil
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

from osgeo import gdal
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsProject,
    QgsVectorLayer,
    QgsFeature,
    QgsGeometry,
    QgsRasterLayer,
    QgsMeshLayer,
    QgsVectorTileLayer,
    QgsPointCloudLayer,
    QgsTiledSceneLayer,
    QgsGroupLayer,
    QgsAnnotationLayer,
    QgsAnnotationPointTextItem,
    QgsPointXY,
    QgsPluginLayer,
    QgsPluginLayerType,
)

# Import from any checkout directory, independently of other installed plugin versions.
spec = importlib.util.spec_from_file_location(
    "bundle", Path(__file__).resolve().parents[1] / "bundle.py"
)
bundle = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = bundle
spec.loader.exec_module(bundle)

LOCAL_LINKS = {"Mesh", "PointCloud", "TiledScene", "VectorTile"}


class DemoLayer(QgsPluginLayer):
    def __init__(self):
        super().__init__("qc_demo", "Demo")
        self.setValid(True)

    def clone(self):
        return DemoLayer()

    def setTransformContext(self, context):
        pass

    def writeXml(self, node, doc, context):
        node.toElement().setAttribute("type", "plugin")
        node.toElement().setAttribute("name", "qc_demo")
        return True

    def readXml(self, *args):
        return True


class Factory(QgsPluginLayerType):
    def __init__(self):
        super().__init__("qc_demo")

    def createLayer(self, *args):
        return DemoLayer()


def sample():
    layer = QgsVectorLayer("Point?crs=epsg:4326&field=a:integer", "Samples", "memory")
    f = QgsFeature(layer.fields())
    f.setAttributes([38])
    f.setGeometry(QgsGeometry.fromWkt("Point (1 2)"))
    if not layer.dataProvider().addFeatures([f])[0]:
        raise RuntimeError("Could not populate the sample layer.")
    return layer


def make_layer(kind, project, folder):
    context = project.transformContext()
    if kind == "Mesh":
        return QgsMeshLayer(str(folder / "quad_and_triangle.2dm"), "Mesh", "mdal")
    if kind == "VectorTile":
        return QgsVectorTileLayer("type=vtpk&url=" + str(folder / "testvtpk.vtpk"), "VT")
    if kind == "PointCloud":
        return QgsPointCloudLayer(str(folder / "rgb.copc.laz"), "Cloud", "copc")
    if kind == "TiledScene":
        return QgsTiledSceneLayer(str(folder / "tileset.json"), "City", "cesiumtiles")
    if kind == "Plugin":
        return DemoLayer()
    if kind == "Annotation":
        layer = QgsAnnotationLayer("Note", QgsAnnotationLayer.LayerOptions(context))
        layer.addItem(QgsAnnotationPointTextItem("Test", QgsPointXY(1, 2)))
        return layer
    if kind == "Group":
        child = sample()
        project.addMapLayer(child, False)
        layer = QgsGroupLayer("Composite", QgsGroupLayer.LayerOptions(context))
        layer.setChildLayers([child])
        return layer
    if kind == "Raster":
        path = str(folder / "data.tif")
        ds = gdal.GetDriverByName("GTiff").Create(path, 2, 3, 1, gdal.GDT_Byte)
        ds.SetGeoTransform((10, 1, 0, 40, 0, -1))
        ds.GetRasterBand(1).Fill(17)
        ds = None
        return QgsRasterLayer(path, "DEM", "gdal")
    if kind == "MainAnnotation":
        project.mainAnnotationLayer().addItem(QgsAnnotationPointTextItem("Test", QgsPointXY(1, 2)))
    elif kind.endswith("Attachment"):
        Path(project.createAttachedFile("photo.txt")).write_bytes(b"attachment marker")
    elif kind != "Vector":
        raise ValueError(f"Uncovered layer type {kind}")
    return sample()


def inspect(path, kind, key):
    project = QgsProject()
    try:
        if not project.read(str(path)):
            return "read error"
        layer = project.mapLayer(key)
        if layer is None:
            return "absent"
        if not layer.isValid():
            return "invalid"
        if kind == "Vector":
            return "value 38" if any(f["a"] == 38 for f in layer.getFeatures()) else "empty"
        if kind == "Raster":
            return "pixel %s" % gdal.Open(layer.source()).ReadAsArray()[0, 0]
        if kind == "Group":
            return f"{len(layer.childLayers())} child"
        if kind in ("Annotation", "MainAnnotation"):
            notes = project.mainAnnotationLayer() if kind == "MainAnnotation" else layer
            return f"{len(notes.items())} note"
        if kind.endswith("Attachment"):
            present = any(
                Path(a).read_bytes() == b"attachment marker" for a in project.attachedFiles()
            )
            return "present" if present else "missing"
        return "valid"
    finally:
        project.clear()


def probe(kind, root, fixtures, absolute):
    source = root / "source"
    source.mkdir()
    if kind in LOCAL_LINKS:
        for name in ("quad_and_triangle.2dm", "testvtpk.vtpk", "rgb.copc.laz", "tileset.json"):
            shutil.copyfile(fixtures / name, source / name)
    p = QgsProject.instance()
    p.clear()
    p.setFilePathStorage(Qgis.FilePathType.Absolute if absolute else Qgis.FilePathType.Relative)
    layer = make_layer(kind, p, source)
    if not layer.isValid():
        raise RuntimeError(f"Input {kind} unavailable. Check providers and fixtures.")
    p.addMapLayer(layer)
    key = layer.id()
    path = source / ("example.qgs" if kind == "QgsAttachment" else "example.qgz")
    if not p.write(str(path)):
        raise RuntimeError(p.error())
    before = inspect(path, kind, key)
    archive = bundle.export_project(p, root, "Pack", archive=True, allow_links=True)
    p.clear()
    restored = root / "restored"
    with ZipFile(archive) as z:
        z.extractall(restored)
    target = restored / "Pack.qgz"
    moved = inspect(target, kind, key)
    source.rename(root / "hidden")
    offline = inspect(target, kind, key)
    if kind == "Plugin":
        QgsApplication.pluginLayerRegistry().removePluginLayerType("qc_demo")
        offline += " / unregistered " + inspect(target, kind, key)
    print(kind, "absolute" if absolute else "relative", before, moved, offline, sep=" | ")


if __name__ == "__main__":
    if QgsApplication.instance() is not None:
        raise RuntimeError("Run from a separate Python process, outside QGIS Desktop.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as profile:
        app = QgsApplication([], False, profile)
        app.initQgis()
        factory = Factory()
        QgsApplication.pluginLayerRegistry().addPluginLayerType(factory)
        print(Qgis.QGIS_VERSION)
        print("Type | Paths | Saved source | Extracted package | Source offline")
        for kind in list(Qgis.LayerType.__members__) + [
            "QgsAttachment",
            "QgzAttachment",
            "MainAnnotation",
        ]:
            for absolute in [False, True] if kind in LOCAL_LINKS else [False]:
                with tempfile.TemporaryDirectory() as tmp:
                    probe(kind, Path(tmp), args.fixtures, absolute)
        QgsProject.instance().clear()
        app.exitQgis()
