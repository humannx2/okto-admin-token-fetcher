"""Token-image upload endpoint (multipart light + dark PNGs)."""

from flask import Blueprint, jsonify, request

from clients.okto import fetch_csrf_token
from config import BASE_NAME_RE, MAX_IMAGE_BYTES
from services.image_upload import upload_light_dark_pair

images_bp = Blueprint("images", __name__)


@images_bp.route("/api/upload-token-image", methods=["POST"])
def upload_token_image():
    # Multipart, not JSON.
    session_cookie = (request.form.get("session_cookie") or "").strip()
    base_name      = (request.form.get("base_name") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    # Normalise base name: strip a trailing .png so users can paste a filename.
    if base_name.lower().endswith(".png"):
        base_name = base_name[:-4]
    if not base_name or not BASE_NAME_RE.match(base_name):
        return jsonify({
            "error": "Invalid base name. Use letters, digits, dot, dash, underscore (max 80 chars).",
        }), 400

    light = request.files.get("light")
    dark  = request.files.get("dark")
    if not light or not dark:
        return jsonify({"error": "Both 'light' and 'dark' image files are required."}), 400

    payloads, error_response = _read_image_payloads([("light", light), ("dark", dark)])
    if error_response is not None:
        return error_response

    cookies = {"okto-admin": session_cookie}

    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return jsonify({
            "error": "Could not obtain CSRF token; please re-login to the Okto admin and retry.",
        }), 502

    results = upload_light_dark_pair(base_name, payloads, cookies, csrf_token)

    return jsonify({
        "base_name": base_name,
        "light": results["light"],
        "dark":  results["dark"],
    })


def _read_image_payloads(files_and_themes):
    """Validate mimetype/size of each file; return (payloads, error_response).

    On success ``error_response`` is ``None`` and ``payloads`` is
    ``{theme: bytes}``. On failure ``payloads`` is ``None`` and
    ``error_response`` is a Flask ``(json, status)`` tuple ready to return.
    """
    payloads = {}
    for theme, fs in files_and_themes:
        mime = (fs.mimetype or "").lower()
        if not (mime.startswith("image/") or mime == "application/octet-stream"):
            return None, (jsonify({"error": f"{theme.capitalize()} file is not an image (got {mime or 'unknown'})."}), 400)
        blob = fs.read()
        if not blob:
            return None, (jsonify({"error": f"{theme.capitalize()} file is empty."}), 400)
        if len(blob) > MAX_IMAGE_BYTES:
            mb = MAX_IMAGE_BYTES // (1024 * 1024)
            return None, (jsonify({"error": f"{theme.capitalize()} file is larger than {mb} MB."}), 400)
        payloads[theme] = blob
    return payloads, None
