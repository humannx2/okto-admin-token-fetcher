"""SDUI screen orchestration: resolve a screen into slots + widgets.

Mirrors the ``services/token_lookup.py`` contract — every entrypoint returns
``(data, error_message, http_status)`` with exactly one of ``data`` /
``error_message`` populated, so route handlers stay thin.
"""

import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor

import requests

from clients.okto import (
    fetch_csrf_token,
    get_screen_slots,
    get_all_widgets,
    get_widget_record,
    save_widget_record,
    create_screen,
    create_widget,
)
from config import (
    SDUI_THEME_MAP,
    SDUI_THEME_TOKEN,
    DEFAULT_SCREEN_STATUS,
    MAX_SCREEN_CREATE,
    SCREEN_CREATE_WORKERS,
    DEFAULT_SCREEN_CONFIG,
    SCREEN_NAME_RE,
    DEFAULT_WIDGET_STATUS,
    MAX_WIDGET_CREATE,
    DEFAULT_WIDGET_CONFIG,
    WIDGET_ROW_FIELDS,
    WIDGET_EVENT_TIME_RE,
    WIDGET_NAME_PREFIX,
    WIDGET_DEEPLINK_TEMPLATE,
    BODY_IMAGE_URL_PATH,
)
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


def get_widget_detail(widget_id: str, cookies: dict):
    """Fetch one widget record and normalise it for the Homepage editor.

    Same editables / preview_images shape as widgets nested under
    ``get_screen_detail``, but loaded directly via the AdminJS widget edit
    endpoint (no screen → slots join).

    Returns ``(detail, error, status)``. ``detail`` is shaped as::

        {"widget_id": "<uuid>", "widget": {id, name, ..., config,
         preview_images, editables}}
    """
    widget_id = (widget_id or "").strip()
    if not widget_id:
        return None, "widget_id is required.", 400

    record, error, status = _fetch_json(lambda: get_widget_record(widget_id, cookies))
    if error:
        return None, error, status

    params = (record.get("record") or {}).get("params") or {}
    if not params:
        return None, "Widget record returned no params.", 502

    widget = _normalise_widget({
        "id":          params.get("id") or widget_id,
        "name":        params.get("name"),
        "description": params.get("description"),
        "status":      params.get("status"),
        "widget_type": params.get("widget_type"),
        "config":      params.get("config"),
    })
    return {"widget_id": widget_id, "widget": widget}, None, 200


def list_earnings_bottomsheet_widgets(cookies: dict):
    """List widgets named ``custom_earnings_bottomsheet_{market}`` with bodyImageUrl.

    Filters the full SDUI catalog by ``WIDGET_NAME_PREFIX``, parses each
    widget's config, and returns the current ``bodyImageUrl`` plus the JSON
    path the frontend should send back on save.

    Returns ``(result, error, status)`` where ``result`` is::

        {"widgets": [{"id", "name", "market_name", "status", "bodyImageUrl"}],
         "body_image_path": BODY_IMAGE_URL_PATH,
         "count": N}
    """
    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return None, "Could not obtain CSRF token; please re-login to the Okto admin and retry.", 502

    widgets, error, status = _fetch_json(
        lambda: get_all_widgets(cookies, csrf_token)
    )
    if error:
        return None, error, status

    rows = []
    for w in (widgets.get("result") or []):
        name = (w.get("name") or "").strip()
        if not name.startswith(WIDGET_NAME_PREFIX):
            continue

        raw_config = w.get("config")
        config = raw_config
        if isinstance(raw_config, str) and raw_config.strip():
            try:
                config = json.loads(raw_config)
            except ValueError:
                config = None

        body_url = _get_at_path(config, BODY_IMAGE_URL_PATH)
        if body_url is None:
            body_url = ""
        elif not isinstance(body_url, str):
            body_url = str(body_url)

        rows.append({
            "id":           w.get("id"),
            "name":         name,
            "market_name":  name[len(WIDGET_NAME_PREFIX):],
            "status":       w.get("status"),
            "bodyImageUrl": body_url,
        })

    rows.sort(key=lambda r: (r.get("market_name") or "").lower())
    return {
        "widgets": rows,
        "body_image_path": list(BODY_IMAGE_URL_PATH),
        "count": len(rows),
    }, None, 200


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


