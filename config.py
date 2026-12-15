"""Module-level constants shared across the backend.

Keeping every magic number / regex / path here means the rest of the
codebase reads as orchestration over named values, and a future
operator only needs to look in one place to retune banner geometry,
upload caps, SSRF allowlists, etc.
"""

import os
import re

BASE_URL = "https://okto-admin.okto.tech"

# Server-Driven UI (SDUI) admin page name. The admin frontend addresses its
# screen/slot/widget actions as `/api/pages/SDUIPage?type=<action>`.
SDUI_PAGE = "SDUIPage"

# AdminJS resource id backing SDUI widgets. Widget records (including the
# stringified `config` blob holding preview_urls and navigation routes) are
# edited via the standard AdminJS action endpoints on this resource, e.g.
# `/api/resources/engagement-service-widgets/records/<id>/edit`.
WIDGETS_RESOURCE = "engagement-service-widgets"

# Widget preview URLs sometimes embed a `@{theme}` placeholder (e.g.
# `.../app_images/@{theme}/swap.png`). The mobile app substitutes the active
# theme's asset-folder name at render time. These are the concrete folder
# names the placeholder resolves to on the image CDN (same folders used by
# IMAGE_TYPE_LIGHT / IMAGE_TYPE_DARK uploads).
SDUI_THEME_MAP = {
    "light": "light_defi_sdk_dcx",
    "dark":  "dark_defi_sdk_dcx",
}
# The placeholder token the map above expands. Kept as a constant so the
# extractor and any future writer agree on the exact spelling.
SDUI_THEME_TOKEN = "@{theme}"

# The labelled SDUI screens surfaced under the dashboard's "Alpha" tab. Kept
# as a list of {label, screen_id} so operators can extend it without touching
# the route/service layer. Labels are human-facing; screen_id is the UUID the
# SDUIPage actions key off.
ALPHA_SCREENS = [
    {"label": "Header", "screen_id": "e06c0300-2999-4608-8be3-2cd840c24e05"},
    {"label": "Body",   "screen_id": "6799ed69-2b0f-4812-8be1-8d8a403d76b8"},
]

# The labelled SDUI widgets surfaced under the dashboard's "Carousels" tab.
# Same preview_url / deeplink / dimension edit flow as Alpha Screens, but
# pinned directly to widget records (no screen → slots join). Extend the
# list to add more carousel widgets without touching routes/services.
#
# Carousel cards: leave width/height/route inputs empty to keep the card's
# current defaults (Top Story routes ship empty; fill only when needed).
HOMEPAGE_WIDGETS = [
    {"label": "HomePage Cards",        "widget_id": "48762b08-edf6-4ed1-8d63-973c7c859a94"},
    {"label": "On the Radar",          "widget_id": "817c7384-1872-4497-8eec-4aeeb3b4594a"},
    {"label": "Top Story",             "widget_id": "995a96c6-d61c-4619-9b6e-9d87b07e5dee"},
    {"label": "Whale Trades Header",   "widget_id": "efd03dee-31ae-4275-abdb-4fa738f5d67c"},
    {"label": "Whale Trades Body",     "widget_id": "a0aae8de-048d-4a19-9f5a-ba32cbe1f18a"},
]

# Notion card drops. ``section`` is the select value on the drop.
# ``carousel`` is the publish key (and the hosted file-name prefix).
# ``label`` must match a HOMEPAGE_WIDGETS label. A new dashboard section is
# a new row here plus a new Section option on the Notion database.
SECTION_TARGETS = [
    {"section": "Homepage",     "carousel": "hp",    "label": "HomePage Cards"},
    {"section": "On the Radar", "carousel": "radar", "label": "On the Radar"},
    {"section": "Whale trade",  "carousel": "whale", "label": "Whale Trades Body"},
]

# AdminJS resource id backing SDUI screens. New screens are created via the
# resource-level `actions/new` endpoint (multipart form), which accepts
# `name`, `description`, `status`, `tenantId`, and a stringified `config`.
SCREENS_RESOURCE = "engagement-service-screens"

# Tenants a screen can belong to (the `tenantId` FK on a screen record). Kept
# as a labelled list so the bulk-create UI can offer a dropdown; extend as new
# tenants appear. ``DEFAULT_SCREEN_TENANT_ID`` is the pre-selected value.
SCREEN_TENANTS = [
    {"label": "COINDCX", "tenant_id": "ee461674-3881-5896-9ea7-b93a92c553c1"},
    {"label": "OKTO",    "tenant_id": "3c877819-3edf-4a57-82af-0ae5d0833eb6"},
]
DEFAULT_SCREEN_TENANT_ID = SCREEN_TENANTS[0]["tenant_id"]
# Default `status` value for a freshly-created screen (matches the admin UI).
DEFAULT_SCREEN_STATUS = "enable"
# Status values offered by the bulk-screen-create dropdown.
SCREEN_STATUSES = ["enable", "disable"]

