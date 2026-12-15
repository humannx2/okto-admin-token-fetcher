"""Plain data types shared across the publish package."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

Carousel = Literal["hp", "radar"]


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
