"""Turn Claude's Tasks uploads into SDUI card-drop rows.

Claude writes on the Tasks database. This job downloads those zips, keeps
Homepage, On the Radar, and Whale trade, and creates or updates one Pending
row per section in the SDUI card drops database. Market outlook and Scalp
setups are ignored. Filenames are rewritten to ``1_ANT_light.png``.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field

from publish.notion_contract import CARD_COUNT, OWNER_EMAIL

# The Tasks database Claude can edit. SDUI card drops stays private to this tool.
TASKS_DATABASE_ID = "431e14bf-195d-80f7-aede-c4f6a45aa734"

SECTION_HOMEPAGE = "Homepage"
SECTION_RADAR = "On the Radar"
SECTION_WHALE = "Whale trade"
SECTIONS = (SECTION_HOMEPAGE, SECTION_RADAR, SECTION_WHALE)

_PNG_NAME = re.compile(
    r"^(?:home-)?([1-4])[-_](.+?)_(light|dark)\.png$",
    re.IGNORECASE,
)
_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,31}$")
_PAGE_ID = re.compile(r"([0-9a-fA-F]{32})")


@dataclass
class NormalizedSection:
    section: str
    tickers: dict[int, str]
    zip_bytes: bytes
    zip_name: str


@dataclass
class SyncPlan:
    sections: list[NormalizedSection] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def page_id_from_reference(value: str) -> str:
    """A Notion URL or a dashed/undashed id, as ``8-4-4-4-12``."""
    match = None
    for match in _PAGE_ID.finditer(value or ""):
        pass
    if match is None:
        raise ValueError(f"No Notion page id in {value!r}.")
    hexid = match.group(1).lower()
    return f"{hexid[0:8]}-{hexid[8:12]}-{hexid[12:16]}-{hexid[16:20]}-{hexid[20:32]}"


def plan_from_zips(named_zips: list[tuple[str, bytes]]) -> SyncPlan:
    """``named_zips`` is ``(filename, zip bytes)`` from one Tasks page."""
    plan = SyncPlan()
    slots: dict[str, dict[tuple[int, str], tuple[str, bytes]]] = {name: {} for name in SECTIONS}
    for filename, blob in named_zips:
        kind = _zip_kind(filename)
        if kind == "skip":
            plan.skipped.append(filename)
            continue
        if kind is None:
            plan.problems.append(f"Could not tell which section {filename} belongs to.")
            continue
        try:
            archive = zipfile.ZipFile(io.BytesIO(blob))
        except zipfile.BadZipFile:
            plan.problems.append(f"{filename} is not a valid zip.")
            continue
        with archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                base = info.filename.replace("\\", "/").split("/")[-1]
                parsed = parse_png_name(base)
                if parsed is None:
                    if base.lower().endswith(".png"):
                        plan.problems.append(f"Unexpected file {base} in {filename}.")
                    continue
                position, ticker, theme = parsed
                section = _section_for_file(kind, base)
                current = slots[section].get((position, theme))
                incoming = (ticker, archive.read(info))
                if current is not None and current != incoming:
                    plan.problems.append(
                        f"{section} card {position} {theme} is in more than one file."
                    )
                    continue
                slots[section][(position, theme)] = incoming

    for section in SECTIONS:
        built = _build_section(section, slots[section])
        if isinstance(built, str):
            if slots[section]:
                plan.problems.append(built)
            continue
        plan.sections.append(built)
    return plan


def parse_png_name(name: str) -> tuple[int, str, str] | None:
    """``(position, ticker, theme)`` from Claude's names or the schema names.

    ``home-4-S&P500_light.png`` and ``1_WhaleFavourite_ANT_light.png`` both
    become ticker ``SP500`` and ``ANT``. The words before the last underscore
    are a label, not the ticker.
    """
    match = _PNG_NAME.match(name or "")
    if not match:
        return None
    raw = match.group(2).split("_")[-1].replace("&", "")
    ticker = raw.upper()
    if not _TICKER.match(ticker):
        return None
    return int(match.group(1)), ticker, match.group(3).lower()


def _zip_kind(filename: str) -> str | None:
    folded = filename.lower().replace("-", " ").replace("_", " ")
    if "outlook" in folded or "scalp" in folded:
        return "skip"
    if "whale" in folded:
        return "whale"
    if "home" in folded and "radar" in folded:
        return "split"
    if "radar" in folded:
        return "radar"
    if "home" in folded:
        return "home"
    return None


def _section_for_file(kind: str, basename: str) -> str:
    if kind == "whale":
        return SECTION_WHALE
    if kind == "radar":
        return SECTION_RADAR
    if kind == "home":
        return SECTION_HOMEPAGE
    if basename.lower().startswith("home-"):
        return SECTION_HOMEPAGE
    return SECTION_RADAR


def _build_section(section: str, slots: dict) -> NormalizedSection | str:
    tickers: dict[int, str] = {}
    files: list[tuple[str, bytes]] = []
    for position in range(1, CARD_COUNT + 1):
        light = slots.get((position, "light"))
        dark = slots.get((position, "dark"))
        if light is None or dark is None:
            return f"{section} is missing a light or dark PNG for card {position}."
        if light[0] != dark[0]:
            return f"{section} card {position} light ticker {light[0]} does not match dark ticker {dark[0]}."
        tickers[position] = light[0]
        files.append((f"{position}_{light[0]}_light.png", light[1]))
        files.append((f"{position}_{dark[0]}_dark.png", dark[1]))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, blob in files:
            archive.writestr(name, blob)
    safe = section.replace(" ", "_")
    return NormalizedSection(section, tickers, buffer.getvalue(), f"{safe}.zip")
