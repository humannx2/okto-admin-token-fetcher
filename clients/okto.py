"""Okto admin gateway client.

Each function speaks one specific upstream call. They do NOT translate
errors into HTTP responses — that's the routes/services layer's job.
"""

import requests

from config import BASE_URL, SDUI_PAGE, WIDGETS_RESOURCE, SCREENS_RESOURCE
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


def _sdui_headers(csrf_token: str) -> dict:
    """Headers for an SDUIPage action call.

    The admin frontend issues these as same-origin POSTs from the
    ``/pages/SDUIPage`` view, so we mirror the ``origin`` + ``referer`` +
    ``x-csrf-token`` trio (see ``post_onboard_image`` for the same shape).
    """
    return {
        **get_headers("/pages/SDUIPage"),
        "origin":       BASE_URL,
        "x-csrf-token": csrf_token,
    }


def get_screen_slots(screen_id: str, cookies: dict, csrf_token: str):
    """Fetch the slots (and their widget targeting) for one SDUI screen.

    Empty-body POST to ``/api/pages/SDUIPage?type=get-screen-slots``. Returns
    the raw ``requests.Response``; the service layer interprets it.
    """
    return requests.post(
        f"{BASE_URL}/api/pages/{SDUI_PAGE}",
        params={"type": "get-screen-slots", "screenId": screen_id},
        headers=_sdui_headers(csrf_token),
        cookies=cookies,
        timeout=15,
    )


def get_all_widgets(cookies: dict, csrf_token: str):
    """Fetch the full SDUI widget catalog.

    Empty-body POST to ``/api/pages/SDUIPage?type=get-all-widgets``. The
    payload is large (hundreds of widgets); the service layer indexes it by
    widget id to resolve the ids referenced by a screen's slots.
    """
    return requests.post(
        f"{BASE_URL}/api/pages/{SDUI_PAGE}",
        params={"type": "get-all-widgets"},
        headers=_sdui_headers(csrf_token),
        cookies=cookies,
        timeout=30,
    )


def _widget_edit_url(widget_id: str) -> str:
    return f"{BASE_URL}/api/resources/{WIDGETS_RESOURCE}/records/{widget_id}/edit"


def get_widget_record(widget_id: str, cookies: dict):
    """Fetch a single widget record via the AdminJS edit endpoint.

    GET on the record's ``/edit`` action returns ``{record: {params: {...}}}``
    with the current field values — we read the live ``config`` from here right
    before a save so we never clobber concurrent changes. Returns the raw
    ``requests.Response``.
    """
    referer = f"/resources/{WIDGETS_RESOURCE}/records/{widget_id}/edit"
    return requests.get(
        _widget_edit_url(widget_id),
        headers=get_headers(referer_path=referer),
        cookies=cookies,
        timeout=15,
    )


def save_widget_record(widget_id: str, fields: dict, cookies: dict, csrf_token: str):
    """Persist widget field changes via the AdminJS edit endpoint.

    AdminJS rebuilds the record from the submitted params, so ``fields`` must
    carry every editable field (``name``, ``description``, ``status``,
    ``widget_type``, ``config``) — with ``config`` already mutated. Sent
    form-encoded, matching the admin UI's own edit submit. Returns the raw
    ``requests.Response``.
    """
    referer = f"/resources/{WIDGETS_RESOURCE}/records/{widget_id}/edit"
    headers = {
        **get_headers(referer_path=referer),
        "origin":       BASE_URL,
        "x-csrf-token": csrf_token,
    }
    return requests.post(
        _widget_edit_url(widget_id),
        headers=headers,
        cookies=cookies,
        data=fields,
        timeout=20,
    )


def create_screen(fields: dict, cookies: dict, csrf_token: str):
    """Create one SDUI screen via the AdminJS resource-level ``new`` action.

    The admin UI submits this as ``multipart/form-data`` (verified against a
    captured browser request), so we send each field as a non-file multipart
    part — ``requests`` renders ``{"name": (None, value)}`` exactly as the
    ``Content-Disposition: form-data; name="name"`` shape AdminJS expects.
    ``fields`` should carry ``name``, ``description``, ``status``, ``tenantId``
    and a stringified ``config``. Returns the raw ``requests.Response``.
    """
    referer = f"/resources/{SCREENS_RESOURCE}/actions/new"
    headers = {
        **get_headers(referer_path=referer),
        "origin":       BASE_URL,
        "x-csrf-token": csrf_token,
    }
    multipart = {
        key: (None, "" if value is None else str(value))
        for key, value in fields.items()
    }
    return requests.post(
        f"{BASE_URL}/api/resources/{SCREENS_RESOURCE}/actions/new",
        headers=headers,
        cookies=cookies,
        files=multipart,
        timeout=20,
    )


def create_widget(fields: dict, cookies: dict, csrf_token: str):
    """Create one SDUI widget via the AdminJS resource-level ``new`` action.

    Same multipart shape as ``create_screen`` but on the widgets resource.
    ``fields`` should carry ``name``, ``description``, ``status``,
    ``widget_type`` and a stringified ``config``. Passing a blank
    ``widget_type`` skips upstream template-schema validation, so any
    well-formed config is accepted. Returns the raw ``requests.Response``.
    """
    referer = f"/resources/{WIDGETS_RESOURCE}/actions/new"
    headers = {
        **get_headers(referer_path=referer),
        "origin":       BASE_URL,
        "x-csrf-token": csrf_token,
    }
    multipart = {
        key: (None, "" if value is None else str(value))
        for key, value in fields.items()
    }
    return requests.post(
        f"{BASE_URL}/api/resources/{WIDGETS_RESOURCE}/actions/new",
        headers=headers,
        cookies=cookies,
        files=multipart,
        timeout=20,
    )
