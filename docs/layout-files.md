# Files referenced by QGIS layouts

QConsolidate3 1.2.0 · [QGIS 4.4 layout source](https://github.com/qgis/QGIS/tree/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout) · [Collector and restore checks](../layout_assets.py)

Keep the new `layouts/` directory beside the packaged QGZ. The manifest lists its contents under `layout_files`. A missing static picture stops export. When the plugin detects references it cannot resolve statically, the dialog directs you to `layout_warnings` and the manifest sets `requires_external` to true. A clean manifest cannot guarantee that every expression, custom item or web page will work offline.

## Static files copied by the exporter

| QGIS location | What to check |
|---|---|
| [Picture item](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitempicture.cpp#L785-L798) | Logos, photos, north arrows and other SVGs, raster pictures such as PNG and JPEG, and PDFs. QGIS uses Qt image readers, so the receiving system needs the corresponding format support. |
| [Polyline endpoints](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitempolyline.cpp#L464-L498) | SVG start and end markers have separate paths. |
| [Marker symbols](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/symbology/qgsmarkersymbollayer.cpp#L2231-L2245) and [fills](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/symbology/qgsfillsymbollayer.cpp#L2096-L2106) | Static SVG, raster and animated markers and SVG or raster fill files serialized in layout symbols. This scan is scoped to layouts. Separate map layer styles can reference other resources. |

The collector stores each resolved file once and assigns separate paths to different files with the same name. Built-in Qt resources, embedded image data and project attachments keep their existing references. The plugin checks restored print layout picture and endpoint paths before publishing. It does not render every page.

## Expressions and atlas pages

The [expression collector](../layout_dynamic.py) evaluates active picture sources and HTML source URLs using the current layout or the atlas coverage features, with the atlas filter and sort applied. It also recognizes QGIS substitutions in inline HTML image references. For example, `concat(@project_folder, '/photos/', "site", '.png')` can select an image for each current site. The plugin maps observed results to the copies and retains a fallback for new values. The open atlas stays on its current page.

The manifest counts captured results under `dynamic_sources`. Changes to source rows, project variables, feature IDs, dates, rendered page context or plugin functions can produce different results on another machine. Repackage after adding new files. Expressions and their lookup values can retain original paths. Review the project before sharing it.

## HTML, CSS and remote resources

The [web collector](../web_assets.py) processes [HTML frames](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitemhtml.cpp#L809-L841) and [HTML labels](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/core/layout/qgslayoutitemlabel.cpp#L419-L420). It converts static URL frames to embedded HTML, follows stylesheet links, CSS imports and resource URLs, and embeds supported images, fonts and other media as data URLs. It also follows common image references inside plain SVG files. Ordinary hyperlinks stay clickable. The manifest reports cached resources under `embedded_web_resources`.

Public HTTPS retrieval is optional. The downloader uses standard HTTPS ports and system proxy settings, declines non-public addresses and redirects, and does not sign in to websites. QGIS providers and the QGIS layout renderer have their own network behavior. Only package trusted projects. Downloaded code or active HTML can run in a receiving renderer.

Limits include UTF-8 markup, 16 MiB per web file, 64 MiB total input, 256 cached resources, 10 levels of nesting and 128 MiB of expanded references. The plugin warns when it cannot embed a resource. It cannot predict script-generated content, logins or future web requests. Check actual PDF output because HTML and font support vary by QGIS build.

## Fonts

[Font discovery](../layout_fonts.py) checks layout text styles and CSS families, QGIS user fonts and system font locations. It uses fontconfig where available. Matched TTF, OTF and supported collection faces are checked with Qt, copied into `fonts/` and listed by family, style and file. The collector skips local faces marked restricted or bitmap-only. Check licensing separately, including for fonts in CSS. Disable font collection when redistribution is unsuitable. Already embedded data stays in the source markup.

Open the extracted project and use **Load bundled fonts for this session** in the package dialog, then reopen the project. Only load fonts from a trusted source. Loading uses Qt's application font database. A missing face, uncommon font collection, substitution or system-specific style can require manual installation.

## 3D maps and symbols

The [3D collector](../layout_models.py) checks project renderer definitions as well as layout items. QGIS stores [skybox paths](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/3d/qgsskyboxsettings.cpp#L64-L90) separately from [point symbol models](https://github.com/qgis/QGIS/blob/07cadf6f102c52615dc1e9d66c024da370365889/src/3d/symbols/qgspoint3dsymbol.cpp#L77-L84). Panoramic and cube-face images get relative paths. Material texture attributes use the QGIS image cache's embedded format because some material readers skip project path resolution.

Local glTF and GLB models retain referenced buffers and textures. OBJ models retain referenced MTL files and standard texture maps. COLLADA supports relative image dependencies. Keep model assets beneath the model directory. Missing or out-of-tree dependencies can stop export. Review imported FBX and 3DS textures, remote models, uncommon material extensions and custom renderers separately.

## Restore tests

The [packaged-plugin suite](../tests/test_package.py) hides original pictures, HTML, CSS and model files before reopening. It checks two atlas pages, inline HTML substitutions, a data-defined frame URL, restored image and stylesheet bytes, the font load action's underlying Qt call, a real OBJ renderer and its material files. Separate fixtures check skybox attributes, glTF files, texture decoding and optional HTTPS behavior. These checks do not compare rendered 3D frames or every printed page.

[Back to the README](../README.md)
