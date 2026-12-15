"""Which Notion section name writes which carousel widget."""

from config import HOMEPAGE_WIDGETS, SECTION_TARGETS
from publish.models import PublishError


def target_for_section(section: str) -> dict | None:
    for row in SECTION_TARGETS:
        if row["section"] == section:
            return row
    return None


def widget_id_for_label(label: str) -> str:
    for widget in HOMEPAGE_WIDGETS:
        if widget["label"] == label:
            return widget["widget_id"]
    raise PublishError(f"No widget labelled {label!r} in config.HOMEPAGE_WIDGETS.")
