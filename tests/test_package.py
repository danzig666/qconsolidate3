"""Integration suite running only the code inside the built plugin ZIP."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SANDBOX = tempfile.TemporaryDirectory()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SANDBOX.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from osgeo import gdal
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsProject,
    QgsVectorLayer,
    QgsFeature,
    QgsGeometry,
    QgsRasterLayer,
    QgsRelation,
    QgsVectorFileWriter,
)
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.PyQt.QtCore import QT_VERSION_STR

QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", "/usr"), True)
app = QgsApplication([], True)
app.initQgis()
print("QGIS", Qgis.QGIS_VERSION, "Qt", QT_VERSION_STR, flush=True)
version = next(
    s[8:] for s in (ROOT / "metadata.txt").read_text().splitlines() if s.startswith("version=")
)
with ZipFile(ROOT / "dist" / f"qconsolidate3-{version}.zip") as z:
    assert z.testzip() is None
    z.extractall(SANDBOX.name)
sys.path.insert(0, SANDBOX.name)
import qconsolidate3 as plugin
from qconsolidate3 import bundle as b
from qconsolidate3.dialog import PackageDialog


class Interface:
    def __init__(self):
        self.window = QMainWindow()
        self.actions = []
        self.menu = []

    def mainWindow(self):
        return self.window

    def addToolBarIcon(self, action):
        self.actions.append(action)

    def removeToolBarIcon(self, action):
        self.actions.remove(action)

    def addPluginToMenu(self, name, action):
        self.menu.append(action)

    def removePluginMenu(self, name, action):
        self.menu.remove(action)


class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.p = QgsProject.instance()
        self.p.clear()
        self.addCleanup(self.p.clear)

    def vector(
        self,
        name="Parcels",
        schema="field=fid:integer&field=code:string",
        rows=((38, "Őrség"),),
        tree=True,
    ):
        layer = QgsVectorLayer("Point?crs=epsg:4326&" + schema, name, "memory")
        self.assertTrue(layer.isValid())
        self.p.addMapLayer(layer, tree)
        for row in rows:
            f = QgsFeature(layer.fields())
            f.setGeometry(QgsGeometry.fromWkt("Point (18 47)"))
            f.setAttributes(list(row))
            self.assertTrue(layer.dataProvider().addFeatures([f])[0])
        layer.updateExtents()
        return layer

    def raster(self, vrt=False):
        f = self.d / "elevation.tif"
        ds = gdal.GetDriverByName("GTiff").Create(str(f), 4, 3, 1, gdal.GDT_Byte)
        ds.SetGeoTransform((10, 1, 0, 40, 0, -1))
        ds.GetRasterBand(1).Fill(17)
        ds = None
        if vrt:
            ref = self.d / "dem.vrt"
            ds = gdal.Translate(str(ref), str(f), format="VRT")
            ds = None
            f = ref
        l = QgsRasterLayer(str(f), "Elevation", "gdal")
        self.assertTrue(l.isValid())
        self.p.addMapLayer(l)
        return l

    def save(self, suffix=".qgz"):
        self.src = self.d / ("source" + suffix)
        self.assertTrue(self.p.write(str(self.src)))

    def reopen(self, folder, name="Travel"):
        dest = self.d / "moved elsewhere"
        if folder.is_file():
            with ZipFile(folder) as z:
                z.extractall(dest)
        else:
            folder.rename(dest)
        p = QgsProject()
        self.addCleanup(p.clear)
        self.assertTrue(p.read(str(dest / (name + ".qgz"))), p.error())
        self.assertEqual(set(p.mapLayers()), set(self.p.mapLayers()))
        for layer in p.mapLayers().values():
            self.assertTrue(layer.isValid(), layer.source())
            self.assertTrue(layer.source().startswith(str(dest)), layer.source())
        return p

    def export(self, **kw):
        return b.export_project(self.p, self.d, "Travel", **kw)

    def test_pending_changes_and_real_fid_are_preserved(self):
        l = self.vector(
            schema="field=fid:integer&field=code:string&field=qc_id:integer",
            rows=((38, "old", 50), (38, "Őrség", 50)),
        )
        self.save()
        before = self.src.read_bytes()
        self.assertTrue(l.startEditing())
        fid = next(l.getFeatures()).id()
        self.assertTrue(l.changeAttributeValue(fid, 1, "new"))
        state = (l.fields().names(), l.undoStack().index(), self.p.isDirty(), self.p.fileName())
        copy = self.reopen(self.export())
        self.assertEqual(self.src.read_bytes(), before)
        self.assertTrue(l.isEditable() and l.isModified())
        self.assertEqual(
            state, (l.fields().names(), l.undoStack().index(), self.p.isDirty(), self.p.fileName())
        )
        self.assertEqual(next(l.dataProvider().getFeatures())["code"], "old")
        values = [(f["fid"], f["code"], f["qc_id"]) for f in copy.mapLayer(l.id()).getFeatures()]
        self.assertCountEqual(values, [(38, "new", 50), (38, "Őrség", 50)])

    def test_duplicate_names_nested_groups_and_relation(self):
        group = self.p.layerTreeRoot().addGroup("Planning").addGroup("Boundaries")
        a = self.vector("District / A", tree=False)
        group.addLayer(a)
        c = self.vector("District / A")
        rel = QgsRelation()
        rel.setId("same-name")
        rel.setName("Match by code")
        rel.setReferencingLayer(a.id())
        rel.setReferencedLayer(c.id())
        rel.addFieldPair("code", "code")
        self.p.relationManager().addRelation(rel)
        self.save(".qgs")
        p = self.reopen(self.export(archive=True))
        self.assertNotEqual(p.mapLayer(a.id()).source(), p.mapLayer(c.id()).source())
        self.assertEqual(p.layerTreeRoot().findLayer(a.id()).parent().name(), "Boundaries")
        self.assertTrue(p.relationManager().relation("same-name").isValid())

    def test_shapefile_zip_has_all_files(self):
        l = self.vector()
        self.save()
        out = self.export(vector_format=b.SHP, archive=True)
        with ZipFile(out) as z:
            self.assertTrue(
                {".shp", ".shx", ".dbf", ".prj", ".cpg"} <= {Path(f).suffix for f in z.namelist()}
            )
        p = self.reopen(out)
        self.assertEqual(next(p.mapLayer(l.id()).getFeatures())["code"], "Őrség")

    def test_standalone_raster(self):
        l = self.raster()
        self.save()
        out = self.export()
        (self.d / "elevation.tif").unlink()
        p = self.reopen(out)
        self.assertEqual(p.mapLayer(l.id()).width(), 4)

    def test_vrt_becomes_independent(self):
        l = self.raster(True)
        self.save()
        out = self.export(archive=True)
        (self.d / "dem.vrt").unlink()
        (self.d / "elevation.tif").unlink()
        p = self.reopen(out)
        self.assertEqual(gdal.Open(p.mapLayer(l.id()).source()).ReadAsArray()[0, 0], 17)

    def test_existing_targets_and_unsafe_names(self):
        self.vector()
        self.save()
        for path in ("Travel", "Travel.zip"):
            (self.d / path).write_bytes(b"untouchable")
            with self.assertRaises(b.PackageError):
                self.export(archive=path.endswith(".zip"))
            self.assertEqual((self.d / path).read_bytes(), b"untouchable")
        for bad in ("", "CON", "../escape", ".", "a/b", "trailing."):
            with self.assertRaises(b.PackageError):
                b.export_project(self.p, self.d, bad)

    def test_cancel_during_zip(self):
        self.vector()
        self.save()

        def stop(v, _):
            if v >= 88:
                raise b.Cancelled()

        with self.assertRaises(b.Cancelled):
            self.export(archive=True, progress=stop)
        self.assertEqual(list(self.d.iterdir()), [self.src])

    def test_failure_after_writing_data(self):
        self.vector()
        self.save()
        with patch.object(b, "_project_copy", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.export()
        self.assertEqual(list(self.d.iterdir()), [self.src])

    def test_unsaved_or_dirty_projects(self):
        self.vector()
        with self.assertRaises(b.PackageError):
            self.export()
        self.save()
        self.p.setDirty(True)
        with self.assertRaises(b.PackageError):
            self.export()

    def test_attachments_and_manifest(self):
        self.vector()
        self.save()
        with ZipFile(self.src, "a") as z:
            z.writestr("photo.txt", "payload")
        out = self.export()
        with ZipFile(out / "Travel.qgz") as z:
            self.assertEqual(z.read("photo.txt"), b"payload")
        data = json.loads((out / "manifest.json").read_text())
        self.assertEqual(data["layers"][0]["features"], 1)

    def test_only_main_annotation(self):
        from qgis.core import QgsAnnotationPointTextItem, QgsPointXY

        self.p.mainAnnotationLayer().addItem(QgsAnnotationPointTextItem("Survey", QgsPointXY(1, 2)))
        self.save()
        out = self.export()
        self.assertEqual(len(self.reopen(out).mainAnnotationLayer().items()), 1)

    def test_plain_attachments(self):
        self.vector()
        Path(self.p.createAttachedFile("field.txt")).write_bytes(b"sample")
        self.save(".qgs")
        out = self.export()
        restored = self.reopen(out)
        self.assertIn(b"sample", [Path(path).read_bytes() for path in restored.attachedFiles()])

    def test_attachment_collisions(self):
        self.vector()
        self.save(".qgs")
        for names in [
            ("../unsafe",),
            ("photo", "PHOTO"),
            ("Travel.qgs",),
            ("travel.qgd",),
            ("C:/bad",),
        ]:
            with ZipFile(self.d / "source_attachments.zip", "w") as archive:
                for name in names:
                    archive.writestr(name, "data")
            with self.assertRaises(b.PackageError):
                self.export()
            self.assertFalse((self.d / "Travel").exists())

    def test_scene_dependencies(self):
        root = self.d / "city"
        sub = root / "tiles"
        sub.mkdir(parents=True)
        index = root / "tileset.json"
        index.write_text('{"content":{"uri":"tiles/sub.json"}}')
        (sub / "sub.json").write_text('{"content":{"url":"building.gltf"}}')
        (sub / "building.gltf").write_text(
            '{"buffers":[{"uri":"../model%201.bin"},{"uri":"data:image/png;base64,abc"}]}'
        )
        (root / "model 1.bin").write_bytes(b"data")
        (root / "unrelated.txt").write_text("private")
        self.assertEqual(
            {f.as_posix() for f in b.datasets.files(index, True)},
            {"tileset.json", "tiles/sub.json", "tiles/building.gltf", "model 1.bin"},
        )
        (self.d / "other").write_text("outside")
        for uri in ("missing.bin", "../other", "https://example.invalid/tile", "{level}.b3dm"):
            index.write_text(json.dumps({"content": {"uri": uri}}))
            with self.assertRaises(ValueError):
                b.datasets.files(index, True)

    def test_local_xyz_tiles(self):
        from qgis.core import QgsVectorTileLayer

        tiles = self.d / "tiles"
        (tiles / "0/0").mkdir(parents=True)
        for ext in ("png", "pbf"):
            (tiles / f"0/0/0.{ext}").write_bytes(b"tile marker")
            uri = "type=xyz&url=" + tiles.as_uri() + "/{z}/{x}/{y}." + ext + "&zmin=0&zmax=2"
            layer = (
                QgsRasterLayer(uri, "My tiles", "wms")
                if ext == "png"
                else QgsVectorTileLayer(uri, "My tiles")
            )
            self.assertTrue(layer.isValid())
            self.p.addMapLayer(layer)
        (tiles / "0/0/private.png").write_bytes(b"private")
        self.save()
        out = self.export()
        tiles.rename(self.d / "unavailable")
        self.assertEqual(len(list((out / "data").rglob("0.png"))), 1)
        self.assertEqual(len(list((out / "data").rglob("0.pbf"))), 1)
        self.assertFalse(list(out.rglob("private.png")))
        restored = QgsProject()
        self.addCleanup(restored.clear)
        self.assertTrue(restored.read(str(out / "Travel.qgz")))
        for layer in restored.mapLayers().values():
            template = b.datasets.source_file(layer)
            self.assertEqual(
                (template.parents[2] / "0" / "0" / ("0" + template.suffix)).read_bytes(),
                b"tile marker",
            )

    def test_wrong_path_prevents_publication(self):
        self.vector()
        self.save()
        with patch.object(b.datasets, "source_file", return_value=self.src):
            with self.assertRaisesRegex(b.PackageError, "restore check"):
                self.export()
        self.assertFalse((self.d / "Travel").exists())

    def test_invalid_layer(self):
        self.p.addMapLayer(QgsVectorLayer(str(self.d / "missing.shp"), "Missing", "ogr"))
        self.save()
        with self.assertRaises(b.PackageError):
            self.export(allow_links=True)

    def test_empty_layer(self):
        self.vector(rows=())
        self.save()
        self.reopen(self.export())

    def test_existing_geopackage_key_and_subset(self):
        original = self.vector(rows=((42, "keep"), (12, "omit")))
        source = self.d / "source.gpkg"
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerOptions = ["FID=fid"]
        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            original, str(source), self.p.transformContext(), opts
        )
        self.assertEqual(result[0], QgsVectorFileWriter.WriterError.NoError)
        self.p.clear()
        l = QgsVectorLayer(str(source), "Real table", "ogr")
        self.assertTrue(l.setSubsetString("\"code\" = 'keep'"))
        self.p.addMapLayer(l)
        self.save()
        before = source.read_bytes()
        new_project = self.reopen(self.export())
        self.assertEqual(before, source.read_bytes())
        out = new_project.mapLayer(l.id())
        self.assertEqual([f["fid"] for f in out.getFeatures()], [42])
        self.assertEqual(out.subsetString(), "")
        self.assertEqual(QgsVectorLayer(str(source), "all", "ogr").featureCount(), 2)

    def test_linked_xyz_needs_consent(self):
        layer = QgsRasterLayer(
            "type=xyz&url=https://example.invalid/{z}/{x}/{y}.png", "Tiles", "wms"
        )
        self.assertTrue(layer.isValid())
        self.p.addMapLayer(layer)
        self.save()
        with self.assertRaises(b.PackageError):
            self.export()
        out = self.export(allow_links=True)
        p = QgsProject()
        self.addCleanup(p.clear)
        self.assertTrue(p.read(str(out / "Travel.qgz")))
        self.assertEqual(p.mapLayer(layer.id()).providerType(), "wms")
        report = (out / "manifest.json").read_text()
        self.assertIn(b.LINK, report)
        self.assertTrue(json.loads(report)["requires_external"])
        self.assertNotIn("example.invalid", report)

    def test_attribute_table(self):
        layer = QgsVectorLayer("None?field=label:string", "Lookups", "memory")
        f = QgsFeature(layer.fields())
        f.setAttributes(["Example"])
        self.assertTrue(layer.dataProvider().addFeatures([f])[0])
        self.p.addMapLayer(layer)
        self.save()
        result = self.reopen(self.export())
        self.assertEqual(next(result.mapLayer(layer.id()).getFeatures())["label"], "Example")

    def test_no_overwrite_at_publish(self):
        self.vector()
        self.save()
        dest = self.d / "Travel.zip"

        def race(v, _):
            if v == 99:
                dest.write_bytes(b"another export")

        with self.assertRaises(b.PackageError):
            self.export(archive=True, progress=race)
        self.assertEqual(dest.read_bytes(), b"another export")

    def test_shp_long_name_rejected(self):
        self.vector(schema="field=long_field_name:integer&field=code:string")
        self.save()
        with self.assertRaisesRegex(b.PackageError, "10 bytes"):
            self.export(vector_format=b.SHP)
        self.assertFalse((self.d / "Travel").exists())

    def test_long_text_protected(self):
        self.vector(rows=((42, "ü" * 150),))
        self.save()
        with self.assertRaisesRegex(b.PackageError, "254 bytes"):
            self.export(vector_format=b.SHP)

    def test_cancel_verification(self):
        self.vector()
        self.save()

        def stop(v, _):
            if v >= 95:
                raise b.Cancelled()

        with self.assertRaises(b.Cancelled):
            self.export(archive=True, progress=stop)
        self.assertEqual(list(self.d.iterdir()), [self.src])

    def test_raster_companions(self):
        self.raster()
        Path(self.d, "elevation.tif.aux.xml").write_text(
            "<PAMDataset><Metadata><MDI key='foo'>bar</MDI></Metadata></PAMDataset>"
        )
        self.save()
        out = self.export(archive=True)
        with ZipFile(out) as z:
            self.assertTrue(any(f.endswith("elevation.tif.aux.xml") for f in z.namelist()))

    def test_dialog_and_reload(self):
        self.vector("District boundaries")
        self.vector("Public transport")
        self.raster()
        self.save()
        iface = Interface()
        obj = plugin.classFactory(iface)
        for _ in range(2):
            obj.initGui()
            self.assertEqual(len(iface.actions), 1)
            self.assertFalse(iface.actions[0].icon().isNull())
            obj.unload()
            self.assertFalse(iface.actions or iface.menu)
        dialog = PackageDialog(iface)
        dialog.location.setText(str(self.d))
        dialog.name.setText("Travel")
        dialog.show()
        app.processEvents()
        if os.environ.get("QC_SCREENSHOT"):
            dialog.grab().save(os.environ["QC_SCREENSHOT"])
        self.assertTrue(dialog.create.isEnabled(), dialog.status.text())
        dialog.create.click()
        self.assertTrue(dialog.result_path, dialog.status.text())
        self.assertFalse(dialog.create.isEnabled())
        self.reopen(dialog.result_path)
        dialog.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
