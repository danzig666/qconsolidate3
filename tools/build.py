"""Build the installable ZIP from an explicit, deterministic file list."""

from configparser import ConfigParser
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "__init__.py",
    "qconsolidate.py",
    "dialog.py",
    "provider.py",
    "bundle.py",
    "datasets.py",
    "native.py",
    "memory_data.py",
    "saver/__init__.py",
    "saver/reader.py",
    "saver/mldata.py",
    "saver/toolbox.py",
    "saver/LICENSE",
    "layout_assets.py",
    "layout_dynamic.py",
    "layout_fonts.py",
    "layout_models.py",
    "web_assets.py",
    "icons/qconsolidate.png",
    "icons/qconsolidate.svg",
    "metadata.txt",
    "LICENSE",
    "README.md",
)


def build():
    meta = ConfigParser()
    meta.read(ROOT / "metadata.txt", encoding="utf-8")
    target = ROOT / "dist" / ("qconsolidate3-" + meta["general"]["version"] + ".zip")
    target.parent.mkdir(exist_ok=True)
    with ZipFile(target, "w") as archive:
        for name in FILES:
            entry = ZipInfo("qconsolidate3/" + name)
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, (ROOT / name).read_bytes(), compress_type=ZIP_DEFLATED)
    return target


if __name__ == "__main__":
    print(build())
