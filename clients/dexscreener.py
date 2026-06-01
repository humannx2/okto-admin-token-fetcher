"""DEX Screener public API client (read-only)."""

import requests


def fetch_dexscreener_token_info(address: str):
    """Server-side DEX Screener lookup returning `(logo_url, symbol, name)`.

    Walks the response's `pairs` and returns the first one whose
    `baseToken.address` matches (case-insensitive) and has a non-empty
    `info.imageUrl`. `symbol` and `name` both come from the matched
    pair's `baseToken.*` and are used as fallbacks when the caller
    doesn't pass explicit `symbol` / `name` query params to
    /api/render-banner.

    Returns `(None, None, None)` on any failure (network error, non-200,
    bad JSON, no matching pair, no logo).

    verify=False rationale matches `/api/proxy-image` (corp SSL proxies).
    """
    try:
        r = requests.get(
            f"https://api.dexscreener.com/latest/dex/tokens/{address}",
            timeout=10, verify=False,
        )
    except requests.exceptions.RequestException:
        return None, None, None

    if r.status_code != 200:
        return None, None, None

    try:
        data = r.json() or {}
    except ValueError:
        return None, None, None

    for p in (data.get("pairs") or []):
        base = (p.get("baseToken") or {})
        if (base.get("address") or "").lower() != address.lower():
            continue
        url = (p.get("info") or {}).get("imageUrl")
        if not url:
            continue
        return url, (base.get("symbol") or None), (base.get("name") or None)
    return None, None, None


# Backwards-compatible thin wrapper. Kept because earlier code (and any
# external scripts) only need the URL.
def fetch_dexscreener_logo_url(address: str):
    url, _sym, _name = fetch_dexscreener_token_info(address)
    return url
