"""Work out what a publish run will change, without changing anything."""

import hashlib
from datetime import date
from pathlib import Path

from publish.bff_client import BffError
from publish.carousel import card_at, carousel_label, carousel_widget_id, list_cards, on_tap_route
from publish.hosted import fetch_hosted
from publish.images import validate_pair
from publish.links import make_base_name, resolve_deeplink, sdui_image_url, theme_urls
from publish.models import Card, PlannedCard, PublishError


def build_plan(cards: list[Card], bff, day: date, overwrite: bool = False,
               fetch=fetch_hosted) -> list[PlannedCard]:
    """One ``PlannedCard`` per card, in order. A dead cookie raises ``BffError``."""
    details: dict[str, object] = {}
    names: set[str] = set()
    plan = []
    for card in cards:
        pc = PlannedCard(card=card)
        try:
            _plan_card(pc, bff, day, overwrite, fetch, details, names)
        except BffError as e:
            if e.expired:
                raise
            pc.problems.append(str(e))
        except PublishError as e:
            pc.problems.append(str(e))
        plan.append(pc)
    return plan


def _plan_card(pc: PlannedCard, bff, day, overwrite, fetch, details, names) -> None:
    card = pc.card
    pc.widget_id = carousel_widget_id(card.carousel)
    if pc.widget_id not in details:
        try:
            details[pc.widget_id] = bff.widget_detail(pc.widget_id)
        except BffError as e:
            if e.expired:
                raise
            details[pc.widget_id] = e
    detail = details[pc.widget_id]
    if isinstance(detail, Exception):
        raise PublishError(f"Could not read {carousel_label(card.carousel)}: {detail}")

    editables = (detail.get("widget") or {}).get("editables") or []
    target = card_at(editables, card.position)
    image, link = target.preview, on_tap_route(target)
    dims = {d.get("label"): d.get("value") for d in image.get("dimensions") or []}

    pc.problems.extend(validate_pair(card.light, card.dark, dims.get("width"), dims.get("height")))

    pc.base_name = make_base_name(card.carousel, card.symbol, day)
    if pc.base_name in names:
        raise PublishError(f"another card in this run already uses the file name {pc.base_name}.png; "
                           "give the cards different symbols.")
    names.add(pc.base_name)
    pc.sdui_url = sdui_image_url(pc.base_name)
    pc.deeplink = resolve_deeplink(card, bff)

    pc.edits = [{"path": list(image["path"]), "value": pc.sdui_url},
                {"path": list(link["path"]), "value": pc.deeplink}]
    pc.old_values = {tuple(image["path"]): image.get("value"), tuple(link["path"]): link.get("value")}

    if pc.problems:
        return  # unreadable images: no point comparing them with the CDN
    local = {"light": Path(card.light).read_bytes(), "dark": Path(card.dark).read_bytes()}
    for theme, url in theme_urls(pc.sdui_url).items():
        hosted = fetch(url)
        if hosted is None:
            pc.upload_needed = True
        elif hosted != local[theme]:
            if overwrite:
                pc.upload_needed = pc.overwrites = True
            else:
                pc.problems.append(f"{url} already holds a different image; rerun with --overwrite "
                                   "to replace it, or change the symbol.")
    if pc.overwrites:
        others = [c.position for c in list_cards(editables)
                  if c.preview and c.preview.get("value") == pc.sdui_url and c.position != card.position]
        if others:
            pc.problems.append(f"{pc.base_name}.png is also shown on card {', '.join(map(str, others))}; "
                               "overwriting it would change that card too. Use a different symbol.")


def render_table(plan: list[PlannedCard]) -> str:
    rows = [
        "| # | Carousel | Card | Image now → new | Deeplink now → new | Status |",
        "|---|---|---|---|---|---|",
    ]
    links = []
    for i, pc in enumerate(plan, start=1):
        old = list(pc.old_values.values())
        old_img, old_link = (old + ["?", "?"])[:2]
        status = "ready" + ("" if pc.upload_needed else " (images already hosted)") if pc.ok \
            else "REFUSED: " + "; ".join(pc.problems)
        rows.append(
            f"| {i} | {carousel_label(pc.card.carousel)} | {pc.card.position} | "
            f"{_cell(old_img)} → {_cell(pc.sdui_url)} | {_cell(old_link)} → {_cell(pc.deeplink)} | "
            f"{_cell(status)} |"
        )
        if pc.sdui_url:
            urls = theme_urls(pc.sdui_url)
            links.append(f"- #{i} light: {urls['light']}\n- #{i} dark: {urls['dark']}")
    return "\n".join(rows + ([""] + links if links else []))


def _cell(value) -> str:
    return "—" if value in (None, "") else str(value).replace("|", "\\|")


def approval_record(pc: PlannedCard) -> dict:
    """What the operator approved for this card, for ``apply`` to hold the run to."""
    def digest(path):
        try:
            return hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except OSError:
            return None
    return {
        "carousel": pc.card.carousel,
        "position": pc.card.position,
        "base_name": pc.base_name,
        "edits": pc.edits,
        "old_values": [[list(p), v] for p, v in pc.old_values.items()],
        "light_sha256": digest(pc.card.light),
        "dark_sha256": digest(pc.card.dark),
    }


def hold_to_approved(plan: list[PlannedCard], approved: list[dict]) -> None:
    """Refuse every card that no longer matches the preview the operator approved."""
    if len(plan) != len(approved):
        for pc in plan:
            pc.problems.append("the manifest changed since the preview you approved; run plan again.")
        return
    labels = {"base_name": "file name", "edits": "new values", "old_values": "card's current values",
              "light_sha256": "light image", "dark_sha256": "dark image"}
    for pc, then in zip(plan, approved):
        now = approval_record(pc)
        changed = [label for key, label in labels.items() if now.get(key) != then.get(key)]
        if (now["carousel"], now["position"]) != (then.get("carousel"), then.get("position")):
            changed.insert(0, "target card")
        if changed:
            pc.problems.append(f"changed since the preview you approved ({', '.join(changed)}); "
                               "run plan again and re-check.")
