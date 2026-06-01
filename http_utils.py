"""Small HTTP helpers shared by every upstream client.

Lives one rung below `clients/` so both okto.py and dexscreener.py can
import without circular dance.
"""

from config import BASE_URL, STATE_AFTER_RE


def get_headers(referer_path: str = "/resources/onboarding-service-token"):
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
        "referer": f"{BASE_URL}{referer_path}",
        "user-agent": "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
    }


def extract_state_after(diff_blob: str):
    """Pull `state={..., after=VALUE, ...}` out of a difference blob."""
    if not isinstance(diff_blob, str):
        return None
    m = STATE_AFTER_RE.search(diff_blob)
    return m.group(1) if m else None


def looks_like_login_page(resp) -> bool:
    """Detect Okto's "expired cookie" response (HTML login page, status 200).

    Okto's admin gateway doesn't issue a 401 on cookie expiry — it
    serves the login page as `text/html` with status 200 instead. Without
    a sniff like this, callers that expect JSON fall into their
    `ValueError -> 502 non-JSON response` branch, and operators chase
    phantom upstream/SSL bugs when all they need is to re-paste the
    cookie. We check both the Content-Type header (primary signal) and
    the body prefix (the gateway occasionally drops the precise type).
    Cheap enough to run on every upstream response.
    """
    try:
        ct = (resp.headers.get("Content-Type") or "").lower()
    except Exception:
        ct = ""
    if "text/html" in ct:
        return True
    # Body sniff is bounded to the first 64 chars so we don't pay the
    # full-body decode cost on a 10 MB JSON payload.
    try:
        head = (resp.text[:64] if resp.text else "").lstrip().lower()
    except Exception:
        return False
    return head.startswith("<!doctype html") or head.startswith("<html")
