"""Builders for widget-detail payloads shaped like /api/homepage/widget-detail."""

import copy

HP = "48762b08-edf6-4ed1-8d63-973c7c859a94"
RADAR = "817c7384-1872-4497-8eec-4aeeb3b4594a"


def preview(i, url, w=300, h=150):
    mp = ["children", i, "data", "bindings", 0, "mappings"]
    return {"kind": "preview_url", "label": "preview_url", "path": mp + ["preview_url"], "value": url,
            "dimensions": [{"label": "width", "path": mp + ["width"], "value": w},
                           {"label": "height", "path": mp + ["height"], "value": h}]}


def route(i, value):
    return {"kind": "deeplink", "label": "on_tap route",
            "path": ["children", i, "data", "commands", "on_tap", 0, "data", "route"], "value": value}


def detail(widget_id, n=3, overrides=None):
    """A carousel with ``n`` cards; ``overrides`` = {position: (image, route)}."""
    editables = []
    for i in range(n):
        image, link = (overrides or {}).get(i + 1, (f"https://img/old{i + 1}.png", f"dcxgo://old{i + 1}"))
        editables += [preview(i, image), route(i, link)]
    return {"widget_id": widget_id, "widget": {"id": widget_id, "editables": editables}}


def with_values(payload, values):
    """Copy of ``payload`` with editable values replaced: {tuple(path): value}."""
    out = copy.deepcopy(payload)
    for e in out["widget"]["editables"]:
        if tuple(e["path"]) in values:
            e["value"] = values[tuple(e["path"])]
    return out


IMG0 = ("children", 0, "data", "bindings", 0, "mappings", "preview_url")
ROUTE0 = ("children", 0, "data", "commands", "on_tap", 0, "data", "route")
IMG1 = ("children", 1, "data", "bindings", 0, "mappings", "preview_url")
ROUTE1 = ("children", 1, "data", "commands", "on_tap", 0, "data", "route")
