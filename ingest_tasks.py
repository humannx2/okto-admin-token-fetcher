#!/usr/bin/env python3
"""Copy the newest Tasks card upload into the SDUI card-drops database.

Does not publish carousels. Run Publish from Notion after this when the
rows look right.

    python3 ingest_tasks.py
"""

import tempfile
from pathlib import Path

from publish.notion_client import NotionError
from publish.tasks_ingest import sync_tasks


def main() -> int:
    try:
        with tempfile.TemporaryDirectory(prefix="tasks-ingest-") as work:
            result = sync_tasks(Path(work))
    except NotionError as exc:
        print(exc)
        return 1
    title = result.get("source_title") or result.get("source_page_id") or "Tasks"
    print(title)
    ignored = result.get("ignored") or []
    if ignored:
        print("Ignored: " + ", ".join(ignored))
    sections = result.get("sections") or []
    if not sections:
        print(result.get("message") or "Nothing to copy.")
        return 0
    for row in sections:
        tickers = ", ".join(
            f"{position} {row['tickers'][position]}"
            for position in ("1", "2", "3", "4")
            if position in (row.get("tickers") or {})
        )
        problems = row.get("problems") or []
        if problems:
            print(f"{row['section']}: {'; '.join(problems)}")
            continue
        print(f"{row['section']}: {row['action']} ({tickers})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
