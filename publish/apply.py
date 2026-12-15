"""Carry out a plan: back up, upload, save once per carousel, verify.

Order per carousel:
1. Re-read the carousel; refuse it if any target value moved since the preview.
2. Write the backup (old values of every path we will change).
3. Upload image pairs that are not already hosted.
4. One ``update-widget`` call with every card's edits.
5. Re-read and fetch each theme URL to prove the cards are live.

An expired cookie stops the run: cards already uploaded are reported as
``uploaded_not_wired`` (rerunning is safe — identical hosted bytes skip the
upload), everything after is ``skipped``.
"""

import json
from datetime import datetime
from pathlib import Path

from publish.bff_client import BffError
from publish.hosted import fetch_hosted
from publish.links import theme_urls
from publish.models import CardResult, PlannedCard, PublishError
from publish.carousel import carousel_label

COOKIE_EXPIRED = "cookie expired — paste a fresh okto-admin cookie and rerun"


def apply_plan(plan: list[PlannedCard], bff, backup_dir: Path, now: datetime,
               fetch=fetch_hosted) -> list[CardResult]:
    results: dict[int, CardResult] = {}
    groups: dict[str, list[int]] = {}
    for i, pc in enumerate(plan):
        if pc.ok:
            groups.setdefault(pc.widget_id, []).append(i)
        else:
            results[i] = _result(pc, "skipped", error="; ".join(pc.problems))

    stopped = False
    for widget_id, indexes in groups.items():
        if stopped:
            for i in indexes:
                results[i] = _result(plan[i], "skipped", error=COOKIE_EXPIRED)
            continue
        try:
            _apply_carousel(widget_id, [plan[i] for i in indexes], indexes, bff, backup_dir, now,
                            fetch, results)
        except _Stop:
            stopped = True
    return [results[i] for i in range(len(plan))]


class _Stop(Exception):
    """Raised after recording results when the cookie expired."""


def _apply_carousel(widget_id, cards, indexes, bff, backup_dir, now, fetch, results):
    uploaded: set[int] = set()

    def stop(error=COOKIE_EXPIRED):
        for i, pc in zip(indexes, cards):
            if i not in results:
                status = "uploaded_not_wired" if i in uploaded else "skipped"
                results[i] = _result(pc, status, backup=backup, error=error)
        raise _Stop()

    backup = None
    try:
        current = _current_values(bff.widget_detail(widget_id))
    except BffError as e:
        if e.expired:
            stop()
        return _fail_all(cards, indexes, results, f"could not read the carousel: {e}")

    moved = [f"card {pc.card.position}" for pc in cards
             if any(current.get(path) != old for path, old in pc.old_values.items())]
    if moved:
        label = carousel_label(cards[0].card.carousel)
        return _fail_all(cards, indexes, results,
                         f"{label} changed since the preview ({', '.join(moved)}); run plan again.")

    backup = _write_backup(backup_dir, widget_id, cards, now)

    live = []
    for i, pc in zip(indexes, cards):
        if pc.upload_needed:
            try:
                bff.upload_pair(pc.base_name, Path(pc.card.light).read_bytes(), Path(pc.card.dark).read_bytes())
                uploaded.add(i)
            except BffError as e:
                if e.expired:
                    stop()
                results[i] = _result(pc, "failed", backup=backup, error=str(e))
                continue
        live.append((i, pc))
    if not live:
        return

    edits = [e for _, pc in live for e in pc.edits]
    try:
        saved = bff.update_widget(widget_id, edits)
    except BffError as e:
        if e.expired:
            stop()
        for i, pc in live:
            status = "uploaded_not_wired" if i in uploaded else "failed"
            results[i] = _result(pc, status, backup=backup, error=f"save failed: {e}")
        return

    skipped = {tuple(p) for p in (saved.get("skipped") or []) if isinstance(p, list)}
    try:
        after = _current_values(bff.widget_detail(widget_id))
    except BffError as e:
        after, verify_error = None, f"saved, but could not re-read to verify: {e}"
    for i, pc in live:
        missed = [p for p in (tuple(e["path"]) for e in pc.edits) if p in skipped]
        if missed:
            results[i] = _result(pc, "failed", backup=backup,
                                 error=f"edit not applied at {list(missed[0])} (carousel changed?)")
            continue
        if after is None:
            results[i] = _result(pc, "failed", backup=backup, error=verify_error)
            continue
        problem = _verify(pc, after, fetch)
        results[i] = _result(pc, "failed" if problem else "published", backup=backup, error=problem)


def _verify(pc: PlannedCard, after: dict, fetch) -> str | None:
    for edit in pc.edits:
        if after.get(tuple(edit["path"])) != edit["value"]:
            return f"saved value at {edit['path']} is {after.get(tuple(edit['path']))!r}, not the new one"
    for theme, url in theme_urls(pc.sdui_url).items():
        try:
            body = fetch(url)
        except PublishError as e:
            return f"{theme} image check failed: {e}"
        if not body:
            return f"{theme} image is not served at {url}"
    return None


def restore_backup(path: Path, bff) -> dict:
    """Put back the values a backup recorded, if nobody changed them since."""
    data = json.loads(Path(path).read_text())
    widget_id = data["widget_id"]
    current = _current_values(bff.widget_detail(widget_id))
    changed = [e["path"] for e in data["new"] if current.get(tuple(e["path"])) != e["value"]]
    if changed:
        raise PublishError(f"{data.get('label', widget_id)} changed after this publish "
                           f"(e.g. {changed[0]}); not restoring over newer edits.")
    edits = [{"path": o["path"], "value": str(o["value"])} for o in data["old"]
             if isinstance(o["value"], str) and o["value"] != ""]
    not_restorable = [o["path"] for o in data["old"] if not (isinstance(o["value"], str) and o["value"])]
    result = bff.update_widget(widget_id, edits) if edits else {"updated": 0, "skipped": []}
    return {**result, "not_restorable": not_restorable}


def _write_backup(backup_dir: Path, widget_id: str, cards: list[PlannedCard], now: datetime) -> Path:
    folder = Path(backup_dir) / widget_id
    folder.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime('%Y%m%dT%H%M%SZ')
    path, n = folder / f"{stamp}.json", 1
    while path.exists():  # never overwrite: an earlier backup may hold the original values
        n += 1
        path = folder / f"{stamp}-{n}.json"
    path.write_text(json.dumps({
        "widget_id": widget_id,
        "label": carousel_label(cards[0].card.carousel),
        "taken_at": now.isoformat(),
        "old": [{"path": list(p), "value": v} for pc in cards for p, v in pc.old_values.items()],
        "new": [e for pc in cards for e in pc.edits],
    }, indent=2))
    return path


def _current_values(detail: dict) -> dict:
    values = {}
    for e in (detail.get("widget") or {}).get("editables") or []:
        values[tuple(e["path"])] = e.get("value")
        for d in e.get("dimensions") or []:
            values[tuple(d["path"])] = d.get("value")
    return values


def _fail_all(cards, indexes, results, error):
    for i, pc in zip(indexes, cards):
        results[i] = _result(pc, "failed", error=error)


def _result(pc: PlannedCard, status, backup=None, error=None) -> CardResult:
    return CardResult(carousel=pc.card.carousel, position=pc.card.position, status=status,
                      sdui_url=pc.sdui_url, backup=backup, error=error)