def mutate_widget_card(widget_id: str, action: str, component_path: list, cookies: dict):
    """Duplicate or discard one card component inside a widget's config.

    ``component_path`` locates the card node (e.g. ``["children", 2]``). The
    parent of the final index must be a list — only that list entry is
    cloned or removed; every other sibling stays untouched.

    ``action`` is ``"duplicate"`` (insert a deep copy immediately after the
    source) or ``"discard"`` (remove the entry).

    Returns ``(result, error, status)``. ``result`` =
    ``{"widget_id", "action", "component_path", "index"}``.
    """
    widget_id = (widget_id or "").strip()
    action = (action or "").strip().lower()
    if not widget_id:
        return None, "widget_id is required.", 400
    if action not in ("duplicate", "discard"):
        return None, "action must be 'duplicate' or 'discard'.", 400
    if not isinstance(component_path, list) or not component_path:
        return None, "component_path must be a non-empty array.", 400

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

    ok, err = _mutate_list_entry(config, component_path, action)
    if not ok:
        return None, err, 409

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

    rec_errors = (saved.get("record") or {}).get("errors") or {}
    notice = saved.get("notice") or {}
    if rec_errors:
        first = next(iter(rec_errors.values()), {})
        msg = first.get("message") if isinstance(first, dict) else str(first)
        return None, f"Save rejected: {msg or 'validation error'}", 422
    if notice.get("type") == "error":
        return None, f"Save rejected: {notice.get('message') or 'unknown error'}", 422

    index = component_path[-1]
    return {
        "widget_id":      widget_id,
        "action":         action,
        "component_path": component_path,
        "index":          index,
    }, None, 200


def _mutate_list_entry(config, component_path: list, action: str):
    """Clone or remove the list entry at ``component_path``.

    Returns ``(ok, error_message)``. Requires the final path step to be an
    int indexing a list — that is the card slot being mutated.
    """
    last = component_path[-1]
    if not isinstance(last, int):
        return False, "Card path must end at a list index (cannot mutate a singleton child)."

    parent = _get_at_path(config, component_path[:-1])
    # Root-level list configs use an empty parent path.
    if component_path[:-1] == []:
        parent = config
    if not isinstance(parent, list):
        return False, "Card parent is not a list; refusing to mutate."
    if last < 0 or last >= len(parent):
        return False, "Card index is out of range (refresh and retry)."

    if action == "duplicate":
        parent.insert(last + 1, copy.deepcopy(parent[last]))
    else:  # discard
        parent.pop(last)

    # Top Story (and similar) cards tag analytics with 1-based banner_position.
    # Keep those in sync with list order after insert/remove so a Duplicate
    # does not leave two cards claiming the same position.
    _renumber_banner_positions(parent)
    return True, None


def _renumber_banner_positions(cards: list) -> None:
    """Rewrite ``banner_position`` on each card to match its 1-based index.

    No-op for cards that do not carry the property (e.g. On the Radar).
    """
    if not isinstance(cards, list):
        return
    for i, card in enumerate(cards):
        if not isinstance(card, dict):
            continue
        data = card.get("data")
        if not isinstance(data, dict):
            continue
        commands = data.get("commands")
        if not isinstance(commands, dict):
            continue
        position = i + 1
        for actions in commands.values():
            if not isinstance(actions, list):
                continue
            for action in actions:
                if not isinstance(action, dict) or action.get("id") != "analytics":
                    continue
                adata = action.get("data")
                if not isinstance(adata, dict):
                    continue
                props = adata.get("properties")
                if isinstance(props, dict) and "banner_position" in props:
                    props["banner_position"] = position


def bulk_create_screens(names, tenant_id, cookies,
                        status: str = "", description: str = ""):
    """Create one SDUI screen per name using DEFAULT_SCREEN_CONFIG.

    Each name must match ``us_perps_earn_details_{asset_name}_bs``. The
    extracted ``asset_name`` is substituted into the analytics
    ``properties.screen_name`` (``earn_details_{asset_name}_bs``). Names are
    trimmed, blanks dropped, and duplicates removed (order preserved).

    Returns ``(result, error, status)``. ``result`` is::

        {"rows": [{"name", "ok", "id", "error", "status"}],
         "count", "ok_count", "error_count"}
    """
    prepared, prep_err = _prepare_screen_rows(names)
    if prep_err:
        return None, prep_err, 400

    tenant_id = (tenant_id or "").strip()
    if not tenant_id:
        return None, "A tenant is required to create screens.", 400

    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return None, "Could not obtain CSRF token; please re-login to the Okto admin and retry.", 502

    shared = {
        "description": description or "",
        "status":      status or DEFAULT_SCREEN_STATUS,
        "tenantId":    tenant_id,
    }

    def create_one(item):
        fields = {"name": item["name"], "config": item["config"], **shared}
        return _create_row(item["name"], lambda: create_screen(fields, cookies, csrf_token))

    with ThreadPoolExecutor(max_workers=SCREEN_CREATE_WORKERS) as pool:
        rows = list(pool.map(create_one, prepared))

    ok_count = sum(1 for r in rows if r["ok"])
    return {
        "rows":        rows,
        "count":       len(rows),
        "ok_count":    ok_count,
        "error_count": len(rows) - ok_count,
    }, None, 200


