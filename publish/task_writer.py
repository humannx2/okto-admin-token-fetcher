"""Read zip files off a Tasks page and write SDUI card-drop rows."""

from publish.notion_client import (
    API,
    NotionDrops,
    NotionError,
    _default_session,
    notion_credentials,
)
from publish.notion_contract import (
    NOTION_VERSION,
    OWNER_EMAIL,
    PROP_OWNER,
    PROP_SECTION,
    PROP_STATUS,
    PROP_ZIP,
    STATUS_PENDING,
    ticker_prop,
)
from publish.task_sync import SECTIONS, SyncPlan, plan_from_zips, page_id_from_reference


class TaskWriter:
    def __init__(self, token: str, database_id: str, session=None):
        self._token = token
        self.database_id = database_id
        self._session = session or _default_session()
        self._reader = NotionDrops(token, database_id, work_dir=_nowhere(), session=self._session)

    def sync_page(self, page: str) -> dict:
        page_id = page_id_from_reference(page)
        named = self._zip_files(page_id)
        if not named:
            raise NotionError(f"No zip files on Tasks page {page_id}.")
        plan = plan_from_zips(named)
        written = [self._upsert(section) for section in plan.sections]
        return {
            "page_id": page_id,
            "written": written,
            "skipped": plan.skipped,
            "problems": plan.problems,
        }

    def _zip_files(self, page_id: str) -> list[tuple[str, bytes]]:
        found = []
        cursor = None
        while True:
            path = f"/blocks/{page_id}/children?page_size=100"
            if cursor:
                path += f"&start_cursor={cursor}"
            data = self._reader._request("GET", path, {})
            for block in data.get("results") or []:
                name, url = _file_url(block)
                if not name or not url or not name.lower().endswith(".zip"):
                    continue
                found.append((name, self._reader._download(url)))
            if not data.get("has_more"):
                return found
            cursor = data.get("next_cursor")

    def _upsert(self, section) -> dict:
        existing = self._pending(section.section)
        file_id = self._upload(section.zip_name, section.zip_bytes)
        properties = _properties(section, file_id)
        if existing:
            page_id = existing
            self._reader._request("PATCH", f"/pages/{page_id}", {"properties": properties})
            action = "updated"
        else:
            created = self._reader._request("POST", "/pages", {
                "parent": {"database_id": self.database_id},
                "properties": properties,
            })
            page_id = created.get("id")
            action = "created"
        return {
            "action": action,
            "section": section.section,
            "page_id": page_id,
            "tickers": [section.tickers[i] for i in range(1, 5)],
            "zip_name": section.zip_name,
        }

    def _pending(self, section: str) -> str | None:
        data = self._reader._request("POST", f"/databases/{self.database_id}/query", {
            "page_size": 5,
            "filter": {"and": [
                {"property": PROP_SECTION, "select": {"equals": section}},
                {"property": PROP_STATUS, "status": {"equals": STATUS_PENDING}},
                {"property": PROP_OWNER, "email": {"equals": OWNER_EMAIL}},
            ]},
        })
        results = [row for row in (data.get("results") or []) if isinstance(row, dict) and row.get("id")]
        return results[0]["id"] if results else None

    def _upload(self, filename: str, blob: bytes) -> str:
        created = self._reader._request("POST", "/file_uploads", {
            "mode": "single_part",
            "filename": filename,
            "content_type": "application/zip",
        })
        file_id = created.get("id")
        if not file_id:
            raise NotionError(f"Notion did not accept the upload of {filename}.")
        try:
            resp = self._session.post(
                f"{API}/file_uploads/{file_id}/send",
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Notion-Version": NOTION_VERSION,
                },
                files={"file": (filename, blob, "application/zip")},
                timeout=60,
            )
        except Exception as exc:
            raise NotionError(f"Upload of {filename} failed: {exc}") from exc
        if not 200 <= resp.status_code < 300:
            message = ""
            try:
                message = (resp.json() or {}).get("message") or ""
            except ValueError:
                message = (resp.text or "")[:200]
            raise NotionError(message or f"Upload of {filename} returned {resp.status_code}.")
        return file_id


def _properties(section, file_id: str) -> dict:
    properties = {
        "Name": {"title": [{"type": "text", "text": {"content": section.section}}]},
        PROP_SECTION: {"select": {"name": section.section}},
        PROP_OWNER: {"email": OWNER_EMAIL},
        PROP_STATUS: {"status": {"name": STATUS_PENDING}},
        PROP_ZIP: {"files": [{
            "name": section.zip_name,
            "type": "file_upload",
            "file_upload": {"id": file_id},
        }]},
    }
    for position, ticker in section.tickers.items():
        properties[ticker_prop(position)] = {
            "rich_text": [{"type": "text", "text": {"content": ticker}}],
        }
    return properties


def _file_url(block: dict) -> tuple[str, str]:
    if not isinstance(block, dict) or block.get("type") != "file":
        return "", ""
    body = block.get("file") or {}
    name = body.get("name") or ""
    hosted = body.get("file") if body.get("type", "file") == "file" else body.get("external")
    if not isinstance(hosted, dict):
        hosted = body.get("file") or body.get("external") or {}
    return name, (hosted.get("url") or "") if isinstance(hosted, dict) else ""


def _nowhere():
    from pathlib import Path
    return Path(".")


def sync_page(page: str) -> dict:
    token, database_id = notion_credentials()
    return TaskWriter(token, database_id).sync_page(page)


# Imported so a caller can see which sections this job will write.
__all__ = ["SECTIONS", "SyncPlan", "sync_page", "plan_from_zips"]
