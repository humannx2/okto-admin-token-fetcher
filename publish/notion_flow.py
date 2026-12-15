"""Turn pending Notion drops into a preview, then publish only what was approved.

Preview never uploads and never writes a widget. Publish refuses to run
unless the caller passes ``confirm=True`` together with the preview's
approval snapshot, and it re-checks that snapshot against a fresh read
before anything is uploaded.
"""

import re
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from publish.apply import COOKIE_EXPIRED, apply_plan
from publish.carousel import list_cards
from publish.hosted import fetch_hosted
from publish.last_log import format_last_links, last_sdui, load_log, write_section
from publish.links import deeplink_for_ticker
from publish.models import Card, PlannedCard, PublishError
from publish.notion_client import NotionDrops, NotionError, SectionDrop, notion_credentials
from publish.notion_contract import CARD_COUNT
from publish.planner import approval_record, build_plan, hold_to_approved
from publish.sections import target_for_section, widget_id_for_label
from publish.zipdrop import ticker_mismatches

ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT / "logs" / "last-published.json"
PREVIEW_ROOT = ROOT / "logs" / "notion-previews"
BACKUP_DIR = ROOT / "backups"

APPROVAL_REQUIRED = "Approval is required before anything is published to production."


@dataclass
class SectionPlan:
    page_id: str
    section: str
    ready: bool = False
    problems: list = field(default_factory=list)
    cards: list[PlannedCard] = field(default_factory=list)


class _CachingBff:
    """One widget read per id, shared by the card-count check and ``build_plan``."""

    def __init__(self, bff):
        self._bff = bff
        self._widgets = {}

    def widget_detail(self, widget_id):
        if widget_id not in self._widgets:
            self._widgets[widget_id] = self._bff.widget_detail(widget_id)
        return self._widgets[widget_id]

    def __getattr__(self, name):
        return getattr(self._bff, name)


def plan_drops(drops: list[SectionDrop], bff, day: date, log: dict,
               fetch=fetch_hosted) -> list[SectionPlan]:
    """One plan per drop. A section is ready only when all four cards are."""
    bff = _CachingBff(bff)
    seen: dict[str, list[SectionPlan]] = {}
    plans = []
    for drop in drops:
        plan = _plan_drop(drop, bff, day, log, fetch)
        plans.append(plan)
        if drop.section:
            seen.setdefault(drop.section, []).append(plan)
    for group in seen.values():
        if len(group) < 2:
            continue
        for plan in group:
            plan.ready = False
            plan.problems.append(
                f"More than one pending {plan.section} drop. Publish or archive the extra row."
            )
    return plans


def preview_payload(plans: list[SectionPlan], day: date, preview_id: str | None,
                    log: dict) -> dict:
    sections = [_section_json(plan, preview_id, log) for plan in plans]
    ready = [plan for plan in plans if plan.ready]
    approval = None
    if ready:
        approval = {
            "day": day.isoformat(),
            "sections": [
                {
                    "page_id": plan.page_id,
                    "section": plan.section,
                    "cards": [approval_record(pc) for pc in plan.cards],
                }
                for plan in ready
            ],
        }
    message = None
    if not sections:
        message = "No pending drops from adi.vaish03@gmail.com."
    return {"sections": sections, "approval": approval, "preview_id": preview_id, "message": message}


def stash_preview_images(plans: list[SectionPlan], preview_id: str,
                         root: Path = PREVIEW_ROOT) -> None:
    dest = root / preview_id
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for plan in plans:
        slug = preview_slug(plan.section)
        for pc in plan.cards:
            for theme, path in (("light", pc.card.light), ("dark", pc.card.dark)):
                target = dest / f"{slug}-{pc.card.position}-{theme}.png"
                target.write_bytes(Path(path).read_bytes())


