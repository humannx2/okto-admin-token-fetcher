"""Turn a Tasks upload into the SDUI zip contract.

Claude writes zips on a Tasks page, under headings. Homepage, On the Radar,
and Whale trade are kept. Market Outlook and Scalp setups are ignored.
Card names are rewritten to ``1_TICKER_light.png`` when they are not already
in that shape. ``S&P500`` becomes ``SP500``. A whale label such as
``1_WhaleFavourite_ANT_light.png`` keeps only the last segment, ``ANT``.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from publish.notion_contract import CARD_COUNT, MAX_ZIP_BYTES, MAX_ZIP_ENTRIES
from publish.zipdrop import extract_zip

SECTIONS = ("Homepage", "On the Radar", "Whale trade")

_HEADINGS = {
    "homepage": "Homepage",
    "home page": "Homepage",
    "on the radar": "On the Radar",
    "whale trade": "Whale trade",
    "whale trades": "Whale trade",
}

_SKIP = ("market outlook", "scalp")

# home-1-ANT_light.png, 1-ANT_light.png, 1_WhaleFavourite_ANT_light.png
_LOOSE_NAME = re.compile(
    r"^(?:home-)?([1-4])[-_](.+)_(light|dark)\.png$",
    re.IGNORECASE,
)
_TICKER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


@dataclass
class NormalizedZip:
    data: bytes
    tickers: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)


def section_for(heading: str | None, filename: str) -> str | None:
    """Section this file belongs to, or None when it should be ignored."""
    folded = (heading or "").strip().casefold()
    if folded and any(marker in folded for marker in _SKIP):
        return None
    if folded in _HEADINGS:
        return _HEADINGS[folded]
    return _section_from_filename(filename)


def normalize_zip(data: bytes, dest: Path) -> NormalizedZip:
    """Return a schema zip and the four tickers, or problems and no bytes."""
    if len(data) > MAX_ZIP_BYTES:
        return NormalizedZip(b"", {}, ["Zip is larger than 45 MB."])
    cards, problems = extract_zip(data, dest)
    if not problems and len(cards) == CARD_COUNT:
        return NormalizedZip(data, {card.position: _clean_ticker(card.filename_ticker) for card in cards}, [])
    rebuilt, tickers, rebuild_problems = _rebuild(data)
    if rebuild_problems:
        return NormalizedZip(b"", {}, rebuild_problems)
    check, check_problems = extract_zip(rebuilt, dest / "rebuilt")
    if check_problems or len(check) != CARD_COUNT:
        return NormalizedZip(b"", {}, check_problems or ["Zip did not produce four cards."])
    return NormalizedZip(rebuilt, tickers, [])


def _section_from_filename(filename: str) -> str | None:
    stem = Path(filename).name.casefold()
    if any(marker in stem for marker in _SKIP) or "outlook" in stem:
        return None
    compact = stem.replace("-", "_")
    if compact.startswith("homepage") or compact.startswith("home_"):
        return "Homepage"
    if "whale" in compact:
        return "Whale trade"
    if "on_the_radar" in compact or compact.startswith("radar"):
        return "On the Radar"
    return None


def _clean_ticker(raw: str) -> str:
    text = raw.replace("&", "").strip()
    if "_" in text:
        text = text.rsplit("_", 1)[-1]
    return text.upper()


def _rebuild(data: bytes) -> tuple[bytes, dict, list[str]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return b"", {}, ["Zip is not a valid .zip file."]
    problems: list[str] = []
    found: dict[tuple[int, str], tuple[str, bytes]] = {}
    with archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        if len(entries) > MAX_ZIP_ENTRIES:
            return b"", {}, [f"Zip has too many files ({len(entries)})."]
        for info in entries:
            base = Path(info.filename).name
            if not base or base.startswith(".") or base.startswith("__"):
                continue
            match = _LOOSE_NAME.match(base)
            if not match:
                if base.lower().endswith(".png"):
                    problems.append(f"Could not read a card name from {base}.")
                continue
            ticker = _clean_ticker(match.group(2))
            if not _TICKER.match(ticker):
                problems.append(f"{base} has no usable ticker.")
                continue
            position = int(match.group(1))
            theme = match.group(3).lower()
            key = (position, theme)
            if key in found:
                problems.append(f"Duplicate {theme} image for card {position}.")
                continue
            found[key] = (ticker, archive.read(info))

    tickers: dict[int, str] = {}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as out:
        for position in range(1, CARD_COUNT + 1):
            light = found.get((position, "light"))
            dark = found.get((position, "dark"))
            if light is None or dark is None:
                problems.append(f"Card {position} needs both a light and a dark PNG.")
                continue
            if light[0] != dark[0]:
                problems.append(
                    f"Card {position} light ticker {light[0]} does not match dark ticker {dark[0]}."
                )
                continue
            tickers[position] = light[0]
            out.writestr(f"{position}_{light[0]}_light.png", light[1])
            out.writestr(f"{position}_{light[0]}_dark.png", dark[1])
    if problems or len(tickers) != CARD_COUNT:
        return b"", {}, problems or ["Zip did not produce four cards."]
    return buffer.getvalue(), tickers, []
