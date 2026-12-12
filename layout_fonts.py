"""Find layout font files and make them available for an explicit session restore."""

import json
import os
from pathlib import Path
import shutil
import subprocess

from qgis.core import QgsApplication
from qgis.PyQt.QtGui import QFont, QFontDatabase, QRawFont


def _locations(family, style):
    for path, names in QgsApplication.fontManager().userFontToFamilyMap().items():
        if family in names:
            yield Path(path)
    if shutil.which("fc-match"):
        try:
            result = subprocess.run(
                ["fc-match", "-f", "%{file}", "--", family + ":style=" + style],
                capture_output=True,
                timeout=4,
                check=True,
            )
            yield Path(os.fsdecode(result.stdout))
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        # Windows and macOS installations often lack fontconfig.
        from qgis.PyQt.QtCore import QStandardPaths

        for directory in QStandardPaths.standardLocations(
            QStandardPaths.StandardLocation.FontsLocation
        ):
            for file in Path(directory).rglob("*"):
                if file.suffix.lower() in (".ttf", ".otf", ".ttc"):
                    yield file


def _face(path):
    if not path.is_file() or path.suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc"):
        return None
    return QRawFont(str(path), 16)


def collect(doc, folder, copy, warnings, extra, enabled):
    wanted = set()
    for layout in doc.getElementsByTagName("Layout"):
        for node in layout.getElementsByTagName("*"):
            family = node.getAttribute("fontFamily")
            if not family:
                continue
            weight = int(node.getAttribute("fontWeight") or 400)
            bold = weight >= (600 if weight > 99 else 63)
            style = (
                node.getAttribute("namedStyle")
                or (
                    ("Bold" if bold else "")
                    + (" Italic" if node.getAttribute("fontItalic") == "1" else "")
                ).strip()
            )
            wanted.add((family, style))
    for name in extra:
        if name.lower() not in (
            "serif",
            "sans-serif",
            "monospace",
            "inherit",
            "system-ui",
            "cursive",
            "fantasy",
        ):
            wanted.add((name, ""))
    result = []
    saved = {}
    for family, style in sorted(wanted):
        if not enabled:
            warnings.add("Layout font collection is disabled.")
            continue
        target = QRawFont.fromFont(QFont(family))
        if family.lower() in ("sans serif", "sans-serif", "serif", "monospace"):
            family = target.familyName()
        if not style:
            style = target.styleName() or "Regular"
        for path in _locations(family, style):
            face = _face(path)
            if not face or not face.isValid() or face.familyName().casefold() != family.casefold():
                continue
            if face.styleName().casefold() != style.casefold() and not (
                {face.styleName().lower(), style.lower()}
                <= {"regular", "book", "normal", "roman", ""}
            ):
                continue
            # Respect restricted and bitmap-only embedding flags in the OS/2 table.
            flags = int.from_bytes(bytes(face.fontTable("OS/2"))[8:10], "big")
            if flags & 0x202:
                warnings.add(f"Embedding restrictions on font {family} ({style}).")
                break
            if path not in saved:
                dest = folder / "fonts" / f"face-{len(saved) + 1:03d}{path.suffix}"
                dest.parent.mkdir(exist_ok=True)
                copy(path, dest)
                check = _face(dest)
                if not check or not check.isValid() or check.familyName() != face.familyName():
                    raise ValueError(f"Could not verify font {family}.")
                saved[path] = dest.relative_to(folder).as_posix()
            result.append({"family": family, "style": style, "file": saved[path]})
            break
        else:
            warnings.add(f"Could not locate font {family} ({style}).")
    return result


def packaged_fonts(project):
    project_file = Path(project.fileName())
    manifest = project_file.parent / "manifest.json"
    if not project_file.is_file() or not manifest.is_file():
        return []
    try:
        info = json.loads(manifest.read_text(encoding="utf-8"))
        if info["project"] != project_file.name:
            return []
        base = project_file.parent.resolve() / "fonts"
        if base.is_symlink():
            return []
        paths = {project_file.parent / row["file"] for row in info.get("fonts", [])}
        return sorted(
            p
            for p in paths
            if p.parent.resolve() == base
            and not p.is_symlink()
            and p.is_file()
            and p.suffix.lower() in (".otf", ".ttf", ".otc", ".ttc")
        )
    except (OSError, ValueError, TypeError, KeyError):
        return []


def load(paths):
    # Only called in response to an explicit action on a trusted package.
    return [p for p in paths if QFontDatabase.addApplicationFont(str(p)) < 0]
