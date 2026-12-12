"""Portable QGIS skyboxes, textured materials and local 3D point symbols."""

from base64 import b64encode
import re
from . import datasets


def _model_files(source):
    if source.suffix.lower() in (".gltf", ".glb"):
        return datasets.files(source, True)
    result = {source}
    if source.suffix.lower() == ".dae":
        from xml.etree import ElementTree

        xml = ElementTree.parse(source)
        for image in xml.findall(".//{*}library_images/{*}image/{*}init_from"):
            name = "".join(image.itertext()).strip()
            if name and not name.startswith("data:"):
                result.add(datasets._local(source.parent, source.parent, name))
    if source.suffix.lower() == ".obj":
        for name in re.findall(r"^\s*mtllib\s+(.+)$", source.read_text(encoding="utf-8-sig"), re.M):
            mtl = datasets._local(source.parent, source.parent, name.strip())
            result.add(mtl)
            for ref in re.findall(
                r"^\s*(?:map_\w+|bump|disp|decal|norm|refl)\s+(.+)$",
                mtl.read_text(encoding="utf-8-sig"),
                re.I | re.M,
            ):
                ref = ref.strip()
                if ref.startswith("-"):
                    ref = ref.split()[-1]
                result.add(datasets._local(source.parent, mtl.parent, ref))
    return sorted(f.relative_to(source.parent) for f in result)


def collect(doc, resources):
    models = {}
    for node in doc.getElementsByTagName("*"):
        if node.nodeName == "shape-properties":
            for opt in node.getElementsByTagName("Option"):
                if opt.getAttribute("name") != "model" or not opt.getAttribute("value"):
                    continue
                path = resources.local(opt.getAttribute("value"))
                if not path:
                    resources.warnings.add("Check remote or dynamic 3D models.")
                    continue
                if path.suffix.lower() not in (
                    ".obj",
                    ".gltf",
                    ".glb",
                    ".stl",
                    ".ply",
                    ".dae",
                    ".fbx",
                    ".3ds",
                ):
                    raise ValueError(f"Unknown model format {path.suffix}.")
                if path.suffix.lower() in (".fbx", ".3ds"):
                    resources.warnings.add("Check external textures in imported 3D models.")
                if path not in models:
                    root = resources.folder / "layouts" / f"model-{len(models) + 1:03d}"
                    for part in _model_files(path):
                        output = root / part
                        output.parent.mkdir(exist_ok=True, parents=True)
                        resources.copy(path.parent / part, output)
                        resources.files.append(output.relative_to(resources.folder).as_posix())
                    models[path] = (
                        "./" + (root / path.name).relative_to(resources.folder).as_posix()
                    )
                opt.setAttribute("value", models[path])
        for attr in node.attributes.keys():
            if not attr.endswith(("-texture-path", "_texture_path")):
                continue
            value = node.getAttribute(attr)
            if not value or value.startswith(("base64:", "attachment:", ":/")):
                continue
            path = resources.image(value)
            if not path:
                continue
            if attr.endswith("_texture_path"):
                # QGIS material settings bypass QgsPathResolver and read the image cache.
                node.setAttribute(
                    attr, "base64:" + b64encode((resources.folder / path).read_bytes()).decode()
                )
            else:
                node.setAttribute(attr, "./" + path)
