"""Copy Claude's latest Tasks upload into the SDUI card-drops database.

This writes Notion rows only. It does not upload images or change live
carousels. Market Outlook and Scalp setups on the Tasks page are skipped.
"""

import os
from pathlib import Path

import requests

from publish.notion_client import API, NotionError, _default_session, notion_credentials
from publish.notion_contract import (
    OWNER_EMAIL,
    PROP_LAST_LINKS,
    PROP_OWNER,
    PROP_SECTION,
    PROP_STATUS,
    PROP_ZIP,
    STATUS_PENDING,
    NOTION_VERSION,
    ticker_prop,
)
from publish.tasks_normalize import section_for, normalize_zip

# Tasks database that holds Claude's uploads. Override with NOTION_TASKS_DATABASE_ID.
TASKS_DATABASE_ID = "431e14bf-195d-80f7-aede-c4f6a45aa734"
_PAGE_SCAN = 10


def sync_tasks(work_dir: Path) -> dict:
    """Find the newest Tasks page that has card zips and upsert SDUI rows."""
    token, database_id = notion_credentials()
    tasks_id = (os.environ.get("NOTION_TASKS_DATABASE_ID") or TASKS_DATABASE_ID).strip()
    return TasksIngest(token, database_id, tasks_id).sync(work_dir)


class TasksIngest:
    def __init__(self, token: str, database_id: str, tasks_database_id: str,
                 session: requests.Session | None = None):
        self._token = token
        self._database_id = database_id
        self._tasks_id = tasks_database_id
        self._session = session or _default_session()

    def sync(self, work_dir: Path) -> dict:
        page = self._latest_card_page()
        if page is None:
            return {
                "source_page_id": "",
                "source_title": "",
                "ignored": [],
                "sections": [],
                "message": "No Tasks page with Homepage, On the Radar, or Whale trade zips.",
            }
        page_id = page["id"]
        blocks = self._children(page_id)
        files, ignored = classify_blocks(blocks)
        sections = []
        for section, name, url in _one_per_section(files):
            try:
                blob = self._download(url)
            except NotionError as exc:
                sections.append(_row(section, problems=[f"Could not download {name}: {exc}"]))
                continue
            normalized = normalize_zip(blob, work_dir / _slug(section))
            if normalized.problems or not normalized.data:
                sections.append(_row(section, problems=normalized.problems or ["Zip could not be read."]))
                continue
            try:
                upload_id = self._upload_zip(f"{_slug(section)}.zip", normalized.data)
                existing = self._pending_page(section)
                properties = _properties(section, normalized.tickers, upload_id, f"{_slug(section)}.zip")
                if existing:
                    saved = self._request("PATCH", f"/pages/{existing}", {"properties": properties})
                    action = "updated"
                else:
                    saved = self._request("POST", "/pages", {
                        "parent": {"database_id": self._database_id},
                        "properties": properties,
                    })
                    action = "created"
            except NotionError as exc:
                sections.append(_row(section, tickers=normalized.tickers, problems=[str(exc)]))
                continue
            sections.append(_row(
                section,
                action=action,
                page_id=saved.get("id") or existing or "",
                tickers=normalized.tickers,
            ))
        return {
            "source_page_id": page_id,
            "source_title": _page_title(page),
            "ignored": ignored,
            "sections": sections,
        }

    def _latest_card_page(self) -> dict | None:
        body = self._request("POST", f"/databases/{self._tasks_id}/query", {
            "page_size": _PAGE_SCAN,
            "sorts": [{"timestamp": "last_edited_time", "direction": "descending"}],
        })
        for page in body.get("results") or []:
            if not isinstance(page, dict) or page.get("archived"):
                continue
            files, _ignored = classify_blocks(self._children(page["id"]))
            if files:
                return page
        return None

    def _children(self, block_id: str) -> list[dict]:
        blocks: list[dict] = []
        cursor = None
        while True:
            path = f"/blocks/{block_id}/children?page_size=100"
            if cursor:
                path += f"&start_cursor={cursor}"
            body = self._request("GET", path, None)
            blocks.extend(item for item in (body.get("results") or []) if isinstance(item, dict))
            if not body.get("has_more"):
                return blocks
            cursor = body.get("next_cursor")
            if not cursor:
                return blocks

    def _pending_page(self, section: str) -> str:
        body = self._request("POST", f"/databases/{self._database_id}/query", {
            "page_size": 5,
            "filter": {"and": [
                {"property": PROP_OWNER, "email": {"equals": OWNER_EMAIL}},
                {"property": PROP_SECTION, "select": {"equals": section}},
                {"property": PROP_STATUS, "status": {"equals": STATUS_PENDING}},
            ]},
            "sorts": [{"timestamp": "last_edited_time", "direction": "descending"}],
        })
        for page in body.get("results") or []:
            if isinstance(page, dict) and page.get("id") and not page.get("archived"):
                return page["id"]
        return ""

    def _upload_zip(self, filename: str, data: bytes) -> str:
        created = self._request("POST", "/file_uploads", {
            "mode": "single_part",
            "filename": filename,
            "content_type": "application/zip",
        })
        upload_id = created.get("id") or ""
        if not upload_id:
            raise NotionError("Notion did not return a file upload id.")
        try:
            resp = self._session.post(
                f"{API}/file_uploads/{upload_id}/send",
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Notion-Version": NOTION_VERSION,
                },
                files={"file": (filename, data, "application/zip")},
                timeout=60,
            )
        except requests.RequestException as exc:
            raise NotionError(f"Could not upload {filename}: {exc}") from exc
        if not 200 <= resp.status_code < 300:
            message = _error_message(resp)
            raise NotionError(message or f"File upload returned {resp.status_code}.")
        return upload_id

    def _download(self, url: str) -> bytes:
        try:
            resp = self._session.get(url, timeout=60)
        except requests.RequestException as exc:
            raise NotionError(f"download failed: {exc}") from exc
        if resp.status_code != 200:
            raise NotionError(f"download returned {resp.status_code}")
        return resp.content

    def _request(self, method: str, path: str, payload: dict | None) -> dict:
        kwargs = {
            "headers": {
                "Authorization": f"Bearer {self._token}",
                "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json",
            },
            "timeout": 30,
        }
        if payload is not None:
            kwargs["json"] = payload
        try:
            resp = self._session.request(method, f"{API}{path}", **kwargs)
        except requests.RequestException as exc:
            raise NotionError(f"Notion request failed: {exc}") from exc
        if resp.status_code == 401:
            raise NotionError("Notion rejected the token.")
        if not 200 <= resp.status_code < 300:
            raise NotionError(_error_message(resp) or f"Notion returned {resp.status_code}.")
        try:
            body = resp.json()
        except ValueError as exc:
            raise NotionError("Notion returned a non-JSON response.") from exc
        if not isinstance(body, dict):
            raise NotionError("Notion returned a non-JSON response.")
        return body


