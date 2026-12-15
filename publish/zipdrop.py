"""Unpack a section zip into four light/dark pairs."""

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

from config import MAX_IMAGE_BYTES
from publish.notion_contract import CARD_COUNT, MAX_ZIP_ENTRIES, ZIP_ENTRY_RE


@dataclass(frozen=True)
class ZipCard:
    position: int
    filename_ticker: str
    light: Path
    dark: Path


def extract_zip(data: bytes, dest: Path) -> tuple[list[ZipCard], list[str]]:
    """Write the four pairs under ``dest``. Problems refuse the whole zip."""
    if len(data) > 45 * 1024 * 1024:
        return [], ["Zip is larger than 45 MB."]
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return [], ["Zip is not a valid .zip file."]

    problems: list[str] = []
    found: dict[tuple[int, str], tuple[str, bytes]] = {}
    with archive:
        entries = archive.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            return [], [f"Zip has too many files ({len(entries)})."]
        for info in entries:
            if info.is_dir():
                continue
            base = _safe_base(info.filename)
            if base is None:
                continue
            match = ZIP_ENTRY_RE.match(base)
            if not match:
                if base.lower().endswith(".png"):
                    problems.append(f"Unexpected file {base}. Use names like 1_BTC_light.png.")
                continue
            if info.file_size > MAX_IMAGE_BYTES:
                problems.append(f"{base} is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
                continue
            position = int(match.group(1))
            ticker = match.group(2)
            theme = match.group(3).lower()
            key = (position, theme)
            if key in found:
                problems.append(f"Duplicate {theme} image for card {position}.")
                continue
            found[key] = (ticker, archive.read(info))

    dest.mkdir(parents=True, exist_ok=True)
    cards: list[ZipCard] = []
    for position in range(1, CARD_COUNT + 1):
        light = found.get((position, "light"))
        dark = found.get((position, "dark"))
        if light is None or dark is None:
            problems.append(f"Card {position} needs both a light and a dark PNG.")
            continue
        if light[0].casefold() != dark[0].casefold():
            problems.append(
                f"Card {position} light ticker {light[0]} does not match dark ticker {dark[0]}."
            )
            continue
        light_path = dest / f"{position}_light.png"
        dark_path = dest / f"{position}_dark.png"
        light_path.write_bytes(light[1])
        dark_path.write_bytes(dark[1])
        cards.append(ZipCard(position, light[0], light_path, dark_path))
    return cards, problems


def ticker_mismatches(cards: list[ZipCard], notion_tickers: dict[int, str]) -> list[str]:
    """Filename tickers must equal the Notion properties. The deeplink uses Notion."""
    problems = []
    by_pos = {card.position: card for card in cards}
    for position in range(1, CARD_COUNT + 1):
        notion = (notion_tickers.get(position) or "").strip()
        card = by_pos.get(position)
        if not notion:
            problems.append(f"Ticker {position} is empty in Notion.")
            continue
        if card is None:
            continue
        if notion.casefold() != card.filename_ticker.casefold():
            problems.append(
                f"Card {position} file ticker {card.filename_ticker} does not match "
                f"Notion ticker {notion}."
            )
    return problems


def _safe_base(name: str) -> str | None:
    cleaned = (name or "").replace("\\", "/")
    parts = [part for part in cleaned.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    if any(part == "__MACOSX" or part.startswith("__MACOSX") for part in parts):
        return None
    base = parts[-1]
    if not base or base.startswith("."):
        return None
    return base