# Default SDUI config stamped onto every bulk-created screen. ``{asset_name}``
# is filled from the screen name (see SCREEN_NAME_RE).
DEFAULT_SCREEN_CONFIG = {
    "id": "column",
    "data": {
        "commands": {
            "on_section_viewed": [
                {
                    "id": "analytics",
                    "data": {
                        "name": "screen_viewed",
                        "properties": {
                            "screen_name": "earn_details_{asset_name}_bs",
                        },
                    },
                }
            ]
        }
    },
    "children": [],
}
# Screen names must look like: us_perps_earn_details_hyundai_bs
SCREEN_NAME_RE = re.compile(r"^us_perps_earn_details_(.+)_bs$")
SCREEN_NAME_HINT = "us_perps_earn_details_{asset_name}_bs"
# Hard cap on how many screens one bulk-create request may attempt, plus the
# upstream fan-out concurrency (mirrors the bulk-lookup tuning rationale).
MAX_SCREEN_CREATE = 100
SCREEN_CREATE_WORKERS = 5

# Bulk widget creation. Widgets are created via the same AdminJS pattern as
# screens (multipart `actions/new` on WIDGETS_RESOURCE) but carry no tenant —
# only `name`, `description`, `status`, a blank `widget_type`, and a `config`.
# Leaving `widget_type` blank skips the upstream template-schema validation
# (a non-blank type like `spaced_box` forces `config` to match that template),
# so the bulk creator accepts any well-formed config JSON.
MAX_WIDGET_CREATE = 100
DEFAULT_WIDGET_STATUS = "enable"
# Status values offered by the bulk-widget-create dropdown. Matches the
# enable/disable vocabulary used across engagement-service records.
WIDGET_STATUSES = ["enable", "disable"]

# Default SDUI config stamped onto every bulk-created widget. Per-row fields
# (see WIDGET_ROW_FIELDS) are written into
# data.bindings[0].mappings.custom_earnings_bottomsheet_config.
DEFAULT_WIDGET_CONFIG = {
    "id": "custom_earnings_bottomsheet",
    "data": {
        "bindings": [
            {
                "mappings": {
                    "custom_earnings_bottomsheet_config": {
                        "ticker": "",
                        "imageUrl": "",
                        "eventTime": "",
                        "eventType": "",
                        "buttonText": "Trade Now",
                        "bodyImageUrl": "",
                        "infoDeeplink": (
                            "okto://sdui-bottom-sheet?screenId=us_perps_earning_info"
                            "&height=800&headertext=Earnings%20info&crossbutton=true"
                        ),
                        "closeDeeplink": None,
                        "buttonDeeplink": "",
                    }
                },
                "source_type": "pre-filled",
            }
        ]
    },
}
# Keys that vary per widget row (everything else stays as in DEFAULT_WIDGET_CONFIG).
# ``buttonDeeplink`` is derived from the market ticker (see WIDGET_DEEPLINK_TEMPLATE)
# and shown read-only in the UI; the widget record name is
# ``custom_earnings_bottomsheet_{TICKER}``.
WIDGET_ROW_FIELDS = (
    "ticker",
    "imageUrl",
    "eventTime",
    "eventType",
    "bodyImageUrl",
    "buttonDeeplink",
)
WIDGET_NAME_PREFIX = "custom_earnings_bottomsheet_"
WIDGET_DEEPLINK_TEMPLATE = (
    "dcxgo://go.coindcx.com/usperps?market=xyz:{market_ticker}&tab=trade&side=long"
)
# JSON path into DEFAULT_WIDGET_CONFIG for the bottomsheet image URL.
# Used by Alpha Update list + save (frontend echoes it back on edit).
BODY_IMAGE_URL_PATH = [
    "data",
    "bindings",
    0,
    "mappings",
    "custom_earnings_bottomsheet_config",
    "bodyImageUrl",
]
# e.g. "22 May, 2:30AM" — day, short month, comma, h:mmAM/PM (no space before AM/PM).
WIDGET_EVENT_TIME_RE = re.compile(
    r"^(?:[1-9]|[12]\d|3[01]) "
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec), "
    r"(?:[1-9]|1[0-2]):[0-5]\d(?:AM|PM)$"
)

# Maximum addresses we accept in a single bulk-lookup request.
MAX_BULK = 200
# Concurrency for the upstream fan-out in /api/bulk-lookup-tokens.
BULK_WORKERS = 5

