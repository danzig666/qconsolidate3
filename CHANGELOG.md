# QConsolidate3 changelog

## Unreleased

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

**Known limits.** Local mesh, vector tile, point cloud and tiled scene files can be missing after relocation. Plain QGS attachment archives are omitted. See the [restore tests and workarounds](https://github.com/danzig666/qconsolidate3/blob/master/docs/layer-coverage.md).

## v0.2.0

- Released an experimental plugin for QGIS 3 with manual installation through the plugin manager.
- Converted vectors to GeoPackage or Shapefile and copied rasters.
- Used layer IDs and unique filenames to distinguish duplicate layer names.
- Supported custom project names and optional ZIP packaging.
