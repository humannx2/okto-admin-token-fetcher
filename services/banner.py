"""Banner image compositing pipeline.

Pure image-processing code: takes inputs, returns PNG bytes (or an
error string + status). No Flask, no request objects.
"""

import re
from io import BytesIO
from urllib.parse import urlparse

import requests
from PIL import Image, ImageDraw, ImageFont

from config import (
    BANNER_HEADLINE_BG,
    BANNER_HEADLINE_CHAR_BUDGET,
    BANNER_HEADLINE_FG,
    BANNER_HEADLINE_FONT_CANDIDATES,
    BANNER_HEADLINE_GREEN,
    BANNER_HEADLINE_MAX_PT,
    BANNER_HEADLINE_MAX_WIDTH,
    BANNER_HEADLINE_MIN_PT,
    BANNER_HEADLINE_ORIGIN,
    BANNER_HEADLINE_RECT,
    BANNER_HEADLINE_SUFFIX,
    BANNER_LOGO_RECT,
    BANNER_OUTPUT_SIZE,
    BANNER_PATHS,
    PROXY_IMAGE_HOSTS,
    PROXY_IMAGE_MAX_BYTES,
)
from clients.dexscreener import fetch_dexscreener_token_info


def _load_banner_headline_font(size: int):
    """Pick the first usable bold sans-serif font for the banner headline.

    Returns a PIL ImageFont. Falls back to PIL's pixelated default if
    none of the candidate truetype files exist — better than crashing,
    even though the result won't match the original "FARTCOIN:" style.
    """
    for path in BANNER_HEADLINE_FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


def _validate_logo_url(logo_url: str):
    """Return ``None`` when ``logo_url`` is an allowlisted http(s) image URL.

    Otherwise returns an ``(error, status)`` tuple ready for the caller.
    Same SSRF rules as ``/api/proxy-image``.
    """
    try:
        parsed = urlparse(logo_url)
    except ValueError:
        return "invalid logo_url", 400
    if parsed.scheme not in ("http", "https"):
        return "logo_url must be http(s)", 400
    if (parsed.hostname or "").lower() not in PROXY_IMAGE_HOSTS:
        return "logo_url host not in allowlist", 403
    return None


def render_banner_png(theme: str, address: str, symbol_override: str = "",
                     name_override: str = "", copy_override: str = "",
                     logo_url: str = ""):
    """Composite the banner and return ``(png_bytes, error, http_status)``.

    Exactly one of ``png_bytes`` / ``error`` is populated. The route layer
    wraps the bytes (or error) in a Flask Response.

    ``logo_url`` (optional) skips the server-side DEX Screener metadata
    lookup — useful when the browser already resolved the logo but this
    host cannot reach ``api.dexscreener.com`` (corp proxy / timeouts).
    """
    if theme not in BANNER_PATHS:
        return None, "theme must be 'light' or 'dark'", 400
    if not address:
        return None, "address required", 400

    ds_symbol = ds_name = None
    logo_url = (logo_url or "").strip()

    if logo_url:
        bad = _validate_logo_url(logo_url)
        if bad:
            return None, bad[0], bad[1]
    else:
        # Prefer an explicit browser-supplied logo; only hit DEX Screener
        # server-side when the caller didn't pass one. Network failures
        # used to collapse into a 404 ("no logo"), which hid timeouts.
        logo_url, ds_symbol, ds_name, ds_err = fetch_dexscreener_token_info(address)
        if ds_err:
            return None, ds_err, 502
        if not logo_url:
            return None, "no DEX Screener logo found for this token", 404

    try:
        logo_resp = requests.get(logo_url, timeout=10, verify=False, stream=True)
    except requests.exceptions.RequestException as e:
        return None, f"logo fetch error: {e}", 502

    if logo_resp.status_code != 200:
        return None, f"logo upstream {logo_resp.status_code}", 502

    logo_bytes = logo_resp.raw.read(PROXY_IMAGE_MAX_BYTES + 1, decode_content=True)
    if len(logo_bytes) > PROXY_IMAGE_MAX_BYTES:
        return None, "logo too large", 413

    try:
        template = Image.open(BANNER_PATHS[theme]).convert("RGBA")
        logo     = Image.open(BytesIO(logo_bytes)).convert("RGBA")
    except (FileNotFoundError, OSError) as e:
        return None, f"image decode error: {e}", 500

    _composite_logo(template, logo)
    _draw_headline(template, theme, symbol_override, name_override,
                  copy_override, ds_symbol, ds_name)

    # Invariant: the headline redraw and logo composite are both in-place
    # mutations, so the canvas must still be at the template's native size.
    # If this ever fires, something added a resize step above and the
    # downloaded PNG would no longer slot into the templates the design
    # team built around.
    if template.size != BANNER_OUTPUT_SIZE:
        return None, f"banner size drift: got {template.size}, expected {BANNER_OUTPUT_SIZE}", 500

    out = BytesIO()
    template.save(out, format="PNG", optimize=True)
    return out.getvalue(), None, 200


