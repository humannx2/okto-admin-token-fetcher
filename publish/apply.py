"""Carry out a plan: back up, upload, check, save once per carousel, verify.

Order per carousel:
1. Re-read the carousel; refuse it if any target value differs from the plan.
2. Write the backup (each card's old and new values; with --overwrite, also a
   copy of every hosted image about to be replaced).
3. Upload image pairs that are not already hosted.
4. Fetch both theme URLs of every card and require the bytes to equal the local
   PNGs; a card that fails is dropped before anything goes live.
5. One ``update-widget`` call with the remaining cards' edits.
6. Re-read and re-fetch to prove the cards are live.

The local tool answers a dead cookie with 401 on reads but 502 ("Could not
obtain CSRF token") on writes, so any write error is followed by a read: a 401
there means the cookie expired and the run stops. Cards already uploaded are
then ``uploaded_not_wired`` (rerunning is safe — identical hosted bytes skip the
upload); everything after is ``skipped``.
"""

import json
from datetime import datetime
from pathlib import Path

from publish.bff_client import BffError
from publish.carousel import carousel_label
from publish.hosted import fetch_hosted
from publish.links import theme_urls
from publish.models import CardResult, PlannedCard, PublishError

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
        run = _CarouselRun(widget_id, [(i, plan[i]) for i in indexes], bff, backup_dir, now, fetch, results)
        try:
            run.go()
        except _Stop:
            stopped = True
    return [results[i] for i in range(len(plan))]


class _Stop(Exception):
    """Raised after recording results when the cookie expired."""


class _CarouselRun:
    def __init__(self, widget_id, cards, bff, backup_dir, now, fetch, results):
        self.widget_id, self.cards, self.bff = widget_id, cards, bff
        self.backup_dir, self.now, self.fetch, self.results = backup_dir, now, fetch, results
        self.uploaded: set[int] = set()
        self.backup = None

    def go(self):
        try:
            current = _current_values(self.bff.widget_detail(self.widget_id))
        except BffError as e:
            if e.expired:
                self._stop()
            return self._fail_rest(f"could not read the carousel: {e}")

        moved = [f"card {pc.card.position}" for _, pc in self.cards
                 if any(current.get(path) != old for path, old in pc.old_values.items())]
        if moved:
            label = carousel_label(self.cards[0][1].card.carousel)
            return self._fail_rest(f"{label} changed since the preview ({', '.join(moved)}); run plan again.")

        self.backup = _write_backup(self.backup_dir, self.widget_id, [pc for _, pc in self.cards], self.now)
        self._keep_replaced_images()

        live = []
        for i, pc in self.cards:
            if pc.upload_needed:
                try:
                    self.bff.upload_pair(pc.base_name, *_local(pc).values())
                    self.uploaded.add(i)
                except BffError as e:
                    self._fail_or_stop(i, pc, str(e))
                    continue
            problem = _check_images(pc, self.fetch)
            if problem:
                self._set(i, pc, "failed", problem + " — not saved")
                continue
            live.append((i, pc))
        if not live:
            return

        try:
            saved = self.bff.update_widget(self.widget_id, [e for _, pc in live for e in pc.edits])
        except BffError as e:
            if e.expired or self._cookie_dead():
                self._stop()
            for i, pc in live:
                self._set(i, pc, "failed", f"save failed: {e}")
            return

        skipped = {tuple(p) for p in (saved.get("skipped") or []) if isinstance(p, list)}
        try:
            after = _current_values(self.bff.widget_detail(self.widget_id))
            verify_error = None
        except BffError as e:
            after, verify_error = None, f"saved, but could not re-read to verify: {e}"
        for i, pc in live:
            missed = [p for p in (tuple(e["path"]) for e in pc.edits) if p in skipped]
            if missed:
                self._set(i, pc, "failed", f"edit not applied at {list(missed[0])} (carousel changed?)")
            elif after is None:
                self._set(i, pc, "failed", verify_error)
            else:
                problem = _verify_saved(pc, after) or _check_images(pc, self.fetch)
                self._set(i, pc, "failed" if problem else "published", problem)

    def _keep_replaced_images(self):
        """With --overwrite, save the hosted bytes we are about to replace."""
        for _, pc in self.cards:
            if not pc.overwrites:
                continue
            for theme, url in theme_urls(pc.sdui_url).items():
                old = self.fetch(url)
                if old:
                    (self.backup.parent / f"{self.backup.stem}-{pc.base_name}-{theme}.png").write_bytes(old)

    def _cookie_dead(self) -> bool:
        try:
            self.bff.widget_detail(self.widget_id)
        except BffError as e:
            return e.expired
        except PublishError:
            return False
        return False

    def _fail_or_stop(self, i, pc, error):
        if self._cookie_dead():
            self._stop()
        self._set(i, pc, "failed", error)

    def _stop(self):
        for i, pc in self.cards:
            if i not in self.results:
                status = "uploaded_not_wired" if i in self.uploaded else "skipped"
                self._set(i, pc, status, COOKIE_EXPIRED)
        raise _Stop()

    def _fail_rest(self, error):
        for i, pc in self.cards:
            if i not in self.results:
                self._set(i, pc, "failed", error)

    def _set(self, i, pc, status, error=None):
        self.results[i] = _result(pc, status, backup=self.backup, error=error)


