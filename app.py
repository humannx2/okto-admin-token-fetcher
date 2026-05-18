from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import requests
import os

app = Flask(__name__, static_folder="static")
CORS(app)

BASE_URL = "https://okto-admin.okto.tech"

def get_headers():
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
        "referer": f"{BASE_URL}/resources/onboarding-service-token",
        "user-agent": "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
    }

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
        results.append({
            "token_id": p.get("id"),
            "name": p.get("name"),
            "symbol": p.get("symbol"),
            "address": p.get("address"),
            "network_id": p.get("networkId"),
            "is_active": p.get("isActive"),
            "decimals": p.get("decimals"),
            "coingecko_id": p.get("coingeckoId"),
        })

    return jsonify({"results": results, "count": len(results)})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)
