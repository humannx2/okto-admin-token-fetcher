"""Alpha SDUI endpoints: list labelled screens + resolve a screen's slots."""

from flask import Blueprint, jsonify, request

from config import ALPHA_SCREENS
from services.sdui import get_screen_detail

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
