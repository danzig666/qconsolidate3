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
    QgsPalLayerSettings,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsProject,
    QgsVectorLayer,
    QgsFeature,
    QgsGeometry,
    QgsRasterLayer,
    QgsRelation,
    QgsVectorFileWriter,
    QgsVectorLayerSimpleLabeling,
    QgsVectorLayerUtils,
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
        l.setScaleBasedVisibility(True)
        l.setMinimumScale(50000)
        l.setMaximumScale(500)
        self.save()
        out = self.export(archive=True)
        (self.d / "dem.vrt").unlink()
        (self.d / "elevation.tif").unlink()
        p = self.reopen(out)
        r = p.mapLayer(l.id())
        self.assertEqual(
            (r.hasScaleBasedVisibility(), r.minimumScale(), r.maximumScale()), (True, 50000, 500)
        )
        self.assertEqual(gdal.Open(r.source()).ReadAsArray().tolist(), [[17] * 4] * 3)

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

    def test_unsaved_new_features_of_a_geopackage(self):
        original = self.vector(rows=((1, "one"), (7, "seven"), (9, "nine")))
        source = self.d / "source.gpkg"
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerOptions = ["FID=fid"]
        QgsVectorFileWriter.writeAsVectorFormatV3(
            original, str(source), self.p.transformContext(), opts
        )
        self.p.clear()
        l = QgsVectorLayer(str(source), "Real table", "ogr")
        self.p.addMapLayer(l)
        self.save()
        self.assertTrue(l.startEditing())
        self.assertTrue(l.deleteFeature(9))
        for code in ("new 1", "new 2"):
            point = QgsGeometry.fromWkt("Point (19 47)")
            self.assertTrue(
                l.addFeature(QgsVectorLayerUtils.createFeature(l, point, {1: code}))
            )
        out = QgsVectorLayer(str(self.export() / "data" / "001_Real table" / "features.gpkg"))
        self.assertTrue(out.isValid())
        values = {f["code"]: f["fid"] for f in out.getFeatures()}
        self.assertEqual((values.pop("one"), values.pop("seven")), (1, 7))
        self.assertEqual(set(values), {"new 1", "new 2"})
        self.assertEqual(set(values.values()), {8, 9})
        self.assertTrue(l.isEditable() and l.isModified())
        l.rollBack()

    def test_line_breaks_in_project_attributes(self):
        text = '-- comment\n"code" || \'\n\' ||\t\'<b>\'\r\n'
        xml = "<!DOCTYPE qgis PUBLIC 'a' 'b'><qgis><!-- a\n<b\nc> --><l/><n><![CDATA[<x\ny>]]></n></qgis>"
        doc = b.minidom.parseString(xml)
        doc.getElementsByTagName("l")[0].setAttribute("text", text)
        doc.getElementsByTagName("l")[0].setAttribute("plain", "a &#10; b")
        copy = b.minidom.parseString(b._project_xml(doc))
        node = copy.getElementsByTagName("l")[0]
        self.assertEqual(node.getAttribute("text"), text)
        self.assertEqual(node.getAttribute("plain"), "a &#10; b")
        self.assertEqual(copy.getElementsByTagName("n")[0].firstChild.data, "<x\ny>")
        self.assertEqual(copy.documentElement.firstChild.data, " a\n<b\nc> ")

        l = self.vector()
        settings = QgsPalLayerSettings()
        settings.fieldName = text
        settings.isExpression = True
        l.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        self.save()
        p = QgsProject()
        self.addCleanup(p.clear)
        self.assertTrue(p.read(str(self.export() / "Travel.qgz")))
        self.assertEqual(p.mapLayer(l.id()).labeling().settings().fieldName, text)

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

    def layout(self):
        from qgis.core import QgsPrintLayout

        layout = QgsPrintLayout(self.p)
        layout.initializeDefaults()
        layout.setName("Offline")
        self.p.layoutManager().addLayout(layout)
        return layout

    def png(self, path, color=0xFF334455):
        from qgis.PyQt.QtGui import QImage

        image = QImage(16, 16, QImage.Format.Format_RGB32)
        image.fill(color)
        self.assertTrue(image.save(str(path)))
        return path.read_bytes()

    def test_dynamic_atlas_picture(self):
        from qgis.core import QgsLayoutItemPicture, QgsProperty, QgsLayoutObject

        layout = self.layout()
        coverage = self.vector(schema="field=image:string", rows=(("one.png",), ("two.png",)))
        layout.atlas().setCoverageLayer(coverage)
        layout.atlas().setEnabled(True)
        expected = {}
        for i, name in enumerate(("one.png", "two.png")):
            expected[name] = self.png(self.d / name, 0xFF123456 + i)
        key = QgsLayoutObject.DataDefinedProperty.PictureSource
        for prop in (
            QgsProperty.fromExpression("""concat(@project_folder, '/', "image")"""),
            QgsProperty.fromField("image"),
        ):
            pic = QgsLayoutItemPicture(layout)
            layout.addLayoutItem(pic)
            pic.dataDefinedProperties().setProperty(key, prop)
        self.save()
        out = self.export(archive=True)
        for name in expected:
            (self.d / name).unlink()
        restored = self.reopen(out)
        layout = restored.layoutManager().layoutByName("Offline")
        atlas = layout.atlas()
        self.assertTrue(atlas.beginRender())
        try:
            self.assertEqual(atlas.count(), 2)
            for i in range(2):
                self.assertTrue(atlas.seekTo(i))
                name = layout.reportContext().feature()["image"]
                pics = [x for x in layout.items() if isinstance(x, QgsLayoutItemPicture)]
                self.assertEqual(len(pics), 2)
                for pic in pics:
                    result = (
                        pic.dataDefinedProperties()
                        .property(key)
                        .valueAsString(pic.createExpressionContext())[0]
                    )
                    self.assertEqual(Path(result).read_bytes(), expected[name])
        finally:
            atlas.endRender()
        report = json.loads((self.d / "moved elsewhere" / "manifest.json").read_text())
        self.assertEqual(report["dynamic_sources"], 4)
        self.assertFalse(report["layout_warnings"])

    def test_html_and_fonts(self):
        from qgis.core import QgsLayoutItemHtml, QgsLayoutFrame, QgsLayoutItemLabel, QgsTextFormat
        from qgis.PyQt.QtGui import QFont
        from qgis.PyQt.QtCore import QUrl
        from qconsolidate3 import layout_fonts
        from base64 import b64encode, b64decode
        import re

        self.vector()
        layout = self.layout()
        web = self.d / "web"
        web.mkdir()
        image = self.png(web / "logo.png")
        (web / "style.css").write_text("body{background-image:url('logo.png')}")
        page = web / "page.html"
        page.write_text('<link rel="stylesheet" href="style.css"><img src="logo.png">')
        html = QgsLayoutItemHtml(layout)
        frame = QgsLayoutFrame(layout, html)
        html.addFrame(frame)
        html.setUrl(QUrl.fromLocalFile(str(page)))
        label = QgsLayoutItemLabel(layout)
        label.setMode(QgsLayoutItemLabel.Mode.ModeHtml)
        label.setText('<img src="web/logo.png">')
        fmt = QgsTextFormat()
        fmt.setFont(QFont("DejaVu Serif", 12))
        label.setTextFormat(fmt)
        layout.addLayoutItem(label)
        self.save()
        out = self.export(archive=True)
        web.rename(self.d / "offline")
        restored = self.reopen(out)
        layout = restored.layoutManager().layoutByName("Offline")
        text = next(x for x in layout.items() if isinstance(x, QgsLayoutItemLabel)).text()
        self.assertIn(b64encode(image).decode(), text)
        html = next(f for f in layout.multiFrames() if isinstance(f, QgsLayoutItemHtml))
        self.assertEqual(html.contentMode(), QgsLayoutItemHtml.ContentMode.ManualHtml)
        self.assertIn(b64encode(image).decode(), html.html())
        css = re.search('data:text/css;base64,([^"]+)', html.html()).group(1)
        self.assertIn(b64encode(image), b64decode(css))
        report = json.loads((self.d / "moved elsewhere" / "manifest.json").read_text())
        self.assertFalse(report["layout_warnings"])
        self.assertEqual(report["fonts"][0]["family"], "DejaVu Serif")
        fonts = layout_fonts.packaged_fonts(restored)
        self.assertEqual(len(fonts), 1)
        self.assertEqual(layout_fonts.load(fonts), [])

    def test_web_assets_opt_in_and_nested(self):
        from qconsolidate3 import web_assets
        from base64 import b64encode, b64decode
        import re

        warnings = set()
        page = "https://example.invalid/page.html"
        png = self.png(self.d / "web.png")

        def serve(url):
            return {
                "https://example.invalid/main.css": (b'@import "nested/style.css"', "text/css"),
                "https://example.invalid/nested/style.css": (
                    b"div{background:url(../image.png)}",
                    "text/css",
                ),
                "https://example.invalid/image.png": (png, "image/png"),
            }[url]

        html = (
            '<a href="other">keep</a><link rel="stylesheet" href="main.css"><img src="image.png">'
        )
        with patch.object(web_assets, "download", side_effect=serve) as request:
            web = web_assets.Web(self.d, warnings, False, lambda: None)
            self.assertEqual(web.html(html, page), html)
            self.assertTrue(warnings)
            request.assert_not_called()
            warnings.clear()
            web = web_assets.Web(self.d, warnings, True, lambda: None)
            result = web.html(html, page)
            self.assertIn('href="other"', result)
            self.assertIn(b64encode(png).decode(), result)
            css = b64decode(re.search('data:text/css;base64,([^"]+)', result).group(1))
            nested = b64decode(re.search(b'data:text/css;base64,([^"]+)', css).group(1))
            self.assertIn(b64encode(png), nested)
            self.assertEqual(request.call_count, 3)
            self.assertFalse(warnings)
            self.assertNotIn(
                "base64", web.html('<img src="' + (self.d / "web.png").as_uri() + '">', page)
            )
            self.assertTrue(warnings)

    def test_web_assets_inline_atlas(self):
        from qgis.core import QgsLayoutItemLabel
        from base64 import b64encode

        layout = self.layout()
        coverage = self.vector(schema="field=image:string", rows=(("one.png",), ("two.png",)))
        layout.atlas().setCoverageLayer(coverage)
        layout.atlas().setEnabled(True)
        label = QgsLayoutItemLabel(layout)
        layout.addLayoutItem(label)
        label.setMode(QgsLayoutItemLabel.Mode.ModeHtml)
        label.setText("""<img src='[% "image" %]'>""")
        expected = {
            name: self.png(self.d / name, 0xFF123456 + i)
            for i, name in enumerate(("one.png", "two.png"))
        }
        self.save()
        out = self.export()
        for name in expected:
            (self.d / name).unlink()
        restored = self.reopen(out)
        layout = restored.layoutManager().layoutByName("Offline")
        label = next(i for i in layout.items() if isinstance(i, QgsLayoutItemLabel))
        atlas = layout.atlas()
        self.assertTrue(atlas.beginRender())
        try:
            for i in range(2):
                self.assertTrue(atlas.seekTo(i))
                key = layout.reportContext().feature()["image"]
                self.assertIn(b64encode(expected[key]).decode(), label.currentText())
        finally:
            atlas.endRender()

    def test_web_assets_dynamic_url(self):
        from qgis.core import QgsLayoutItemHtml, QgsLayoutFrame, QgsProperty, QgsLayoutObject
        from base64 import b64decode

        self.vector()
        layout = self.layout()
        page = self.d / "dynamic.html"
        page.write_text("<h1>Local page</h1>")
        html = QgsLayoutItemHtml(layout)
        html.addFrame(QgsLayoutFrame(layout, html))
        key = QgsLayoutObject.DataDefinedProperty.SourceUrl
        html.dataDefinedProperties().setProperty(
            key, QgsProperty.fromExpression("'" + page.as_uri() + "'")
        )
        self.save()
        out = self.export()
        page.unlink()
        restored = self.reopen(out)
        target = restored.layoutManager().layoutByName("Offline")
        html = next(f for f in target.multiFrames() if isinstance(f, QgsLayoutItemHtml))
        url = (
            html.dataDefinedProperties()
            .property(key)
            .valueAsString(target.createExpressionContext())[0]
        )
        self.assertTrue(url.startswith("data:text/html;base64,"))
        self.assertEqual(b64decode(url.split(",", 1)[1]), b"<h1>Local page</h1>")

    def test_web_assets_font_opt_out(self):
        from qgis.core import QgsLayoutItemLabel

        self.vector()
        layout = self.layout()
        label = QgsLayoutItemLabel(layout)
        layout.addLayoutItem(label)
        label.setMode(QgsLayoutItemLabel.Mode.ModeHtml)
        label.setText('<style>@font-face {font-family: Demo; src: url("demo.woff2")}</style>')
        (self.d / "demo.woff2").write_bytes(b"placeholder")
        self.save()
        out = self.export(include_fonts=False)
        report = json.loads((out / "manifest.json").read_text())
        self.assertFalse(report["fonts"])
        self.assertTrue(report["layout_warnings"])
        self.assertEqual(report["embedded_web_resources"], 0)

    def test_model_restore(self):
        from qgis._3d import Qgs3D, QgsVectorLayer3DRenderer, QgsPoint3DSymbol

        Qgs3D.initialize()
        layer = self.vector()
        assets = self.d / "models"
        assets.mkdir()
        obj = assets / "test.obj"
        obj.write_text("mtllib test.mtl\nv 0 0 0\nv 0 1 0\nv 1 0 0\nf 1 2 3\n")
        (assets / "test.mtl").write_text("newmtl wood\nmap_Kd texture.png\n")
        texture = self.png(assets / "texture.png")
        symbol = QgsPoint3DSymbol()
        symbol.setShape(QgsPoint3DSymbol.Shape.Model)
        symbol.setShapeProperties({"model": str(obj)})
        layer.setRenderer3D(QgsVectorLayer3DRenderer(symbol))
        self.save()
        out = self.export(archive=True)
        assets.rename(self.d / "hidden")
        restored = self.reopen(out)
        renderer = restored.mapLayer(layer.id()).renderer3D()
        from qgis.PyQt.QtXml import QDomDocument
        from qgis.core import QgsReadWriteContext

        doc = QDomDocument()
        elem = doc.createElement("renderer-3d")
        doc.appendChild(elem)
        renderer.writeXml(elem, QgsReadWriteContext())
        from xml.dom import minidom

        model = Path(
            next(
                e.getAttribute("value")
                for e in minidom.parseString(doc.toString()).getElementsByTagName("Option")
                if e.getAttribute("name") == "model"
            )
        )
        self.assertTrue(model.is_file())
        self.assertTrue((model.parent / "test.mtl").is_file())
        self.assertEqual((model.parent / "texture.png").read_bytes(), texture)

    def test_skybox_texture_and_gltf(self):
        from qgis.PyQt.QtCore import QSize
        from qconsolidate3 import layout_assets
        from xml.dom import minidom

        self.vector()
        self.save()
        image = self.png(self.d / "texture.png")
        (self.d / "mesh.bin").write_bytes(b"geometry")
        (self.d / "test.gltf").write_text(
            '{"buffers":[{"uri":"mesh.bin"}],"images":[{"uri":"texture.png"}]}'
        )
        doc = minidom.parseString(
            '<Layout><background panoramic-texture-path="./texture.png" posX-texture-path="./texture.png"/><material diffuse_texture_path="./texture.png"/><shape-properties><Option name="model" value="./test.gltf"/></shape-properties></Layout>'
        )
        folder = self.d / "snapshot"
        folder.mkdir()
        import shutil

        report = layout_assets.collect(
            doc, self.p, folder, shutil.copyfile, False, True, lambda: None
        )
        self.assertFalse(report["layout_warnings"])
        (self.d / "texture.png").unlink()
        sky = doc.getElementsByTagName("background")[0]
        self.assertEqual((folder / sky.getAttribute("posX-texture-path")).read_bytes(), image)
        self.assertEqual(
            sky.getAttribute("posX-texture-path"), sky.getAttribute("panoramic-texture-path")
        )
        model = folder / doc.getElementsByTagName("Option")[0].getAttribute("value")
        self.assertEqual((model.parent / "mesh.bin").read_bytes(), b"geometry")
        self.assertEqual((model.parent / "texture.png").read_bytes(), image)
        path = doc.getElementsByTagName("material")[0].getAttribute("diffuse_texture_path")
        self.assertFalse(
            QgsApplication.imageCache().pathAsImage(path, QSize(), True, 1.0)[0].isNull()
        )

    def saved_memory(self, version=2, loaded=False):
        layer = QgsVectorLayer(
            "Point?crs=epsg:4326&field=fid:integer&field=code:string", "Saved", "memory"
        )
        layer.setId("Saved_00000000_0000_0000_0000_000000000001")
        self.p.addMapLayer(layer)
        data = (ROOT / "tests" / "fixtures" / f"saved{version}.mldata").read_bytes()
        if loaded:
            f = QgsFeature(layer.fields())
            f.setGeometry(QgsGeometry.fromWkt("Point (18 47)"))
            f.setAttributes([38, "Őrség"])
            self.assertTrue(layer.dataProvider().addFeatures([f])[0])
        return layer, data

    def test_native_mldata_sidecar(self):
        layer, data = self.saved_memory()
        self.save()
        external = Path(str(self.src) + ".mldata")
        external.write_bytes(data)
        out = self.export(vector_format=b.ORIGINAL, archive=True)
        self.assertEqual(layer.featureCount(), 0)
        external.unlink()
        root = self.d / "trip"
        with ZipFile(out) as z:
            z.extractall(root)
        report = json.loads((root / "manifest.json").read_text())
        self.assertTrue(report["requires_external"])
        self.assertEqual(report["layers"][0]["features"], 1)
        self.assertEqual(report["memory_data"], "Travel.qgz.mldata")
        self.assertEqual((root / report["memory_data"]).read_bytes(), data)
        restored = QgsProject()
        self.addCleanup(restored.clear)
        self.assertTrue(restored.read(str(root / "Travel.qgz")))
        b.memory_data.verify(restored, root / "Travel.qgz", report["layers"])
        copy = restored.mapLayer(layer.id())
        self.assertEqual(copy.providerType(), "memory")
        self.assertEqual(next(copy.getFeatures())["code"], "Őrség")

    def test_native_mldata_qgs_attachment(self):
        layer, data = self.saved_memory(3, True)
        Path(self.p.createAttachedFile("layers.mldata")).write_bytes(data)
        self.save(".qgs")
        out = self.export(vector_format=b.ORIGINAL)
        with ZipFile(out / "Travel.qgz") as z:
            self.assertEqual(
                z.read(next(x for x in z.namelist() if x.endswith("layers.mldata"))), data
            )
        report = json.loads((out / "manifest.json").read_text())
        self.assertEqual(report["memory_data"], "embedded")
        self.assertEqual(report["layers"][0]["mldata_version"], 3)
        self.assertEqual(layer.featureCount(), 1)

    def test_native_mldata_to_snapshot(self):
        layer, data = self.saved_memory(3)
        Path(self.p.createAttachedFile("layers.mldata")).write_bytes(data)
        self.save()
        out = self.export()
        copy = self.reopen(out)
        self.assertEqual(layer.featureCount(), 0)
        row = next(copy.mapLayer(layer.id()).getFeatures())
        self.assertEqual(row["code"], "Őrség")
        self.assertEqual(row.geometry().asWkt(), "Point (18 47)")

    def test_native_mldata_legacy(self):
        layer, data = self.saved_memory()
        # v1 has no subset QString following the layer ID.
        end = 28 + int.from_bytes(data[24:28], "big")
        self.save()
        Path(str(self.src) + ".mldata").write_bytes(
            data[:20] + (1).to_bytes(4, "big") + data[24:end] + data[end + 4 :]
        )
        copy = self.reopen(self.export())
        self.assertEqual(next(copy.mapLayer(layer.id()).getFeatures())["code"], "Őrség")

    def test_native_mldata_conflict(self):
        _, data = self.saved_memory()
        Path(self.p.createAttachedFile("layers.mldata")).write_bytes(data)
        self.save()
        Path(str(self.src) + ".mldata").write_bytes(data + b"x")
        with self.assertRaisesRegex(b.PackageError, "Conflicting"):
            self.export(vector_format=b.ORIGINAL)

    def test_native_mldata_stale(self):
        layer, data = self.saved_memory(3, True)
        self.save()
        Path(str(self.src) + ".mldata").write_bytes(data)
        fid = next(layer.getFeatures()).id()
        self.assertTrue(layer.dataProvider().changeAttributeValues({fid: {1: "new"}}))
        with self.assertRaisesRegex(b.PackageError, "differs"):
            self.export(vector_format=b.ORIGINAL)
        self.assertTrue(layer.startEditing())
        self.assertTrue(layer.changeAttributeValue(fid, 1, "edited"))
        copy = self.reopen(self.export(vector_format=b.ORIGINAL))
        self.assertEqual(next(copy.mapLayer(layer.id()).getFeatures())["code"], "edited")

    def test_native_mldata_unloaded_edits(self):
        layer, data = self.saved_memory()
        self.save()
        Path(str(self.src) + ".mldata").write_bytes(data)
        self.assertTrue(layer.startEditing())
        self.assertTrue(layer.addFeature(QgsFeature(layer.fields())))
        with self.assertRaisesRegex(b.PackageError, "unloaded"):
            self.export(vector_format=b.ORIGINAL)

    def test_native_mldata_corrupt(self):
        layer, data = self.saved_memory()
        self.save()
        Path(str(self.src) + ".mldata").write_bytes(data[:-6])
        with self.assertRaisesRegex(b.PackageError, "Memory Layer Saver"):
            self.export(vector_format=b.ORIGINAL)
        self.assertFalse((self.d / "Travel").exists())
        self.assertEqual(layer.featureCount(), 0)

    def test_native_live_scratch(self):
        layer = self.vector()
        self.save()
        out = self.export(vector_format=b.ORIGINAL)
        restored = self.reopen(out)
        self.assertEqual(next(restored.mapLayer(layer.id()).getFeatures())["code"], "Őrség")
        self.assertEqual(restored.mapLayer(layer.id()).providerType(), "ogr")

    def test_native_delimited_text(self):
        path = self.d / "survey 1.csv"
        path.write_text("x,y,code\n12,34,water\n")
        layer = QgsVectorLayer(
            path.as_uri() + "?type=csv&xField=x&yField=y&crs=EPSG:4326", "Sites", "delimitedtext"
        )
        self.assertTrue(layer.isValid())
        self.p.addMapLayer(layer)
        self.p.setFilePathStorage(Qgis.FilePathType.Absolute)
        self.save()
        content = path.read_bytes()
        out = self.export(vector_format=b.ORIGINAL, archive=True)
        path.unlink()
        root = self.d / "moved"
        with ZipFile(out) as z:
            z.extractall(root)
        copy = QgsProject()
        self.addCleanup(copy.clear)
        self.assertTrue(copy.read(str(root / "Travel.qgz")))
        saved = copy.mapLayer(layer.id())
        self.assertEqual(saved.providerType(), "delimitedtext")
        self.assertEqual(b.native.source(saved).read_bytes(), content)
        self.assertEqual(next(saved.getFeatures()).geometry().asWkt(), "Point (12 34)")

    def test_native_shapefile_geojson(self):
        source = self.vector()
        files = self.d / "Survey"
        files.mkdir()
        for driver, ext in [("ESRI Shapefile", "shp"), ("GeoJSON", "geojson")]:
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = driver
            result = QgsVectorFileWriter.writeAsVectorFormatV3(
                source, str(files / ("map." + ext)), self.p.transformContext(), opts
            )
            self.assertEqual(result[0], QgsVectorFileWriter.WriterError.NoError)
        self.p.clear()
        for ext in ["shp", "geojson"]:
            self.p.addMapLayer(QgsVectorLayer(str(files / ("map." + ext)), "Survey", "ogr"))
        (files / "map.shp.xml").write_text("<metadata/>")
        (files / "other.txt").write_text("private")
        self.save()
        out = self.export(vector_format=b.ORIGINAL, archive=True)
        with ZipFile(out) as z:
            paths = {Path(f).name: f for f in z.namelist()}
            for ext in ("shp", "dbf", "shx", "prj", "geojson", "shp.xml"):
                name = "map." + ext
                self.assertEqual(z.read(paths[name]), (files / name).read_bytes())
            self.assertNotIn("other.txt", paths)
        files.rename(self.d / "offline")
        restored = self.reopen(out)
        for layer in restored.mapLayers().values():
            self.assertEqual(next(layer.getFeatures())["code"], "Őrség")

    def test_native_vrt(self):
        l = self.raster(True)
        self.save()
        out = self.export(vector_format=b.ORIGINAL)
        (self.d / "dem.vrt").unlink()
        (self.d / "elevation.tif").unlink()
        copy = self.reopen(out)
        uri = copy.mapLayer(l.id()).source()
        self.assertTrue(uri.endswith(".vrt"))
        self.assertEqual(gdal.Open(uri).ReadAsArray().tolist(), [[17] * 4] * 3)

    def test_native_shared_gpkg(self):
        import sqlite3

        source = self.vector(rows=((42, "first"), (53, "second")))
        path = self.d / "Mixed survey.gpkg"
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = "sites"
        self.assertEqual(
            QgsVectorFileWriter.writeAsVectorFormatV3(
                source, str(path), self.p.transformContext(), opts
            )[0],
            QgsVectorFileWriter.WriterError.NoError,
        )
        self.p.clear()
        connection = sqlite3.connect(path)
        self.addCleanup(connection.close)
        connection.execute("PRAGMA journal_mode=WAL")
        for code in ("first", "second"):
            layer = QgsVectorLayer(
                str(path) + f"|layername=sites|subset=code='{code}'", "sites", "ogr"
            )
            self.assertTrue(layer.isValid())
            self.p.addMapLayer(layer)
        self.save()
        connection.execute("CREATE TABLE other(note TEXT)")
        connection.execute("INSERT INTO other VALUES ('committed')")
        connection.commit()
        out = self.export(vector_format=b.ORIGINAL)
        self.assertEqual(len(list(out.rglob("*.gpkg"))), 1)
        connection.close()
        path.rename(self.d / "offline.gpkg")
        copy = self.reopen(out)
        self.assertCountEqual(
            [next(l.getFeatures())["code"] for l in copy.mapLayers().values()], ["first", "second"]
        )
        for layer in copy.mapLayers().values():
            self.assertTrue(layer.subsetString())
            self.assertIn("layername=sites", layer.source())
        with sqlite3.connect(next((self.d / "moved elsewhere").rglob("*.gpkg"))) as db:
            self.assertEqual(db.execute("SELECT note FROM other").fetchone()[0], "committed")
            self.assertEqual(db.execute("SELECT count(*) FROM sites").fetchone()[0], 2)

    def test_native_pending_edits_blocked(self):
        layer = self.vector()
        self.save()
        out = self.export()
        self.p.clear()
        self.assertTrue(self.p.read(str(out / "Travel.qgz")))
        layer = next(iter(self.p.mapLayers().values()))
        self.assertTrue(layer.startEditing())
        self.assertTrue(layer.changeAttributeValue(next(layer.getFeatures()).id(), 2, "changed"))
        with self.assertRaisesRegex(b.PackageError, "Save layer edits"):
            b.export_project(self.p, self.d, "Other", vector_format=b.ORIGINAL)
        self.assertTrue(layer.isModified())
        self.assertFalse((self.d / "Other").exists())

    def test_widget_paths_after_move(self):
        from qgis.core import QgsEditorWidgetSetup, QgsValueRelationFieldFormatter

        original = self.vector("Lookup")
        opts = QgsVectorFileWriter.SaveVectorOptions()
        path = self.d / "private_lookup.gpkg"
        QgsVectorFileWriter.writeAsVectorFormatV3(
            original, str(path), self.p.transformContext(), opts
        )
        self.p.clear()
        a = QgsVectorLayer(str(path), "Lookup", "ogr")
        self.p.addMapLayer(a)
        c = self.vector("Main")
        cfg = {
            "Layer": a.id(),
            "LayerName": a.name(),
            "LayerSource": a.source(),
            "LayerProviderName": "ogr",
            "Key": "fid",
            "Value": "code",
        }
        c.setEditorWidgetSetup(0, QgsEditorWidgetSetup("ValueRelation", cfg))
        ref = {
            "ReferencedLayerId": a.id(),
            "ReferencedLayerDataSource": a.source(),
            "ReferencedLayerProviderKey": "ogr",
            "ReferencedLayerName": a.name(),
        }
        c.setEditorWidgetSetup(1, QgsEditorWidgetSetup("RelationReference", ref))
        self.save()
        out = self.export(archive=True)
        layer_id = c.id()
        self.assertEqual(c.editorWidgetSetup(0).config()["LayerSource"], str(path))
        self.p.clear()
        path.rename(self.d / "offline.gpkg")
        dest = self.d / "relocated"
        with ZipFile(out) as z:
            z.extractall(dest)
        project = dest / "Travel.qgz"
        self.assertNotIn("private_lookup.gpkg", b._snapshot(project)[0].toxml())
        self.assertTrue(self.p.read(str(project)))
        restored = self.p.mapLayer(layer_id)
        widget = restored.editorWidgetSetup(restored.fields().indexOf("fid"))
        self.assertEqual(widget.type(), "ValueRelation")
        config = widget.config()
        target = self.p.mapLayer(config["Layer"])
        self.assertEqual((dest / config["LayerSource"]).resolve(), Path(target.source()))
        self.assertEqual(config["LayerProviderName"], "ogr")
        reference = restored.editorWidgetSetup(restored.fields().indexOf("code")).config()
        self.assertEqual(reference["ReferencedLayerDataSource"], config["LayerSource"])
        self.assertEqual(
            [x.value for x in QgsValueRelationFieldFormatter.createCache(config)], ["Őrség"]
        )

    def test_repeated_geopackage_key(self):
        layer = self.vector(
            schema="field=qc_id:integer&field=code:string", rows=((55, "A"), (55, "B"))
        )
        key = layer.id()
        self.save()
        for name in ("First", "Second", "Third"):
            out = b.export_project(self.p, self.d, name)
            self.p.clear()
            self.assertTrue(self.p.read(str(out / (name + ".qgz"))))
            layer = self.p.mapLayer(key)
            self.assertEqual(layer.fields().names(), ["qc_id_", "qc_id", "code"])
            self.assertCountEqual(
                [(f["qc_id_"], f["qc_id"], f["code"]) for f in layer.getFeatures()],
                [(1, 55, "A"), (2, 55, "B")],
            )

    def test_same_source_filtered_duplicates(self):
        self.vector(rows=((42, "keep"), (53, "second")))
        self.save()
        out = self.export()
        self.p.clear()
        source = str(next(out.rglob("*.gpkg")))
        for code in ["keep", "second"]:
            layer = QgsVectorLayer(source + f"|subset=code='{code}'", "duplicate", "ogr")
            self.assertTrue(layer.isValid())
            self.p.addMapLayer(layer)
        self.save()
        result = b.export_project(self.p, self.d, "Again", archive=True)
        self.p.clear()
        out.rename(self.d / "gone")
        with ZipFile(result) as z:
            z.extractall(self.d / "move")
        self.assertTrue(self.p.read(str(self.d / "move/Again.qgz")))
        layers = list(self.p.mapLayers().values())
        self.assertCountEqual(
            [(f["fid"], f["code"]) for x in layers for f in x.getFeatures()],
            [(42, "keep"), (53, "second")],
        )
        self.assertEqual(len(set(x.source() for x in layers)), 2)
        for layer in layers:
            self.assertEqual(layer.fields().names(), ["qc_id", "fid", "code"])
            self.assertEqual(layer.featureCount(), 1)

    def test_layout_symbol_and_runtime_dependencies(self):
        from qgis.core import (
            QgsPrintLayout,
            QgsMarkerSymbol,
            QgsSvgMarkerSymbolLayer,
            QgsLayoutItemMarker,
            QgsLayoutItemLabel,
        )

        self.vector()
        svg = self.d / "layout marker.svg"
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle cx="5" cy="5" r="3"/></svg>'
        )
        layout = QgsPrintLayout(self.p)
        layout.initializeDefaults()
        layout.setName("legend")
        self.p.layoutManager().addLayout(layout)
        marker = QgsLayoutItemMarker(layout)
        symbol = QgsMarkerSymbol([QgsSvgMarkerSymbolLayer(str(svg))])
        marker.setSymbol(symbol)
        layout.addLayoutItem(marker)
        label = QgsLayoutItemLabel(layout)
        label.setMode(QgsLayoutItemLabel.Mode.ModeHtml)
        label.setText('<img src="local.png">')
        layout.addLayoutItem(label)
        self.save()
        warnings = []
        out = self.export(layout_warnings=warnings)
        report = json.loads((out / "manifest.json").read_text())
        self.assertTrue(report["requires_external"])
        self.assertIn("Some HTML, CSS or SVG resources could not be embedded.", warnings)
        self.assertEqual(len(report["layout_files"]), 1)
        svg.rename(self.d / "hidden.svg")
        restored = self.reopen(out)
        items = restored.layoutManager().layoutByName("legend").items()
        item = next(i for i in items if isinstance(i, QgsLayoutItemMarker))
        self.assertTrue(Path(item.symbol().symbolLayer(0).path()).is_file())

    def test_layout_assets(self):
        from qgis.core import QgsPrintLayout, QgsLayoutItemPicture, QgsLayoutItemPolyline
        from qgis.PyQt.QtGui import QImage

        self.vector()
        self.p.setFilePathStorage(Qgis.FilePathType.Absolute)
        layout = QgsPrintLayout(self.p)
        layout.initializeDefaults()
        layout.setName("test")
        self.p.layoutManager().addLayout(layout)
        expected = []
        for i in range(2):
            sub = self.d / str(i)
            sub.mkdir()
            svg = sub / "symbol.svg"
            svg.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle cx="5" cy="5" r="{i + 2}"/></svg>'
            )
            png = sub / "symbol.png"
            image = QImage(8, 8, QImage.Format.Format_RGB32)
            image.fill(i)
            self.assertTrue(image.save(str(png)))
            for path in (svg, png):
                pic = QgsLayoutItemPicture(layout)
                pic.setPicturePath(str(path))
                layout.addLayoutItem(pic)
                expected.append(path.read_bytes())
        line = QgsLayoutItemPolyline(layout)
        line.setStartSvgMarkerPath(str(svg))
        line.setEndSvgMarkerPath(str(svg))
        layout.addLayoutItem(line)
        self.save()
        out = self.export(archive=True)
        for i in range(2):
            (self.d / str(i)).rename(self.d / ("gone" + str(i)))
        p = self.reopen(out)
        restored = p.layoutManager().layoutByName("test")
        items = restored.items()
        pictures = [Path(i.picturePath()) for i in items if isinstance(i, QgsLayoutItemPicture)]
        self.assertCountEqual([p.read_bytes() for p in pictures], expected)
        marker = next(i for i in items if isinstance(i, QgsLayoutItemPolyline))
        self.assertIn(Path(marker.startSvgMarkerPath()), pictures)
        self.assertEqual(marker.startSvgMarkerPath(), marker.endSvgMarkerPath())
        report = json.loads((self.d / "moved elsewhere" / "manifest.json").read_text())
        self.assertEqual(len(report["layout_files"]), 4)
        self.assertFalse(report["layout_warnings"])

    def test_missing_layout_picture(self):
        from qgis.core import QgsPrintLayout, QgsLayoutItemPicture

        self.vector()
        layout = QgsPrintLayout(self.p)
        layout.initializeDefaults()
        layout.setName("test")
        self.p.layoutManager().addLayout(layout)
        pic = QgsLayoutItemPicture(layout)
        pic.setPicturePath(str(self.d / "missing.png"))
        layout.addLayoutItem(pic)
        self.save()
        with self.assertRaisesRegex(b.PackageError, "Missing layout resource"):
            self.export()
        self.assertFalse((self.d / "Travel").exists())

    def algorithm(self):
        obj = plugin.classFactory(None)
        obj.initProcessing()
        self.addCleanup(obj.unload)
        obj.initProcessing()
        alg = QgsApplication.processingRegistry().createAlgorithmById(
            "qconsolidate3:packageproject"
        )
        self.assertIsNotNone(alg)
        self.assertTrue(alg.flags() & Qgis.ProcessingAlgorithmFlag.NoThreading)
        return alg

    def process(self, alg, feedback=None, error=None, **options):
        ctx = QgsProcessingContext()
        ctx.setProject(self.p)
        feedback = feedback or QgsProcessingFeedback()
        params = dict(DESTINATION=str(self.d), **options)
        result, ok = alg.run(params, ctx, feedback)
        if error:
            self.assertFalse(ok)
            self.assertIn(error, feedback.textLog())
        else:
            self.assertTrue(ok, feedback.textLog())
        return result

    def test_processing_live(self):
        layer = self.vector()
        self.save()
        feedback = QgsProcessingFeedback()
        result = self.process(self.algorithm(), feedback)
        self.assertEqual(result["FOLDER"], str(self.d / "source"))
        self.assertEqual(result["OUTPUT"], result["FOLDER"])
        self.assertEqual(result["QGZ"], str(self.d / "source" / "source.qgz"))
        self.assertEqual(json.loads(Path(result["MANIFEST"]).read_text())["format"], b.GPKG)
        self.assertFalse(result["REQUIRES_EXTERNAL"])
        self.assertEqual(result["LAYER_COUNT"], 1)
        self.assertEqual(feedback.progress(), 100)
        self.assertEqual(
            self.reopen(Path(result["OUTPUT"]), "source").mapLayer(layer.id()).featureCount(), 1
        )

    def test_processing_disk(self):
        layer, data = self.saved_memory(3)
        key = layer.id()
        self.save(".qgs")
        Path(str(self.src) + ".mldata").write_bytes(data)
        self.p.clear()
        active = self.vector("Untouched")
        self.p.setDirty(True)
        feedback = QgsProcessingFeedback()
        result = self.process(
            self.algorithm(), feedback, PROJECT=str(self.src), NAME="Trip", FORMAT=2, ARCHIVE=True
        )
        self.assertEqual(result["ZIP"], str(self.d / "Trip.zip"))
        self.assertTrue(result["REQUIRES_EXTERNAL"])
        self.assertEqual(result["ZIP"], result["OUTPUT"])
        with ZipFile(result["ZIP"]) as z:
            self.assertEqual(z.read("Trip.qgz.mldata"), data)
            row = json.loads(z.read("manifest.json"))["layers"][0]
            self.assertEqual(row["id"], key)
            self.assertEqual(row["features"], 1)
        self.assertIn("Memory Layer Saver", feedback.textLog())
        self.assertTrue(self.p.isDirty())
        self.assertEqual(self.p.mapLayer(active.id()), active)

    def test_processing_options(self):
        self.vector(schema="field=code:string", rows=(("one",),))
        self.save()
        with patch.object(b, "export_project", wraps=b.export_project) as call:
            result = self.process(
                self.algorithm(), FORMAT=1, INCLUDE_FONTS=False, DOWNLOAD_WEB=True
            )
            self.assertTrue(call.call_args.kwargs["download_web"])
            self.assertFalse(call.call_args.kwargs["include_fonts"])
        self.assertEqual(len(list(Path(result["OUTPUT"]).rglob("*.shp"))), 1)

    def test_processing_links(self):
        self.p.addMapLayer(
            QgsRasterLayer("type=xyz&url=https://example.invalid/{z}/{x}/{y}.png", "Tiles", "wms")
        )
        self.save()
        alg = self.algorithm()
        self.process(alg, error="Tiles")
        result = self.process(alg, ALLOW_LINKS=True)
        self.assertTrue(result["REQUIRES_EXTERNAL"])
        self.assertIn("Tiles", result["WARNINGS"])

    def test_processing_guardrails(self):
        self.vector()
        self.save()
        alg = self.algorithm()
        self.process(alg, error="Cannot read", PROJECT=str(self.d / "missing.qgs"))
        self.process(alg)
        self.process(alg, error="already exists")
        self.p.setDirty(True)
        self.process(alg, error="latest project changes", NAME="Other")
        self.assertFalse((self.d / "Other").exists())

    def test_processing_cancel(self):
        self.vector()
        self.save()
        fb = QgsProcessingFeedback()
        fb.progressChanged.connect(lambda value: fb.cancel() if value >= 99 else None)
        self.process(self.algorithm(), fb, ARCHIVE=True)
        self.assertTrue(fb.isCanceled())
        self.assertFalse((self.d / "source.zip").exists())
        self.assertFalse(list(self.d.glob(".qconsolidate-*")))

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
            self.assertIsNone(QgsApplication.processingRegistry().providerById("qconsolidate3"))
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
    try:
        unittest.main(verbosity=2)
    finally:
        QgsProject.instance().clear()
        app.processEvents()
        app.exitQgis()
