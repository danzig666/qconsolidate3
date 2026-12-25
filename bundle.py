"""Portable project packaging. All PyQGIS calls run on the GUI thread."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from xml.dom import minidom
from zipfile import ZIP_DEFLATED, ZipFile

from osgeo import gdal
from qgis.core import (
    Qgis,
    QgsProject,
    QgsFeature,
    QgsFields,
    QgsRasterLayer,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from . import datasets, layout_assets, memory_data, native
from .native import ORIGINAL, NATIVE, SAVED

LOCAL = "Copy dataset"
PROJECT = "In project"
GPKG = "GeoPackage"
SHP = "Shapefile"
LINK = "Keep linked"
COPY = "Copy raster"
TIFF = "GeoTIFF"
INVALID = "Unavailable"
_RESERVED = {"con", "prn", "aux", "nul"} | {f"{p}{i}" for p in ("lpt", "com") for i in range(1, 10)}


class PackageError(Exception):
    pass


class Cancelled(PackageError):
    pass


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    action: str
    reason: str = ""


def safe_name(text):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")[:80].rstrip(" .")
    if name.split(".")[0].casefold() in _RESERVED:
        name = "_" + name
    return name


def project_file(project):
    path = Path(project.fileName())
    if not path.is_file() or path.suffix.lower() not in (".qgs", ".qgz"):
        raise PackageError("Save the project as a local QGS or QGZ file first.")
    if project.isDirty():
        raise PackageError("Save the latest project changes before packaging.")
    return path


def plan(project, vector_format=GPKG):
    """Keep live references for services which cannot be packaged as local data."""
    items = []
    saver = bool(memory_data.candidates(project))
    for key, layer in project.mapLayers().items():
        reason = ""
        if not layer.isValid():
            action, reason = INVALID, "Repair this layer before packaging"
        elif layer.type() in (Qgis.LayerType.Annotation, Qgis.LayerType.Group):
            action, reason = PROJECT, "Saved in project XML"
        elif layer.type() == Qgis.LayerType.Plugin:
            action, reason = LINK, "Requires plugin layer type " + layer.pluginLayerType()
        elif layer.type() in (
            Qgis.LayerType.PointCloud,
            Qgis.LayerType.VectorTile,
            Qgis.LayerType.Mesh,
            Qgis.LayerType.TiledScene,
        ) or (
            layer.providerType() == "wms"
            and {"type=mbtiles", "type=xyz"}.intersection(layer.source().split("&"))
        ):
            path = datasets.source_file(layer)
            if path and (path.is_file() or datasets.tile_template(path)):
                action, reason = LOCAL, layer.providerType()
            else:
                action, reason = LINK, "External dataset or service"
        elif vector_format == ORIGINAL and native.source(layer):
            if isinstance(layer, QgsVectorLayer) and layer.isModified():
                action, reason = INVALID, "Save layer edits first or select GeoPackage"
            else:
                action, reason = NATIVE, "Whole dataset, including hidden rows and tables"
        elif isinstance(layer, QgsVectorLayer):
            if layer.providerType().lower() in (
                "wfs",
                "arcgisfeatureserver",
                "vectortile",
                "oapif",
            ):
                action, reason = LINK, "Live query or service"
            elif vector_format == ORIGINAL:
                if memory_data.enabled(layer) and saver and not layer.isModified():
                    action, reason = (
                        SAVED,
                        "Saved layers need Memory Layer Saver. Other scratch layers use GeoPackage.",
                    )
                else:
                    action, reason = GPKG, "Snapshot of live data, including pending edits"
            else:
                action = vector_format
                if layer.isModified():
                    reason = "Includes pending edits"
                if layer.subsetString():
                    reason = (reason + " · " if reason else "") + "Filtered rows only"
        elif isinstance(layer, QgsRasterLayer) and layer.providerType() == "gdal":
            src = layer.source()
            if os.path.isfile(src):
                action = (
                    COPY
                    if Path(src).suffix.lower()
                    in (".tif", ".tiff", ".jpg", ".jpeg", ".png", ".jp2", ".img", ".asc")
                    else TIFF
                )
            elif src.upper().startswith(("GPKG:", "NETCDF:", "HDF5:")):
                action = TIFF
            else:
                action, reason = LINK, "External raster"
        else:
            action, reason = LINK, layer.providerType() or "External layer"
        items.append(Item(key, layer.name(), action, reason))
    notes = project.mainAnnotationLayer()
    if notes.items():
        items.append(
            Item(notes.id(), notes.name() or "Main annotations", PROJECT, "Main annotations")
        )
    return sorted(items, key=lambda x: (x.name.casefold(), x.id))


def _free_field(base, names):
    while base.casefold() in names:
        base += "_"
    return base


def _vector(layer, base, fmt, context, step):
    source = layer.fields()
    indices = [
        i
        for i in range(source.count())
        if source.fieldOrigin(i) in (Qgis.FieldOrigin.Provider, Qgis.FieldOrigin.Edit)
    ]
    fields = QgsFields()
    for i in indices:
        fields.append(source.at(i))
    names = {name.casefold() for name in fields.names()}
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.fileEncoding = "UTF-8"
    key = None
    next_key = 1
    if fmt == GPKG:
        path = base.with_suffix(".gpkg")
        opts.driverName = "GPKG"
        opts.layerName = "features"
        # Reuse an actual GeoPackage primary key, including older package keys.
        # Ordinary fields called fid or qc_id must retain their values and duplicates.
        fid = _free_field("qc_id", names)
        keys = layer.primaryKeyAttributes()
        if (
            layer.providerType() == "ogr"
            and layer.storageType() == "GPKG"
            and len(keys) == 1
            and keys[0] in indices
        ):
            fid = source.at(keys[0]).name()
            key = indices.index(keys[0])
            if layer.editBuffer() and layer.editBuffer().addedFeatures():
                # Unsaved new features have no key yet and are read first: number them after the rest.
                used = (f.attribute(keys[0]) for f in layer.getFeatures())
                next_key = max((v for v in used if isinstance(v, int)), default=0) + 1
        opts.layerOptions = [
            "FID=" + fid,
            "GEOMETRY_NAME=" + _free_field("qc_geom", names),
        ]
    else:
        if layer.wkbType() == Qgis.WkbType.NoGeometry or not indices:
            raise PackageError("Shapefile requires geometry and attributes. Use GeoPackage.")
        if any(len(name.encode("utf-8")) > 10 for name in names):
            raise PackageError("A field name exceeds 10 bytes. Use GeoPackage to preserve it.")
        path = base.with_suffix(".shp")
        opts.driverName = "ESRI Shapefile"

    writer = QgsVectorFileWriter.create(
        str(path), fields, layer.wkbType(), layer.crs(), context, opts
    )
    if not writer or writer.hasError() != QgsVectorFileWriter.WriterError.NoError:
        raise PackageError(writer.errorMessage() if writer else "Could not create vector file.")
    count = 0
    expected = layer.featureCount()
    try:
        for original in layer.getFeatures():
            if count % 256 == 0:
                step(count / max(expected, count + 1))
            output = QgsFeature(fields)
            output.setAttributes([original.attribute(i) for i in indices])
            if key is not None and not isinstance(output.attribute(key), int):
                output.setAttribute(key, next_key)
                next_key += 1
            if fmt == SHP and any(
                isinstance(v, str) and len(v.encode("utf-8")) > 254 for v in output.attributes()
            ):
                raise PackageError("Text exceeds the Shapefile limit of 254 bytes. Use GeoPackage.")
            if original.hasGeometry():
                output.setGeometry(original.geometry())
            if not writer.addFeature(output):
                raise PackageError(writer.lastError() or "Could not write a feature.")
            count += 1
        if not writer.flushBuffer():
            raise PackageError(writer.lastError() or "Could not finish the vector file.")
    finally:
        del writer
    if expected >= 0 and expected != count:
        raise PackageError(f"Expected {expected} features but read {count}.")
    check = QgsVectorLayer(str(path), "check", "ogr")
    if not check.isValid() or check.featureCount() != count:
        raise PackageError("The exported vector failed its feature count check.")
    if not set(fields.names()).issubset(check.fields().names()):
        raise PackageError("The export changed field names. Check the source schema.")
    return path, count


def _copy_file(src, dst, step):
    total = max(src.stat().st_size, 1)
    with src.open("rb") as reader, dst.open("xb") as writer:
        while True:
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            writer.write(chunk)
            step(writer.tell() / total)


def _raster(layer, folder, action, step):
    source = layer.source()
    if action == COPY:
        src = Path(source)
        path = folder / src.name
        dataset = gdal.Open(source)
        if dataset is None:
            raise PackageError("GDAL could not read this raster.")
        companions = {Path(p) for p in dataset.GetFileList() or []}
        dataset = None
        companions.add(src)
        for f in companions:
            if f.parent.resolve() != src.parent.resolve() or not f.is_file():
                raise PackageError(
                    "The raster depends on external files. Convert it to GeoTIFF first."
                )
        for i, f in enumerate(sorted(companions)):
            _copy_file(f, folder / f.name, lambda v: step((i + v) / len(companions)))
    else:
        path = folder / "raster.tif"
        stopped = []

        def update(fraction, *_):
            try:
                step(fraction)
                return 1
            except Exception as exc:
                stopped.append(exc)
                return 0

        try:
            ds = gdal.Translate(
                str(path),
                source,
                format="GTiff",
                callback=update,
                creationOptions=["TILED=YES", "COMPRESS=DEFLATE", "BIGTIFF=IF_SAFER"],
            )
        finally:
            if stopped:
                raise stopped[0]
        if ds is None:
            raise PackageError("GDAL could not create the GeoTIFF.")
        ds = None
    check = QgsRasterLayer(str(path), "check", "gdal")
    if not check.isValid() or (check.width(), check.height(), check.bandCount()) != (
        layer.width(),
        layer.height(),
        layer.bandCount(),
    ):
        raise PackageError("The exported raster failed its size or band count check.")
    return path, None


def _element(node, name):
    return next((e for e in node.childNodes if e.nodeName == name), None)


def _text(node):
    return "".join(
        n.data for n in node.childNodes if n.nodeType in (n.TEXT_NODE, n.CDATA_SECTION_NODE)
    )


def _set_text(node, value):
    while node.firstChild:
        node.removeChild(node.firstChild)
    node.appendChild(node.ownerDocument.createTextNode(value))


def _snapshot(path):
    if path.suffix.lower() == ".qgs":
        return minidom.parse(str(path)), path.name
    with ZipFile(path) as archive:
        projects = [n for n in archive.namelist() if n.lower().endswith(".qgs")]
        if len(projects) != 1:
            raise PackageError("Expected exactly one project inside the QGZ.")
        return minidom.parseString(archive.read(projects[0])), projects[0]


def _nodes(doc):
    records = _element(doc.documentElement, "projectlayers")
    if records is None:
        raise PackageError("This project has no layer definitions.")
    result = {}
    for node in records.childNodes:
        if node.nodeName != "maplayer":
            continue
        key = _element(node, "id")
        if key is None or node.getAttribute("embedded") == "1":
            raise PackageError("Embedded project layers must be made local first.")
        result[_text(key)] = node
    return result


def _widget_sources(doc, changes):
    keys = {
        "ValueRelation": ("Layer", "LayerSource", "LayerProviderName"),
        "RelationReference": (
            "ReferencedLayerId",
            "ReferencedLayerDataSource",
            "ReferencedLayerProviderKey",
        ),
    }
    for widget in doc.getElementsByTagName("editWidget"):
        spec = keys.get(widget.getAttribute("type"))
        if not spec:
            continue
        id_key, uri_key, provider_key = spec
        config = _element(widget, "config")
        group = _element(config, "Option") if config else None
        if not group:
            continue
        opts = {n.getAttribute("name"): n for n in group.childNodes if n.nodeName == "Option"}
        if id_key not in opts:
            continue
        change = changes.get(opts[id_key].getAttribute("value"))
        if change:
            for name, value in zip((uri_key, provider_key), change):
                if name in opts:
                    opts[name].setAttribute("value", value)


def _patch(doc, nodes, changes, preserved):
    _widget_sources(doc, changes)
    for atlas in doc.getElementsByTagName("Atlas"):
        change = changes.get(atlas.getAttribute("coverageLayer"))
        if change:
            atlas.setAttribute("coverageLayerSource", change[0])
            atlas.setAttribute("coverageLayerProvider", change[1])
    for key, (uri, provider) in changes.items():
        node = nodes[key]
        _set_text(_element(node, "datasource"), uri)
        p = _element(node, "provider")
        _set_text(p, provider)
        if provider != "ogr" or key in preserved:
            continue
        p.setAttribute("encoding", "UTF-8")
        subset = _element(node, "subsetString")
        if subset is not None:
            _set_text(subset, "")
    for node in doc.getElementsByTagName("layer-tree-layer"):
        change = changes.get(node.getAttribute("id"))
        if change:
            node.setAttribute("source", change[0])
            node.setAttribute("providerKey", change[1])
    # An explicit old project home must not anchor the new relative data paths.
    home = _element(doc.documentElement, "homePath")
    if home is not None:
        home.setAttribute("path", "")
    # QGIS 4 writes both named properties and legacy element names.
    for props in doc.documentElement.childNodes:
        if props.nodeName != "properties":
            continue
        for paths in props.childNodes:
            if paths.nodeName == "Paths" or (
                paths.nodeName == "properties" and paths.getAttribute("name") == "Paths"
            ):
                for flag in paths.childNodes:
                    if flag.nodeName == "Absolute" or (
                        flag.nodeName == "properties" and flag.getAttribute("name") == "Absolute"
                    ):
                        _set_text(flag, "false")


def _project_xml(doc):
    """Serialise the project with the line breaks and tabs of its attribute values.

    minidom writes them unescaped before Python 3.13 and the next reader turns them into spaces,
    which joins the lines of labels and expressions.
    """

    def escape(match):
        tag = match.group()
        if tag.startswith(("<!", "<?")):
            return tag
        return tag.replace("\n", "&#10;").replace("\t", "&#9;")

    xml = doc.toxml(encoding="utf-8").decode("utf-8")
    xml = re.sub(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<[^>]*>", escape, xml, flags=re.DOTALL)
    return xml.replace("\r", "&#13;").encode("utf-8")


def _project_copy(path, member, doc, dest):
    """Preserve attachments and the auxiliary SQLite database without extracting the archive."""
    with ZipFile(dest, "x", ZIP_DEFLATED, allowZip64=True) as out:
        out.writestr(dest.stem + ".qgs", _project_xml(doc))
        plain = path.suffix.lower() == ".qgs"
        archive = path
        if plain:
            aux = path.with_suffix(".qgd")
            if aux.is_file():
                out.write(aux, dest.stem + ".qgd")
            archive = path.with_name(path.stem + "_attachments.zip")
            if not archive.is_file():
                return
        names = {name.casefold() for name in out.namelist()}
        with ZipFile(archive) as src:
            for entry in src.infolist():
                name = entry.filename
                if entry.is_dir() or (not plain and name == member):
                    continue
                if not plain and name == str(Path(member).with_suffix(".qgd")):
                    name = dest.stem + ".qgd"
                elif name.lower().endswith((".qgd", ".qgs")):
                    raise PackageError("Attachment conflicts with project files.")
                if (
                    name.casefold() in names
                    or "\\" in name
                    or ":" in name
                    or any(
                        part in ("", ".", "..") or part.endswith((" ", "."))
                        for part in name.split("/")
                    )
                ):
                    raise PackageError("Unsafe or duplicate attachment name.")
                names.add(name.casefold())
                with src.open(entry) as reader, out.open(name, "w", force_zip64=True) as writer:
                    shutil.copyfileobj(reader, writer)


def _dataset(project, layer, node, folder, sub, step):
    source = datasets.source_file(layer)
    if datasets.tile_template(source):
        base = source.parents[2]
        files = datasets.tile_files(source)
    else:
        base = source.parent
        files = datasets.files(source, layer.type() == Qgis.LayerType.TiledScene)
    copies = [(base / f, sub / f) for f in files]
    extra = _element(node, "extra-datasets")
    if extra is not None:
        for index, uri in enumerate(extra.getElementsByTagName("uri")):
            path = Path(project.pathResolver().readPath(_text(uri)))
            if not path.is_absolute() or not path.is_file():
                raise PackageError("Missing or unsupported additional mesh dataset.")
            dest = sub / f"extra-{index}" / path.name
            copies.append((path, dest))
            _set_text(uri, "./" + dest.relative_to(folder).as_posix())
    for i, (src, dest) in enumerate(copies):
        dest.parent.mkdir(parents=True, exist_ok=True)
        _copy_file(src, dest, lambda value: step((i + value) / len(copies)))
    output = sub / source.relative_to(base)
    uri = datasets.relative_uri(layer, source, "./" + output.relative_to(folder).as_posix())
    return output, uri, len(copies)


def _verify(project, saved, records, original_doc):
    with ZipFile(saved) as z:
        if z.testzip():
            raise PackageError("Project attachment integrity check failed.")
    # Avoid opening services while verifying the other layers of a mixed project.
    original_saved = saved
    external = {r["id"] for r in records if r["action"] == LINK and "plugin" not in r}
    if external:
        doc, member = _snapshot(saved)
        nodes = _nodes(doc)
        for key in external:
            node = nodes[key]
            node.parentNode.removeChild(node)
        for node in list(doc.getElementsByTagName("layer-tree-layer")):
            if node.getAttribute("id") in external:
                node.parentNode.removeChild(node)
        check = saved.with_name(".check-" + saved.name)
        _project_copy(saved, member, doc, check)
        saved = check
    restored = QgsProject()
    try:
        if not restored.read(str(saved)):
            raise PackageError("Cannot reopen packaged project.")
        if not layout_assets.verify(restored, saved.parent, original_doc):
            raise PackageError("A layout image failed the restore check.")
        if set(restored.mapLayers()) != set(project.mapLayers()) - external:
            raise PackageError("Packaged layer IDs changed.")
        if len(restored.mainAnnotationLayer().items()) != len(
            project.mainAnnotationLayer().items()
        ):
            raise PackageError("Main annotations did not restore.")
        memory_data.verify(restored, original_saved, records)
        for row in records:
            key = row["id"]
            if key in external or key == project.mainAnnotationLayer().id():
                continue
            original, layer = project.mapLayer(key), restored.mapLayer(key)
            valid = layer.isValid() and layer.type() == original.type()
            if valid and "file" in row:
                path = (
                    native.source(layer) if row["action"] == NATIVE else datasets.source_file(layer)
                )
                valid = (
                    path is not None and path.resolve() == (saved.parent / row["file"]).resolve()
                )
            if valid and row["action"] == NATIVE:
                valid = layer.providerType() == original.providerType()
                if isinstance(layer, QgsVectorLayer):
                    valid = (
                        valid
                        and layer.subsetString() == original.subsetString()
                        and layer.fields().names() == original.fields().names()
                    )
                elif isinstance(layer, QgsRasterLayer):
                    valid = valid and (layer.width(), layer.height(), layer.bandCount()) == (
                        original.width(),
                        original.height(),
                        original.bandCount(),
                    )
            if valid and "plugin" in row:
                valid = layer.pluginLayerType() == row["plugin"]
            if valid and "features" in row:
                valid = layer.featureCount() == row["features"]
            if valid and layer.type() == Qgis.LayerType.Mesh:
                valid = layer.datasetGroupCount() == original.datasetGroupCount()
            if valid and layer.type() == Qgis.LayerType.PointCloud:
                valid = layer.dataProvider().pointCount() == original.dataProvider().pointCount()
            if valid and layer.type() == Qgis.LayerType.Group:
                valid = [x.id() for x in layer.childLayers()] == [
                    x.id() for x in original.childLayers() if x.id() not in external
                ]
            if valid and layer.type() == Qgis.LayerType.Annotation:
                valid = len(layer.items()) == len(original.items())
            if not valid:
                raise PackageError(row["layer"] + " failed the project restore check.")
    finally:
        restored.clear()
    if external:
        saved.unlink()
        return "Local layers checked separately. External links untested."
    return "Reopened locally and checked layer sources."


def _archive(folder, packed, progress):
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    total = max(sum(f.stat().st_size for f in files), 1)
    done = 0
    with ZipFile(packed, "x", ZIP_DEFLATED, allowZip64=True) as z:
        for path in files:
            progress(88 + int(7 * done / total), "Packing " + path.name)
            with (
                path.open("rb") as src,
                z.open(path.relative_to(folder).as_posix(), "w", force_zip64=True) as dst,
            ):
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)
                    done += len(chunk)
                    progress(88 + int(7 * done / total), "Packing " + path.name)
    # Reading every member to EOF verifies its CRC and keeps Cancel responsive.
    done = 0
    with ZipFile(packed) as z:
        for member in z.infolist():
            with z.open(member) as src:
                while chunk := src.read(1024 * 1024):
                    done += len(chunk)
                    progress(95 + int(3 * done / total), "Verifying archive")


def export_project(
    project,
    parent,
    name,
    vector_format=GPKG,
    archive=False,
    allow_links=False,
    progress=lambda value, message: None,
    layout_warnings=None,
    include_fonts=True,
    download_web=False,
    report=None,
):
    """Publish exactly one new folder or archive, never merge into prior output."""
    src = project_file(project)
    parent = Path(parent)
    if not parent.is_dir() or not name or safe_name(name) != name:
        raise PackageError("Choose an existing folder and a valid package name.")
    if vector_format not in (GPKG, SHP, ORIGINAL):
        raise PackageError("Unknown vector format.")
    target = parent / (name + ".zip" if archive else name)
    if os.path.lexists(target):
        raise PackageError("That destination already exists. Choose a different name.")
    items = plan(project, vector_format)
    if not items:
        raise PackageError("The project has no layers.")
    for item in items:
        if item.action == INVALID or (item.action == LINK and not allow_links):
            raise PackageError(f"{item.name} · {item.reason}. Review the layer list.")
    doc, member = _snapshot(src)
    nodes = _nodes(doc)
    if set(nodes) != {i.id for i in items if i.id != project.mainAnnotationLayer().id()}:
        raise PackageError("The project on disk differs from the open layers. Save it again.")
    changes, records = {}, []
    with tempfile.TemporaryDirectory(prefix=".qconsolidate-", dir=parent) as tmp:
        folder = Path(tmp) / "project"
        folder.mkdir()
        sources = native.Store(_copy_file)
        preserved = set()
        try:
            memory = memory_data.load(project, Path(tmp))
        except Exception as exc:
            raise PackageError(f"Could not read Memory Layer Saver data · {exc}") from exc
        for index, item in enumerate(items):

            def step(value, i=index, title=item.name):
                progress(int(85 * (i + value) / len(items)), title)

            step(0)
            layer = (
                project.mainAnnotationLayer()
                if item.id == project.mainAnnotationLayer().id()
                else project.mapLayer(item.id)
            )
            if layer is None or not layer.isValid():
                raise PackageError(f"{item.name} changed while packaging.")
            row = {"layer": item.name, "id": item.id, "action": item.action, "note": item.reason}
            records.append(row)
            row["type"] = layer.type().name
            if layer.type() == Qgis.LayerType.Plugin:
                row["plugin"] = layer.pluginLayerType()
            if item.action in (LINK, PROJECT):
                continue
            saved_layer = memory.layers.get(item.id)
            if saved_layer is not None:
                if (
                    layer.isModified()
                    and layer.dataProvider().featureCount() == 0
                    and saved_layer.featureCount() > 0
                ):
                    raise PackageError(
                        item.name
                        + " has pending edits over unloaded .mldata. Preserve your edits separately and load the saved data first."
                    )
                if not layer.isModified() and layer.featureCount() == 0:
                    layer = saved_layer
                    row["note"] = "Recovered from .mldata"
                if item.action == SAVED:
                    if layer is not saved_layer and not memory_data.same_rows(layer, saved_layer):
                        raise PackageError(
                            item.name
                            + " differs from .mldata. Save it with Memory Layer Saver or use GeoPackage."
                        )
                    row.update(
                        features=saved_layer.featureCount(),
                        mldata_version=memory.version,
                        note="Requires Memory Layer Saver"
                        + (" Danzig" if memory.version >= 3 else ""),
                    )
                    continue
            if item.action == SAVED:
                row.update(action=GPKG, note="Scratch layer without a saved .mldata entry")
            sub = folder / "data" / f"{index + 1:03d}_{safe_name(item.name) or 'layer'}"
            try:
                if item.action == NATIVE:
                    path = native.source(layer)
                    output = sources.save(path, sub, step)
                    row["file"] = output.relative_to(folder).as_posix()
                    changes[item.id] = (
                        native.relative_uri(layer, path, "./" + row["file"]),
                        layer.providerType(),
                    )
                    preserved.add(item.id)
                    if isinstance(layer, QgsVectorLayer) and layer.featureCount() >= 0:
                        row["features"] = layer.featureCount()
                    continue
                sub.mkdir(parents=True)
                if item.action == LOCAL:
                    output, uri, row["files"] = _dataset(
                        project, layer, nodes[item.id], folder, sub, step
                    )
                    changes[item.id] = (uri, layer.providerType())
                    row["file"] = output.relative_to(folder).as_posix()
                    continue
                if row["action"] in (GPKG, SHP):
                    output, count = _vector(
                        layer, sub / "features", row["action"], project.transformContext(), step
                    )
                    row["features"] = count
                    provider = "ogr"
                else:
                    output, _ = _raster(layer, sub, item.action, step)
                    provider = "gdal"
            except Cancelled:
                raise
            except Exception as exc:
                raise PackageError(f"{item.name} · {exc}") from exc
            row["file"] = output.relative_to(folder).as_posix()
            changes[item.id] = ("./" + row["file"], provider)
        progress(86, "Writing project")
        _patch(doc, nodes, changes, preserved)
        try:
            resources = layout_assets.collect(
                doc,
                project,
                folder,
                lambda src, dst: _copy_file(
                    src, dst, lambda _: progress(86, "Copying layout assets")
                ),
                download_web,
                include_fonts,
                lambda: progress(86, "Resolving layout dependencies"),
            )
        except ValueError as exc:
            raise PackageError(str(exc)) from exc
        warnings = resources["layout_warnings"]
        if layout_warnings is not None:
            layout_warnings.extend(warnings)
        saved = folder / (name + ".qgz")
        _project_copy(src, member, doc, saved)
        saver_file = None
        if vector_format == ORIGINAL and (memory.sidecar or memory.embedded):
            saver_file = memory.publish(
                saved,
                lambda source, target: _copy_file(
                    source, target, lambda _: progress(86, "Copying memory layer data")
                ),
            )
        if set(_nodes(_snapshot(saved)[0])) != set(nodes):
            raise PackageError("The bundled project could not be verified.")
        progress(87, "Checking restored layers")
        verification = _verify(project, saved, records, doc)
        manifest = {
            "project": saved.name,
            "format": vector_format,
            "memory_data": saver_file,
            "qgis": Qgis.QGIS_VERSION,
            "verification": verification,
            **resources,
            "requires_external": bool(warnings)
            or any(r["action"] in (LINK, SAVED) for r in records),
            "layers": records,
        }
        (folder / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if archive:
            packed = Path(tmp) / "bundle.zip"
            _archive(folder, packed, progress)
        progress(99, "Finishing")
        if os.path.lexists(target):
            raise PackageError("Destination appeared during export. Choose a new name.")
        if archive:
            if os.name == "nt":
                packed.rename(target)  # On Windows rename refuses an existing file.
            else:
                os.link(packed, target)  # Exclusive publication on POSIX.
        else:
            folder.rename(target)
    if report is not None:
        report.update(manifest)
    return target