def _composite_logo(template: Image.Image, logo: Image.Image) -> None:
    """In-place: paste a circular-masked, supersampled logo onto template."""
    x, y, w, h = BANNER_LOGO_RECT
    # Supersample 4x so the circular mask edge anti-aliases cleanly when
    # we downsample back to the destination size with LANCZOS.
    SS = 4
    big  = logo.resize((w * SS, h * SS), Image.LANCZOS)
    mask = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, w * SS, h * SS), fill=255)
    big.putalpha(mask)
    circular = big.resize((w, h), Image.LANCZOS)

    template.alpha_composite(circular, dest=(x, y))


def _draw_headline(template: Image.Image, theme: str, symbol_override: str,
                  name_override: str, copy_override: str,
                  ds_symbol, ds_name) -> None:
    """In-place: erase the baked-in headline strip and draw the new one.

    We always repaint the full "FARTCOIN: Trending on DEX" strip and
    redraw "{TICKER}: <suffix>" together. Drawing both pieces in
    one pass keeps the inter-word gap exactly one space wide regardless
    of the new ticker length — otherwise a short ticker like "BTC:"
    leaves a visible hole where "FARTCOIN" used to be.

    Identifier resolution priority:
      1. `symbol` query param            (Okto truth, ticker-style)
      2. DEX Screener `baseToken.symbol` (CDN truth, ticker-style)
      3. `name` query param              (Okto truth, sentence-case)
      4. DEX Screener `baseToken.name`   (CDN truth, sentence-case)
    Whichever resolves first is the prefix; symbols are sanitised to
    ticker chars + uppercased, names allow spaces and preserve case
    so tokens like "The Chubby Elephant" stay readable instead of
    being mangled into "THECHUBBYELEPHANT" or — much worse — falling
    back to a hardcoded "FARTCOIN:".
    """
    raw_symbol = symbol_override or ds_symbol or ""
    safe_symbol = re.sub(r"[^A-Za-z0-9._\-]", "", raw_symbol)[:16].upper()
    if not safe_symbol:
        raw_name = name_override or ds_name or ""
        # Allow spaces + common punctuation; cap at 24 so the longest
        # plausible name still has room for the suffix at MIN_PT.
        safe_symbol = re.sub(r"[^A-Za-z0-9 ._\-]", "", raw_name).strip()[:24]
        # Don't uppercase — sentence case is the whole point of the name.

    draw = ImageDraw.Draw(template)
    # Repaint the old headline footprint with the flat background colour
    # (band verified uniform via pixel sampling — fill is invisible).
    draw.rectangle(BANNER_HEADLINE_RECT, fill=BANNER_HEADLINE_BG[theme])

    # Resolve the green suffix: caller-provided copy override (if any),
    # else the canonical "Trending on DEX". Sanitise to printable
    # ASCII + common punctuation so a hostile value can't sneak in
    # control codes, then enforce the same character budget the
    # frontend's counter advertises. Going over is silently truncated
    # rather than rejected — operators iterating on copy would rather
    # see a clipped preview than an error toast.
    if copy_override:
        cleaned_copy = re.sub(r"[^\x20-\x7E]", "", copy_override).strip()
        max_copy_len = max(0, BANNER_HEADLINE_CHAR_BUDGET - len(safe_symbol))
        suffix = cleaned_copy[:max_copy_len] or BANNER_HEADLINE_SUFFIX
    else:
        suffix = BANNER_HEADLINE_SUFFIX

    # If we have an identifier, draw "<ID>: <suffix>"; otherwise drop the
    # prefix entirely and just render the green suffix. Never silently
    # ship someone else's token name as a fallback.
    if safe_symbol:
        ticker = f"{safe_symbol}: "
    else:
        ticker = ""

    # Pick the largest font size (down to MIN_PT) that still fits the
    # combined "TICKER: <suffix>" inside the headline slot. Both pieces
    # are drawn at the same size so they share a baseline; only the
    # combined length drives the shrink.
    chosen_font = None
    for pt in range(BANNER_HEADLINE_MAX_PT, BANNER_HEADLINE_MIN_PT - 1, -1):
        f = _load_banner_headline_font(pt)
        total_w = draw.textlength(ticker + suffix, font=f)
        if total_w <= BANNER_HEADLINE_MAX_WIDTH:
            chosen_font = f
            break
    if chosen_font is None:
        # Even at MIN_PT the combined string overflows. Shrink the
        # ticker with an ellipsis until the whole headline fits. The
        # ticker is always at least 2 chars (": " trailing pair) so
        # the loop below is safe — `ticker[:-3]` may briefly drop the
        # trailing space, but the next iteration restores ": ".
        chosen_font = _load_banner_headline_font(BANNER_HEADLINE_MIN_PT)
        while len(ticker) > 3 and draw.textlength(ticker + suffix, font=chosen_font) > BANNER_HEADLINE_MAX_WIDTH:
            ticker = ticker[:-3] + ": "
        if ticker:
            ticker = ticker[:-2] + "…: "

    x0, y0 = BANNER_HEADLINE_ORIGIN
    if ticker:
        draw.text((x0, y0), ticker, fill=BANNER_HEADLINE_FG[theme], font=chosen_font)
        ticker_w = draw.textlength(ticker, font=chosen_font)
    else:
        ticker_w = 0
    # Position the green suffix immediately after the ticker (the
    # trailing space inside `ticker` gives the natural single-space
    # gap that matches the original layout).
    draw.text((x0 + ticker_w, y0), suffix, fill=BANNER_HEADLINE_GREEN[theme], font=chosen_font)
