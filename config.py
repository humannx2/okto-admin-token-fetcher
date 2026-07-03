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
# names the placeholder resolves to on the image CDN (verified: the bare
# `light`/`dark` folders 403, `light_okto`/`dark_okto` serve 200).
SDUI_THEME_MAP = {
    "light": "light_okto",
    "dark":  "dark_okto",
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
BANNERS_DIR = os.path.join("static", "banners")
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

# Headline text replacement: the template has "FARTCOIN: Trending on DEX"
# baked in across x=165..650, y=38..73 (the bottom extent is set by the
# descender of the "g" in "Trending" — NOT the cap-line of "DEX"). The
# ticker ("FARTCOIN:") is in black/white depending on theme; the suffix
# ("Trending on DEX") is in a theme-specific green. We erase the whole
# strip and redraw both pieces so the gap between the ticker and the
# green suffix is always exactly one space — otherwise short tickers
# like "BTC:" leave a big visual hole before the green text.
#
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
