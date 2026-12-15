"""In-process stand-in for ``BffClient`` so the dashboard does not call itself.

``build_plan`` and ``apply_plan`` talk to a small client. The Carousels
screen already holds the operator's cookie, so the Notion routes use the
same services the HTTP endpoints do.
"""

from clients.okto import fetch_csrf_token
from publish.bff_client import BffError
from publish.models import PublishError
from services.image_upload import upload_light_dark_pair
from services.sdui import get_widget_detail, update_widget


class ServiceBff:
    def __init__(self, cookie: str):
        self.cookies = {"okto-admin": cookie}

    def __repr__(self) -> str:
        return "ServiceBff()"

    def lookup_token(self, address: str):
        raise PublishError("Notion cards take their deeplink from the ticker, not a token lookup.")

    def widget_detail(self, widget_id: str) -> dict:
        detail, error, status = get_widget_detail(widget_id, self.cookies)
        if error:
            raise BffError(status or 502, error)
        return detail

    def update_widget(self, widget_id: str, edits: list) -> dict:
        result, error, status = update_widget(widget_id, edits, self.cookies)
        if error:
            raise BffError(status or 502, error)
        return result

    def upload_pair(self, base_name: str, light: bytes, dark: bytes) -> dict[str, str]:
        csrf = fetch_csrf_token(self.cookies)
        if not csrf:
            raise BffError(502, "Could not obtain CSRF token; please re-login to the Okto admin and retry.")
        results = upload_light_dark_pair(
            base_name, {"light": light, "dark": dark}, self.cookies, csrf,
        )
        urls = {}
        for theme in ("light", "dark"):
            row = results[theme]
            if not row.get("ok") or not row.get("url"):
                raise BffError(
                    row.get("status") or 502,
                    f"{theme} upload failed: {row.get('error') or 'no URL returned'}",
                )
            urls[theme] = row["url"]
        return urls