def _prepare_screen_rows(names):
    """Validate screen names and stamp each into a full config JSON string.

    Returns ``(prepared, error)`` where ``prepared`` is
    ``[{"name", "config", "asset_name"}, ...]``.
    """
    names = _normalise_names(names)
    if not names:
        return None, "No screen names provided."
    if len(names) > MAX_SCREEN_CREATE:
        return None, f"Too many screens ({len(names)}); cap is {MAX_SCREEN_CREATE}."

    prepared = []
    for name in names:
        m = SCREEN_NAME_RE.match(name)
        if not m:
            return None, (
                f"Invalid screen name '{name}'. Expected "
                f"us_perps_earn_details_{{asset_name}}_bs "
                f"(e.g. us_perps_earn_details_hyundai_bs)."
            )
        asset_name = m.group(1)
        if not asset_name:
            return None, f"Invalid screen name '{name}': empty asset_name."
        config = _build_screen_config(asset_name)
        prepared.append({
            "name":       name,
            "asset_name": asset_name,
            "config":     json.dumps(config, ensure_ascii=False),
        })
    return prepared, None


def _build_screen_config(asset_name: str) -> dict:
    """Deep-copy DEFAULT_SCREEN_CONFIG and substitute ``{asset_name}``."""
    config = json.loads(json.dumps(DEFAULT_SCREEN_CONFIG))
    try:
        props = config["data"]["commands"]["on_section_viewed"][0]["data"]["properties"]
        props["screen_name"] = f"earn_details_{asset_name}_bs"
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError("DEFAULT_SCREEN_CONFIG is missing the expected analytics path") from e
    return config


def bulk_create_widgets(rows, cookies, status: str = "", description: str = ""):
    """Create one SDUI widget per row, each with the earnings-bottomsheet config.

    ``rows`` is a list of dicts carrying the per-widget overrides
    (``ticker``, ``imageUrl``, ``eventTime``, ``eventType``, ``bodyImageUrl``;
    ``buttonDeeplink`` is derived server-side from the ticker). The widget
    ``name`` is ``custom_earnings_bottomsheet_{TICKER}``. Every other config
    key comes from ``DEFAULT_WIDGET_CONFIG``. ``widget_type`` is left blank.

    Returns ``(result, error, status)`` with the same shape as
    ``bulk_create_screens``.
    """
    prepared, prep_err = _prepare_widget_rows(rows)
    if prep_err:
        return None, prep_err, 400

    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return None, "Could not obtain CSRF token; please re-login to the Okto admin and retry.", 502

    shared = {
        "description": description or "",
        "status":      status or DEFAULT_WIDGET_STATUS,
        "widget_type": "",
    }

    def create_one(item):
        fields = {
            "name":   item["name"],
            "config": item["config"],
            **shared,
        }
        return _create_row(item["name"], lambda: create_widget(fields, cookies, csrf_token))

    with ThreadPoolExecutor(max_workers=SCREEN_CREATE_WORKERS) as pool:
        result_rows = list(pool.map(create_one, prepared))

    ok_count = sum(1 for r in result_rows if r["ok"])
    return {
        "rows":        result_rows,
        "count":       len(result_rows),
        "ok_count":    ok_count,
        "error_count": len(result_rows) - ok_count,
    }, None, 200


