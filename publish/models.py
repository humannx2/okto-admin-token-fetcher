"""Plain data types shared across the publish package."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# A key from config.SECTION_TARGETS (``hp``, ``radar``, ``whale``, …).
Carousel = str


class PublishError(Exception):
    """A problem the operator must fix; the message is shown as-is."""


@dataclass(frozen=True)
class Card:
    """One card to publish: a light/dark PNG pair replacing ``position`` in ``carousel``."""

    carousel: Carousel
    position: int
    light: Path
    dark: Path
    symbol: Optional[str] = None
    address: Optional[str] = None
    network: Optional[str] = None
    deeplink: Optional[str] = None


@dataclass(frozen=True)
class CarouselCard:
    """One card as the Carousels tab shows it: its image editable and its routes."""

    position: int
    component_path: tuple
    preview: Optional[dict]
    routes: tuple = ()


@dataclass
class PlannedCard:
    """What publishing one card will do; ``problems`` non-empty means it won't."""

    card: Card
    widget_id: Optional[str] = None
    base_name: Optional[str] = None
    sdui_url: Optional[str] = None
    deeplink: Optional[str] = None
    edits: list = field(default_factory=list)
    old_values: dict = field(default_factory=dict)
    upload_needed: bool = False
    overwrites: bool = False  # replaces a hosted image that differs (--overwrite)
    problems: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass
class CardResult:
    """What happened to one card in an ``apply`` run."""

    carousel: str
    position: int
    status: Literal["published", "uploaded_not_wired", "failed", "skipped"]
    sdui_url: Optional[str] = None
    backup: Optional[Path] = None
    error: Optional[str] = None