def publish_approved(plans: list[SectionPlan], approval: dict, bff, *,
                     backup_dir: Path, log_path: Path, now: datetime,
                     fetch=fetch_hosted, mark_published=None) -> dict:
    """Upload and save the sections that still match ``approval``.

    ``mark_published(page_id, last_links_text)`` runs only after all four
    cards of that section verify as published. A section that drifted since
    the preview is left untouched.
    """
    approved_sections = _approved_sections(approval)
    by_key = {(plan.page_id, plan.section): plan for plan in plans}
    to_apply: list[tuple[SectionPlan, PlannedCard]] = []
    refused = []
    for item in approved_sections:
        plan = by_key.get((item["page_id"], item["section"]))
        problems = _reject_reasons(plan, item["cards"])
        if problems:
            refused.append({"section": item["section"], "page_id": item["page_id"], "problems": problems})
            continue
        to_apply.extend((plan, pc) for pc in plan.cards)

    published = []
    results = []
    if to_apply:
        applied = apply_plan([pc for _, pc in to_apply], bff, backup_dir, now, fetch=fetch)
        grouped: dict[tuple, list] = {}
        for (plan, pc), result in zip(to_apply, applied):
            grouped.setdefault((plan.page_id, plan.section), []).append((plan, pc, result))
            results.append({
                "section": plan.section,
                "position": pc.card.position,
                "status": result.status,
                "sdui_url": result.sdui_url,
                "error": result.error,
            })
        for key, rows in grouped.items():
            plan = rows[0][0]
            if len(rows) != CARD_COUNT or any(result.status != "published" for _, _, result in rows):
                problems = [result.error for _, _, result in rows if result.error]
                refused.append({
                    "section": plan.section,
                    "page_id": plan.page_id,
                    "problems": problems or ["Not every card in this section was published."],
                })
                continue
            cards = [_published_card(pc, result) for _, pc, result in rows]
            write_section(log_path, plan.section, plan.page_id, cards, now)
            notion_error = None
            if mark_published is not None:
                try:
                    mark_published(plan.page_id, format_last_links(cards))
                except NotionError as exc:
                    notion_error = str(exc)
            published.append({
                "section": plan.section,
                "page_id": plan.page_id,
                "cards": cards,
                "notion_error": notion_error,
            })
    return {"published": published, "refused": refused, "results": results}


def run_preview(bff, day: date, *, work_dir: Path, preview_root: Path = PREVIEW_ROOT,
                log_path: Path = LOG_PATH, fetch=fetch_hosted) -> dict:
    token, database_id = notion_credentials()
    drops = NotionDrops(token, database_id, work_dir).pending()
    log = load_log(log_path)
    plans = plan_drops(drops, bff, day, log, fetch)
    preview_id = uuid.uuid4().hex
    stash_preview_images(plans, preview_id, preview_root)
    return preview_payload(plans, day, preview_id, log)


def run_publish(bff, approval: dict, *, confirm: bool, now: datetime, work_dir: Path,
                backup_dir: Path = BACKUP_DIR, log_path: Path = LOG_PATH,
                fetch=fetch_hosted) -> dict:
    """Fresh read, then publish. Returns before any Notion or widget call when not confirmed."""
    if confirm is not True:
        raise PublishError(APPROVAL_REQUIRED)
    if not isinstance(approval, dict):
        raise PublishError("Missing the preview you approved. Open the popup again.")
    _approved_sections(approval)
    day = date.fromisoformat(approval["day"])
    token, database_id = notion_credentials()
    notion = NotionDrops(token, database_id, work_dir)
    log = load_log(log_path)
    plans = plan_drops(notion.pending(), bff, day, log, fetch)
    return publish_approved(
        plans, approval, bff,
        backup_dir=backup_dir, log_path=log_path, now=now, fetch=fetch,
        mark_published=notion.mark_published,
    )


