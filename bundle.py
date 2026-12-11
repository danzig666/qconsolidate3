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
    QgsFeature,
    QgsFields,
    QgsRasterLayer,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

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
    for key, layer in project.mapLayers().items():
        reason = ""
        if not layer.isValid():
            action, reason = INVALID, "Repair this layer before packaging"
        elif isinstance(layer, QgsVectorLayer):
            if layer.providerType().lower() in (
                "wfs",
                "arcgisfeatureserver",
                "virtual",
                "vectortile",
                "oapif",
            ):
                action, reason = LINK, "Live query or service"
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
    if fmt == GPKG:
        path = base.with_suffix(".gpkg")
        opts.driverName = "GPKG"
        opts.layerName = "features"
        # Let OGR create a separate physical key. Preserve even duplicate user fid values.
        opts.layerOptions = [
            "FID=" + _free_field("qc_id", names),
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


def _patch(doc, nodes, changes):
    for key, (uri, provider) in changes.items():
        node = nodes[key]
        _set_text(_element(node, "datasource"), uri)
        p = _element(node, "provider")
        _set_text(p, provider)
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
    properties = _element(doc.documentElement, "properties")
    for props in properties.getElementsByTagName("Paths") if properties is not None else ():
        absolute = _element(props, "Absolute")
        if absolute is not None:
            _set_text(absolute, "false")


def _project_copy(path, member, doc, dest):
    """Preserve attachments and the auxiliary SQLite database without extracting the archive."""
    with ZipFile(dest, "x", ZIP_DEFLATED, allowZip64=True) as out:
        out.writestr(dest.stem + ".qgs", doc.toxml(encoding="utf-8"))
        if path.suffix.lower() == ".qgs":
            aux = path.with_suffix(".qgd")
            if aux.is_file():
                out.write(aux, dest.stem + ".qgd")
        else:
            with ZipFile(path) as src:
                for entry in src.infolist():
                    name = entry.filename
                    if name == member or entry.is_dir():
                        continue
                    if name == str(Path(member).with_suffix(".qgd")):
                        name = dest.stem + ".qgd"
                    if name.startswith("/") or ".." in Path(name).parts or "\\" in name:
                        raise PackageError("Invalid attachment name in QGZ.")
                    with src.open(entry) as reader, out.open(name, "w", force_zip64=True) as writer:
                        shutil.copyfileobj(reader, writer)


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
):
    """Publish exactly one new folder or archive, never merge into prior output."""
    src = project_file(project)
    parent = Path(parent)
    if not parent.is_dir() or not name or safe_name(name) != name:
        raise PackageError("Choose an existing folder and a valid package name.")
    if vector_format not in (GPKG, SHP):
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
    if set(nodes) != {i.id for i in items}:
        raise PackageError("The project on disk differs from the open layers. Save it again.")
    changes, records = {}, []
    with tempfile.TemporaryDirectory(prefix=".qconsolidate-", dir=parent) as tmp:
        folder = Path(tmp) / "project"
        folder.mkdir()
        for index, item in enumerate(items):

            def step(value, i=index, title=item.name):
                progress(int(85 * (i + value) / len(items)), title)

            step(0)
            layer = project.mapLayer(item.id)
            if layer is None or not layer.isValid():
                raise PackageError(f"{item.name} changed while packaging.")
            row = {"layer": item.name, "id": item.id, "action": item.action, "note": item.reason}
            records.append(row)
            if item.action == LINK:
                continue
            sub = folder / "data" / f"{index + 1:03d}_{safe_name(item.name) or 'layer'}"
            sub.mkdir(parents=True)
            try:
                if item.action in (GPKG, SHP):
                    output, count = _vector(
                        layer, sub / "features", item.action, project.transformContext(), step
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
        _patch(doc, nodes, changes)
        saved = folder / (name + ".qgz")
        _project_copy(src, member, doc, saved)
        if set(_nodes(_snapshot(saved)[0])) != set(nodes):
            raise PackageError("The bundled project could not be verified.")
        (folder / "manifest.json").write_text(
            json.dumps(
                {
                    "project": saved.name,
                    "qgis": Qgis.QGIS_VERSION,
                    "layers": records,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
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
    return target
