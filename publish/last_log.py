"""The last SDUI link that was actually published, per section and card."""

import json
from datetime import datetime
from pathlib import Path


def load_log(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def last_sdui(log: dict, section: str, position: int) -> str | None:
    cards = (log.get(section) or {}).get("cards") or []
    for card in cards:
        if isinstance(card, dict) and card.get("position") == position and card.get("sdui_url"):
            return card["sdui_url"]
    return None


def write_section(path: Path, section: str, page_id: str, cards: list[dict], when: datetime) -> None:
    """Replace that section's record. Other sections stay as they were."""
    log = load_log(path)
    log[section] = {
        "published_at": when.isoformat(),
        "page_id": page_id,
        "cards": cards,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(log, indent=2))
    tmp.replace(path)


def format_last_links(cards: list[dict]) -> str:
    lines = []
    for card in cards:
        lines.append(f"{card['position']} {card['ticker']} {card['sdui_url']}")
    return "\n".join(lines)
