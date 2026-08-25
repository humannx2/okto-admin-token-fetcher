"""Alpha SDUI endpoints: list labelled screens + resolve a screen's slots."""

from flask import Blueprint, jsonify, request

from config import (
    ALPHA_SCREENS,
    SCREEN_TENANTS,
    DEFAULT_SCREEN_STATUS,
    DEFAULT_SCREEN_TENANT_ID,
    MAX_SCREEN_CREATE,
    SCREEN_STATUSES,
    SCREEN_NAME_HINT,
    DEFAULT_WIDGET_STATUS,
    MAX_WIDGET_CREATE,
    WIDGET_STATUSES,
    WIDGET_ROW_FIELDS,
)
from services.sdui import (
    get_screen_detail,
    update_widget,
    mutate_widget_card,
    bulk_create_screens,
    bulk_create_widgets,
    fetch_google_sheet_csv,
    list_earnings_bottomsheet_widgets,
)

alpha_bp = Blueprint("alpha", __name__)


@alpha_bp.route("/api/alpha/screens", methods=["GET"])
def alpha_screens():
    """Return the labelled SDUI screens surfaced under the Alpha tab.

    No cookie required — this is static config the frontend renders into a
    clickable list.
    """
    return jsonify({"screens": ALPHA_SCREENS})


@alpha_bp.route("/api/alpha/create-options", methods=["GET"])
def alpha_create_options():
    """Static options the bulk screen creator renders (tenants, defaults).

    No cookie required — lets the frontend build the tenant dropdown and
    prefill the status/cap without hardcoding them client-side.
    """
    return jsonify({
        "tenants":               SCREEN_TENANTS,
        "default_tenant_id":     DEFAULT_SCREEN_TENANT_ID,
        "default_status":        DEFAULT_SCREEN_STATUS,
        "screen_statuses":       SCREEN_STATUSES,
        "screen_name_hint":      SCREEN_NAME_HINT,
        "max_screens":           MAX_SCREEN_CREATE,
        "default_widget_status": DEFAULT_WIDGET_STATUS,
        "max_widgets":           MAX_WIDGET_CREATE,
        "widget_statuses":       WIDGET_STATUSES,
        "widget_row_fields":     list(WIDGET_ROW_FIELDS),
        "widget_event_time_hint": "22 May, 2:30AM",
    })


