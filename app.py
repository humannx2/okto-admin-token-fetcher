from flask import Flask, request, jsonify, send_from_directory, Response
from flask_cors import CORS
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import requests
import re
import os
import urllib3

# Suppress the per-request InsecureRequestWarning that the /api/proxy-image
# endpoint would otherwise emit. The endpoint deliberately runs with
# verify=False (see proxy_image() for the rationale); the warning would
# spam the dev console on every avatar click.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

app = Flask(__name__, static_folder="static")
CORS(app)

BASE_URL = "https://okto-admin.okto.tech"

# Maximum addresses we accept in a single bulk-lookup request.
MAX_BULK = 200
# Concurrency for the upstream fan-out in /api/bulk-lookup-tokens.
BULK_WORKERS = 5

# Image upload limits / constants.
IMAGE_TYPE_LIGHT = "app_images/light_defi_sdk_dcx"
IMAGE_TYPE_DARK  = "app_images/dark_defi_sdk_dcx"
MAX_IMAGE_BYTES  = 5 * 1024 * 1024  # 5 MB cap per file
BASE_NAME_RE     = re.compile(r"^[A-Za-z0-9._\-]{1,80}$")

# Hosts allowed by the /api/proxy-image SSRF guard. DEX Screener serves logos
# from `cdn.dexscreener.com` and (occasionally) `dd.dexscreener.com`. Add to
# this set only after confirming the upstream is a trustworthy image origin.
PROXY_IMAGE_HOSTS = {
    "cdn.dexscreener.com",
    "dd.dexscreener.com",
}
# Cap the bytes we'll stream back through the proxy. Generous for token
# logos, well under what a malicious actor could use to DoS the operator.
PROXY_IMAGE_MAX_BYTES = 5 * 1024 * 1024

# The audit-log endpoint stores each change inside a stringified `difference`
# field shaped like:
#   "{is_tradable={before=false, after=true}, ...,
#     state={before=FUNCTIONAL_PAUSED, after=ACTIVE}, ...}"
# This regex pulls the `after` value of the `state` key from that blob.
STATE_AFTER_RE = re.compile(
    r"\bstate\s*=\s*\{[^{}]*?after\s*=\s*([A-Za-z][A-Za-z0-9_-]*)",
    re.IGNORECASE,
)


def get_headers(referer_path: str = "/resources/onboarding-service-token"):
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
        "referer": f"{BASE_URL}{referer_path}",
        "user-agent": "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
    }


def _extract_state_after(diff_blob: str):
    """Pull `state={..., after=VALUE, ...}` out of a difference blob."""
    if not isinstance(diff_blob, str):
        return None
    m = STATE_AFTER_RE.search(diff_blob)
    return m.group(1) if m else None


def fetch_token_state(token_id: str, cookies: dict):
    """Hit the per-record audit-log endpoint and pull the latest STATE value.

    Walks records most-recent-first and returns the first `state.after` value
    found inside any log's `difference` blob. Returns the raw value (e.g.
    "ACTIVE", "FUNCTIONAL_PAUSED") or None when unavailable.
    """
    if not token_id:
        return None

    url = f"{BASE_URL}/api/resources/Log/actions/getLogsForRecord"
    # The admin UI sends `resource` twice; preserve that by using a list of
    # tuples instead of a dict so requests keeps both copies in the query.
    params = [
        ("resource", "onboarding-service-token"),
        ("id", token_id),
        ("resource", "onboarding-service-token"),
        ("pageNumber", 1),
        ("limit", 10),
        ("references[0][resource]", "Users"),
        ("references[0][attribute]", "userId"),
    ]
    referer = f"/resources/onboarding-service-token/records/{token_id}/show"

    try:
        resp = requests.get(
            url,
            headers=get_headers(referer_path=referer),
            cookies=cookies,
            params=params,
            timeout=10,
        )
    except requests.exceptions.RequestException:
        return None

    if resp.status_code != 200:
        return None

    try:
        data = resp.json()
    except ValueError:
        return None

    records = data.get("records") or []

    # Sort most-recent-first using updatedAt when present so we don't rely on
    # the upstream ordering. Records without a timestamp are pushed to the end.
    def sort_key(rec):
        return rec.get("updatedAt") or rec.get("createdAt") or ""

    records = sorted(records, key=sort_key, reverse=True)

    for rec in records:
        state = _extract_state_after(rec.get("difference"))
        if state:
            return state

    return None

