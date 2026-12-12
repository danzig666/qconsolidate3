"""Preserve local datasource formats, provider options and shared containers."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import quote
from xml.etree import ElementTree

from osgeo import gdal
from qgis.core import QgsProviderRegistry

ORIGINAL = "Keep original formats"
NATIVE = "Copy source"
SAVED = "Memory Layer Saver"

# Driver file lists do not consistently include optional indexes and CRS files.
_COMPANIONS = {
    ".shp": ".dbf .shx .prj .qpj .cpg .sbn .sbx .qix .fix .idm .ind .ain .aih .atx .ixs .mxs .shp.xml",
    ".dbf": ".cpg .dbt .mdx",
    ".tab": ".dat .id .map .ind",
    ".mif": ".mid",
    ".csv": ".csvt .prj .qpj",
    ".dxf": ".prj",
    ".gml": ".gfs .xsd",
    ".tif": ".tfw .tifw .wld .prj",
    ".tiff": ".tfw .tiffw .wld .prj",
    ".jpg": ".jgw .jpgw .wld",
    ".png": ".pgw .pngw .wld",
    ".asc": ".prj",
}


def source(layer):
    provider = layer.providerType()
    if provider not in ("ogr", "gdal", "delimitedtext", "spatialite"):
        return None
    parts = QgsProviderRegistry.instance().decodeUri(provider, layer.source())
    name = parts.get("path") or parts.get("database")
    if not name:
        return None
    path = Path(name)
    if not path.is_absolute():
        return None
    if path.is_file() or (path.suffix.lower() == ".gdb" and path.is_dir()):
        return path
    return None


def relative_uri(layer, path, relative):
    uri = layer.source()
    if layer.providerType() == "delimitedtext":
        return "file:" + quote(relative, safe="/") + uri[len(uri.partition("?")[0]) :]
    for name in (path.as_posix(), str(path)):
        if name in uri:
            return uri.replace(name, relative, 1)
    raise ValueError("Cannot preserve this provider URI safely.")


def _database(path, dest, step):
    # A plain file copy can lose committed rows from the SQLite write-ahead log.
    started = time.monotonic()

    def progress(status, remaining, total):
        if status in (5, 6) and time.monotonic() - started > 10:
            raise ValueError("Database is busy. Finish editing and try again.")
        step(1 - remaining / max(1, total))

    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(str(dest))) as dst,
    ):
        src.backup(dst, pages=256, progress=progress)
        dst.execute("PRAGMA journal_mode=DELETE")
        if dst.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("SQLite snapshot failed validation.")


def _companions(path):
    files = {path}
    if path.suffix.lower() not in (".zip", ".kmz", ".gz", ".tar"):
        ds = gdal.OpenEx(str(path), gdal.OF_READONLY | gdal.OF_VECTOR | gdal.OF_RASTER)
        if ds:
            for filename in ds.GetFileList() or []:
                f = Path(filename)
                if f.parent.resolve() != path.parent.resolve() or not f.is_file():
                    raise ValueError("Dataset depends on files outside its directory.")
                files.add(f)
    names = {path.stem.lower() + ext for ext in _COMPANIONS.get(path.suffix.lower(), "").split()}
    names.update(path.name.lower() + ext for ext in (".aux.xml", ".ovr", ".msk"))
    files.update(x for x in path.parent.iterdir() if x.name.lower() in names and x.is_file())
    return sorted(files)


class Store:
    def __init__(self, copy):
        self.copy = copy
        self.saved = {}
        self.active = set()

    def save(self, path, folder, step):
        key = path.resolve()
        if key in self.saved:
            return self.saved[key]
        if key in self.active:
            raise ValueError("Circular VRT dependency.")
        self.active.add(key)
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / path.name
        suffix = path.suffix.lower()
        if suffix == ".vrt":
            self._vrt(path, dest, step)
        elif path.is_dir():
            files = [p for p in path.iterdir() if not p.name.lower().endswith(".lock")]
            dest.mkdir()
            for i, f in enumerate(files):
                if f.is_symlink() or not f.is_file():
                    raise ValueError("Unsupported file geodatabase member.")
                self.copy(f, dest / f.name, lambda v: step((i + v) / len(files)))
        else:
            with path.open("rb") as stream:
                sqlite = stream.read(16) == b"SQLite format 3\x00"
            if sqlite:
                _database(path, dest, step)
            else:
                files = _companions(path)
                for i, f in enumerate(files):
                    if f != path and f.is_symlink():
                        raise ValueError("Linked companion file requires manual review.")
                    self.copy(f, folder / f.name, lambda v: step((i + v) / len(files)))
        self.saved[key] = dest
        self.active.remove(key)
        return dest

    def _vrt(self, path, dest, step):
        tree = ElementTree.parse(path)
        root = tree.getroot()
        refs = [
            e
            for e in root.iter()
            if e.tag in ("SourceFilename", "SourceDataset", "SrcDataSource", "SourceFile")
        ]
        if not refs or root.find(".//PixelFunctionCode") is not None:
            raise ValueError("Unsupported VRT. Use snapshot mode.")
        for i, node in enumerate(refs):
            name = node.text or ""
            dep = Path(name)
            if node.get("relativeToVRT") == "1":
                dep = path.parent / dep
            if not dep.is_absolute() or not dep.is_file() or dep.is_symlink():
                raise ValueError("Missing or external VRT dependency. Use snapshot mode.")
            # Keep each source's sidecars together, even across duplicate names.
            dep = dep.resolve()
            if dep.suffix.lower() != ".vrt" and not gdal.OpenEx(
                str(dep), gdal.OF_VECTOR | gdal.OF_RASTER
            ):
                raise ValueError("Unrecognized VRT dependency. Use snapshot mode.")
            target = self.save(
                dep, dest.parent / "sources" / str(i + 1), lambda v: step((i + v) / len(refs))
            )
            node.text = Path(os.path.relpath(target, dest.parent)).as_posix()
            node.set("relativeToVRT", "1")
        tree.write(dest, encoding="utf-8", xml_declaration=True)
        for ext in (".aux.xml", ".ovr", ".msk"):
            side = Path(str(path) + ext)
            if side.is_file() and not side.is_symlink():
                self.copy(side, Path(str(dest) + ext), step)