def _plan_drop(drop: SectionDrop, bff, day: date, log: dict, fetch) -> SectionPlan:
    plan = SectionPlan(page_id=drop.page_id, section=drop.section, problems=list(drop.problems))
    if drop.cards or any((drop.tickers or {}).values()):
        plan.problems.extend(ticker_mismatches(drop.cards, drop.tickers or {}))
    target = target_for_section(drop.section) if drop.section else None
    if drop.section and target is None:
        plan.problems.append(
            f"Unknown section {drop.section!r}. Add it to SECTION_TARGETS before it can be published."
        )
    if plan.problems and not drop.cards:
        return plan
    if target is None or not drop.cards:
        return plan

    widget_id = widget_id_for_label(target["label"])
    try:
        detail = bff.widget_detail(widget_id)
    except PublishError as exc:
        plan.problems.append(str(exc))
        return plan
    editables = (detail.get("widget") or {}).get("editables") or []
    live = list_cards(editables)
    if len(live) != CARD_COUNT:
        plan.problems.append(
            f"{target['label']} has {len(live)} cards; this flow replaces exactly {CARD_COUNT}."
        )
        return plan

    cards = []
    for zip_card in drop.cards:
        ticker = (drop.tickers.get(zip_card.position) or "").strip()
        try:
            deeplink = deeplink_for_ticker(ticker) if ticker else None
        except PublishError as exc:
            plan.problems.append(str(exc))
            deeplink = None
        if not deeplink:
            continue
        cards.append(Card(
            carousel=target["carousel"],
            position=zip_card.position,
            light=zip_card.light,
            dark=zip_card.dark,
            symbol=ticker,
            deeplink=deeplink,
        ))
    if len(cards) != CARD_COUNT:
        return plan

    planned = build_plan(cards, bff, day, fetch=fetch)
    plan.cards = planned
    for pc in planned:
        plan.problems.extend(pc.problems)
    plan.ready = not plan.problems and all(pc.ok for pc in planned) and len(planned) == CARD_COUNT
    return plan


def preview_slug(section: str) -> str:
    """Folder-safe section name used in preview image URLs."""
    return re.sub(r"[^A-Za-z0-9]+", "_", section or "").strip("_")


def _section_json(plan: SectionPlan, preview_id: str | None, log: dict) -> dict:
    cards = []
    for pc in plan.cards:
        old = list(pc.old_values.values())
        old_image, old_link = (old + [None, None])[:2]
        position = pc.card.position
        new_image = None
        if preview_id:
            slug = preview_slug(plan.section)
            new_image = f"/api/homepage/notion-preview-image/{preview_id}/{slug}/{position}/light"
        cards.append({
            "position": position,
            "ticker": pc.card.symbol,
            "old_image": old_image,
            "new_image": new_image,
            "old_deeplink": old_link,
            "deeplink": pc.deeplink,
            "sdui_url": pc.sdui_url,
            "last_published": last_sdui(log, plan.section, position),
            "problems": list(pc.problems),
        })
    return {
        "page_id": plan.page_id,
        "section": plan.section,
        "ready": plan.ready,
        "problems": list(dict.fromkeys(plan.problems)),
        "cards": cards,
    }


def _approved_sections(approval: dict) -> list[dict]:
    day = approval.get("day")
    if not isinstance(day, str):
        raise PublishError("The approval is missing its date. Open the popup again.")
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise PublishError("The approval date is not valid. Open the popup again.") from exc
    sections = approval.get("sections")
    if not isinstance(sections, list) or not sections:
        raise PublishError("Missing the preview you approved. Open the popup again.")
    cleaned = []
    for item in sections:
        if not isinstance(item, dict) or not item.get("page_id") or not item.get("section"):
            raise PublishError("The approval is missing a section. Open the popup again.")
        cards = item.get("cards")
        if not isinstance(cards, list) or len(cards) != CARD_COUNT:
            raise PublishError(
                f"{item.get('section')} approval does not cover {CARD_COUNT} cards. Open the popup again."
            )
        cleaned.append({"page_id": item["page_id"], "section": item["section"], "cards": cards})
    return cleaned


def _reject_reasons(plan: SectionPlan | None, approved_cards: list) -> list[str]:
    if plan is None:
        return ["This drop is no longer pending."]
    if not plan.ready:
        return plan.problems or ["This section is not ready to publish."]
    if len(plan.cards) != len(approved_cards):
        return ["The drop changed since the preview. Open the popup again."]
    hold_to_approved(plan.cards, approved_cards)
    problems = [problem for pc in plan.cards for problem in pc.problems]
    return problems


def _published_card(pc: PlannedCard, result) -> dict:
    return {
        "position": pc.card.position,
        "ticker": pc.card.symbol,
        "sdui_url": result.sdui_url,
        "deeplink": pc.deeplink,
    }


def cookie_expired(result: dict) -> bool:
    return any((row.get("error") or "") == COOKIE_EXPIRED or COOKIE_EXPIRED in (row.get("error") or "")
               for row in result.get("results") or [])
