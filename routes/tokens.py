"""Token-lookup endpoints (single + bulk)."""

from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, jsonify, request

from config import BULK_WORKERS, MAX_BULK
from services.token_lookup import lookup_single_token

tokens_bp = Blueprint("tokens", __name__)


@tokens_bp.route("/api/lookup-token", methods=["POST"])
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


@tokens_bp.route("/api/bulk-lookup-tokens", methods=["POST"])
def bulk_lookup_tokens():
    body = request.json or {}
    raw_addresses = body.get("addresses") or []
    session_cookie = (body.get("session_cookie") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    if not isinstance(raw_addresses, list) or not raw_addresses:
        return jsonify({"error": "addresses must be a non-empty array."}), 400

    addresses = _normalise_addresses(raw_addresses)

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


def _normalise_addresses(raw_addresses: list) -> list:
    """Strip, drop empties, dedupe while preserving order."""
    seen = set()
    out = []
    for a in raw_addresses:
        if not isinstance(a, str):
            continue
        addr = a.strip()
        if not addr or addr in seen:
            continue
        seen.add(addr)
        out.append(addr)
    return out
