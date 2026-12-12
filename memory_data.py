"""Read Memory Layer Saver archives into isolated layers. Never edit the user's project."""

from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile
from qgis.core import QgsVectorLayer
from .saver.reader import Reader
import shutil
import hashlib


def candidates(project):
    path = Path(project.fileName())
    files = [Path(s) for s in project.attachedFiles() if s.endswith("layers.mldata")]
    files.append(Path(str(path) + ".mldata"))
    return [f for f in files if f.is_file() and f.stat().st_size]


def enabled(layer):
    return layer.providerType() == "memory" and layer.customProperty(
        "SaveMemoryProvider", True
    ) in (True, "True", "true")


def _checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.digest()


def _archive_data(path, work):
    archive = (
        path if path.suffix.lower() == ".qgz" else path.with_name(path.stem + "_attachments.zip")
    )
    if archive.is_file():
        with ZipFile(archive) as z:
            for i, member in enumerate(z.infolist()):
                if member.filename.endswith("layers.mldata") and member.file_size:
                    file = work / f"saver-{i}.mldata"
                    with z.open(member) as src, file.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                    yield file


@dataclass
class Snapshot:
    layers: dict
    version: int = 0
    sidecar: Path = None
    embedded: bool = False

    def publish(self, project_file, copy):
        if self.sidecar and not self.embedded:
            target = Path(str(project_file) + ".mldata")
            copy(self.sidecar, target)
            return target.name
        return "embedded"


def load(project, work):
    layers = {k: l for k, l in project.mapLayers().items() if enabled(l)}
    if not layers:
        return Snapshot({})
    path = Path(project.fileName())
    attached = list(_archive_data(path, work))
    sidecar = Path(str(path) + ".mldata")
    files = attached.copy()
    if sidecar.is_file() and sidecar.stat().st_size:
        files.append(sidecar)
    if not files:
        return Snapshot({})
    if len(files) > 1 and len({_checksum(f) for f in files}) > 1:
        raise ValueError(
            "Conflicting embedded and separate .mldata files. Resolve them in Memory Layer Saver first."
        )
    targets = {}
    for key, layer in layers.items():
        clone = QgsVectorLayer(layer.source(), layer.name(), "memory")
        if not clone.isValid():
            raise ValueError("Cannot create isolated memory layer for " + layer.name())
        clone.setCrs(layer.crs())
        clone.setSubsetString("")
        targets[key] = clone
    with Reader(str(files[0])) as reader:
        reader.read_layers(targets)
        if len(set(reader.layer_ids)) != len(reader.layer_ids):
            raise ValueError("Duplicate layer IDs in .mldata.")
        restored = {key: targets[key] for key in reader.layer_ids if key in targets}
        return Snapshot(restored, reader.version, sidecar if not attached else None, bool(attached))


def same_rows(live, saved):
    if (
        live.subsetString() != saved.subsetString()
        or live.dataProvider().fields().names() != saved.fields().names()
    ):
        return False
    if live.featureCount() != saved.featureCount():
        return False
    for a, b in zip(live.dataProvider().getFeatures(), saved.getFeatures(), strict=True):
        if a.attributes() != b.attributes() or a.geometry().asWkb() != b.geometry().asWkb():
            return False
    return True


def verify(project, saved, records):
    targets = {r["id"]: project.mapLayer(r["id"]) for r in records if "mldata_version" in r}
    if not targets:
        return
    files = [
        Path(f)
        for f in project.attachedFiles()
        if f.endswith("layers.mldata") and Path(f).stat().st_size
    ]
    file = files[0] if files else Path(str(saved) + ".mldata")
    with Reader(str(file)) as reader:
        reader.read_layers(targets)
        if not set(targets).issubset(reader.layer_ids):
            raise ValueError("Missing memory layer in the packaged .mldata file.")
