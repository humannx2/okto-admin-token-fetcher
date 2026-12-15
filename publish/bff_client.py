"""Thin client for the local Flask tool (``app.py``) the operator runs.

Every call goes to the tool's own JSON endpoints, which in turn talk to the
Okto admin with the operator's cookie. The cookie is held here and sent in the
request body exactly like the browser UI sends it; it is never logged and is
kept out of ``repr``.
"""

import requests

from publish.models import PublishError

TIMEOUT = 60  # seconds; uploads and widget saves fan out upstream


class BffError(PublishError):
    """The local tool answered with an error (``status`` is its HTTP status)."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status

    @property
    def expired(self) -> bool:
        return self.status == 401


class BffClient:
    def __init__(self, base_url: str, cookie: str, session: requests.Session | None = None):
        self.base_url = base_url.rstrip("/")
        self._cookie = cookie
        self._session = session or requests.Session()

    def __repr__(self) -> str:
        return f"BffClient({self.base_url!r})"

    def lookup_token(self, address: str) -> list[dict]:
        try:
            body = self._post_json("/api/lookup-token", {"address": address})
        except BffError as e:
            if e.status == 404:
                return []
            raise
        return list(body.get("results") or [])

    def upload_pair(self, base_name: str, light: bytes, dark: bytes) -> dict[str, str]:
        body = self._request(
            "/api/upload-token-image",
            data={"session_cookie": self._cookie, "base_name": base_name},
            files={
                "light": (f"{base_name}.png", light, "image/png"),
                "dark": (f"{base_name}.png", dark, "image/png"),
            },
        )
        urls = {}
        for theme in ("light", "dark"):
            row = body.get(theme) or {}
            if not row.get("ok") or not row.get("url"):
                status = row.get("status") or 502
                raise BffError(status, f"{theme} upload failed: {row.get('error') or 'no URL returned'}")
            urls[theme] = row["url"]
        return urls

    def widget_detail(self, widget_id: str) -> dict:
        return self._post_json("/api/homepage/widget-detail", {"widget_id": widget_id})

    def update_widget(self, widget_id: str, edits: list[dict]) -> dict:
        return self._post_json("/api/homepage/update-widget", {"widget_id": widget_id, "edits": edits})

    def _post_json(self, path: str, payload: dict) -> dict:
        return self._request(path, json={**payload, "session_cookie": self._cookie})

    def _request(self, path: str, **kwargs) -> dict:
        try:
            resp = self._session.post(f"{self.base_url}{path}", timeout=TIMEOUT, **kwargs)
        except requests.ConnectionError as e:
            raise PublishError(
                f"Local Okto tool not reachable at {self.base_url} — is app.py running?"
            ) from e
        except requests.RequestException as e:
            raise PublishError(f"Request to the local Okto tool failed: {e}") from e

        try:
            body = resp.json()
        except ValueError:
            body = None

        if not 200 <= resp.status_code < 300:
            message = (body or {}).get("error") if isinstance(body, dict) else None
            raise BffError(resp.status_code, message or f"Local tool returned {resp.status_code}")
        if not isinstance(body, dict):
            raise BffError(502, f"Local tool returned a non-JSON response for {path}")
        return body
