"""Names, image links and deeplinks for a published card.

The formats mirror what the dashboard already produces: the Image Upload
panel's "SDUI" link (``static/js/panels/image-upload.js``) and the Token
Lookup card's deeplink (``static/js/panels/token-lookup.js``).
"""

import re
from datetime import date
from urllib.parse import quote

from config import BASE_NAME_RE, SDUI_THEME_MAP, SDUI_THEME_TOKEN, WIDGET_DEEPLINK_TEMPLATE
from publish.models import Card, PublishError

IMAGE_HOST_PREFIX = "https://images.okto.tech/app_images"
DEEPLINK_TEMPLATE = "dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId={token_id}"
_UNSAFE = re.compile(r"[^a-z0-9._-]")


def make_base_name(carousel: str, symbol: str | None, day: date) -> str:
    """``<carousel>_<symbol>_<yyyymmdd>``, lowercased, unsafe chars dropped."""
    parts = [carousel, _UNSAFE.sub("", (symbol or "").lower()), day.strftime("%Y%m%d")]
    name = "_".join(p for p in parts if p)[:80]
    if not BASE_NAME_RE.match(name):
        raise PublishError(f"Could not build a valid file name from {parts!r}.")
    return name


def sdui_image_url(base: str) -> str:
    """The theme-templated link the app expands to the light or dark folder."""
    return f"{IMAGE_HOST_PREFIX}/{SDUI_THEME_TOKEN}/{base}.png"


def theme_urls(sdui_url: str) -> dict[str, str]:
    """The concrete URLs the app requests in each theme for ``sdui_url``."""
    return {theme: sdui_url.replace(SDUI_THEME_TOKEN, folder) for theme, folder in SDUI_THEME_MAP.items()}


_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,31}$")


def deeplink_for_ticker(ticker: str) -> str:
    """US perps trade link. The ticker is whatever Notion stored, uppercased."""
    market = (ticker or "").strip().upper()
    if not _TICKER_RE.match(market):
        raise PublishError(f"Ticker {ticker!r} cannot be used in a deeplink.")
    return WIDGET_DEEPLINK_TEMPLATE.format(market_ticker=market)


def resolve_deeplink(card: Card, bff) -> str:
    """The card's explicit deeplink, else the buy deeplink for its token."""
    if card.deeplink:
        return card.deeplink

    found = bff.lookup_token(card.address)
    if not found:
        raise PublishError(f"No Okto token found for address {card.address}.")
    tokens = found
    if len(tokens) > 1 and card.network:
        wanted = card.network.lower()
        tokens = [t for t in tokens if (t.get("network_name") or "").lower() == wanted]
    if len(tokens) != 1:
        networks = ", ".join(sorted({t.get("network_name") or "?" for t in found}))
        raise PublishError(
            f"Address {card.address} matches tokens on {networks}; set \"network\" on the card."
        )

    token_id = tokens[0].get("token_id")
    if not token_id:
        raise PublishError(f"Token for {card.address} has no token_id.")
    return DEEPLINK_TEMPLATE.format(token_id=quote(str(token_id), safe=""))
