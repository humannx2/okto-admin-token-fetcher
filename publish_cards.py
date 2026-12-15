#!/usr/bin/env python3
"""Publish HP / On the Radar cards to the homepage carousels.

Needs the local tool running (``python3 app.py``) and the operator's cookie in
``OKTO_ADMIN_COOKIE``. Nothing is uploaded or saved except by ``apply``.

    python3 publish_cards.py cards   --carousel hp            # see Card 1..N
    python3 publish_cards.py plan    --manifest cards/m.json  # preview, no writes
    python3 publish_cards.py apply   --manifest cards/m.json  # upload + save + verify
    python3 publish_cards.py restore --backup backups/<widget>/<time>.json

Exit codes: 0 ok · 1 some cards refused/failed · 2 no cookie · 3 cookie expired
· 4 other error (e.g. local tool not running).
"""

import argparse
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from publish.apply import apply_plan, restore_backup
from publish.bff_client import BffClient, BffError
from publish.carousel import carousel_label, carousel_widget_id, list_cards
from publish.hosted import fetch_hosted
from publish.manifest import load_manifest
from publish.models import PublishError
from publish.planner import build_plan, render_table

DEFAULT_BFF = "http://127.0.0.1:5050"
BACKUP_DIR = Path(__file__).resolve().parent / "backups"
NO_COOKIE = "Set OKTO_ADMIN_COOKIE (copy the okto-admin cookie value)."
EXPIRED = "Cookie expired — paste a fresh okto-admin cookie and rerun."


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    cookie = (os.environ.get("OKTO_ADMIN_COOKIE") or "").strip()
    if not cookie:
        print(NO_COOKIE, file=sys.stderr)
        return 2
    bff = BffClient(args.bff, cookie)
    try:
        return args.handler(args, bff)
    except BffError as e:
        if e.expired:
            print(EXPIRED + " Nothing was uploaded or saved.", file=sys.stderr)
            return 3
        print(f"Error: {e}", file=sys.stderr)
        return 4
    except PublishError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 4


def _cmd_cards(args, bff) -> int:
    detail = bff.widget_detail(carousel_widget_id(args.carousel))
    print(f"{carousel_label(args.carousel)} — cards as numbered in the Carousels tab\n")
    print("| Card | Image | Size | on_tap route |\n|---|---|---|---|")
    for c in list_cards((detail.get("widget") or {}).get("editables") or []):
        image = c.preview or {}
        dims = {d.get("label"): d.get("value") for d in image.get("dimensions") or []}
        size = f"{dims['width']:g}x{dims['height']:g}" if {"width", "height"} <= dims.keys() else "—"
        taps = [r.get("value") or "(empty)" for r in c.routes if r.get("label") == "on_tap route"]
        print(f"| {c.position} | {image.get('value', '—')} | {size} | {', '.join(taps) or '—'} |")
    return 0


def _cmd_plan(args, bff) -> int:
    plan = build_plan(load_manifest(Path(args.manifest)), bff, date.today(), args.overwrite, fetch=fetch_hosted)
    print(render_table(plan))
    return 0 if all(pc.ok for pc in plan) else 1


def _cmd_apply(args, bff) -> int:
    plan = build_plan(load_manifest(Path(args.manifest)), bff, date.today(), args.overwrite, fetch=fetch_hosted)
    print(render_table(plan))
    if not all(pc.ok for pc in plan) and not args.only_ok:
        print("\nSome cards were refused; nothing was uploaded or saved. "
              "Fix them, or rerun with --only-ok to publish the rest.", file=sys.stderr)
        return 1

    results = apply_plan(plan, bff, BACKUP_DIR, datetime.now(timezone.utc), fetch=fetch_hosted)
    print("\n| Carousel | Card | Result | Image link | Backup | Note |\n|---|---|---|---|---|---|")
    for r in results:
        print(f"| {carousel_label(r.carousel)} | {r.position} | {r.status} | {r.sdui_url or '—'} | "
              f"{r.backup or '—'} | {r.error or ''} |")
    if any(r.status == "uploaded_not_wired" for r in results):
        print(f"\n{EXPIRED} Uploaded images stay hosted; rerunning apply reuses them.", file=sys.stderr)
        return 3
    return 0 if all(r.status == "published" for r in results) else 1


def _cmd_restore(args, bff) -> int:
    result = restore_backup(Path(args.backup), bff)
    print(f"Restored {result.get('updated', 0)} value(s).")
    for path in result.get("not_restorable") or []:
        print(f"Could not restore an empty value at {path}; set it by hand in the Carousels tab.")
    return 0 if not result.get("skipped") and not result.get("not_restorable") else 1


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bff", default=DEFAULT_BFF, help=f"local tool URL (default {DEFAULT_BFF})")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("cards", help="list a carousel's cards by position")
    s.add_argument("--carousel", choices=["hp", "radar"], required=True)
    s.set_defaults(handler=_cmd_cards)

    for name, handler, helptext in (("plan", _cmd_plan, "preview only"),
                                    ("apply", _cmd_apply, "upload, save and verify")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("--manifest", required=True)
        s.add_argument("--overwrite", action="store_true",
                       help="replace a hosted image of the same name that differs")
        if name == "apply":
            s.add_argument("--only-ok", action="store_true", help="publish the cards that passed, skip the rest")
        s.set_defaults(handler=handler)

    s = sub.add_parser("restore", help="put back the values from a backup")
    s.add_argument("--backup", required=True)
    s.set_defaults(handler=_cmd_restore)
    return p


if __name__ == "__main__":
    sys.exit(main())
