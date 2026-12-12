"""Handle static QGIS layout assets and report runtime dependencies."""

from pathlib import Path
from base64 import b64decode
import mimetypes
from urllib.parse import urljoin
from . import layout_dynamic, layout_fonts, layout_models
from .web_assets import Web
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


def _references(layout):
    for item in layout.getElementsByTagName("LayoutItem"):
        for key in ("file", "startMarkerFile", "endMarkerFile"):
            if item.getAttribute(key):
                yield item, key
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


class Resources:
    def __init__(self, project, folder, copy, online, tick):
        self.resolver = project.pathResolver()
        self.base = Path(project.fileName()).parent
        self.copy = copy
        self.folder = folder
        self.tick = tick
        self.files = []
        self.images = {}
        self.warnings = set()
        self.web = Web(self.base, self.warnings, online, tick)
        self.dynamic = 0

    def local(self, source):
        if source.startswith("file:"):
            source = QUrl(source).toLocalFile()
        if not Path(source).is_absolute() and QUrl(source).scheme():
            return None
        resolved = Path(self.resolver.readPath(source))
        if not resolved.is_absolute():
            resolved = self.base / source
            if not resolved.is_file() and source.lower().endswith(".svg"):
                resolved = Path(QgsSymbolLayerUtils.svgSymbolNameToPath(source, self.resolver))
        if not resolved.is_absolute() or not resolved.is_file():
            raise ValueError(
                f"Missing layout resource {resolved.name}. Repair the layout and save again."
            )
        return resolved.resolve()

    def image(self, source):
        if "[%" in source:
            self.warnings.add("Check expression-based layout images.")
            return None
        path = self.local(source)
        if (path or source) in self.images:
            return self.images[path or source]
        if path is None:
            data = self.web.replace(source, self.web.base)
            if not data.startswith("data:image/"):
                self.warnings.add("Check remote layout images.")
                return None
            mime, encoded = data.split(",", 1)
            suffix = mimetypes.guess_extension(mime[5:].split(";")[0]) or ".png"
        else:
            suffix = path.suffix
            if (
                suffix.lower() not in (".pdf", ".svg", ".svgz")
                and not QImageReader(str(path)).canRead()
            ):
                raise ValueError(f"Unsupported layout image {path.name}.")
        dest = self.folder / "layouts" / f"asset-{len(self.images) + 1:03d}{suffix}"
        dest.parent.mkdir(exist_ok=True)
        if path is None:
            dest.write_bytes(b64decode(encoded))
        elif suffix.lower() == ".svg":
            try:
                original = path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError:
                self.warnings.add("Check nested images in non-UTF-8 SVGs.")
                original = ""
            updated = self.web.svg(original, path.as_uri())
            if updated != original:
                dest.write_text(updated, encoding="utf-8")
            else:
                self.copy(path, dest)
        else:
            self.copy(path, dest)
            if dest.stat().st_size != path.stat().st_size:
                raise ValueError("Incomplete layout resource copy.")
        relative = dest.relative_to(self.folder).as_posix()
        self.images[path or source] = relative
        self.files.append(relative)
        return relative


def _html(layout, web, live, resources):
    web.dynamic = lambda ref, base: layout_dynamic.html_source(ref, live, None, resources, base)
    for frame in layout.getElementsByTagName("LayoutMultiFrame"):
        if not frame.hasAttribute("html"):
            continue
        url = frame.getAttribute("url")
        base = web.base
        if url and frame.getAttribute("contentMode") == "0":
            # A data-defined URL must remain in URL mode for the expression to work.
            dynamic = any(
                o.getAttribute("name") == "dataDefinedSourceUrl"
                for o in frame.getElementsByTagName("Option")
            )
            if dynamic:
                frame.setAttribute("url", web.replace(url, base, "html"))
            else:
                try:
                    base = urljoin(base, url)
                    data, _ = web.read(base, "html")
                    frame.setAttribute("html", data.decode("utf-8-sig"))
                    frame.setAttribute("contentMode", "1")
                    frame.setAttribute("url", "")
                except (OSError, ValueError):
                    web.warnings.add("Could not snapshot an HTML frame URL.")
        if frame.getAttribute("html"):
            frame.setAttribute("html", web.html(frame.getAttribute("html"), base))
        if frame.getAttribute("stylesheet"):
            frame.setAttribute("stylesheet", web.css(frame.getAttribute("stylesheet"), web.base))
    for item in layout.getElementsByTagName("LayoutItem"):
        if item.getAttribute("htmlState") == "1":
            current = (
                live.itemByUuid(item.getAttribute("uuid")) if hasattr(live, "itemByUuid") else None
            )
            web.dynamic = lambda ref, base: layout_dynamic.html_source(
                ref, live, current, resources, base
            )
            item.setAttribute("labelText", web.html(item.getAttribute("labelText"), web.base))
    web.dynamic = None


def collect(doc, project, folder, copy, online, fonts, tick):
    r = Resources(project, folder, copy, online, tick)
    r.web.fonts = fonts
    for layout in doc.getElementsByTagName("Layout"):
        _html(layout, r.web, project.layoutManager().layoutByName(layout.getAttribute("name")), r)
        layout_dynamic.capture(layout, project, r)
        for node, attr in _references(layout):
            source = node.getAttribute(attr)
            if source.lower().startswith(("base64:", "data:", "attachment:", ":/")):
                continue
            path = r.image(source)
            if path:
                node.setAttribute(attr, "./" + path)
    layout_models.collect(doc, r)
    faces = layout_fonts.collect(doc, folder, copy, r.warnings, r.web.families, fonts)
    return {
        "layout_files": r.files,
        "layout_warnings": sorted(r.warnings),
        "fonts": faces,
        "dynamic_sources": r.dynamic,
        "embedded_web_resources": len(r.web.cache),
    }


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
