"""Alpha SDUI endpoints: list labelled screens + resolve a screen's slots."""

from flask import Blueprint, jsonify, request

from config import (
    ALPHA_SCREENS,
    SCREEN_TENANTS,
    DEFAULT_SCREEN_STATUS,
    DEFAULT_SCREEN_TENANT_ID,
    MAX_SCREEN_CREATE,
    SCREEN_STATUSES,
    DEFAULT_WIDGET_STATUS,
    MAX_WIDGET_CREATE,
    WIDGET_STATUSES,
    WIDGET_ROW_FIELDS,
)
from services.sdui import (
    get_screen_detail,
    update_widget,
    bulk_create_screens,
    bulk_create_widgets,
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
        "max_screens":           MAX_SCREEN_CREATE,
        "default_widget_status": DEFAULT_WIDGET_STATUS,
        "max_widgets":           MAX_WIDGET_CREATE,
        "widget_statuses":       WIDGET_STATUSES,
        "widget_row_fields":     list(WIDGET_ROW_FIELDS),
        "widget_event_time_hint": "22 May, 2:30AM",
    })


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


@alpha_bp.route("/api/alpha/create-screens", methods=["POST"])
def alpha_create_screens():
    """Bulk-create SDUI screens: one screen per name, sharing one config JSON."""
    body = request.json or {}
    session_cookie = (body.get("session_cookie") or "").strip()
    names          = body.get("names")
    config         = body.get("config")
    tenant_id      = (body.get("tenant_id") or "").strip()
    status         = (body.get("status") or "").strip()
    description    = (body.get("description") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400
    if not isinstance(names, list):
        return jsonify({"error": "names must be an array."}), 400

    cookies = {"okto-admin": session_cookie}
    result, error, status_code = bulk_create_screens(
        names, config, tenant_id, cookies, status=status, description=description,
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
