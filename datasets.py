"""Discover local dependencies without sweeping unrelated project directories."""

import json
from pathlib import Path
import re
import struct
from urllib.parse import quote, unquote, urlsplit

from qgis.core import Qgis, QgsProviderRegistry
from qgis.PyQt.QtCore import QUrl


def source_file(layer):
    source = layer.source()
    if Path(source).is_absolute():
        return Path(source)
    parts = QgsProviderRegistry.instance().decodeUri(layer.providerType(), source)
    path = parts.get("path") or parts.get("url") or ""
    if path.startswith("file:"):
        path = QUrl(path).toLocalFile()
    return Path(path) if Path(path).is_absolute() else None


def tile_template(path):
    return (
        path is not None
        and tuple(p.lower() for p in path.parts[-3:-1]) == ("{z}", "{x}")
        and re.fullmatch(r"\{-?y\}\.[a-z0-9]+", path.name.lower())
    )


def tile_files(template):
    # Only include numeric tile paths matching this template's extension.
    root = template.parents[2]
    paths = []
    for z in root.iterdir():
        if not z.name.isdecimal() or z.is_symlink() or not z.is_dir():
            continue
        for x in z.iterdir():
            if not x.name.isdecimal() or x.is_symlink() or not x.is_dir():
                continue
            for y in x.iterdir():
                if (
                    y.stem.isdecimal()
                    and y.suffix == template.suffix
                    and y.is_file()
                    and not y.is_symlink()
                ):
                    paths.append(y.relative_to(root))
    if not paths:
        raise ValueError("No matching local XYZ tiles.")
    return sorted(paths)


def relative_uri(layer, path, relative):
    if layer.type() in (Qgis.LayerType.VectorTile, Qgis.LayerType.Raster):
        if layer.type() == Qgis.LayerType.Raster:
            relative = "file:" + (
                quote(relative, safe="/.") if Qgis.QGIS_VERSION_INT >= 40000 else relative
            )
        elif tile_template(path):
            relative = "file:" + relative
        # Keep the query's other parameters and their original escaping.
        query = layer.source().split("&")
        urls = [i for i, part in enumerate(query) if part.startswith("url=")]
        if len(urls) != 1:
            raise ValueError("Expected one local vector tile URL.")
        query[urls[0]] = "url=" + quote(
            relative, safe=":/" if Qgis.QGIS_VERSION_INT < 40000 else ""
        )
        return "&".join(query)
    if layer.source() == str(path) or Path(layer.source()) == path:
        return relative
    if str(path) in layer.source():
        return layer.source().replace(str(path), relative, 1)
    raise ValueError("Cannot safely rewrite this dataset URI.")


def _references(data):
    if isinstance(data, dict):
        for key, value in data.items():
            if key in ("uri", "url", "schemaUri") and isinstance(value, str):
                yield value
            else:
                yield from _references(value)
    elif isinstance(data, list):
        for value in data:
            yield from _references(value)


def _gltf(path):
    # Modern batched 3D models wrap a GLB after four variable-length tables.
    with path.open("rb") as stream:
        if path.suffix.lower() == ".b3dm":
            magic, version, size, *lengths = struct.unpack("<4s6I", stream.read(28))
            if magic != b"b3dm" or version != 1 or size != path.stat().st_size:
                raise ValueError("Invalid batched 3D model.")
            stream.seek(28 + sum(lengths))
        magic, version, size, length, chunk = struct.unpack("<4sIII4s", stream.read(20))
        if (
            magic != b"glTF"
            or version != 2
            or chunk != b"JSON"
            or length > size - 20
            or size > path.stat().st_size - stream.tell() + 20
        ):
            raise ValueError("Unsupported or incomplete binary glTF.")
        return json.loads(stream.read(length))


def _local(root, directory, uri):
    url = urlsplit(uri)
    if url.scheme or url.netloc or url.query or not url.path:
        raise ValueError("Dataset requires an external resource.")
    name = unquote(url.path)
    if any(c in name for c in "{}\\:") or name.startswith("/"):
        raise ValueError("Absolute or templated dataset reference.")
    path = directory / name
    # Check before resolving symlinks, including links inside the dataset.
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.is_symlink():
            raise ValueError("Dataset dependency is a symbolic link.")
    path = path.resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Missing or out-of-tree dataset file {path.name}")
    return path


def files(source, scene=False):
    """Return paths relative to the data root, retaining nested resource paths."""
    root = source.parent.resolve()
    pending = [root / source.name]
    seen = set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing or linked dataset file {path.name}")
        seen.add(path)
        suffix = path.suffix.lower()
        refs = []
        if path.name.lower() == "ept.json":
            for folder in ("ept-data", "ept-hierarchy", "ept-sources"):
                base = path.parent / folder
                if base.is_symlink() or (folder != "ept-sources" and not base.is_dir()):
                    raise ValueError(f"Missing or linked EPT directory {folder}")
                for item in base.rglob("*"):
                    if item.is_symlink():
                        raise ValueError("Linked EPT dependency.")
                    if item.is_file() and item.suffix.lower() in (
                        ".json",
                        ".laz",
                        ".las",
                        ".bin",
                        ".zst",
                    ):
                        pending.append(item)
        elif suffix == ".vpc":
            for feature in json.loads(path.read_bytes())["features"]:
                refs.extend(a["href"] for a in feature["assets"].values())
        elif scene and suffix in (".json", ".gltf", ".glb", ".b3dm"):
            data = _gltf(path) if suffix in (".glb", ".b3dm") else json.loads(path.read_bytes())
            refs = _references(data)
        elif scene and suffix in (".i3dm", ".cmpt", ".subtree"):
            raise ValueError("Cannot verify dependencies of this 3D tile format.")
        elif suffix == ".mbtiles":
            for sidecar in ("-wal", "-journal"):
                journal = Path(str(path) + sidecar)
                if journal.exists() and journal.stat().st_size:
                    raise ValueError("Close the tile writer and checkpoint the database first.")
        for uri in refs:
            if not uri.startswith("data:"):
                pending.append(_local(root, path.parent, uri))
    return sorted(p.relative_to(root) for p in seen)
