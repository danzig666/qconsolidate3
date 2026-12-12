<img src="icons/qconsolidate.svg" width="72" alt="QConsolidate">

# QConsolidate3

Package a QGIS project for another computer. Choose a folder or ZIP, review the layers, and open the resulting QGZ with its local data alongside it.

**[Download the plugin ZIP](https://github.com/danzig666/qconsolidate3/releases/download/v1.4.0/qconsolidate3-1.4.0.zip)** · [Processing guide](#run-from-qgis-processing) · [Changelog](CHANGELOG.md) · [Release notes](https://github.com/danzig666/qconsolidate3/releases/latest) · [Layer coverage and restore tests](docs/layer-coverage.md)

QGIS 3.40+ and QGIS 4 · Qt 5 and Qt 6 · AGPL-3.0-or-later

## See it in action

![QGIS 4 walkthrough showing how to choose ZIP archive, review seven layers, create the package and reopen the extracted Riverside project](docs/walkthrough.gif)

*This 17-second walkthrough uses a sample project in QGIS 4.4. We moved the extracted project, hid the original terrain file and verified that all seven layers loaded from the copy.* [View the restored map as a still image](docs/restored.png) · [Follow the written steps](#package-your-project)

> [!IMPORTANT]
> **Check the layer plan before going offline.** Version 1.4.0 handles all nine QGIS layer types and reopens local layers before publishing. **Keep linked** means the recipient still needs a service, dataset or plugin. Rebuild older packages from the originals to recover previously omitted files. [See the restore results](docs/layer-coverage.md).

## Install

1. Download **qconsolidate3-1.4.0.zip** from the release assets. Leave the plugin ZIP intact. GitHub's automatic source archives have a different directory structure.
2. In QGIS, open **Plugins → Manage and Install Plugins → Install from ZIP**. Select the file and install it.
3. Enable **QConsolidate3**. Click the stacked map icon or choose **Plugins → QConsolidate → Package project**.

If a previous installation used a different plugin folder, disable the old copy to avoid duplicate buttons.

## Package your project

1. **Save the project locally.** For a plain QGS, keep its companion attachment ZIP beside it. The dialog offers QGIS's Save action for a new or changed project.
2. **Choose a destination.** Enter a new package name and an existing parent directory. Use **Folder** for a local copy or **ZIP archive** for a single file to send. Existing destinations are refused.
3. **Choose a data format.** Select **Keep original formats** to copy local files. GeoPackage preserves longer field names and supports tables without geometry. Choose Shapefile only when the receiving application needs it.
4. **Read the layer plan.** Check the proposed action and coordinate system for each layer. Review filters and unsaved edits before you share the data.
5. **Choose layout options.** Leave **Include local layout fonts** checked if you can redistribute the fonts. Enable **Download public HTTPS layout assets** only for trusted projects. The downloader sends the requested URLs to remote servers and can use your system proxy.
6. Click **Create package**. When it finishes, choose **Show in folder**.

<img src="docs/package.png" width="734" alt="Package project dialog with six vector layers set to GeoPackage and a terrain model set to Copy raster">

### Keep original formats

Choose **Folder** or **ZIP archive**, then select **Keep original formats** under **Data format**. Save edits to file-backed layers first. Check the action beside each layer before creating the package.

<img src="docs/keep-formats.png" width="734" alt="ZIP export with a CSV source and saved memory observations in QGIS 4">

**A source copy includes the whole dataset.** Two filtered layers using one GeoPackage share one copy, including unused tables and rows hidden by filters. The filters still apply when you open the map. Use GeoPackage snapshots for filtered exports and review project attachments separately before sharing.

- Local sources such as Shapefile, GeoJSON, CSV and GeoTIFF keep their formats and companion files. Supported VRTs keep their source files and use relative paths.
- Scratch layers without saved data and vector queries without a copyable local file use GeoPackage snapshots. Services marked **Keep linked** still require access.
- If a source cannot be copied safely, review the error and try a snapshot format.

#### Memory Layer Saver

QConsolidate reads versions 1–3 of `.mldata` from the QGZ, the QGS attachment archive or a file beside the project. It matches records by layer ID. If an unedited layer opens empty, QConsolidate can recover its saved features without changing the open project.

- **To keep an editable memory layer**, save it with Memory Layer Saver and choose **Keep original formats**. On the receiving computer, enable a compatible saver before opening the QGZ. Use [Memory Layer Saver Danzig](https://github.com/danzig666/QGIS-MemoryLayerSaver-Plugin) for version 3. Match the embedded or separate-file setting shown by `memory_data` in the manifest. Without the saver the layer may appear empty.
- **To open the data without the saver**, choose **GeoPackage**. The resulting layer uses a local database. Memory layers with pending edits also use snapshots in original-format mode.
- If saved copies conflict, resolve them in Memory Layer Saver first. If live features differ from saved rows, save the layer again or take a snapshot of the live data.

### Take a print layout offline

QConsolidate checks the current layout and atlas features for files. A field that chooses a different photo on each atlas page can now travel with the project. Test the extracted copy with the original photos unavailable.

| Resource | What travels with the project |
|---|---|
| Data-defined pictures and HTML | The current results of fields and expressions, with a lookup in the exported project. New or changed values can still use the original expression. |
| HTML labels and frames | Local pages, images, nested CSS, web fonts and supported media embedded in the QGZ. Public HTTPS downloads are optional. |
| Fonts | Matching local font files in `fonts/`. The recipient can load them for the current QGIS session. |
| 3D assets | Skybox images, material textures, local models and supported sidecars, including OBJ materials and glTF buffers. |

**Restore fonts from a trusted package.** Open the extracted QGZ, choose **Plugins → QConsolidate → Package project**, click **Load bundled fonts for this session**, then close the dialog and reopen the QGZ. No system installation is required. Check font licenses before sharing.

Review `layout_warnings` in `manifest.json`. Check the first and last atlas pages, missing fonts, HTML output and 3D textures before discarding any original. Live websites, future expression results, scripts and provider-specific assets can still require external access. [Layout file coverage and tests](docs/layout-files.md)

### What goes into the package?

| Layer plan action | What the recipient gets |
|---|---|
| **Copy source** | Local dataset in its original format, with provider options and shared sources preserved. |
| **Memory Layer Saver** | Memory layer with matching saved data. Unmatched scratch layers use GeoPackage. |
| **GeoPackage** | One dataset per vector layer or table. The exporter reuses a single physical GeoPackage primary key. For other sources it generates a separate key and preserves user fields. |
| **Shapefile** | A set of companion files per layer. Field names over 10 bytes and text over 254 UTF-8 bytes stop the export. Types and numeric precision can change. |
| **Copy raster** | The local raster plus same-directory companions reported by GDAL. |
| **GeoTIFF** | A materialized raster snapshot, including supported VRTs. Allow room for the expanded pixels. |
| **Copy dataset** | Local meshes with additional datasets, tile archives, XYZ tiles, point clouds and supported 3D scenes with their referenced assets. |
| **In project** | Group membership, annotation layers and main project annotations. |
| **Keep linked** | A saved definition requiring an external service, original source or plugin. The manifest identifies required plugin layer types. |
| **Unavailable** | Export stops. Repair the source in QGIS, save the project and try again. |

**Vector snapshots include pending edits.** A provider subset filter limits the exported rows. Selecting features on the map does not. The exporter leaves the original edit session and its undo history alone. A snapshot can change internal feature IDs, database behavior and provider-specific field types.

### When the dialog asks about links

In this example, **Reference tiles** uses a service. Confirm the checkbox only if the recipient will have access. The ZIP does not include the service's tiles. For offline fieldwork, prepare a suitable local dataset first, subject to the provider's terms.

<img src="docs/linked.png" width="630" alt="QGIS linked-layer warning with one reference tile service and Create package disabled pending confirmation">

For a linked local file, a relative path can point inside the new folder instead of back to the original. An absolute path only works while that same location is accessible. See [all nine layer types](docs/layer-coverage.md) before relying on a package as a backup.

## Run from QGIS Processing

QConsolidate3 1.4.0 adds the Processing algorithm `qconsolidate3:packageproject`. Enable the plugin and open **Processing Toolbox → QConsolidate3 → Package project**. Choose **Run as Batch Process** to package multiple projects. Give each row a distinct output name if project filenames repeat.

In the **Graphical Modeler**, add **Package project** as a step and connect a project file and destination directory. Use `OUTPUT` for the resulting path or `REQUIRES_EXTERNAL` to flag packages that need review. The algorithm packages layers already in the project. Save any new model outputs into the project before packaging them.

<img src="docs/processing.png" width="800" alt="QGIS Processing dialog for Package project with original formats selected">

**Save project changes before running.** Leave `PROJECT` blank to include live scratch features from the current Processing context. Specifying a file opens a separate project, even if the same file is open in QGIS. Only memory features persisted to disk can be recovered in that case. Existing packages are never overwritten.

| Input | Meaning | Default |
|---|---|---|
| `PROJECT` | Path to a trusted QGS or QGZ | Current project |
| `DESTINATION` | Existing parent directory | Required |
| `NAME` | New package name without extension | Project filename stem |
| `FORMAT` | 0 GeoPackage, 1 Shapefile, 2 Keep original formats | 0 |
| `ARCHIVE` | Create a ZIP instead of a folder | False |
| `ALLOW_LINKS` | Permit layers that need external sources | False |
| `INCLUDE_FONTS` | Copy available local layout fonts | True |
| `DOWNLOAD_WEB` | Fetch public HTTPS layout assets | False |

In the QGIS Python console, run the following to package the current project. Replace the example directory with an existing folder.

```python
import processing

result = processing.run("qconsolidate3:packageproject", {
    "DESTINATION": "/data/backups",
    "NAME": "Survey",
    "FORMAT": 2,
    "ARCHIVE": True,
})
print(result["OUTPUT"], result["WARNINGS"])
```

For unattended runs, install the plugin in the profile used by `qgis_process`. Use `qgis_process help qconsolidate3:packageproject` to inspect its inputs and outputs after enabling it. If needed, enable it once with `qgis_process plugins enable qconsolidate3`.

```sh
qgis_process --json run qconsolidate3:packageproject -- \
  PROJECT="/data/Fieldwork.qgz" DESTINATION="/data/backups" \
  NAME=Fieldwork-copy FORMAT=0 ARCHIVE=1
```

Use `OUTPUT` for the package path in either mode. Folder runs also return `FOLDER`, `QGZ` and `MANIFEST`. ZIP runs return `ZIP` and store the manifest inside the archive. For automation, check `LAYER_COUNT`, `REQUIRES_EXTERNAL` and `WARNINGS`. Processing reports progress, supports cancellation between steps and uses the same restore checks as the desktop dialog.

## Open and verify the copy

**Extract the entire project ZIP** before opening its QGZ. For folder output, move the whole folder. Keep these items together.

| Item | Purpose |
|---|---|
| `Riverside.qgz` | Project with layer IDs, groups, styles, layouts and project relations. |
| `Riverside.qgz.mldata` | Separate Memory Layer Saver data when present. Keep the matching name beside the QGZ. |
| `data/` | Numbered directories for copied layers, including those with duplicate display names. |
| `layouts/` | Local pictures, symbols, models and their dependent files. |
| `fonts/` | Font files found and verified during packaging, when enabled. |
| `manifest.json` | Check `requires_external`, `layout_warnings` and `verification` first. Each layer has an action, type and notes. Copied datasets include a path or tile template. |

Use a second machine or a clean QGIS profile without access to the original data. Check for broken layers, compare row counts, inspect raster values, and open a representative layout. Check joins, labels, auxiliary fields, forms, attachments and anything that uses internal feature IDs. A successful export alone cannot verify these dependencies.

Before sharing, review connection strings, attachments, macros and private attributes. The manifest omits source URIs, but the project can still contain sensitive information. Review packaged font rights, expression text, URLs, external layer styles, forms, third-party plugins and embedded projects.

## Development

The bundled [Memory Layer Saver reader and format helpers](https://github.com/danzig666/QGIS-MemoryLayerSaver-Plugin/tree/4b7779a23a940252282f352038a82495706c0564/MemoryLayerSaverDanzig) retain their [BSD license](saver/LICENSE).

Build the installable ZIP with Python 3. Run the tests with QGIS's Python environment. The example uses a Linux installation under `/usr`.

```sh
python3 tools/build.py
QT_QPA_PLATFORM=offscreen QGIS_PREFIX_PATH=/usr python3 tests/test_package.py
```

The integration suite loads the built ZIP from a temporary profile. The [automated portability audit](docs/layer-coverage.md#reproduce-the-audit) additionally checks what happens when source files disappear. The two serve different purposes.

The exporter stages data beside the destination, checks datasets and verifies ZIP contents before publication. Leave space for both the staged folder and the archive. POSIX ZIP publication requires hard-link support. Use folder mode if the filesystem lacks it. Large operations run on the QGIS main thread, with cancellation checks between batches.

[Report an issue](https://github.com/danzig666/qconsolidate3/issues) with your QGIS version, provider, export format and a minimal project without sensitive data.

### Preparing a release

Record user-visible changes as short bullets under **Unreleased** in [CHANGELOG.md](CHANGELOG.md). Before tagging, move them under a heading matching the tag exactly, such as `## v1.4.0`. Keep one change per line beginning with `- `. Preview the GitHub release text with `python3 tools/release_notes.py v1.4.0`.

Update the metadata version, build and test the ZIP, then commit its checksum in `releases/v1.4.0.sha256`. The tag workflow verifies the package and publishes only the matching changelog section with installation instructions. Missing, duplicate or bullet-free entries stop publication.

## Credits and license

QConsolidate3 descends from [OQ-Consolidate](https://github.com/gem/oq-consolidate) and [Alexander Bruy's QConsolidate](https://github.com/alexbruy/qconsolidate). Distributed under the [GNU Affero General Public License](LICENSE), version 3 or later.
