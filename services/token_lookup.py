"""Token lookup orchestration: list call + audit-log enrichment."""

import requests

from clients.okto import list_tokens_by_address, fetch_token_state
from http_utils import looks_like_login_page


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

    try:
        resp = list_tokens_by_address(token_address, cookies)
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {str(e)}", 502

    if resp.status_code == 401:
        return None, "Session expired. Please update your cookie.", 401

    if resp.status_code != 200:
        return None, f"Upstream returned {resp.status_code}", resp.status_code

    # Okto's admin gateway has a quirk: when the session cookie is
    # invalid or expired, instead of returning 401 it serves the login
    # page as `text/html` with status **200**. See
    # `looks_like_login_page` for the sniff rationale.
    if looks_like_login_page(resp):
        return None, "Session expired. Please update your cookie.", 401

    try:
        data = resp.json()
    except ValueError:
        return None, "Upstream returned a non-JSON response.", 502

    records = data.get("records", [])
    if not records:
        return None, f"No token found for address: {token_address}", 404

    results = []
    for record in records:
        results.append(_normalise_record(record, cookies))

    return results, None, 200


def _normalise_record(record: dict, cookies: dict) -> dict:
    """Flatten one upstream record into the shape the frontend expects."""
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

    # Source of truth for the badge: the list/dashboard record's own
    # ``state`` / ``is_active`` (what the Okto admin show page displays).
    # Audit-log ``state.after`` is only a fallback — preferring logs can
    # surface a stale transition (e.g. FUNCTIONAL_PAUSED) after the record
    # has already moved to ACTIVE.
    raw_state    = first("state", "status")
    raw_is_active = p.get("is_active")
    if not isinstance(raw_is_active, bool):
        raw_is_active = p.get("isActive")

    if isinstance(raw_state, str) and raw_state.strip():
        state_label = raw_state.strip()
        is_active = state_label.upper() == "ACTIVE"
        state_source = "list"
    elif isinstance(raw_is_active, bool):
        is_active = raw_is_active
        state_label = "ACTIVE" if is_active else "INACTIVE"
        state_source = "list"
    else:
        log_state = fetch_token_state(token_id, cookies)
        if log_state:
            state_label = log_state
            is_active = log_state.strip().upper() == "ACTIVE"
            state_source = "log"
        else:
            is_active = False
            state_label = "UNKNOWN"
            state_source = "none"

    return {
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
    }