def _local(pc: PlannedCard) -> dict[str, bytes]:
    return {"light": Path(pc.card.light).read_bytes(), "dark": Path(pc.card.dark).read_bytes()}


def _check_images(pc: PlannedCard, fetch) -> str | None:
    """Both theme URLs must serve exactly the local PNGs."""
    local = _local(pc)
    for theme, url in theme_urls(pc.sdui_url).items():
        try:
            body = fetch(url)
        except PublishError as e:
            return f"{theme} image check failed: {e}"
        if not body:
            return f"{theme} image is not served at {url}"
        if body != local[theme]:
            return f"{theme} image at {url} is not the uploaded file"
    return None


def _verify_saved(pc: PlannedCard, after: dict) -> str | None:
    for edit in pc.edits:
        value = after.get(tuple(edit["path"]))
        if value != edit["value"]:
            return f"saved value at {edit['path']} is {value!r}, not the new one"
    return None


def restore_backup(path: Path, bff) -> dict:
    """Put back each card's old values, if that card still shows what we published.

    Cards that were never published, or were edited again since, are left alone
    and listed in ``not_restored``. Raises if no card can be restored.
    """
    data = json.loads(Path(path).read_text())
    widget_id = data["widget_id"]
    current = _current_values(bff.widget_detail(widget_id))

    edits, not_restored, not_restorable = [], [], []
    for card in data["cards"]:
        if any(current.get(tuple(e["path"])) != e["value"] for e in card["new"]):
            not_restored.append(card["position"])
            continue
        for old in card["old"]:
            if isinstance(old["value"], str) and old["value"]:
                edits.append({"path": old["path"], "value": old["value"]})
            else:
                not_restorable.append(old["path"])

    if not edits and not not_restorable:
        raise PublishError(f"{data.get('label', widget_id)} changed after this publish (or it never went "
                           "live); not restoring over newer edits.")
    result = bff.update_widget(widget_id, edits) if edits else {"updated": 0, "skipped": []}
    return {**result, "not_restored": not_restored, "not_restorable": not_restorable}


def _write_backup(backup_dir: Path, widget_id: str, cards: list[PlannedCard], now: datetime) -> Path:
    folder = Path(backup_dir) / widget_id
    folder.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime('%Y%m%dT%H%M%SZ')
    path, n = folder / f"{stamp}.json", 1
    while path.exists():  # never overwrite: an earlier backup may hold the original values
        n += 1
        path = folder / f"{stamp}_{n}.json"  # "_" sorts after ".", so name order = time order
    path.write_text(json.dumps({
        "widget_id": widget_id,
        "label": carousel_label(cards[0].card.carousel),
        "taken_at": now.isoformat(),
        "cards": [{
            "position": pc.card.position,
            "base_name": pc.base_name,
            "old": [{"path": list(p), "value": v} for p, v in pc.old_values.items()],
            "new": pc.edits,
        } for pc in cards],
    }, indent=2))
    return path


def _current_values(detail: dict) -> dict:
    values = {}
    for e in (detail.get("widget") or {}).get("editables") or []:
        values[tuple(e["path"])] = e.get("value")
        for d in e.get("dimensions") or []:
            values[tuple(d["path"])] = d.get("value")
    return values


def _result(pc: PlannedCard, status, backup=None, error=None) -> CardResult:
    return CardResult(carousel=pc.card.carousel, position=pc.card.position, status=status,
                      sdui_url=pc.sdui_url, backup=backup, error=error)