# Image upload limits / constants.
IMAGE_TYPE_LIGHT = "app_images/light_defi_sdk_dcx"
IMAGE_TYPE_DARK  = "app_images/dark_defi_sdk_dcx"
MAX_IMAGE_BYTES  = 5 * 1024 * 1024  # 5 MB cap per file
BASE_NAME_RE     = re.compile(r"^[A-Za-z0-9._\-]{1,80}$")

# Hosts allowed by the /api/proxy-image SSRF guard. DEX Screener serves logos
# from `cdn.dexscreener.com` and (occasionally) `dd.dexscreener.com`. Add to
# this set only after confirming the upstream is a trustworthy image origin.
PROXY_IMAGE_HOSTS = {
    "cdn.dexscreener.com",
    "dd.dexscreener.com",
}
# Cap the bytes we'll stream back through the proxy. Generous for token
# logos, well under what a malicious actor could use to DoS the operator.
PROXY_IMAGE_MAX_BYTES = 5 * 1024 * 1024

# Banner generation constants. Templates are 1005x156 RGBA PNGs with the
# Fartcoin "F" baked into the coin spot; we overlay a circular-masked token
# logo on top of that area. Tweak BANNER_LOGO_RECT if alignment drifts.
_ROOT = os.path.dirname(os.path.abspath(__file__))
BANNERS_DIR = os.path.join(_ROOT, "public", "static", "banners")
BANNER_PATHS = {
    "light": os.path.join(BANNERS_DIR, "light.png"),
    "dark":  os.path.join(BANNERS_DIR, "dark.png"),
}
# (x, y, width, height) in template pixel space. Mask is a circle inscribed
# in this rect. Tuned against the 1005x156 "Trending on DEX" template — the
# coin face occupies a ~108x108 px disc centred at (78, 78) on the left
# edge, so this rect inscribes a circle that exactly fills it.
BANNER_LOGO_RECT = (24, 24, 108, 108)

# All banner outputs MUST be the template's native size. The frontend's
# .token-banner tiles bake in `aspect-ratio: 1005 / 156` and the
# downloadable PNG is meant to drop straight into Figma/Notion — any
# silent resize would break both. The pipeline below is in-place
# (alpha_composite + draw.rectangle + draw.text), but we assert this
# explicitly before serving so a future regression fails loud.
BANNER_OUTPUT_SIZE = (1005, 156)

# BANNER_HEADLINE_RECT is the erase area, padded by 2-3 px on every side
# so anti-aliased edges (and the "g" descender at y=73) can't leak
# through and leave a green sliver under the new text. The 91-px top of
# the "Save ~80% on fees…" subtitle gives ample room to grow downward.
BANNER_HEADLINE_RECT = (160, 35, 660, 77)  # (x0, y0, x1, y1)
BANNER_HEADLINE_ORIGIN = (165, 38)           # top-left where text starts
BANNER_HEADLINE_MAX_WIDTH = BANNER_HEADLINE_RECT[2] - BANNER_HEADLINE_ORIGIN[0]
BANNER_HEADLINE_SUFFIX = "Trending on DEX"
BANNER_HEADLINE_BG = {
    # Sampled directly above and below the existing text band.
    "light": (248, 248, 248, 255),
    "dark":  (31, 31, 31, 255),
}
BANNER_HEADLINE_FG = {
    "light": (22, 22, 22, 255),
    "dark":  (255, 255, 255, 255),
}
# Sampled from the core (non-AA) green pixels of the original text.
BANNER_HEADLINE_GREEN = {
    "light": (16, 207, 132, 255),
    "dark":  (3, 233, 150, 255),
}
# Tried in order; first one that opens wins. The macOS path is canonical
# for the operator laptop this tool ships on; the Linux/Windows fallbacks
# keep the renderer working if you copy the repo to another machine.
BANNER_HEADLINE_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)
BANNER_HEADLINE_MAX_PT = 32   # matches the original "FARTCOIN:" cap-height
BANNER_HEADLINE_MIN_PT = 18   # below this the text starts looking off-style
# Total headline character budget shared with the frontend's char counter.
# The ticker eats len(ticker) chars; the rest is the copy override budget.
# Tuned so the default headline "FARTCOIN: Trending on DEX" (24 chars
# including the colon-space) sits comfortably under the limit.
BANNER_HEADLINE_CHAR_BUDGET = 28

# The audit-log endpoint stores each change inside a stringified `difference`
# field shaped like:
#   "{is_tradable={before=false, after=true}, ...,
#     state={before=FUNCTIONAL_PAUSED, after=ACTIVE}, ...}"
# This regex pulls the `after` value of the `state` key from that blob.
STATE_AFTER_RE = re.compile(
    r"\bstate\s*=\s*\{[^{}]*?after\s*=\s*([A-Za-z][A-Za-z0-9_-]*)",
    re.IGNORECASE,
)
