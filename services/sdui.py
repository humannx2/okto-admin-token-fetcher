"""SDUI screen orchestration: resolve a screen into slots + widgets.

Mirrors the ``services/token_lookup.py`` contract — every entrypoint returns
``(data, error_message, http_status)`` with exactly one of ``data`` /
``error_message`` populated, so route handlers stay thin.
"""

import json

import requests

from clients.okto import (
    fetch_csrf_token,
    get_screen_slots,
    get_all_widgets,
    get_widget_record,
    save_widget_record,
)
from config import SDUI_THEME_MAP, SDUI_THEME_TOKEN
from http_utils import looks_like_login_page


def get_screen_detail(screen_id: str, cookies: dict):
    """Resolve one SDUI screen into its slots and the widgets tagged to them.

    Returns ``(detail, error, status)``. ``detail`` is shaped as::

        {"screen_id": "<uuid>", "slots": [
            {"id", "slot_id", "slot_name", "slot_description", "status",
             "targeting": [{"id", "widget_id", "targeting_type",
                            "targeted_value", "status", "weightage",
                            "widget": {"id", "name", "description", "status",
                                       "widget_type", "config"} | None}]}
        ]}

    ``widget.config`` is the parsed JSON object when the upstream stores a
    valid JSON string, otherwise the raw string (so the UI can still show it).
    """
    screen_id = (screen_id or "").strip()
    if not screen_id:
        return None, "screen_id is required.", 400

    # Non-GET SDUI actions require the frontend CSRF token. Bail early with a
    # clean message rather than POSTing an empty header the gateway rejects.
    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return None, "Could not obtain CSRF token; please re-login to the Okto admin and retry.", 502

    slots, error, status = _fetch_json(
        lambda: get_screen_slots(screen_id, cookies, csrf_token)
    )
    if error:
        return None, error, status

    widgets, error, status = _fetch_json(
        lambda: get_all_widgets(cookies, csrf_token)
    )
    if error:
        return None, error, status

    widget_index = _index_widgets(widgets.get("result"))

    slot_rows = []
    for slot in (slots.get("result") or []):
        targeting_rows = []
        for t in (slot.get("targeting") or []):
            widget_id = t.get("widgetId")
            targeting_rows.append({
                "id":             t.get("id"),
                "widget_id":      widget_id,
                "targeting_type": t.get("targetingType"),
                "targeted_value": t.get("targetedValue"),
                "status":         t.get("status"),
                "weightage":      t.get("weightage"),
                "widget":         _normalise_widget(widget_index.get(widget_id)),
            })
        slot_rows.append({
            "id":               slot.get("id"),
            "slot_id":          slot.get("slotId"),
            "slot_name":        slot.get("slotName"),
            "slot_description": slot.get("slotDescription"),
            "status":           slot.get("status"),
            "targeting":        targeting_rows,
        })

    return {"screen_id": screen_id, "slots": slot_rows}, None, 200


def update_widget(widget_id: str, edits: list, cookies: dict):
    """Apply preview_url / deeplink edits to a widget's config and persist it.

    ``edits`` is a list of ``{"path": [...], "value": "<new>"}`` for non-empty
    inputs only. We re-fetch the live record first (so untouched fields and
    other config values are preserved), set each path, then POST the whole
    record back via the AdminJS edit endpoint.

    Returns ``(result, error, status)``. ``result`` = ``{"widget_id",
    "updated", "skipped"}`` where ``skipped`` lists paths that could not be
    applied (bad path / stale config).
    """
    widget_id = (widget_id or "").strip()
    if not widget_id:
        return None, "widget_id is required.", 400
    if not isinstance(edits, list) or not edits:
        return None, "No edits to apply.", 400

    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return None, "Could not obtain CSRF token; please re-login to the Okto admin and retry.", 502

    record, error, status = _fetch_json(lambda: get_widget_record(widget_id, cookies))
    if error:
        return None, error, status

    params = (record.get("record") or {}).get("params") or {}
    raw_config = params.get("config")
    try:
        config = json.loads(raw_config) if isinstance(raw_config, str) else raw_config
    except ValueError:
        return None, "Widget config is not valid JSON; refusing to overwrite.", 502
    if not isinstance(config, (dict, list)):
        return None, "Widget config has an unexpected shape; refusing to overwrite.", 502

    updated, skipped = 0, []
    for edit in edits:
        path = edit.get("path")
        value = edit.get("value")
        if not isinstance(path, list) or not path or not isinstance(value, str) or value == "":
            skipped.append(path)
            continue
        if _apply_edit(config, path, value):
            updated += 1
        else:
            skipped.append(path)

    if updated == 0:
        return None, "None of the edits could be applied (paths may be stale — refresh and retry).", 409

    fields = {
        "name":        params.get("name", ""),
        "description": params.get("description", ""),
        "status":      params.get("status", ""),
        "widget_type": params.get("widget_type", ""),
        "config":      json.dumps(config, ensure_ascii=False),
    }

    saved, error, status = _fetch_json(
        lambda: save_widget_record(widget_id, fields, cookies, csrf_token)
    )
    if error:
        return None, error, status

    # AdminJS surfaces field-level problems on record.errors and a notice blob.
    rec_errors = (saved.get("record") or {}).get("errors") or {}
    notice = saved.get("notice") or {}
    if rec_errors:
        first = next(iter(rec_errors.values()), {})
        msg = first.get("message") if isinstance(first, dict) else str(first)
        return None, f"Save rejected: {msg or 'validation error'}", 422
    if notice.get("type") == "error":
        return None, f"Save rejected: {notice.get('message') or 'unknown error'}", 422

    return {"widget_id": widget_id, "updated": updated, "skipped": skipped}, None, 200