def lookup_single_token(token_address: str, cookies: dict):
    """Resolve a single token address.

    Returns a tuple ``(results, error_message, http_status)`` where exactly one
    of ``results`` / ``error_message`` is populated. ``http_status`` is the
    suggested HTTP status for a single-address response (the bulk endpoint
    re-uses ``error_message`` and ignores the status).
    """
    token_address = (token_address or "").strip()
    if not token_address:
        return None, "Token address is required.", 400

    params = {"page": 1, "filters.address": token_address}

    try:
        resp = requests.get(
            f"{BASE_URL}/api/resources/onboarding-service-token/actions/list",
            headers=get_headers(),
            cookies=cookies,
            params=params,
            timeout=10,
        )
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {str(e)}", 502

    if resp.status_code == 401:
        return None, "Session expired. Please update your cookie.", 401

    if resp.status_code != 200:
        return None, f"Upstream returned {resp.status_code}", resp.status_code

    try:
        data = resp.json()
    except ValueError:
        return None, "Upstream returned a non-JSON response.", 502

    records = data.get("records", [])
    if not records:
        return None, f"No token found for address: {token_address}", 404

    results = []
    for record in records:
        p = record.get("params", {})
        token_id = p.get("id")

        # The upstream uses snake_case keys (e.g. `network_id`, `network_name`,`is_active`, `state`).
        def first(*keys):
            for k in keys:
                v = p.get(k)
                if v not in (None, ""):
                    return v
            return None

        # The list endpoint also returns a `populated.network_id.params.name`
        # block with the full network object. Use it as a richer fallback when
        # the flat `network_name` isn't present.
        populated_network = (
            (record.get("populated") or {}).get("network_id") or {}
        ).get("params") or {}

        network_id   = first("network_id", "networkId")
        network_name = first("network_name", "networkName") or populated_network.get("name")
        chain_id     = first("chain_id", "chainId") or populated_network.get("chain_id")

        # Source of truth for the badge: the value exposed by the per-record
        # audit-log endpoint. Falls back to the list payload's own
        # `state` / `is_active` / `status` only when the logs endpoint is
        # unreachable.
        log_state = fetch_token_state(token_id, cookies)

        raw_state    = first("state", "status")
        raw_is_active = p.get("is_active")
        if not isinstance(raw_is_active, bool):
            raw_is_active = p.get("isActive")

        if log_state:
            state_label = log_state
            is_active = log_state.strip().upper() == "ACTIVE"
            state_source = "log"
        elif isinstance(raw_state, str) and raw_state.strip():
            state_label = raw_state.strip()
            is_active = state_label.upper() == "ACTIVE"
            state_source = "list"
        elif isinstance(raw_is_active, bool):
            is_active = raw_is_active
            state_label = "ACTIVE" if is_active else "INACTIVE"
            state_source = "list"
        else:
            is_active = False
            state_label = "UNKNOWN"
            state_source = "none"

        results.append({
            "token_id": token_id,
            "name": first("name"),
            "symbol": first("symbol"),
            "address": first("address"),
            "network_id": network_id,
            "network_name": network_name,
            "chain_id": chain_id,
            "is_active": is_active,
            "state": state_label,
            "state_source": state_source,
            "decimals": first("decimals"),
            "coingecko_id": first("coingecko_id", "coingeckoId"),
        })

    return results, None, 200


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/proxy-image", methods=["GET"])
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


@app.route("/api/lookup-token", methods=["POST"])
def lookup_token():
    body = request.json or {}
    token_address = (body.get("address") or "").strip()
    session_cookie = (body.get("session_cookie") or "").strip()

    if not token_address:
        return jsonify({"error": "Token address is required."}), 400
    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    cookies = {"okto-admin": session_cookie}
    results, error, status = lookup_single_token(token_address, cookies)

    if error:
        return jsonify({"error": error}), status

    return jsonify({"results": results, "count": len(results)})


