"""The Notion drop Claude Code writes, and this app reads.

One database row is one dashboard section. Its zip replaces that carousel's
four cards, in order. Deeplinks are built only from the Ticker 1–4
properties. A filename ticker is checked against those properties and is
never used on its own.

Zip entries, positions 1–4::

    1_BTC_light.png
    1_BTC_dark.png
    …
    4_DOGE_dark.png

Anything else in the zip (``.DS_Store``, ``__MACOSX``) is ignored. An
unexpected PNG refuses the section.
"""

import re

OWNER_EMAIL = "adi.vaish03@gmail.com"
CARD_COUNT = 4

PROP_SECTION = "Section"
PROP_OWNER = "Owner"
PROP_STATUS = "Status"
PROP_ZIP = "Zip"
PROP_LAST_LINKS = "Last links"
STATUS_PENDING = "Pending"
STATUS_PUBLISHED = "Published"

# Kept next to the parser so a schema change and the reader stay one edit.
SCHEMA_SQL = """
CREATE TABLE (
  "Name" TITLE,
  "Section" SELECT('Homepage':blue, 'On the Radar':orange, 'Whale trade':purple),
  "Owner" EMAIL,
  "Status" STATUS('Pending':yellow:to_do, 'Published':green:complete),
  "Zip" FILES,
  "Ticker 1" RICH_TEXT,
  "Ticker 2" RICH_TEXT,
  "Ticker 3" RICH_TEXT,
  "Ticker 4" RICH_TEXT,
  "Last links" RICH_TEXT
)
""".strip()

# 1_BTC_light.png — ticker is checked, not trusted, against Notion.
ZIP_ENTRY_RE = re.compile(
    r"^([1-4])_([A-Za-z0-9][A-Za-z0-9._-]{0,31})_(light|dark)\.png$",
    re.IGNORECASE,
)

NOTION_VERSION = "2022-06-28"
MAX_ZIP_BYTES = 45 * 1024 * 1024
MAX_ZIP_ENTRIES = 40


def ticker_prop(position: int) -> str:
    return f"Ticker {position}"
