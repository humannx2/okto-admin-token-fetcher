"""Alpha SDUI endpoints: list labelled screens + resolve a screen's slots."""

from flask import Blueprint, jsonify, request

from config import ALPHA_SCREENS
from services.sdui import get_screen_detail, update_widget

alpha_bp = Blueprint("alpha", __name__)


@alpha_bp.route("/api/alpha/screens", methods=["GET"])
def alpha_screens():
    """Return the labelled SDUI screens surfaced under the Alpha tab.

    No cookie required — this is static config the frontend renders into a
    clickable list.
    """
    return jsonify({"screens": ALPHA_SCREENS})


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
