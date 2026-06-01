"""Image upload orchestration: per-theme upload + parallel fan-out."""

from concurrent.futures import ThreadPoolExecutor

import requests

from clients.okto import post_onboard_image
from config import IMAGE_TYPE_DARK, IMAGE_TYPE_LIGHT
from http_utils import looks_like_login_page


def upload_single_image(theme: str, base_name: str, file_bytes: bytes,
                        cookies: dict, csrf_token: str):
    """Upload one PNG to the OnBoard image-upload endpoint.

    Returns ``(url, error_message, http_status)``. The Okto admin response is
    shaped like ``{"data": "<hosted_url>"}``; we prefer that, falling back to
    a deterministic synthesis ``https://images.okto.tech/<image-type>/<file>``.
    """
    image_type = IMAGE_TYPE_LIGHT if theme == "light" else IMAGE_TYPE_DARK
    filename   = f"{base_name}.png"

    try:
        resp = post_onboard_image(filename, file_bytes, image_type, cookies, csrf_token)
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {e}", 502

    if resp.status_code != 200:
        snippet = (resp.text or "").strip()[:200]
        msg = f"Upstream returned {resp.status_code}"
        if snippet:
            msg += f": {snippet}"
        return None, msg, resp.status_code

    # Same expired-cookie quirk as `lookup_single_token`: 200 + login HTML
    # masquerades as success. Without this check we'd swallow the parse
    # failure below and return a *synthesised* /api/pages/OnBoard URL
    # for an image that never actually uploaded — far worse than a clean
    # error here.
    if looks_like_login_page(resp):
        return None, "Session expired. Please update your cookie.", 401

    url = _extract_uploaded_url(resp)
    return url or f"https://images.okto.tech/{image_type}/{filename}", None, 200


def _extract_uploaded_url(resp):
    """Try a few likely response shapes; fall back to deterministic URL."""
    try:
        data = resp.json()
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    for key in ("data", "url", "location"):
        v = data.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    inner = data.get("data")
    if isinstance(inner, dict):
        v = inner.get("url") or inner.get("location")
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def upload_light_dark_pair(base_name: str, payloads: dict, cookies: dict,
                          csrf_token: str) -> dict:
    """Run the light + dark uploads in parallel; return per-theme results."""
    def run(theme):
        url, err, status = upload_single_image(
            theme, base_name, payloads[theme], cookies, csrf_token,
        )
        return theme, url, err, status

    results = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for theme, url, err, status in pool.map(run, ("light", "dark")):
            results[theme] = {
                "ok": err is None and bool(url),
                "url": url,
                "error": err,
                "status": status,
            }
    return results
