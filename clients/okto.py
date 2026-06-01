"""Okto admin gateway client.

Each function speaks one specific upstream call. They do NOT translate
errors into HTTP responses — that's the routes/services layer's job.
"""

import requests

from config import BASE_URL
from http_utils import get_headers, looks_like_login_page, extract_state_after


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
        state = extract_state_after(rec.get("difference"))
        if state:
            return state

    return None


def list_tokens_by_address(token_address: str, cookies: dict):
    """Call the onboarding-service-token list endpoint filtered by address.

    Returns the raw `requests.Response`. The service layer interprets
    status codes, login-page sniffing, and JSON parsing — keeping this
    function dumb makes it trivial to reuse from a future CLI.
    """
    return requests.get(
        f"{BASE_URL}/api/resources/onboarding-service-token/actions/list",
        headers=get_headers(),
        cookies=cookies,
        params={"page": 1, "filters.address": token_address},
        timeout=10,
    )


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

    # Expired-cookie quirk: 200 + login HTML masquerades as success.
    # Returning None here lets the caller treat it as "couldn't get
    # CSRF" so the upload bails with a clean error instead of POSTing
    # an empty x-csrf-token header that the gateway would reject in a
    # second, less-debuggable way.
    if looks_like_login_page(resp):
        return None

    try:
        data = resp.json()
    except ValueError:
        return None

    token = data.get("csrf")
    return token if isinstance(token, str) and token.strip() else None


def post_onboard_image(filename: str, file_bytes: bytes, image_type: str,
                      cookies: dict, csrf_token: str):
    """Raw multipart POST to the OnBoard image-upload endpoint.

    Returns the `requests.Response` for the service layer to interpret.
    Network errors propagate as `requests.exceptions.RequestException`.
    """
    headers = {
        **get_headers("/pages/OnBoard"),
        "origin":       BASE_URL,
        "x-csrf-token": csrf_token,
    }
    return requests.post(
        f"{BASE_URL}/api/pages/OnBoard",
        params={"type": "image-upload"},
        headers=headers,
        cookies=cookies,
        files={"image-file": (filename, file_bytes, "image/png")},
        data={"image-type": image_type},
        timeout=30,
    )
