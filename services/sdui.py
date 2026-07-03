"""SDUI screen orchestration: resolve a screen into slots + widgets.

Mirrors the ``services/token_lookup.py`` contract — every entrypoint returns
``(data, error_message, http_status)`` with exactly one of ``data`` /
``error_message`` populated, so route handlers stay thin.
"""

import json

import requests

from clients.okto import fetch_csrf_token, get_screen_slots, get_all_widgets
from http_utils import looks_like_login_page


def get_screen_detail(screen_id: str, cookies: dict):
    """Resolve one SDUI screen into its slots and the widgets tagged to them.

    Returns ``(detail, error, status)``. ``detail`` is shaped as::

        {"screen_id": "<uuid>", "slots": [
            {"id", "slot_id", "slot_name", "slot_description", "status",
             "targeting": [{"id", "widget_id", "targeting_type",
                            "targeted_value", "status", "weightage",
                            "widget": {"id", "name", "description", "status",
                                       "widget_type", "config"} | None}]}
        ]}

    ``widget.config`` is the parsed JSON object when the upstream stores a
    valid JSON string, otherwise the raw string (so the UI can still show it).
    """
    screen_id = (screen_id or "").strip()
    if not screen_id:
        return None, "screen_id is required.", 400

    # Non-GET SDUI actions require the frontend CSRF token. Bail early with a
    # clean message rather than POSTing an empty header the gateway rejects.
    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return None, "Could not obtain CSRF token; please re-login to the Okto admin and retry.", 502

    slots, error, status = _fetch_json(
        lambda: get_screen_slots(screen_id, cookies, csrf_token)
    )
    if error:
        return None, error, status

    widgets, error, status = _fetch_json(
        lambda: get_all_widgets(cookies, csrf_token)
    )
    if error:
        return None, error, status

    widget_index = _index_widgets(widgets.get("result"))

    slot_rows = []
    for slot in (slots.get("result") or []):
        targeting_rows = []
        for t in (slot.get("targeting") or []):
            widget_id = t.get("widgetId")
            targeting_rows.append({
                "id":             t.get("id"),
                "widget_id":      widget_id,
                "targeting_type": t.get("targetingType"),
                "targeted_value": t.get("targetedValue"),
                "status":         t.get("status"),
                "weightage":      t.get("weightage"),
                "widget":         _normalise_widget(widget_index.get(widget_id)),
            })
        slot_rows.append({
            "id":               slot.get("id"),
            "slot_id":          slot.get("slotId"),
            "slot_name":        slot.get("slotName"),
            "slot_description": slot.get("slotDescription"),
            "status":           slot.get("status"),
            "targeting":        targeting_rows,
        })

    return {"screen_id": screen_id, "slots": slot_rows}, None, 200


def _fetch_json(call):
    """Run an upstream call and interpret it like ``lookup_single_token``.

    Returns ``(json_dict, error_message, http_status)``. Handles network
    errors, the expired-cookie "200 + login HTML" quirk, non-200s, and
    non-JSON bodies.
    """
    try:
        resp = call()
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {str(e)}", 502

    if resp.status_code == 401:
        return None, "Session expired. Please update your cookie.", 401

    # Okto's gateway serves the login page as text/html with status 200 when
    # the cookie is invalid/expired instead of a 401. Treat it as auth failure.
    if looks_like_login_page(resp):
        return None, "Session expired. Please update your cookie.", 401

    if resp.status_code != 200:
        return None, f"Upstream returned {resp.status_code}", resp.status_code

    try:
        return resp.json(), None, 200
    except ValueError:
        return None, "Upstream returned a non-JSON response.", 502


def _index_widgets(widgets) -> dict:
    """Build a ``{widget_id: widget}`` map from the get-all-widgets payload."""
    index = {}
    for w in (widgets or []):
        wid = w.get("id")
        if wid:
            index[wid] = w
    return index


def _normalise_widget(widget) -> dict:
    """Flatten one widget record; parse its stringified ``config`` blob.

    Returns ``None`` when the referenced widget isn't in the catalog. The
    ``config`` field is ``json.loads``'d when possible so the frontend can
    pretty-print it, falling back to the raw string otherwise.
    """
    if not widget:
        return None

    raw_config = widget.get("config")
    config = raw_config
    if isinstance(raw_config, str) and raw_config.strip():
        try:
            config = json.loads(raw_config)
        except ValueError:
            config = raw_config

    return {
        "id":          widget.get("id"),
        "name":        widget.get("name"),
        "description": widget.get("description"),
        "status":      widget.get("status"),
        "widget_type": widget.get("widget_type"),
        "config":      config,
    }