def _apply_edit(config, path: list, value: str) -> bool:
    """Set ``value`` at ``path`` within ``config``. Returns False on a bad path.

    Walks all but the last path element (each must exist and be the right
    container type), then assigns at the final key/index. The incoming value is
    a string; it is coerced to match the type currently stored there so numeric
    fields like ``width``/``height`` persist as numbers rather than strings.
    """
    node = config
    for step in path[:-1]:
        if isinstance(step, int) and isinstance(node, list):
            if step < 0 or step >= len(node):
                return False
            node = node[step]
        elif isinstance(step, str) and isinstance(node, dict) and step in node:
            node = node[step]
        else:
            return False

    last = path[-1]
    if isinstance(last, int) and isinstance(node, list):
        if last < 0 or last >= len(node):
            return False
        node[last] = _coerce_like(node[last], value)
        return True
    if isinstance(last, str) and isinstance(node, dict) and last in node:
        node[last] = _coerce_like(node[last], value)
        return True
    return False


def _coerce_like(existing, value: str):
    """Coerce a string ``value`` to the type of the ``existing`` value.

    Keeps strings as strings (e.g. preview_url), and turns numeric fields
    (width/height) back into int/float. Falls back to the raw string if the
    input can't be parsed as the target numeric type.
    """
    if isinstance(existing, bool):
        return value
    if isinstance(existing, int):
        try:
            return int(value)
        except ValueError:
            try:
                return float(value)
            except ValueError:
                return value
    if isinstance(existing, float):
        try:
            return float(value)
        except ValueError:
            return value
    return value


def _fetch_json(call):
    """Run an upstream call and interpret it like ``lookup_single_token``.

    Returns ``(json_dict, error_message, http_status)``. Handles network
    errors, the expired-cookie "200 + login HTML" quirk, non-200s, and
    non-JSON bodies.
    """
    try:
        resp = call()
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {str(e)}", 502

    if resp.status_code == 401:
        return None, "Session expired. Please update your cookie.", 401

    # Okto's gateway serves the login page as text/html with status 200 when
    # the cookie is invalid/expired instead of a 401. Treat it as auth failure.
    if looks_like_login_page(resp):
        return None, "Session expired. Please update your cookie.", 401

    if resp.status_code != 200:
        return None, f"Upstream returned {resp.status_code}", resp.status_code

    try:
        return resp.json(), None, 200
    except ValueError:
        return None, "Upstream returned a non-JSON response.", 502


def _index_widgets(widgets) -> dict:
    """Build a ``{widget_id: widget}`` map from the get-all-widgets payload."""
    index = {}
    for w in (widgets or []):
        wid = w.get("id")
        if wid:
            index[wid] = w
    return index


def _normalise_widget(widget) -> dict:
    """Flatten one widget record; parse its stringified ``config`` blob.

    Returns ``None`` when the referenced widget isn't in the catalog. The
    ``config`` field is ``json.loads``'d when possible so the frontend can
    pretty-print it, falling back to the raw string otherwise.
    """
    if not widget:
        return None

    raw_config = widget.get("config")
    config = raw_config
    if isinstance(raw_config, str) and raw_config.strip():
        try:
            config = json.loads(raw_config)
        except ValueError:
            config = raw_config

    return {
        "id":             widget.get("id"),
        "name":           widget.get("name"),
        "description":    widget.get("description"),
        "status":         widget.get("status"),
        "widget_type":    widget.get("widget_type"),
        "config":         config,
        "preview_images": _collect_preview_images(config),
        "editables":      _collect_editables(config),
    }


def _collect_editables(config) -> list:
    """List the editable ``preview_url`` and navigation-route fields in a config.

    Each entry is ``{kind, label, path, value}`` where ``path`` is a JSON-
    serializable list of dict keys (str) / list indices (int) locating the
    value inside the parsed config. The frontend renders one box per entry and
    echoes ``path`` back on save so the backend mutates exactly that location.

    - ``preview_url``: any ``data.bindings[].mappings["preview_url"]``.
    - ``deeplink``: any ``data.commands.<key>[i]`` (or top-level
      ``commands.<key>[i]``) whose action ``id == "navigation"`` -> ``data.route``.
    """
    out = []

    def walk(node, path):
        if not isinstance(node, dict):
            return
        data = node.get("data")
        if isinstance(data, dict):
            _collect_preview_editables(data, path + ["data"], out)
            _collect_deeplink_editables(data.get("commands"), path + ["data", "commands"], out)
        # A few components carry `commands` at the node level rather than under `data`.
        _collect_deeplink_editables(node.get("commands"), path + ["commands"], out)

        for key in ("child", "children"):
            child = node.get(key)
            if isinstance(child, list):
                for i, c in enumerate(child):
                    walk(c, path + [key, i])
            elif isinstance(child, dict):
                walk(child, path + [key])

    walk(config, [])
    return out


