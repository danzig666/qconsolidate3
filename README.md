<img src="icons/qconsolidate.svg" width="72" alt="QConsolidate map layers and location pin">

# QConsolidate3

Take a QGIS project to another machine. Create a folder or ZIP with a QGZ project, local copies of its datasets and a manifest of what was copied or left linked.

[Download the latest plugin ZIP](https://github.com/danzig666/qconsolidate3/releases/latest) · [Report an issue](https://github.com/danzig666/qconsolidate3/issues)

![QConsolidate package planner in QGIS 4](docs/package.png)

## Install

Use QGIS 3.40 or newer, including QGIS 4 with Qt 6. Download the **qconsolidate3-1.0.0.zip** release asset. GitHub's automatic source archives have a different folder structure.

1. In QGIS, choose **Plugins → Manage and Install Plugins → Install from ZIP**.
2. Select the downloaded ZIP, install it and enable **QConsolidate3**.
3. Click the stacked map icon or choose **Plugins → QConsolidate → Package project**.

An older installation under a different directory name can leave a second toolbar button. Disable the old copy before enabling this one.

## Build a package

1. Save your project as a local QGS or QGZ. The dialog offers QGIS's own Save action when necessary. This captures your project structure, layouts, styles and layer IDs. The export itself never saves the open project.
2. Pick a new name, an existing parent directory and either **Folder** or **ZIP archive**. Choose **GeoPackage** for the best field and geometry support. Use **Shapefile** only for compatibility.
3. Review the layer plan. Vector snapshots include pending edits and only the rows visible through a provider subset filter. A selection does not restrict the export. Check the linked-layer notice if a service or live query must stay connected.
4. Choose **Create package**. To use a ZIP, extract the entire archive first. Keep the QGZ, data directory and manifest together when moving them.

### What gets copied

| Input | Result |
|---|---|
| Local, memory and supported database vectors | One dataset per layer. GeoPackage uses a separate generated key so an existing fid remains an ordinary attribute. |
| Non-spatial tables | GeoPackage table. The original layer ID is retained for project relations. |
| Common local GDAL rasters | Original raster plus same-directory companions reported by GDAL. |
| VRTs and other supported GDAL datasets | A materialized GeoTIFF of the selected raster. Check available disk space first. |
| Online basemaps, live queries and other linked layers | Original project references, with explicit confirmation. They still depend on their services or source files. |
| Project attachments and auxiliary storage | QGZ members are carried over, including the project auxiliary database. |

Each dataset has a numbered directory. Duplicate display names cannot overwrite one another. The project keeps its original layer IDs and group structure. The manifest lists actions, relative output files and vector row counts without recording source connection strings.

### Safety and limits

- The exporter reads live features into new files. It does not delete fields, start editing, commit, or roll back your source layers. QGIS objects stay on the main thread. Large exports can occupy the interface. Cancellation is checked between batches and during raster and ZIP operations.
- Outputs are staged beside the destination, checked and then published. Existing targets are refused. ZIP mode needs room for both the staged folder and archive. On POSIX, the destination filesystem must support hard links for ZIP publication. Use folder mode if it does not.
- Invalid layers and embedded project layers need attention before export. Linked local dependencies can still refer to the original location. Check external fonts, SVGs, forms, plugins, layouts, relative paths and other project resources on the receiving computer.
- A package is a snapshot. Database behavior, triggers, provider-specific data types, generated feature IDs and styles that depend on internal feature IDs may change. Check joins and auxiliary data keyed to those IDs. Shapefile has additional width, date, numeric precision and encoding restrictions. Overlong names and text are rejected.
- Review a copy before sharing. Project XML, attachments, macros and linked URIs may contain private information or credentials. The plugin does not sanitize projects.
- Project files must be saved locally. Avoid changing the project or underlying datasets from another application while an export is running.

## Development

Build with stock Python 3 and run the integration suite in the Python environment shipped with QGIS.

```sh
python3 tools/build.py
QT_QPA_PLATFORM=offscreen QGIS_PREFIX_PATH=/usr python3 tests/test_package.py
```

On Windows use the QGIS Python launcher and set QGIS_PREFIX_PATH to the QGIS application directory. The test script extracts the built ZIP into a temporary profile. It exercises real providers, relocation, nested groups, relations, GeoPackage keys, Shapefile sidecars, linked layers, raster conversion, cancellation, failure cleanup and the dialog.

## Credits and license

QConsolidate3 descends from [OQ-Consolidate](https://github.com/gem/oq-consolidate) and [Alexander Bruy's QConsolidate](https://github.com/alexbruy/qconsolidate). Distributed under the [GNU Affero General Public License](LICENSE), version 3 or later.
