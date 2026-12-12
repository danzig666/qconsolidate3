"""Handle static QGIS layout assets and report runtime dependencies."""

from pathlib import Path
import re
from qgis.core import QgsSymbolLayerUtils
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QImageReader

_SYMBOLS = {
    "SvgMarker": "name",
    "RasterMarker": "name",
    "AnimatedMarker": "name",
    "SVGFill": "svgFile",
    "RasterFill": "imageFile",
}


def _references(layout, warnings):
    for item in layout.getElementsByTagName("LayoutItem"):
        for key in ("file", "startMarkerFile", "endMarkerFile"):
            if item.getAttribute(key):
                yield item, key
        if item.getAttribute("htmlState") == "1" and re.search(
            r"src\s*=|url\s*\(|href\s*=", item.getAttribute("labelText"), re.I
        ):
            warnings.add("Check images and links in HTML labels.")
    for frame in layout.getElementsByTagName("LayoutMultiFrame"):
        if (
            frame.getAttribute("url")
            or frame.getAttribute("html")
            or frame.getAttribute("stylesheet")
        ):
            warnings.add("Check HTML frame URLs, stylesheets and nested assets.")
    for opt in layout.getElementsByTagName("Option"):
        if opt.getAttribute("name") in ("dataDefinedSource", "dataDefinedSourceUrl"):
            warnings.add("Check data-defined layout sources.")
    for layer in layout.getElementsByTagName("layer"):
        key = _SYMBOLS.get(layer.getAttribute("class"))
        if not key:
            continue
        for group in layer.childNodes:
            if group.nodeName != "Option":
                continue
            for opt in group.childNodes:
                if (
                    opt.nodeName == "Option"
                    and opt.getAttribute("name") == key
                    and opt.getAttribute("value")
                ):
                    yield opt, "value"


def collect(doc, project, folder, copy):
    resolver = project.pathResolver()
    copied = {}
    warnings = set()
    for layout in doc.getElementsByTagName("Layout"):
        for node, attr in _references(layout, warnings):
            source = node.getAttribute(attr)
            if source.lower().startswith(("base64:", "data:", "attachment:", ":/")):
                continue
            if "[%" in source or (
                not Path(source).is_absolute() and QUrl(source).scheme() not in ("", "file")
            ):
                warnings.add("Check remote or expression-based layout images.")
                continue
            if source.startswith("file:"):
                source = QUrl(source).toLocalFile()
            resolved = resolver.readPath(source)
            if not Path(resolved).is_absolute():
                resolved = QgsSymbolLayerUtils.svgSymbolNameToPath(source, resolver)
            path = Path(resolved)
            if not path.is_absolute() or not path.is_file():
                raise ValueError(
                    f"Missing layout resource {path.name}. Repair the layout and save again."
                )
            path = path.resolve()
            if path not in copied:
                if (
                    path.suffix.lower() not in (".pdf", ".svg", ".svgz")
                    and not QImageReader(str(path)).canRead()
                ):
                    raise ValueError(f"Unsupported layout image {path.name}.")
                # Keep the original extension for QGIS's SVG and raster dispatch.
                dest = folder / "layouts" / f"asset-{len(copied) + 1:03d}{path.suffix}"
                dest.parent.mkdir(exist_ok=True)
                copy(path, dest)
                if dest.stat().st_size != path.stat().st_size:
                    raise ValueError("Incomplete layout resource copy.")
                if path.suffix.lower() == ".svg" and re.search(
                    rb"""(?:href\s*=\s*["']|url\(\s*["']?)(?!#|data:)""", dest.read_bytes(), re.I
                ):
                    warnings.add("Check references inside external SVG files.")
                copied[path] = dest.relative_to(folder).as_posix()
            node.setAttribute(attr, "./" + copied[path])
    return list(copied.values()), sorted(warnings)


def verify(project, folder, doc):
    """Check QGIS resolved static picture and line URLs inside each print layout."""
    from qgis.core import QgsLayoutItemPicture, QgsLayoutItemPolyline

    layouts = {layout.name(): layout for layout in project.layoutManager().printLayouts()}
    for parent in doc.getElementsByTagName("Layouts"):
        for layout in parent.childNodes:
            if layout.nodeName != "Layout":
                continue
            restored = layouts.get(layout.getAttribute("name"))
            for node in layout.getElementsByTagName("LayoutItem"):
                for key in ("file", "startMarkerFile", "endMarkerFile"):
                    uri = node.getAttribute(key)
                    if not uri.startswith("./layouts/asset-"):
                        continue
                    item = restored.itemByUuid(node.getAttribute("uuid")) if restored else None
                    if isinstance(item, QgsLayoutItemPicture):
                        actual = item.picturePath()
                    elif isinstance(item, QgsLayoutItemPolyline):
                        actual = (
                            item.startSvgMarkerPath()
                            if key == "startMarkerFile"
                            else item.endSvgMarkerPath()
                        )
                    else:
                        return False
                    if (
                        not Path(actual).is_file()
                        or Path(actual).resolve() != (folder / uri).resolve()
                    ):
                        return False
    return True
