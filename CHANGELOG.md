# QConsolidate3 changelog

## Unreleased

## v1.4.1

- Fixed line breaks and tabs being lost in the packaged project, which joined multi-line layout labels and could break multi-line label expressions.
- Fixed packaging to GeoPackage when a GeoPackage layer has new features that are not saved yet.
- Fixed missing atlas pictures on Windows when their path is an expression with `@project_folder`.

## v1.4.0

- Added **Package project** to the QGIS Processing Toolbox for current projects and saved QGS or QGZ files.
- Exposed folder and ZIP export, format selection, linked layers, fonts and HTTPS assets for batch jobs, models, PyQGIS and `qgis_process`.
- Returned package paths, layer counts, external dependency status and warnings to Processing callers.
- Documented [Processing inputs, outputs and examples](https://github.com/danzig666/qconsolidate3/blob/v1.4.0/README.md#run-from-qgis-processing).

## v1.3.0

- Added **Keep original formats** for folder and ZIP exports, including local dataset companions and supported VRT sources.
- Preserved layer filters and table selections while copying shared databases once, including committed SQLite log data.
- Added a whole-dataset warning and blocked source copies with pending file edits.
- Preserved embedded and separate Memory Layer Saver files and recovered saved features for portable snapshots.
- Added restore checks for .mldata versions 1–3 and safeguards against conflicting or stale data.

## v1.2.0

- Captured field and expression results for current atlas pictures, HTML URLs and inline images.
- Embedded local HTML pages, stylesheets, nested images and media with optional downloads for public HTTPS resources.
- Added layout font collection and a button to load trusted bundled fonts for the current QGIS session.
- Copied 3D models, OBJ materials, glTF buffers, skybox faces and material textures.
- Added manifest counts, dependency warnings, refreshed screenshots and an [offline layout guide](https://github.com/danzig666/qconsolidate3/blob/v1.2.0/docs/layout-files.md).
- Added eight regression tests covering layout restoration and resource handling.

## v1.1.1

- Packaged local layout pictures, SVG line endpoints and static marker and fill files in a dedicated `layouts/` directory.
- Added restore checks for picture paths and warnings for [layout resources that need review](https://github.com/danzig666/qconsolidate3/blob/v1.1.1/docs/layout-files.md).
- Updated Value Relation and Relation Reference widgets to point to packaged data by layer ID.
- Reused existing GeoPackage primary keys to stop repeated exports from adding columns while preserving user fields.
- Added regression tests for relocated layouts, lookup widgets, repeated exports, duplicate filtered layers and scale-dependent VRTs.

## v1.1.0

- Fixed broken local mesh, vector tile, point cloud and tiled scene paths for projects saved with relative or absolute paths.
- Included additional mesh datasets, local MBTiles, XYZ tile folders and referenced 3D scene assets.
- Preserved plain QGS attachment archives and rejected unsafe or conflicting archive entries.
- Preserved groups and annotations without a linked-layer warning, including annotation-only projects.
- Saved virtual vector results as local snapshots and recorded required plugin types and external dependencies in the manifest.
- Reopened staged local layers and checked their paths before publishing a package.
- Added automated restore tests for all nine QGIS layer types with original source folders hidden.
- Added a screenshot walkthrough and a restore checklist to the README.
- Documented [backup limits for all nine QGIS layer types](https://github.com/danzig666/qconsolidate3/blob/master/docs/layer-coverage.md) and added a repeatable portability check.

## v1.0.0

- **Fixed source data loss.** Exporting to GeoPackage preserves the original `fid` field and leaves pending edits uncommitted.
- Added QGIS 4 and Qt 6 support while retaining support for QGIS 3.40 and later.
- Redesigned the package dialog with a layer plan, a new toolbar icon, progress and cancellation.
- Kept duplicate layer names in separate directories and preserved layer IDs, nested groups and project relations.
- Included raster sidecars, GeoTIFF snapshots of VRTs, Shapefile companions and QGZ attachments.
- Added explicit confirmation for linked services and a JSON manifest describing each layer.
- Staged and verified exports before publishing them to a new folder or ZIP.

**Known limits.** Local mesh, vector tile, point cloud and tiled scene files can be missing after relocation. Plain QGS attachment archives are omitted. Rebuild from the originals using version 1.1.0 or later.

## v0.2.0

- Released an experimental plugin for QGIS 3 with manual installation through the plugin manager.
- Converted vectors to GeoPackage or Shapefile and copied rasters.
- Used layer IDs and unique filenames to distinguish duplicate layer names.
- Supported custom project names and optional ZIP packaging.
