"""Homepage SDUI endpoints: list labelled widgets + resolve one for editing."""

from flask import Blueprint, jsonify, request

from config import HOMEPAGE_WIDGETS
from services.sdui import get_widget_detail, update_widget, mutate_widget_card

homepage_bp = Blueprint("homepage", __name__)


@homepage_bp.route("/api/homepage/widgets", methods=["GET"])
def homepage_widgets():
    """Return the labelled SDUI widgets surfaced under the Homepage tab.

    No cookie required — this is static config the frontend renders into a
    clickable list.
    """
    return jsonify({"widgets": HOMEPAGE_WIDGETS})


@homepage_bp.route("/api/homepage/widget-detail", methods=["POST"])
def homepage_widget_detail():
    body = request.json or {}
    widget_id      = (body.get("widget_id") or "").strip()
    session_cookie = (body.get("session_cookie") or "").strip()

    if not widget_id:
        return jsonify({"error": "widget_id is required."}), 400
    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    cookies = {"okto-admin": session_cookie}
    detail, error, status = get_widget_detail(widget_id, cookies)

    if error:
        return jsonify({"error": error}), status

    return jsonify(detail)


@homepage_bp.route("/api/homepage/update-widget", methods=["POST"])
def homepage_update_widget():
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


@homepage_bp.route("/api/homepage/mutate-card", methods=["POST"])
def homepage_mutate_card():
    """Duplicate or discard one card component inside a homepage widget config."""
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