def _prepare_widget_rows(rows):
    """Validate rows and stamp each into a full config JSON string.

    Returns ``(prepared, error)`` where ``prepared`` is
    ``[{"name", "config"}, ...]``.
    """
    if not isinstance(rows, list) or not rows:
        return None, "No widget rows provided."
    if len(rows) > MAX_WIDGET_CREATE:
        return None, f"Too many widgets ({len(rows)}); cap is {MAX_WIDGET_CREATE}."

    prepared, seen = [], set()
    for i, raw in enumerate(rows):
        if not isinstance(raw, dict):
            return None, f"Row {i + 1} must be an object."

        values = {}
        for key in WIDGET_ROW_FIELDS:
            val = raw.get(key, "")
            if val is None:
                val = ""
            if not isinstance(val, str):
                return None, f"Row {i + 1}: {key} must be a string."
            values[key] = val.strip()

        if not values["ticker"]:
            return None, f"Row {i + 1}: ticker is required."

        market_ticker = values["ticker"].upper()
        values["ticker"] = market_ticker
        values["buttonDeeplink"] = WIDGET_DEEPLINK_TEMPLATE.format(market_ticker=market_ticker)
        widget_name = f"{WIDGET_NAME_PREFIX}{market_ticker}"

        if market_ticker in seen:
            return None, f"Duplicate ticker '{market_ticker}' — each widget name must be unique."
        seen.add(market_ticker)

        if not values["eventTime"]:
            return None, f"Row {i + 1} ({market_ticker}): eventTime is required."
        if not WIDGET_EVENT_TIME_RE.match(values["eventTime"]):
            return None, (
                f"Row {i + 1} ({market_ticker}): eventTime must look like "
                f"'22 May, 2:30AM' (got '{values['eventTime']}')."
            )

        for key in ("imageUrl", "eventType", "bodyImageUrl"):
            if not values[key]:
                return None, f"Row {i + 1} ({market_ticker}): {key} is required."

        config = _build_widget_config(values)
        prepared.append({
            "name":   widget_name,
            "config": json.dumps(config, ensure_ascii=False),
        })

    return prepared, None


def _build_widget_config(values: dict) -> dict:
    """Deep-copy DEFAULT_WIDGET_CONFIG and apply the per-row field overrides."""
    config = json.loads(json.dumps(DEFAULT_WIDGET_CONFIG))
    try:
        block = config["data"]["bindings"][0]["mappings"]["custom_earnings_bottomsheet_config"]
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError("DEFAULT_WIDGET_CONFIG is missing the expected mappings path") from e
    for key in WIDGET_ROW_FIELDS:
        block[key] = values[key]
    return config


_GOOGLE_SHEET_HOSTS = {"docs.google.com", "sheets.google.com"}
_GOOGLE_SHEET_ID_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")


def fetch_google_sheet_csv(url: str):
    """Download a public Google Sheet as CSV text.

    Returns ``(csv_text, error, status)``. Only ``docs.google.com`` /
    ``sheets.google.com`` hosts are accepted (SSRF guard). The sheet must be
    shared as \"Anyone with the link can view\".
    """
    from urllib.parse import urlparse, parse_qs, urlunparse, urlencode

    url = (url or "").strip()
    if not url:
        return None, "url is required.", 400

    try:
        parsed = urlparse(url)
    except ValueError:
        return None, "Invalid URL.", 400

    if parsed.scheme not in ("http", "https"):
        return None, "URL must be http(s).", 400
    host = (parsed.hostname or "").lower()
    if host not in _GOOGLE_SHEET_HOSTS:
        return None, "Only Google Sheets links (docs.google.com) are allowed.", 400

    m = _GOOGLE_SHEET_ID_RE.search(parsed.path or "")
    if not m:
        return None, "Could not find a spreadsheet id in that URL.", 400
    sheet_id = m.group(1)

    qs = parse_qs(parsed.query or "")
    # Prefer explicit ?gid=…, then the #gid= fragment Google Sheets puts in edit URLs.
    gid = (qs.get("gid") or [None])[0]
    if gid is None and parsed.fragment:
        if parsed.fragment.startswith("gid="):
            gid = parsed.fragment.split("=", 1)[1].split("&")[0]
        elif "gid=" in parsed.fragment:
            gid = parse_qs(parsed.fragment).get("gid", [None])[0]

    export_qs = {"format": "csv"}
    if gid is not None:
        export_qs["gid"] = str(gid)
    export_url = urlunparse((
        "https", "docs.google.com",
        f"/spreadsheets/d/{sheet_id}/export",
        "", urlencode(export_qs), "",
    ))

    try:
        resp = requests.get(export_url, timeout=30, allow_redirects=True)
    except requests.exceptions.RequestException as e:
        return None, f"Network error fetching sheet: {str(e)}", 502

    # Google serves an HTML login/consent page when the sheet isn't public.
    ct = (resp.headers.get("Content-Type") or "").lower()
    if resp.status_code != 200:
        return None, f"Google returned {resp.status_code}. Is the sheet shared as 'Anyone with the link'?", resp.status_code
    if "text/html" in ct or (resp.text or "").lstrip().lower().startswith("<!doctype"):
        return None, "Sheet is not publicly readable. Share it as 'Anyone with the link can view', or download CSV and upload the file.", 403

    text = resp.text or ""
    if not text.strip():
        return None, "Sheet export was empty.", 502
    return text, None, 200