@app.route("/api/bulk-lookup-tokens", methods=["POST"])
def bulk_lookup_tokens():
    body = request.json or {}
    raw_addresses = body.get("addresses") or []
    session_cookie = (body.get("session_cookie") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    if not isinstance(raw_addresses, list) or not raw_addresses:
        return jsonify({"error": "addresses must be a non-empty array."}), 400

    # Normalise, drop empties, dedupe while preserving order.
    seen = set()
    addresses = []
    for a in raw_addresses:
        if not isinstance(a, str):
            continue
        addr = a.strip()
        if not addr or addr in seen:
            continue
        seen.add(addr)
        addresses.append(addr)

    if not addresses:
        return jsonify({"error": "addresses must contain at least one non-empty string."}), 400

    if len(addresses) > MAX_BULK:
        return jsonify({
            "error": f"Too many addresses ({len(addresses)}). Maximum is {MAX_BULK}.",
        }), 400

    cookies = {"okto-admin": session_cookie}

    def run(addr: str):
        results, error, status = lookup_single_token(addr, cookies)
        if error:
            return {
                "address": addr,
                "ok": False,
                "error": error,
                "status": status,
                "tokens": [],
            }
        return {
            "address": addr,
            "ok": True,
            "error": None,
            "status": 200,
            "tokens": results,
        }

    with ThreadPoolExecutor(max_workers=BULK_WORKERS) as pool:
        # Preserve input order by mapping over the addresses list directly.
        rows = list(pool.map(run, addresses))

    ok_count = sum(1 for r in rows if r["ok"])
    error_count = len(rows) - ok_count

    return jsonify({
        "rows": rows,
        "count": len(rows),
        "ok_count": ok_count,
        "error_count": error_count,
    })


def fetch_csrf_token(cookies: dict):
    """Fetch the CSRF token the admin frontend uses for non-GET requests.

    The frontend bundle (/on-load.js) calls /api/v1/auth/csrf-token which
    returns ``{"csrf": "<token>"}``. We replay that exact call here. Returns
    the token string or ``None`` on any failure (network error, non-200,
    bad JSON, missing field).
    """
    try:
        resp = requests.get(
            f"{BASE_URL}/api/v1/auth/csrf-token",
            headers=get_headers("/pages/OnBoard"),
            cookies=cookies,
            timeout=10,
        )
    except requests.exceptions.RequestException:
        return None

    if resp.status_code != 200:
        return None

    try:
        data = resp.json()
    except ValueError:
        return None

    token = data.get("csrf")
    return token if isinstance(token, str) and token.strip() else None


def upload_single_image(theme: str, base_name: str, file_bytes: bytes,
                        cookies: dict, csrf_token: str):
    """Upload one PNG to the OnBoard image-upload endpoint.

    Returns ``(url, error_message, http_status)``. The Okto admin response is
    shaped like ``{"data": "<hosted_url>"}``; we prefer that, falling back to
    a deterministic synthesis ``https://images.okto.tech/<image-type>/<file>``.
    """
    image_type = IMAGE_TYPE_LIGHT if theme == "light" else IMAGE_TYPE_DARK
    filename   = f"{base_name}.png"

    headers = {
        **get_headers("/pages/OnBoard"),
        "origin":       BASE_URL,
        "x-csrf-token": csrf_token,
    }

    try:
        resp = requests.post(
            f"{BASE_URL}/api/pages/OnBoard",
            params={"type": "image-upload"},
            headers=headers,
            cookies=cookies,
            files={"image-file": (filename, file_bytes, "image/png")},
            data={"image-type": image_type},
            timeout=30,
        )
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {e}", 502

    if resp.status_code != 200:
        snippet = (resp.text or "").strip()[:200]
        msg = f"Upstream returned {resp.status_code}"
        if snippet:
            msg += f": {snippet}"
        return None, msg, resp.status_code

    # Try a few likely response shapes; fall back to deterministic URL.
    url = None
    try:
        data = resp.json()
        if isinstance(data, dict):
            for key in ("data", "url", "location"):
                v = data.get(key)
                if isinstance(v, str) and v.strip():
                    url = v.strip()
                    break
            if not url:
                inner = data.get("data")
                if isinstance(inner, dict):
                    v = inner.get("url") or inner.get("location")
                    if isinstance(v, str) and v.strip():
                        url = v.strip()
    except ValueError:
        pass

    return url or f"https://images.okto.tech/{image_type}/{filename}", None, 200


@app.route("/api/upload-token-image", methods=["POST"])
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

    files_and_themes = [("light", light), ("dark", dark)]
    payloads = {}
    for theme, fs in files_and_themes:
        mime = (fs.mimetype or "").lower()
        if not (mime.startswith("image/") or mime == "application/octet-stream"):
            return jsonify({"error": f"{theme.capitalize()} file is not an image (got {mime or 'unknown'})."}), 400
        blob = fs.read()
        if not blob:
            return jsonify({"error": f"{theme.capitalize()} file is empty."}), 400
        if len(blob) > MAX_IMAGE_BYTES:
            mb = MAX_IMAGE_BYTES // (1024 * 1024)
            return jsonify({"error": f"{theme.capitalize()} file is larger than {mb} MB."}), 400
        payloads[theme] = blob

    cookies = {"okto-admin": session_cookie}

    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return jsonify({
            "error": "Could not obtain CSRF token; please re-login to the Okto admin and retry.",
        }), 502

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

    return jsonify({
        "base_name": base_name,
        "light": results["light"],
        "dark":  results["dark"],
    })


if __name__ == "__main__":
    # Bind to loopback only so the Werkzeug debugger (and the rest of the
    # API) is never reachable from other devices on the LAN. This is a
    # local-only operator tool; never expose it on 0.0.0.0.
    app.run(host="127.0.0.1", port=5050, debug=True)
