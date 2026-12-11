# What survives a move?

[QConsolidate3 1.0.0](https://github.com/danzig666/qconsolidate3/tree/v1.0.0) · [QGIS 4.4.0 source](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/qgis.h#L205-L216) · Linux · 11 December 2026

**A project can open successfully with missing data.** The QGIS layer-type enumeration has nine members. We exercised each in a ZIP export and opened the extracted project in a new directory. Four local file-backed types failed with relative paths. Repeating those cases with absolute paths worked only while the original remained available.

This is a test of representative layers. QGIS providers, file formats, renderers, external resources and third-party plugins have additional requirements. No single sample establishes coverage of every provider.

## Results by QGIS layer type

The links in the first column point to the source files of the QGIS build used for testing.

| Type | Tested input | Result after hiding the original directory | Recommended action |
|---|---|---|---|
| [Vector](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/vector/qgsvectorlayer.cpp#L2467-L2487) | Memory point with attribute 38 | **Copied.** The GeoPackage returned 38. Reopening the original memory definition alone returned no rows. | Check provider filters, generated IDs and data types. The integration suite also checks a filtered GeoPackage, tables and Shapefile. |
| [Raster](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/raster/qgsrasterlayer.cpp#L2552-L2565) | Single-band GeoTIFF | **Copied.** The restored pixel read 17, matching the source. | Check georeferencing, nodata, bands and sidecars. The separate suite also materializes a VRT. Online XYZ and WMS remain linked. |
| [Plugin](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/project/qgsproject.cpp#L1923-L1929) | Minimal registered custom layer | **Requires its plugin.** The layer reloaded with the test factory installed, then disappeared after unregistering it. | Install the same plugin and follow its instructions for backing up data. This probe checked registration only. |
| [Mesh](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/mesh/qgsmeshlayer.cpp#L1952-L1964) | MDAL 2DM | **Invalid.** No mesh file in the package. | Keep the mesh and all [extra datasets](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/mesh/qgsmeshlayer.cpp#L2059-L2071) together. Reconnect and verify dataset groups and time steps. |
| [Vector tile](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/vectortile/qgsvectortilelayer.cpp#L513-L526) | Local VTPK | **Invalid.** The URL in the provider URI pointed at a missing archive. | Copy the VTPK separately and reconnect the provider. Check styles and sprites. Online tile sources require service access. |
| [Annotation](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/annotations/qgsannotationlayer.cpp#L397-L425) | Point text item | **Stored in project XML.** One item survived. The separate main annotation test also retained one item. | Verify images, SVGs and linked layers separately. A “Keep linked” label alone does not describe the item storage. |
| [Point cloud](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/pointcloud/qgspointcloudlayer.cpp#L515-L527) | Local COPC LAZ | **Invalid.** No point data in the package. | Copy the COPC file and reconnect it. For multi-file sources such as EPT, keep the full directory structure. |
| [Group](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/qgsgrouplayer.cpp#L128-L151) | Composite group with one memory vector | **Stored in project XML.** One child reference resolved. | Inspect every child. A valid group cannot prove that each child has its data. Normal nested layer-tree groups are also covered by the integration suite. |
| [Tiled scene](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/tiledscene/qgstiledscenelayer.cpp#L461-L474) | Local Cesium tileset.json | **Invalid.** No scene descriptor in the package. | Preserve the descriptor, referenced content and subdirectories. The test checked descriptor resolution, not rendering every tile. |

### Why four local links fail

[QGIS writes the encoded datasource](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/qgsmaplayer.cpp#L794-L809) using the provider's path rules. A relative filename such as `./quad_and_triangle.2dm` is [resolved from the project location](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/qgspathresolver.cpp#L96-L163). QConsolidate3 [skips linked layers](../bundle.py#L395-L410) when building its map of replacement URIs. The unchanged relative filename now points into the extracted package.

| Source project setting | Original files still accessible | Original directory hidden |
|---|---|---|
| Relative paths | 0 of 4 linked file layers valid | 0 of 4 valid |
| Absolute paths | 4 of 4 valid | 0 of 4 valid |

**Workaround.** For a shared network location, absolute paths can preserve access when the same path exists for the recipient. For offline use, copy the complete datasets separately, reconnect the layers in the extracted project and save it. Reopen it again without access to the originals.

### Project attachments

We created a text attachment with `QgsProject.createAttachedFile()`, saved the project, confirmed the original marker bytes were readable and looked for the same bytes in the restored project.

| Input | QGIS storage | Result |
|---|---|---|
| Plain QGS | [Sibling file named project_attachments.zip](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/project/qgsproject.cpp#L3308-L3321) | **Missing.** The plugin [copies the QGD sidecar only](../bundle.py#L309-L328) for a plain QGS. |
| Compressed QGZ | [Files inside the project archive](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/project/qgsproject.cpp#L4883-L4907) | **Present.** The marker survived extraction and loss of the source directory. |

**Workaround.** Open the original QGS with its sibling attachment archive present. Save a copy as QGZ, reopen it to check the attachments and package that copy. For an existing backup with missing attachments, recover the original attachment archive before discarding anything.

The main annotation layer is [saved outside the project layer list](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/project/qgsproject.cpp#L3449-L3457). It can survive even though it has no separate manifest row. Auxiliary QGD files and ordinary file paths in form fields are different storage mechanisms. The attachment probe does not establish that auxiliary joins, photos referenced by path or custom layout resources can be recovered.

## Recommended exporter changes

1. **Make local dependencies explicit.** Distinguish files, services and project-owned XML in [the layer plan](../bundle.py#L64-L103). Use provider URI decoding and encoding. Copy known self-contained archives, gather mesh datasets and scene resources, and refuse a promise of offline coverage for unsupported sources.
2. **Preserve attachment archives.** For QGS, import validated members of the sibling attachment ZIP into the new QGZ. Guard against duplicate names and collisions with the project and QGD. Compare attachment contents before publication.
3. **Verify actual restoration.** The current [project check](../bundle.py#L420-L428) compares layer IDs in XML. A matching list can still contain unreadable sources. Validate copied data in an isolated project, check each layer individually and report remaining dependencies. Track missing plugin layers by comparing expected IDs with the layers actually loaded.
4. **Keep the regression cases separate.** A link that still works on the exporter's machine and an independently restorable copy are distinct outcomes. Test both with source availability controlled.

## Reproduce the audit

Use a standalone QGIS 4 Python process with GDAL, NumPy and the tested providers installed. The [audit script](../tools/check_portability.py) creates synthetic layers and uses four small files from the pinned QGIS test data. It prints observations, including known failures. Its exit status alone is not a portability verdict.

```sh
fixtures=$(mktemp -d)
base=https://raw.githubusercontent.com/qgis/QGIS/07cadf6f102c52615dc1e9d66c024da370365889/tests/testdata
for file in mesh/quad_and_triangle.2dm testvtpk.vtpk point_clouds/copc/rgb.copc.laz tiled_scene/tileset.json
do
  curl -fsSL "$base/$file" -o "$fixtures/${file##*/}" || exit 1
done
QT_QPA_PLATFORM=offscreen QGIS_PREFIX_PATH=/usr python3 tools/check_portability.py "$fixtures"
```

The script uses temporary copies, moves the source directory out of reach, and opens the extracted QGZ again. Missing-mesh diagnostics are expected on version 1.0.0. The plugin's standard release tests cover additional vector, raster and GUI cases. [Return to the README](../README.md).