def _normalise_names(names) -> list:
    """Trim, drop blanks, and dedupe screen names while preserving order."""
    if not isinstance(names, list):
        return []
    seen, out = set(), []
    for n in names:
        if not isinstance(n, str):
            continue
        name = n.strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _normalise_config(config):
    """Coerce a dict/list or JSON string into a compact JSON string.

    Returns ``(config_str, error)``. A dict/list is serialised directly; a
    string is validated by round-tripping through ``json.loads`` so we never
    POST a malformed ``config`` blob that the mobile clients can't parse.
    """
    if isinstance(config, (dict, list)):
        return json.dumps(config, ensure_ascii=False), None
    if isinstance(config, str):
        text = config.strip()
        if not text:
            return None, "Config JSON is required."
        try:
            parsed = json.loads(text)
        except ValueError as e:
            return None, f"Config is not valid JSON: {str(e)}"
        return json.dumps(parsed, ensure_ascii=False), None
    return None, "Config must be a JSON object/array or a JSON string."


def _create_row(name: str, call):
    """Run one create call and shape it into a per-name result row."""
    try:
        resp = call()
    except requests.exceptions.RequestException as e:
        return {"name": name, "ok": False, "id": None,
                "error": f"Network error: {str(e)}", "status": 502}

    if resp.status_code == 401 or looks_like_login_page(resp):
        return {"name": name, "ok": False, "id": None,
                "error": "Session expired. Please update your cookie.", "status": 401}

    if resp.status_code not in (200, 201):
        return {"name": name, "ok": False, "id": None,
                "error": f"Upstream returned {resp.status_code}", "status": resp.status_code}

    try:
        data = resp.json()
    except ValueError:
        return {"name": name, "ok": False, "id": None,
                "error": "Upstream returned a non-JSON response.", "status": 502}

    record = data.get("record") or {}
    base_error = record.get("baseError") or {}
    errors = record.get("errors") or {}
    notice = data.get("notice") or {}

    # AdminJS spreads the failure across three places; prefer the most
    # descriptive. `baseError.message` carries the real upstream validation
    # detail (e.g. widget config-vs-template mismatches); `errors` is often
    # just a generic per-field "Invalid".
    base_msg = base_error.get("message") if isinstance(base_error, dict) else None
    if base_msg or errors or notice.get("type") == "error":
        if base_msg:
            msg = base_msg
        elif errors:
            first = next(iter(errors.values()), {})
            msg = first.get("message") if isinstance(first, dict) else str(first)
        else:
            msg = notice.get("message")
        return {"name": name, "ok": False, "id": None,
                "error": f"Rejected: {_one_line(msg) or 'validation error'}", "status": 422}

    return {"name": name, "ok": True,
            "id": _extract_new_id(record.get("params")),
            "error": None, "status": 200}


def _one_line(msg, cap: int = 300) -> str:
    """Collapse a multi-line upstream error into a single capped line."""
    if not msg:
        return ""
    text = " ".join(str(msg).split())
    return text if len(text) <= cap else text[:cap - 1] + "…"


def _extract_new_id(params):
    """Pull the freshly-created screen id out of an AdminJS create response.

    On create, AdminJS returns the new id spread across numeric string keys
    (``{"0": "c", "1": "2", ...}``) rather than a single ``id`` field, so we
    reassemble it. Falls back to a plain ``id`` field if one is present.
    """
    if not isinstance(params, dict):
        return None
    direct = params.get("id")
    if isinstance(direct, str) and direct.strip():
        return direct
    chars, i = [], 0
    while str(i) in params:
        chars.append(str(params[str(i)]))
        i += 1
    joined = "".join(chars).strip()
    return joined or None


def _get_at_path(config, path: list):
    """Read the value at ``path`` within ``config``, or ``None`` if missing."""
    if not isinstance(config, (dict, list)) or not path:
        return None
    node = config
    for step in path:
        if isinstance(step, int) and isinstance(node, list):
            if step < 0 or step >= len(node):
                return None
            node = node[step]
        elif isinstance(step, str) and isinstance(node, dict) and step in node:
            node = node[step]
        else:
            return None
    return node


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
