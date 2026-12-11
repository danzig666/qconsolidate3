"""Fetch the small set of audited upstream datasets into a temporary directory."""

import hashlib
from pathlib import Path
import sys
from urllib.request import urlopen

BASE = "https://raw.githubusercontent.com/qgis/QGIS/07cadf6f102c52615dc1e9d66c024da370365889/tests/testdata/"
FILES = {
    "mesh/quad_and_triangle.2dm": "470564c6c9ada26a966d2c2208318c64f9368113dfbc8cc6f11f0bcc9891c97e",
    "mesh/quad_and_triangle_vertex_scalar.dat": "b86665ccc6ce9a76e968c960611da2b0dabe02c84457cc4d3fb1d8c396ce0512",
    "testvtpk.vtpk": "6edbb77a6739b600e57709c9dba4ce192b0244e7803ea612337b5ae197241fc0",
    "point_clouds/copc/rgb.copc.laz": "88350838ce265efc58d03af64e94d61efc40293fc6fdd61cc05d998aa7149ac8",
    "tiled_scene/tileset.json": "d6bf631d4db70e6f6bda49c73597eae443163d08b0f42eefd79d5ade45b5f2c1",
    "tiled_scene/LOD-1/Mesh-XL-YL-XL-YL.b3dm": "770422a20c1c8158f2883be3e308b4462a8033ccc0283aa88d72b9618dc560fb",
    "isle_of_man.mbtiles": "4d8fac92428854a2f0d1b4c09f395821cc3aa63eb1119020f03bb646b0c851c7",
}

if __name__ == "__main__":
    for name, checksum in FILES.items():
        path = Path(sys.argv[1]) / (
            name.removeprefix("tiled_scene/")
            if name.startswith("tiled_scene/")
            else Path(name).name
        )
        with urlopen(BASE + name, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise RuntimeError(f"Bad checksum for {name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
