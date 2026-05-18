from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from concurrent.futures import ThreadPoolExecutor
import requests
import re
import os

app = Flask(__name__, static_folder="static")
CORS(app)

BASE_URL = "https://okto-admin.okto.tech"

# Maximum addresses we accept in a single bulk-lookup request.
MAX_BULK = 200
# Concurrency for the upstream fan-out in /api/bulk-lookup-tokens.
BULK_WORKERS = 5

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

        # The upstream uses snake_case keys (e.g. `network_id`, `network_name`,
        # `is_active`, `state`). Earlier code read camelCase which always
        # returned None, masking real fields like Network. Read both shapes
        # so we stay forwards-compatible.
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


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)
