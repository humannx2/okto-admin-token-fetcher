from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import requests
import re
import os

app = Flask(__name__, static_folder="static")
CORS(app)

BASE_URL = "https://okto-admin.okto.tech"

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

@app.route("/")
def index():
    return send_from_directory("static", "index.html")

@app.route("/api/lookup-token", methods=["POST"])
def lookup_token():
    body = request.json
    token_address = body.get("address", "").strip()
    session_cookie = body.get("session_cookie", "").strip()

    if not token_address:
        return jsonify({"error": "Token address is required."}), 400
    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    cookies = {"okto-admin": session_cookie}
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
        return jsonify({"error": f"Network error: {str(e)}"}), 502

    if resp.status_code == 401:
        return jsonify({"error": "Session expired. Please update your cookie."}), 401

    if resp.status_code != 200:
        return jsonify({"error": f"Upstream returned {resp.status_code}"}), resp.status_code

    data = resp.json()
    records = data.get("records", [])

    if not records:
        return jsonify({"error": f"No token found for address: {token_address}"}), 404

    results = []
    for record in records:
        p = record.get("params", {})
        token_id = p.get("id")

        # Source of truth for the badge: the "STATE: <value>" tag exposed by
        # the per-record audit-log endpoint. Falls back to the list payload's
        # own `isActive` / `status` only when the logs endpoint is unreachable.
        log_state = fetch_token_state(token_id, cookies)

        raw_status = p.get("status")
        raw_is_active = p.get("isActive")

        if log_state:
            state_label = log_state
            is_active = log_state.strip().upper() == "ACTIVE"
        elif isinstance(raw_is_active, bool):
            is_active = raw_is_active
            state_label = "ACTIVE" if is_active else "INACTIVE"
        elif isinstance(raw_status, str) and raw_status.strip():
            state_label = raw_status.strip()
            is_active = state_label.upper() == "ACTIVE"
        else:
            is_active = bool(raw_is_active)
            state_label = "ACTIVE" if is_active else "INACTIVE"

        results.append({
            "token_id": token_id,
            "name": p.get("name"),
            "symbol": p.get("symbol"),
            "address": p.get("address"),
            "network_id": p.get("networkId"),
            "is_active": is_active,
            "state": state_label,
            "state_source": "log" if log_state else "list",
            "decimals": p.get("decimals"),
            "coingecko_id": p.get("coingeckoId"),
        })

    return jsonify({"results": results, "count": len(results)})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)
