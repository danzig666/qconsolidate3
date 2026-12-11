"""Manual QGIS 4 portability audit. See docs/layer-coverage.md for fixtures and interpretation."""

import argparse
import importlib.util
import json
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
    "qc_audit", Path(__file__).resolve().parents[1] / "__init__.py"
)
bundle = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = bundle
spec.loader.exec_module(bundle)
from qc_audit import bundle

LOCAL_FILES = {"RasterTiles", "Mesh", "PointCloud", "TiledScene", "VectorTile"}


class DemoLayer(QgsPluginLayer):
    def __init__(self):
        super().__init__("qc_demo", "Demo")
        self.setValid(True)
        self.payload = ""

    def clone(self):
        return DemoLayer()

    def setTransformContext(self, context):
        pass

    def writeXml(self, node, doc, context):
        node.toElement().setAttribute("payload", self.payload)
        node.toElement().setAttribute("type", "plugin")
        node.toElement().setAttribute("name", "qc_demo")
        return True

    def readXml(self, node, *args):
        self.payload = node.toElement().attribute("payload")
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
    if kind == "RasterTiles":
        return QgsRasterLayer(
            "type=mbtiles&url=" + (folder / "isle_of_man.mbtiles").as_uri(), "Offline tiles", "wms"
        )
    if kind == "Mesh":
        layer = QgsMeshLayer(str(folder / "quad_and_triangle.2dm"), "Mesh", "mdal")
        if not layer.dataProvider().addDataset(str(folder / "quad_and_triangle_vertex_scalar.dat")):
            raise RuntimeError("Cannot load extra mesh dataset")
        return layer
    if kind == "VectorTile":
        return QgsVectorTileLayer("type=vtpk&url=" + str(folder / "testvtpk.vtpk"), "VT")
    if kind == "PointCloud":
        return QgsPointCloudLayer(str(folder / "rgb.copc.laz"), "Cloud", "copc")
    if kind == "TiledScene":
        return QgsTiledSceneLayer(str(folder / "tileset.json"), "City", "cesiumtiles")
    if kind == "Plugin":
        layer = DemoLayer()
        layer.payload = "survey marker"
        return layer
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
        if kind == "Plugin":
            return layer.payload
        if kind == "Mesh":
            return f"{layer.datasetGroupCount()} groups"
        if kind == "PointCloud":
            return f"{layer.dataProvider().pointCount()} points"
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
    if kind in LOCAL_FILES:
        for name in (
            "isle_of_man.mbtiles",
            "quad_and_triangle.2dm",
            "quad_and_triangle_vertex_scalar.dat",
            "testvtpk.vtpk",
            "rgb.copc.laz",
            "tileset.json",
        ):
            shutil.copyfile(fixtures / name, source / name)
    if kind == "TiledScene":
        # Upstream test data ships a subset of the tiles referenced by the index.
        path = source / "tileset.json"
        data = json.loads(path.read_bytes())
        tile = "LOD-1/Mesh-XL-YL-XL-YL.b3dm"
        branch = next(c for c in data["root"]["children"] if c["content"]["uri"] == tile)
        branch["children"] = []
        data["root"]["children"] = [branch]
        path.write_text(json.dumps(data))
        (source / "LOD-1").mkdir()
        shutil.copyfile(fixtures / tile, source / tile)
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
    archive = bundle.export_project(p, root, "Pack", archive=True, allow_links=kind == "Plugin")
    p.clear()
    restored = root / "restored"
    with ZipFile(archive) as z:
        z.extractall(restored)
    target = restored / "Pack.qgz"
    moved = inspect(target, kind, key)
    source.rename(root / "hidden")
    offline = inspect(target, kind, key)
    expected = {
        "Plugin": "survey marker",
        "Vector": "value 38",
        "Raster": "pixel 17",
        "Annotation": "1 note",
        "MainAnnotation": "1 note",
        "Group": "1 child",
        "QgsAttachment": "present",
        "QgzAttachment": "present",
    }.get(kind, before)
    if moved != expected or offline != expected or offline in ("invalid", "absent", "read error"):
        raise RuntimeError(f"{kind} expected {expected}, got {moved}, {offline}")
    if kind in LOCAL_FILES:
        row = json.loads((restored / "manifest.json").read_bytes())["layers"][0]
        if row["action"] != bundle.LOCAL:
            raise RuntimeError("Unexpected linked layer")
        directory = (restored / row["file"]).parent
        if (
            kind == "TiledScene"
            and (directory / tile).read_bytes() != (fixtures / tile).read_bytes()
        ):
            raise RuntimeError("Scene content changed")
        if kind == "Mesh" and row["files"] != 2:
            raise RuntimeError("Missing extra mesh dataset")
    if kind == "Plugin":
        report = json.loads((restored / "manifest.json").read_bytes())
        if report["layers"][0]["plugin"] != "qc_demo" or not report["requires_external"]:
            raise RuntimeError("Missing plugin dependency")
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
            "RasterTiles",
            "QgsAttachment",
            "QgzAttachment",
            "MainAnnotation",
        ]:
            for absolute in [False, True] if kind in LOCAL_FILES else [False]:
                with tempfile.TemporaryDirectory() as tmp:
                    probe(kind, Path(tmp), args.fixtures, absolute)
        QgsProject.instance().clear()
        app.exitQgis()
