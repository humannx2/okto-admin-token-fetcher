"""Find a card in a homepage carousel by the position the dashboard shows.

``list_cards`` deliberately mirrors ``groupIntoCards`` in
``static/js/panels/widget-edit.js`` so "card 3" here is "Card 3" in the
Carousels tab. Change both together.
"""

from config import HOMEPAGE_WIDGETS, SECTION_TARGETS
from publish.models import CarouselCard, PublishError

CAROUSEL_LABELS = {row["carousel"]: row["label"] for row in SECTION_TARGETS}


def carousel_widget_id(carousel: str) -> str:
    label = CAROUSEL_LABELS.get(carousel)
    for widget in HOMEPAGE_WIDGETS:
        if widget["label"] == label:
            return widget["widget_id"]
    raise PublishError(f"No widget labelled {label!r} in config.HOMEPAGE_WIDGETS.")


def carousel_label(carousel: str) -> str:
    return CAROUSEL_LABELS[carousel]


def list_cards(editables: list[dict]) -> list[CarouselCard]:
    order: list[dict] = []
    by_key: dict[tuple, dict] = {}

    for e in editables:
        key = _component_key(e.get("path"))
        group = by_key.get(key)
        if group is None:
            group = {"preview": None, "routes": [], "component_path": key}
            by_key[key] = group
            order.append(group)
        if e.get("kind") == "preview_url":
            if group["preview"] is None:
                group["preview"] = e
            else:
                # A second image on one component is its own card, placed here.
                order.append({"preview": e, "routes": [], "component_path": key})
        else:
            group["routes"].append(e)

    return [
        CarouselCard(position=i, component_path=g["component_path"],
                     preview=g["preview"], routes=tuple(g["routes"]))
        for i, g in enumerate(order, start=1)
    ]


def card_at(editables: list[dict], position: int) -> CarouselCard:
    cards = list_cards(editables)
    if not 1 <= position <= len(cards):
        raise PublishError(f"position {position} — carousel has {len(cards)} cards.")
    card = cards[position - 1]
    if card.preview is None:
        raise PublishError(f"card {position} has no image (preview_url) to replace.")
    taps = [r for r in card.routes if r.get("label") == "on_tap route"]
    if len(taps) != 1:
        found = "no" if not taps else f"{len(taps)}"
        raise PublishError(f"card {position} has {found} on_tap route(s); expected exactly one.")
    return card


def on_tap_route(card: CarouselCard) -> dict:
    return next(r for r in card.routes if r.get("label") == "on_tap route")


def _component_key(path) -> tuple:
    """Path prefix before ``data`` (else before ``commands``, else all but last)."""
    if not isinstance(path, list):
        return ()
    for marker in ("data", "commands"):
        if marker in path:
            return tuple(path[: path.index(marker)])
    return tuple(path[:-1])