@alpha_bp.route("/api/alpha/fetch-sheet", methods=["POST"])
def alpha_fetch_sheet():
    """Fetch a public Google Sheet as CSV (for bulk-widget row population).

    The sheet must be shared as \"Anyone with the link\". Only
    docs.google.com / sheets.google.com hosts are allowed.
    """
    body = request.json or {}
    url = (body.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url is required."}), 400

    csv_text, error, status = fetch_google_sheet_csv(url)
    if error:
        return jsonify({"error": error}), status
    return jsonify({"csv": csv_text})


@alpha_bp.route("/api/alpha/screen-detail", methods=["POST"])
def alpha_screen_detail():
    body = request.json or {}
    screen_id      = (body.get("screen_id") or "").strip()
    session_cookie = (body.get("session_cookie") or "").strip()

    if not screen_id:
        return jsonify({"error": "screen_id is required."}), 400
    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    cookies = {"okto-admin": session_cookie}
    detail, error, status = get_screen_detail(screen_id, cookies)

    if error:
        return jsonify({"error": error}), status

    return jsonify(detail)


@alpha_bp.route("/api/alpha/earnings-widgets", methods=["POST"])
def alpha_earnings_widgets():
    """List custom_earnings_bottomsheet_{market} widgets with bodyImageUrl.

    Requires session cookie. Returns widgets plus ``body_image_path`` for the
    Alpha Update save flow.
    """
    body = request.json or {}
    session_cookie = (body.get("session_cookie") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    cookies = {"okto-admin": session_cookie}
    result, error, status = list_earnings_bottomsheet_widgets(cookies)

    if error:
        return jsonify({"error": error}), status

    return jsonify(result)


@alpha_bp.route("/api/alpha/update-widget", methods=["POST"])
def alpha_update_widget():
    body = request.json or {}
    widget_id      = (body.get("widget_id") or "").strip()
    session_cookie = (body.get("session_cookie") or "").strip()
    raw_edits      = body.get("edits")

    if not widget_id:
        return jsonify({"error": "widget_id is required."}), 400
    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400
    if not isinstance(raw_edits, list):
        return jsonify({"error": "edits must be an array."}), 400

    # Keep only edits with a non-empty string value — an empty box means
    # "leave the existing value unchanged".
    edits = [
        {"path": e.get("path"), "value": e.get("value")}
        for e in raw_edits
        if isinstance(e, dict) and isinstance(e.get("value"), str) and e.get("value").strip() != ""
    ]
    if not edits:
        return jsonify({"error": "Nothing to update — all boxes were empty."}), 400

    cookies = {"okto-admin": session_cookie}
    result, error, status = update_widget(widget_id, edits, cookies)

    if error:
        return jsonify({"error": error}), status

    return jsonify(result)


@alpha_bp.route("/api/alpha/mutate-card", methods=["POST"])
def alpha_mutate_card():
    """Duplicate or discard one card component inside a widget config."""
    body = request.json or {}
    widget_id      = (body.get("widget_id") or "").strip()
    session_cookie = (body.get("session_cookie") or "").strip()
    action         = (body.get("action") or "").strip()
    component_path = body.get("component_path")

    if not widget_id:
        return jsonify({"error": "widget_id is required."}), 400
    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400
    if not isinstance(component_path, list):
        return jsonify({"error": "component_path must be an array."}), 400

    cookies = {"okto-admin": session_cookie}
    result, error, status = mutate_widget_card(
        widget_id, action, component_path, cookies,
    )

    if error:
        return jsonify({"error": error}), status

    return jsonify(result)


@alpha_bp.route("/api/alpha/create-screens", methods=["POST"])
def alpha_create_screens():
    """Bulk-create SDUI screens from names matching us_perps_earn_details_{asset}_bs.

    Config is always DEFAULT_SCREEN_CONFIG with ``asset_name`` substituted into
    the analytics screen_name property — no free-form config is accepted.
    """
    body = request.json or {}
    session_cookie = (body.get("session_cookie") or "").strip()
    names          = body.get("names")
    tenant_id      = (body.get("tenant_id") or "").strip()
    status         = (body.get("status") or "").strip()
    description    = (body.get("description") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400
    if not isinstance(names, list):
        return jsonify({"error": "names must be an array."}), 400

    cookies = {"okto-admin": session_cookie}
    result, error, status_code = bulk_create_screens(
        names, tenant_id, cookies, status=status, description=description,
    )

    if error:
        return jsonify({"error": error}), status_code

    return jsonify(result)


@alpha_bp.route("/api/alpha/create-widgets", methods=["POST"])
def alpha_create_widgets():
    """Bulk-create earnings-bottomsheet widgets from per-row field overrides.

    Each row supplies ticker / imageUrl / eventTime / eventType / bodyImageUrl /
    buttonDeeplink; the shared DEFAULT_WIDGET_CONFIG is stamped underneath.
    ``widget_type`` is always left blank.
    """
    body = request.json or {}
    session_cookie = (body.get("session_cookie") or "").strip()
    rows           = body.get("rows")
    status         = (body.get("status") or "").strip()
    description    = (body.get("description") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400
    if not isinstance(rows, list):
        return jsonify({"error": "rows must be an array."}), 400

    cookies = {"okto-admin": session_cookie}
    result, error, status_code = bulk_create_widgets(
        rows, cookies, status=status, description=description,
    )

    if error:
        return jsonify({"error": error}), status_code

    return jsonify(result)