def classify_blocks(blocks: list[dict]) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Return ``(section, filename, url)`` rows and the headings that were skipped."""
    heading = None
    files: list[tuple[str, str, str]] = []
    ignored: list[str] = []
    for block in blocks:
        kind = block.get("type")
        if kind in ("heading_1", "heading_2", "heading_3"):
            heading = _plain(block.get(kind) or {})
            folded = heading.casefold()
            if heading and ("market outlook" in folded or "scalp" in folded) and heading not in ignored:
                ignored.append(heading)
            continue
        if kind != "file":
            continue
        body = block.get("file") or {}
        name = body.get("name") or "drop.zip"
        hosted = body.get("file") if body.get("type") == "file" else body.get("external")
        if not isinstance(hosted, dict):
            hosted = body.get("file") or body.get("external") or {}
        url = hosted.get("url") if isinstance(hosted, dict) else ""
        section = section_for(heading, name)
        if section and url:
            files.append((section, name, url))
    return files, ignored


def _one_per_section(files: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """Keep the last zip for each section. A page should only have one."""
    chosen: dict[str, tuple[str, str, str]] = {}
    for item in files:
        chosen[item[0]] = item
    return [chosen[name] for name in ("Homepage", "On the Radar", "Whale trade") if name in chosen]


def _properties(section: str, tickers: dict, upload_id: str, filename: str) -> dict:
    properties = {
        "Name": {"title": [{"type": "text", "text": {"content": section}}]},
        PROP_SECTION: {"select": {"name": section}},
        PROP_OWNER: {"email": OWNER_EMAIL},
        PROP_STATUS: {"status": {"name": STATUS_PENDING}},
        PROP_ZIP: {"files": [{
            "name": filename,
            "type": "file_upload",
            "file_upload": {"id": upload_id},
        }]},
        PROP_LAST_LINKS: {"rich_text": []},
    }
    for position, ticker in tickers.items():
        properties[ticker_prop(int(position))] = {
            "rich_text": [{"type": "text", "text": {"content": str(ticker)}}],
        }
    return properties


def _row(section: str, action: str = "", page_id: str = "", tickers: dict | None = None,
         problems: list | None = None) -> dict:
    return {
        "section": section,
        "action": action,
        "page_id": page_id,
        "tickers": {str(position): ticker for position, ticker in (tickers or {}).items()},
        "problems": problems or [],
    }


def _plain(body: dict) -> str:
    return "".join(
        (part.get("plain_text") or "")
        for part in (body.get("rich_text") or [])
        if isinstance(part, dict)
    ).strip()


def _page_title(page: dict) -> str:
    props = page.get("properties") if isinstance(page.get("properties"), dict) else {}
    for key in ("Name", "title"):
        prop = props.get(key)
        if not isinstance(prop, dict):
            continue
        chunks = prop.get("title") or prop.get("rich_text") or []
        title = "".join(
            (part.get("plain_text") or "") for part in chunks if isinstance(part, dict)
        ).strip()
        if title:
            return title
    return ""


def _slug(section: str) -> str:
    return section.replace(" ", "_")


def _error_message(resp: requests.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return ""
    if isinstance(body, dict):
        return str(body.get("message") or "")
    return ""
