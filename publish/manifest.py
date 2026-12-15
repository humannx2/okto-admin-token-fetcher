"""Load the cards manifest Claude writes before a publish run.

Shape::

    {"cards": [{"carousel": "hp", "position": 2,
                "light": "hp_bipolar_light.png", "dark": "hp_bipolar_dark.png",
                "symbol": "BIPOLAR", "address": "<contract>",
                "network": "SOLANA",          # only when the address is ambiguous
                "deeplink": "dcxgo://..."}]}  # instead of address, for non-token cards

``light``/``dark`` are resolved relative to the manifest's folder.
"""

import json
from pathlib import Path

from publish.models import Card, PublishError

CAROUSELS = ("hp", "radar")


def load_manifest(path: Path) -> list[Card]:
    path = Path(path)
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise PublishError(f"Could not read manifest {path}: {e}") from e

    entries = raw.get("cards") if isinstance(raw, dict) else None
    if not isinstance(entries, list) or not entries:
        raise PublishError(f"Manifest {path} has no cards.")

    cards, seen = [], set()
    for i, entry in enumerate(entries, start=1):
        cards.append(_parse_card(entry, i, path.parent))
        slot = (cards[-1].carousel, cards[-1].position)
        if slot in seen:
            raise PublishError(f"card {i}: two cards target {slot[0]} position {slot[1]}.")
        seen.add(slot)
    return cards


def _parse_card(entry, index: int, base: Path) -> Card:
    where = f"card {index}"
    if not isinstance(entry, dict):
        raise PublishError(f"{where}: must be an object.")

    carousel = entry.get("carousel")
    if carousel not in CAROUSELS:
        raise PublishError(f"{where}: carousel {carousel!r} is not one of {', '.join(CAROUSELS)}.")

    position = entry.get("position")
    if not isinstance(position, int) or isinstance(position, bool) or position < 1:
        raise PublishError(f"{where}: position must be a whole number from 1 (got {position!r}).")

    for key in ("light", "dark"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise PublishError(f"{where}: {key} image path is required.")

    address = _opt_str(entry.get("address"))
    deeplink = _opt_str(entry.get("deeplink"))
    if not address and not deeplink:
        raise PublishError(f"{where}: give either a token address or an explicit deeplink.")

    return Card(
        carousel=carousel,
        position=position,
        light=base / entry["light"],
        dark=base / entry["dark"],
        symbol=_opt_str(entry.get("symbol")),
        address=address,
        network=_opt_str(entry.get("network")),
        deeplink=deeplink,
    )


def _opt_str(value):
    return value.strip() if isinstance(value, str) and value.strip() else None
