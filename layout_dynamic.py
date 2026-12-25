"""Capture picture and HTML URL results without moving the open project's atlas."""

from qgis.core import QgsExpression, QgsExpressionContextScope, QgsFeatureRequest


def _contexts(layout, item, tick):
    context = (item or layout).createExpressionContext()
    atlas = layout.atlas()
    layer = atlas.coverageLayer()
    if not atlas.enabled() or layer is None:
        yield context
        return
    request = QgsFeatureRequest()
    if atlas.filterFeatures() and atlas.filterExpression():
        request.setFilterExpression(atlas.filterExpression())
        request.setExpressionContext(context)
    if atlas.sortFeatures() and atlas.sortExpression():
        request.addOrderBy(atlas.sortExpression(), atlas.sortAscending())
    page = QgsExpression(atlas.pageNameExpression()) if atlas.pageNameExpression() else None
    scope = QgsExpressionContextScope()
    context.appendScope(scope)
    context.setFields(layer.fields())
    for i, feature in enumerate(layer.getFeatures(request), 1):
        if i % 128 == 0:
            tick()
        context.setFeature(feature)
        scope.setVariable("atlas_feature", feature)
        scope.setVariable("atlas_featureid", feature.id())
        scope.setVariable("atlas_featurenumber", i)
        scope.setVariable("atlas_geometry", feature.geometry())
        if page:
            scope.setVariable("atlas_pagename", page.evaluate(context))
        yield context


def capture(layout_node, project, resources):
    layout = project.layoutManager().layoutByName(layout_node.getAttribute("name"))
    for opt in layout_node.getElementsByTagName("Option"):
        kind = opt.getAttribute("name")
        if kind not in ("dataDefinedSource", "dataDefinedSourceUrl"):
            continue
        props = {x.getAttribute("name"): x for x in opt.childNodes if x.nodeName == "Option"}
        if "active" not in props or props["active"].getAttribute("value") not in ("true", "1"):
            continue
        if not layout or not hasattr(layout, "atlas") or "type" not in props:
            resources.warnings.add("Check dynamic report sources.")
            continue
        owner = opt.parentNode
        while owner is not layout_node and owner.nodeName not in ("LayoutItem", "LayoutMultiFrame"):
            owner = owner.parentNode
        item = layout.itemByUuid(owner.getAttribute("uuid"))
        name = {"2": "field", "3": "expression", "1": "val"}.get(
            props["type"].getAttribute("value")
        )
        if name not in props:
            resources.warnings.add("Check unrecognized layout property.")
            continue
        expression = props[name].getAttribute("value")
        if name == "field":
            expression = QgsExpression.quotedColumnRef(expression)
        elif name == "val":
            expression = QgsExpression.quotedString(expression)
        expr = QgsExpression(expression)
        mapping = {}
        quote = QgsExpression.quotedString
        for context in _contexts(layout, item, resources.tick):
            value = expr.evaluate(context)
            if expr.hasEvalError() or not isinstance(value, str) or not value.strip():
                resources.warnings.add("Some expression results could not be resolved.")
                continue
            value = value.strip()
            if value.startswith(("base64:", "data:")):
                continue
            # Normalize project-relative expression results on both sides of the move.
            # @project_folder has backslashes on Windows, so take its value as the expression sees it.
            original = QgsExpression("@project_folder").evaluate(context) or ""
            key = (
                value.replace(original, "@ROOT@")
                if original and "@project_folder" in expression.lower()
                else value
            )
            if key in mapping:
                continue
            if kind == "dataDefinedSourceUrl":
                url = resources.web.replace(value, resources.web.base, "html")
                if url == value:
                    continue
                target = quote(url)
            else:
                path = resources.image(value)
                if not path:
                    continue
                target = "@project_folder || " + quote("/" + path)
            mapping[key] = target
        if not mapping:
            resources.warnings.add("No file results captured for a data-defined layout source.")
            continue
        # Preserve the source expression as fallback for new rows and future values.
        key = "trim(to_string((" + expression + ")))"
        if "@project_folder" in expression.lower():
            key = "replace(" + key + ", @project_folder, '@ROOT@')"
        pairs = ", ".join(quote(k) + ", " + v for k, v in mapping.items())
        replacement = f"coalesce(map_get(map({pairs}), {key}), ({expression}))"
        if QgsExpression(replacement).hasParserError():
            raise ValueError("Invalid packaged layout expression.")
        props["type"].setAttribute("value", "3")
        props[name].setAttribute("name", "expression")
        props[name].setAttribute("value", replacement)
        resources.dynamic += len(mapping)


def html_source(template, layout, item, resources, base):
    """Keep QGIS inline [% ... %] image substitutions live for each atlas row."""
    import re

    if not layout or not hasattr(layout, "atlas"):
        raise ValueError("Unresolved HTML expression.")
    parts = re.split(r"(\[%.*?%\])", template, flags=re.S)
    quote = QgsExpression.quotedString
    expression = " || ".join(
        "to_string((" + part[2:-2].strip() + "))" if part.startswith("[%") else quote(part)
        for part in parts
        if part
    )
    expr = QgsExpression(expression)
    pairs = {}
    for context in _contexts(layout, item, resources.tick):
        value = expr.evaluate(context)
        if expr.hasEvalError() or not isinstance(value, str):
            raise ValueError("Unresolved HTML expression.")
        if value not in pairs:
            pairs[value] = resources.web.resource(value, base)
    if not pairs:
        raise ValueError("No current HTML expression results.")
    resources.dynamic += len(pairs)
    args = ", ".join(quote(k) + ", " + quote(v) for k, v in pairs.items())
    return f"[% coalesce(map_get(map({args}), ({expression})), ({expression})) %]"
