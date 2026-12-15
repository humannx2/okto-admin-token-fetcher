"""Read pending card drops from Notion and write the last published links back.

The Flask app cannot use the Cursor Notion login. Credentials come from
``NOTION_TOKEN`` and ``NOTION_CARD_DROPS_DATABASE_ID``, or from the gitignored
file ``.notion_card_drops.json`` (``{"token", "database_id"}``).
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import requests

from publish.models import PublishError
from publish.notion_contract import (
    CARD_COUNT,
    MAX_ZIP_BYTES,
    NOTION_VERSION,
    OWNER_EMAIL,
    PROP_LAST_LINKS,
    PROP_OWNER,
    PROP_SECTION,
    PROP_STATUS,
    PROP_ZIP,
    STATUS_PENDING,
    STATUS_PUBLISHED,
    ticker_prop,
)
from publish.zipdrop import ZipCard, extract_zip

ROOT = Path(__file__).resolve().parents[1]
CREDENTIALS_FILE = ROOT / ".notion_card_drops.json"
API = "https://api.notion.com/v1"


class NotionError(PublishError):
    """Notion answered with an error, or the drop could not be downloaded."""


class NotionConfigError(NotionError):
    """The operator has not set a token and database id."""


@dataclass
class SectionDrop:
    page_id: str
    section: str
    tickers: dict = field(default_factory=dict)
    cards: list[ZipCard] = field(default_factory=list)
    problems: list = field(default_factory=list)


def notion_credentials() -> tuple[str, str]:
    token = (os.environ.get("NOTION_TOKEN") or "").strip()
    database_id = (os.environ.get("NOTION_CARD_DROPS_DATABASE_ID") or "").strip()
    file_data = _read_credentials_file()
    token = token or (file_data.get("token") or "").strip()
    database_id = database_id or (file_data.get("database_id") or "").strip()
    if not token or not database_id:
        raise NotionConfigError(
            "Notion is not configured. Set NOTION_TOKEN and NOTION_CARD_DROPS_DATABASE_ID, "
            "or put both in .notion_card_drops.json."
        )
    return token, database_id


def _read_credentials_file() -> dict:
    try:
        data = json.loads(CREDENTIALS_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _default_session() -> requests.Session:
    """Use the macOS trust store when certifi does not include the local CA."""
    try:
        import truststore
        truststore.inject_into_ssl()
    except ImportError:
        pass
    return requests.Session()


class NotionDrops:
    """Pending rows owned by ``OWNER_EMAIL``, plus the write-back after publish."""

    def __init__(self, token: str, database_id: str, work_dir: Path,
                 session: requests.Session | None = None):
        self._token = token
        self.database_id = database_id
        self.work_dir = work_dir
        self._session = session or _default_session()

    def __repr__(self) -> str:
        return f"NotionDrops(database_id={self.database_id!r})"

    def pending(self) -> list[SectionDrop]:
        pages = self._query_pending()
        drops = []
        for index, page in enumerate(pages):
            drops.append(self._to_drop(page, self.work_dir / f"drop-{index}"))
        return drops

    def mark_published(self, page_id: str, last_links: str) -> None:
        self._request("PATCH", f"/pages/{page_id}", {
            "properties": {
                PROP_STATUS: {"status": {"name": STATUS_PUBLISHED}},
                PROP_LAST_LINKS: {
                    "rich_text": [{"type": "text", "text": {"content": last_links[:2000]}}],
                },
            },
        })

    def _query_pending(self) -> list[dict]:
        payload = {
            "page_size": 100,
            "filter": {
                "and": [
                    {"property": PROP_OWNER, "email": {"equals": OWNER_EMAIL}},
                    {"property": PROP_STATUS, "status": {"equals": STATUS_PENDING}},
                ]
            },
        }
        pages = []
        while True:
            data = self._request("POST", f"/databases/{self.database_id}/query", payload)
            pages.extend(item for item in (data.get("results") or []) if isinstance(item, dict))
            if not data.get("has_more") or not data.get("next_cursor"):
                return pages
            payload["start_cursor"] = data["next_cursor"]

    def _to_drop(self, page: dict, dest: Path) -> SectionDrop:
        props = page.get("properties") or {}
        page_id = page.get("id") or ""
        section = _select(props.get(PROP_SECTION))
        owner = _email(props.get(PROP_OWNER))
        drop = SectionDrop(page_id=page_id, section=section or "")
        if page.get("archived"):
            drop.problems.append("This Notion row is archived.")
            return drop
        if (owner or "").casefold() != OWNER_EMAIL.casefold():
            drop.problems.append(f"Owner is {owner or 'empty'}, not {OWNER_EMAIL}.")
            return drop
        if not section:
            drop.problems.append("Section is empty.")
            return drop
        tickers = {}
        for position in range(1, CARD_COUNT + 1):
            tickers[position] = _rich(props.get(ticker_prop(position))).strip()
        drop.tickers = tickers
        url, name, file_problem = _zip_file(props.get(PROP_ZIP))
        if file_problem:
            drop.problems.append(file_problem)
            return drop
        try:
            blob = self._download(url)
        except NotionError as exc:
            drop.problems.append(f"Could not download {name}: {exc}")
            return drop
        cards, zip_problems = extract_zip(blob, dest)
        drop.cards = cards
        drop.problems.extend(zip_problems)
        return drop

    def _download(self, url: str) -> bytes:
        try:
            resp = self._session.get(url, timeout=60)
        except requests.RequestException as exc:
            raise NotionError(f"download failed: {exc}") from exc
        if resp.status_code != 200:
            raise NotionError(f"download returned {resp.status_code}")
        if len(resp.content) > MAX_ZIP_BYTES:
            raise NotionError("download is larger than 45 MB")
        return resp.content

    def _request(self, method: str, path: str, payload: dict) -> dict:
        try:
            resp = self._session.request(
                method,
                f"{API}{path}",
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Notion-Version": NOTION_VERSION,
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=30,
            )
        except requests.RequestException as exc:
            raise NotionError(f"Notion request failed: {exc}") from exc
        try:
            body = resp.json()
        except ValueError:
            body = None
        if resp.status_code == 401:
            raise NotionError("Notion rejected the token.")
        if not 200 <= resp.status_code < 300:
            message = body.get("message") if isinstance(body, dict) else None
            raise NotionError(message or f"Notion returned {resp.status_code}.")
        if not isinstance(body, dict):
            raise NotionError("Notion returned a non-JSON response.")
        return body


def _rich(prop) -> str:
    if not isinstance(prop, dict):
        return ""
    return "".join(
        (part.get("plain_text") or "")
        for part in (prop.get("rich_text") or [])
        if isinstance(part, dict)
    )


def _select(prop) -> str:
    if not isinstance(prop, dict):
        return ""
    selected = prop.get("select") or {}
    return (selected.get("name") or "").strip() if isinstance(selected, dict) else ""


def _email(prop) -> str:
    if not isinstance(prop, dict):
        return ""
    return (prop.get("email") or "").strip()


def _zip_file(prop) -> tuple[str | None, str, str | None]:
    files = (prop or {}).get("files") if isinstance(prop, dict) else None
    if not isinstance(files, list) or not files:
        return None, "", "No zip file on this row."
    for item in files:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or "drop.zip"
        if not str(name).lower().endswith(".zip"):
            continue
        hosted = item.get("file") if item.get("type") == "file" else item.get("external")
        url = (hosted or {}).get("url") if isinstance(hosted, dict) else None
        if url:
            return url, name, None
        return None, name, f"{name} has no download URL."
    return None, "", "The row's files do not include a .zip."
