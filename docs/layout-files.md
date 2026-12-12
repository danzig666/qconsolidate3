# Files referenced by QGIS layouts

QConsolidate3 1.1.1 · [QGIS 4.4 layout source](https://github.com/qgis/QGIS/tree/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout) · [Collector and restore checks](../layout_assets.py)

Keep the new `layouts/` directory beside the packaged QGZ. The manifest lists its contents under `layout_files`. A missing static picture stops export. When the plugin detects references it cannot resolve statically, the dialog directs you to `layout_warnings` and the manifest sets `requires_external` to true. A clean manifest cannot guarantee that every expression, custom item or web page will work offline.

## Static files copied by the exporter

| QGIS location | What to check |
|---|---|
| [Picture item](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitempicture.cpp#L785-L798) | Logos, photos, north arrows and other SVGs, raster pictures such as PNG and JPEG, and PDFs. QGIS uses Qt image readers, so the receiving system needs the corresponding format support. |
| [Polyline endpoints](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitempolyline.cpp#L464-L498) | SVG start and end markers have separate paths. |
| [Marker symbols](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/symbology/qgsmarkersymbollayer.cpp#L2231-L2245) and [fills](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/symbology/qgsfillsymbollayer.cpp#L2096-L2106) | Static SVG, raster and animated markers and SVG or raster fill files serialized in layout symbols. This scan is scoped to layouts. Separate map layer styles can reference other resources. |

The collector stores each resolved file once and assigns separate paths to different files with the same name. Built-in Qt resources, embedded image data and project attachments keep their existing references. The plugin checks restored print layout picture and endpoint paths before publishing. It does not render every page.

## Other possible dependencies

- [HTML frames](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitemhtml.cpp#L809-L841) and [HTML labels](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitemlabel.cpp#L419-L420) can use local HTML documents, external websites, CSS, scripts, fonts and images. QGIS stores the frame URL directly. The plugin flags HTML frames with content and common label links. It does not crawl web pages or rewrite markup.
- [Data-defined picture sources and URLs](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutobject.cpp#L139-L140) can change with the atlas feature, field value or project variable. Remote pictures and these properties need review. An atlas filename pattern controls output naming.
- SVGs can reference linked images or style resources. The collector flags common external references in plain SVG files. Embed dependencies before exporting where practical.
- Fonts, custom plugin items, [3D scene settings](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/3d/qgslayoutitem3dmap.cpp#L219-L227), textures and model files may require manual transfer. A QPT template used to create a saved layout is normally unnecessary after import.

## Restore check

Open the extracted project on a second machine or move the source files temporarily out of reach. Export the layout to PDF and compare text wrapping, pictures, marker ends and fills. Check several atlas pages where picture names change. Automated tests move SVG and PNG pictures with matching names, reuse an SVG at both ends of a line, restore an SVG marker, detect an HTML label reference and reject a missing local picture.