def _collect_preview_editables(data: dict, base_path: list, out: list):
    """Append preview_url editables found in a node's ``data.bindings``.

    Each preview_url also carries the ``width``/``height`` from the same
    ``mappings`` block (when present) as ``dimensions`` — these sit alongside
    ``preview_url`` and describe the same component, so they're edited together.
    """
    bindings = data.get("bindings")
    if not isinstance(bindings, list):
        return
    for i, binding in enumerate(bindings):
        if not isinstance(binding, dict):
            continue
        mappings = binding.get("mappings")
        if isinstance(mappings, dict) and isinstance(mappings.get("preview_url"), str):
            mappings_path = base_path + ["bindings", i, "mappings"]
            dimensions = []
            for dim in ("width", "height"):
                if isinstance(mappings.get(dim), (int, float)) and not isinstance(mappings.get(dim), bool):
                    dimensions.append({
                        "label": dim,
                        "path":  mappings_path + [dim],
                        "value": mappings[dim],
                    })
            out.append({
                "kind":       "preview_url",
                "label":      "preview_url",
                "path":       mappings_path + ["preview_url"],
                "value":      mappings["preview_url"],
                "dimensions": dimensions,
            })


def _collect_deeplink_editables(commands, base_path: list, out: list):
    """Append navigation-route editables found in a ``commands`` block."""
    if not isinstance(commands, dict):
        return
    for cmd_key, actions in commands.items():
        if not isinstance(actions, list):
            continue
        for i, action in enumerate(actions):
            if not isinstance(action, dict) or action.get("id") != "navigation":
                continue
            adata = action.get("data")
            if isinstance(adata, dict) and isinstance(adata.get("route"), str):
                out.append({
                    "kind":  "deeplink",
                    "label": f"{cmd_key} route",
                    "path":  base_path + [cmd_key, i, "data", "route"],
                    "value": adata["route"],
                })


def _collect_preview_images(config) -> list:
    """Extract renderable preview image URLs from a parsed widget config.

    Walks the ``child``/``children`` component tree, scanning each node's
    ``data.bindings[].mappings`` for image URL values. A value qualifies when
    it starts with ``http`` or embeds a ``@{...}`` placeholder AND its key
    looks image-ish (contains ``url``/``image``) — this is the same heuristic
    used to discover the fields during planning, and it avoids pulling in
    unrelated string mappings.

    Returns a list (deduped by raw URL, order preserved) of::

        {"raw": str, "themed": bool, "resolvable": bool,
         "variants": [{"theme": "light"|"dark"|None, "url": str}]}

    ``themed`` URLs (containing ``@{theme}``) expand into light/dark variants
    via ``SDUI_THEME_MAP``. ``resolvable`` is False when a variant still
    contains a ``@{...}`` placeholder (e.g. a second token like
    ``@{base_tier}`` we don't resolve), so the frontend can list it as text
    instead of trying to render a broken image.
    """
    raws = []
    seen = set()

    def is_image_value(key, value) -> bool:
        if not isinstance(value, str) or not value.strip():
            return False
        k = key.lower() if isinstance(key, str) else ""
        looks_url = value.startswith("http") or "@{" in value
        return looks_url and ("url" in k or "image" in k or value.startswith("http"))

    def walk(node):
        if not isinstance(node, dict):
            return
        data = node.get("data") or {}
        for binding in (data.get("bindings") or []):
            if not isinstance(binding, dict):
                continue
            mappings = binding.get("mappings") or {}
            if isinstance(mappings, dict):
                for k, v in mappings.items():
                    if is_image_value(k, v) and v not in seen:
                        seen.add(v)
                        raws.append(v)
        for key in ("child", "children"):
            child = node.get(key)
            if isinstance(child, list):
                for c in child:
                    walk(c)
            elif isinstance(child, dict):
                walk(child)

    walk(config)
    return [_describe_preview_url(raw) for raw in raws]


def _describe_preview_url(raw: str) -> dict:
    """Classify a raw preview URL into themed/plain + resolved variants."""
    if SDUI_THEME_TOKEN in raw:
        variants = [
            {"theme": theme, "url": raw.replace(SDUI_THEME_TOKEN, folder)}
            for theme, folder in SDUI_THEME_MAP.items()
        ]
        resolvable = all("@{" not in v["url"] for v in variants)
        return {"raw": raw, "themed": True, "resolvable": resolvable, "variants": variants}

    resolvable = "@{" not in raw
    return {
        "raw":        raw,
        "themed":     False,
        "resolvable": resolvable,
        "variants":   [{"theme": None, "url": raw}],
    }
