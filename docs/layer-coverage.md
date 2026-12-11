# Restore tests for QConsolidate3 1.1.0

The [QGIS 4.4 layer enumeration](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/qgis.h#L205-L216) contains nine types. We tested each on Linux with QGIS 3.40.6 and 4.4.0. Each test extracts a ZIP into a different directory, renames the original source folder and opens the extracted QGZ in a fresh project. The QGIS 4 container had networking disabled.

**If you used 1.0.0**, rebuild from the originals. That version could omit local mesh, vector tile, point cloud and scene files as well as plain QGS attachments. A newer plugin cannot recover files that were never copied.

## Results after hiding the original folder

Each type links to its QGIS implementation. The tests exercise selected providers and formats. Rows marked † ran with both absolute and relative source paths.

| Layer type | Input | Restored result |
|---|---|---|
| [Vector](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/vector/qgsvectorlayer.cpp#L2467-L2487) | Memory point | The GeoPackage returned attribute 38. Reopening the original memory definition alone returned no rows. |
| [Raster](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/raster/qgsrasterlayer.cpp#L2552-L2565) | GeoTIFF and raster MBTiles † | Pixel value 17 survived. The tile archive opened from the new location. |
| [Plugin](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/project/qgsproject.cpp#L1923-L1929) | Registered custom layer | The plugin read its saved “survey marker” value. Removing the factory made the layer disappear. Install the matching plugin before opening the project. |
| [Mesh](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/mesh/qgsmeshlayer.cpp#L1952-L1964) | MDAL 2DM with external DAT † | Both dataset groups survived. The package contained both files. |
| [Vector tile](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/vectortile/qgsvectortilelayer.cpp#L513-L526) | VTPK † | The provider opened the relocated archive. |
| [Annotation](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/annotations/qgsannotationlayer.cpp#L397-L425) | Point text | One item survived in both the regular and main annotation tests. |
| [Point cloud](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/pointcloud/qgspointcloudlayer.cpp#L515-L527) | COPC LAZ † | The provider returned all 134 points. |
| [Group](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/qgsgrouplayer.cpp#L128-L151) | Composite with a memory child | One child remained in the group. |
| [Tiled scene](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/tiledscene/qgstiledscenelayer.cpp#L461-L474) | Cesium tileset † | The scene reopened and its referenced B3DM matched the source byte for byte. The test selects one complete branch because upstream ships only some of the indexed tiles. |

Both the [plain QGS companion archive](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/project/qgsproject.cpp#L3308-L3321) and QGZ test restored the original attachment bytes. Keep `name_attachments.zip` beside `name.qgs` when exporting. A missing companion archive cannot be reconstructed.

## What verification covers

The [exporter](../bundle.py) reopens a staged QGZ, checks layer IDs, validity and local source paths, and compares feature counts, point counts, mesh group counts, group membership and annotation counts where applicable. When remote links are present it uses a temporary project without those links. It checks project archive integrity and reads the final ZIP back before publication.

- **External services and plugins.** Check `requires_external` in the manifest. WMS, remote XYZ, WFS, ArcGIS FeatureServer and OGC API Features can require access to a server. Plugin layers retain the XML their provider saves. The plugin identifier names the required layer factory. The package does not install code, acquire credentials or archive private plugin storage.
- **Dataset dependencies.** The [file collector](../datasets.py) follows local 3D Tiles and glTF references, including modern B3DM and GLB, and handles local VPC assets and standard EPT directories. Absolute, remote or out-of-tree scene references, implicit tile templates and unsupported composite or instanced tiles can stop export. Keep the whole dataset together. Unusual provider sidecars need a separate restore test.
- **Local XYZ.** Only matching numeric paths in a standard `{z}/{x}/{y}.ext` tree are copied. The integration test checks path rewriting and byte transfer. It cannot establish whether the original tile cache covered the desired area.
- **Data fidelity.** Vectors are snapshots of available rows, including filters. Internal IDs, types, database rules and live query behavior can change. Inspect auxiliary fields, joins, custom symbols, forms, linked photos, layout assets and fonts on the destination machine. Embedded project layers must be made local first.

## Reproduce the audit

Run in a standalone QGIS Python environment with GDAL, NumPy and the tested providers available. The [fixture downloader](../tools/fetch_fixtures.py) verifies SHA-256 hashes of pinned QGIS test files. The [audit](../tools/check_portability.py) exits with an error on unexpected restore results.

```sh
fixtures=$(mktemp -d)
python3 tools/fetch_fixtures.py "$fixtures"
QT_QPA_PLATFORM=offscreen QGIS_PREFIX_PATH=/usr python3 tools/check_portability.py "$fixtures"
```

[Installation and package walkthrough](../README.md)
