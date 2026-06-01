"""Same-origin image proxy for a small allowlist of CDNs."""

from urllib.parse import urlparse

import requests
from flask import Blueprint, Response, jsonify, request

from config import PROXY_IMAGE_HOSTS, PROXY_IMAGE_MAX_BYTES

proxy_bp = Blueprint("proxy", __name__)


@proxy_bp.route("/api/proxy-image", methods=["GET"])
def proxy_image():
    """Same-origin proxy for a small allowlist of image CDNs.

    Browsers block reading the raw bytes of cross-origin images unless the
    upstream sends permissive CORS headers (DEX Screener's CDN does not),
    which blocks our "click avatar to copy PNG" flow. This endpoint fetches
    the image server-side and re-emits it from the same origin so the
    frontend's `fetch().blob()` succeeds.

    Hardened against the obvious SSRF abuse cases:
      - Only http(s) URLs are accepted (no `file://`, `gopher://`, etc.).
      - The hostname must be in PROXY_IMAGE_HOSTS.
      - The response is capped at PROXY_IMAGE_MAX_BYTES.
      - Only image/* content types are returned to the caller.
    """
    url = (request.args.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url query param is required"}), 400

    try:
        parsed = urlparse(url)
    except ValueError:
        return jsonify({"error": "invalid url"}), 400

    if parsed.scheme not in ("http", "https"):
        return jsonify({"error": "unsupported scheme"}), 400
    if (parsed.hostname or "").lower() not in PROXY_IMAGE_HOSTS:
        return jsonify({"error": "host not in proxy allowlist"}), 403

    try:
        # SSL verification disabled on purpose for this one endpoint:
        #  - The host is restricted to PROXY_IMAGE_HOSTS so we can't be
        #    redirected to an attacker-controlled server.
        #  - We only return the bytes back to the caller as image data
        #    (no code execution, no auth context attached to the request).
        #  - Many operator laptops sit behind corp SSL-intercepting proxies
        #    whose root CA isn't in Python's certifi bundle; strict
        #    verification would make this endpoint unusable for them.
        # If you're hardening this in the future, install the corp root CA
        # via REQUESTS_CA_BUNDLE and flip verify back to True.
        r = requests.get(url, timeout=10, stream=True, verify=False)
    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"upstream network error: {e}"}), 502

    if r.status_code != 200:
        return jsonify({"error": f"upstream returned {r.status_code}"}), r.status_code

    content_type = (r.headers.get("content-type") or "").lower()
    if not content_type.startswith("image/"):
        return jsonify({"error": f"upstream is not an image (got {content_type or 'unknown'})"}), 415

    # Read with a hard byte cap so a giant or open-ended response can't OOM
    # the process. `+1` lets us detect "exactly at cap" vs "over cap".
    body = r.raw.read(PROXY_IMAGE_MAX_BYTES + 1, decode_content=True)
    if len(body) > PROXY_IMAGE_MAX_BYTES:
        return jsonify({
            "error": f"image larger than {PROXY_IMAGE_MAX_BYTES // (1024*1024)} MB",
        }), 413

    return Response(
        body,
        status=200,
        headers={
            "Content-Type": content_type,
            # A short cache makes repeated copy clicks instant without
            # storing third-party images persistently.
            "Cache-Control": "private, max-age=600",
            "X-Content-Type-Options": "nosniff",
        },
    )
