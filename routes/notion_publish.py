"""Preview Notion card drops, then publish them after an explicit approval.

``/notion-preview`` only reads. ``/notion-publish`` uploads and writes the
live carousels only when the body says ``confirm: true`` and repeats the
preview snapshot. Anything else returns before a production write.
"""

import re
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

from flask import Blueprint, abort, jsonify, request, send_file

from publish.bff_client import BffError
from publish.models import PublishError
from publish.notion_client import NotionConfigError, NotionError
from publish.notion_contract import CARD_COUNT
from publish.notion_flow import (
    APPROVAL_REQUIRED,
    PREVIEW_ROOT,
    cookie_expired,
    run_preview,
    run_publish,
)
from publish.service_bff import ServiceBff
from publish.tasks_ingest import sync_tasks

notion_publish_bp = Blueprint("notion_publish", __name__)

_PREVIEW_ID = re.compile(r"^[0-9a-f]{32}$")


@notion_publish_bp.route("/api/homepage/notion-sync-tasks", methods=["POST"])
def notion_sync_tasks():
    """Copy the newest Tasks upload into SDUI rows. Does not touch carousels."""
    try:
        with tempfile.TemporaryDirectory(prefix="tasks-sync-") as work:
            payload = sync_tasks(Path(work))
    except NotionConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    except NotionError as exc:
        return jsonify({"error": str(exc)}), 502
    return jsonify(payload)


@notion_publish_bp.route("/api/homepage/notion-preview", methods=["POST"])
def notion_preview():
    cookie, error = _cookie()
    if error:
        return error
    try:
        with tempfile.TemporaryDirectory(prefix="notion-drop-") as work:
            payload = run_preview(ServiceBff(cookie), date.today(), work_dir=Path(work))
    except NotionConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    except NotionError as exc:
        return jsonify({"error": str(exc)}), 502
    except BffError as exc:
        return jsonify({"error": str(exc)}), exc.status if exc.status in (401, 400) else 502
    except PublishError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(payload)


@notion_publish_bp.route("/api/homepage/notion-publish", methods=["POST"])
def notion_publish():
    cookie, error = _cookie()
    if error:
        return error
    body = request.json or {}
    # Checked again inside run_publish. This return is the production gate:
    # no Notion download, no image upload, no widget write.
    if body.get("confirm") is not True:
        return jsonify({"error": APPROVAL_REQUIRED}), 400
    approval = body.get("approval")
    if not isinstance(approval, dict):
        return jsonify({"error": "Missing the preview you approved. Open the popup again."}), 400
    try:
        with tempfile.TemporaryDirectory(prefix="notion-drop-") as work:
            result = run_publish(
                ServiceBff(cookie),
                approval,
                confirm=True,
                now=datetime.now(timezone.utc),
                work_dir=Path(work),
            )
    except NotionConfigError as exc:
        return jsonify({"error": str(exc)}), 400
    except NotionError as exc:
        return jsonify({"error": str(exc)}), 502
    except BffError as exc:
        return jsonify({"error": str(exc)}), exc.status if exc.status in (401, 400) else 502
    except PublishError as exc:
        return jsonify({"error": str(exc)}), 400

    if cookie_expired(result):
        result["error"] = "Cookie expired. Paste a fresh okto-admin cookie and try again."
        return jsonify(result), 401
    return jsonify(result)


_SECTION_SLUG = re.compile(r"^[A-Za-z0-9_]{1,40}$")


@notion_publish_bp.route(
    "/api/homepage/notion-preview-image/<preview_id>/<section>/<int:position>/<theme>",
    methods=["GET"],
)
def notion_preview_image(preview_id: str, section: str, position: int, theme: str):
    if theme not in ("light", "dark") or not 1 <= position <= CARD_COUNT:
        abort(404)
    if not _PREVIEW_ID.match(preview_id or "") or not _SECTION_SLUG.match(section or ""):
        abort(404)
    root = PREVIEW_ROOT.resolve()
    path = (root / preview_id / f"{section}-{position}-{theme}.png").resolve()
    if root not in path.parents or not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/png", max_age=0)


def _cookie():
    cookie = ((request.json or {}).get("session_cookie") or "").strip()
    if not cookie:
        return None, (jsonify({"error": "Session cookie is required."}), 400)
    return cookie, None
