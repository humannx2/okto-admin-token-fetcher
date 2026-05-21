from flask import Flask, request, jsonify, send_from_directory, Response
from flask_cors import CORS
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from io import BytesIO
import requests
import re
import os
import urllib3
from PIL import Image, ImageDraw, ImageFont

# Suppress the per-request InsecureRequestWarning that the /api/proxy-image
# endpoint would otherwise emit. The endpoint deliberately runs with
# verify=False (see proxy_image() for the rationale); the warning would
# spam the dev console on every avatar click.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

app = Flask(__name__, static_folder="static")
CORS(app)

BASE_URL = "https://okto-admin.okto.tech"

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
# baked in across x=165..655, y=39..69. The ticker ("FARTCOIN:") is in
# black/white depending on theme; the suffix ("Trending on DEX") is in a
# theme-specific green. We erase the whole strip and redraw both pieces
# so the gap between the ticker and the green suffix is always exactly
# one space — otherwise short tickers like "BTC:" leave a big visual
# hole before the green text.
#
# BANNER_HEADLINE_RECT is the erase area; padded by a couple of px on
# every side so anti-aliased edges of the old text don't leak through.
BANNER_HEADLINE_RECT = (163, 35, 660, 71)  # (x0, y0, x1, y1)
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


def get_headers(referer_path: str = "/resources/onboarding-service-token"):
    return {
        "accept": "application/json, text/plain, */*",
        "accept-language": "en-GB,en-US;q=0.9,en;q=0.8",
        "referer": f"{BASE_URL}{referer_path}",
        "user-agent": "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Mobile Safari/537.36",
    }


def _extract_state_after(diff_blob: str):
    """Pull `state={..., after=VALUE, ...}` out of a difference blob."""
    if not isinstance(diff_blob, str):
        return None
    m = STATE_AFTER_RE.search(diff_blob)
    return m.group(1) if m else None


def fetch_token_state(token_id: str, cookies: dict):
    """Hit the per-record audit-log endpoint and pull the latest STATE value.

    Walks records most-recent-first and returns the first `state.after` value
    found inside any log's `difference` blob. Returns the raw value (e.g.
    "ACTIVE", "FUNCTIONAL_PAUSED") or None when unavailable.
    """
    if not token_id:
        return None

    url = f"{BASE_URL}/api/resources/Log/actions/getLogsForRecord"
    # The admin UI sends `resource` twice; preserve that by using a list of
    # tuples instead of a dict so requests keeps both copies in the query.
    params = [
        ("resource", "onboarding-service-token"),
        ("id", token_id),
        ("resource", "onboarding-service-token"),
        ("pageNumber", 1),
        ("limit", 10),
        ("references[0][resource]", "Users"),
        ("references[0][attribute]", "userId"),
    ]
    referer = f"/resources/onboarding-service-token/records/{token_id}/show"

    try:
        resp = requests.get(
            url,
            headers=get_headers(referer_path=referer),
            cookies=cookies,
            params=params,
            timeout=10,
        )
    except requests.exceptions.RequestException:
        return None

    if resp.status_code != 200:
        return None

    try:
        data = resp.json()
    except ValueError:
        return None

    records = data.get("records") or []

    # Sort most-recent-first using updatedAt when present so we don't rely on
    # the upstream ordering. Records without a timestamp are pushed to the end.
    def sort_key(rec):
        return rec.get("updatedAt") or rec.get("createdAt") or ""

    records = sorted(records, key=sort_key, reverse=True)

    for rec in records:
        state = _extract_state_after(rec.get("difference"))
        if state:
            return state

    return None

def fetch_dexscreener_token_info(address: str):
    """Server-side DEX Screener lookup returning `(logo_url, symbol)`.

    Walks the response's `pairs` and returns the first one whose
    `baseToken.address` matches (case-insensitive) and has a non-empty
    `info.imageUrl`. The `symbol` comes from the same matched pair's
    `baseToken.symbol` and is used as a fallback when the caller doesn't
    pass an explicit `symbol` query param to /api/render-banner.

    Returns `(None, None)` on any failure (network error, non-200, bad
    JSON, no matching pair, no logo).

    verify=False rationale matches `/api/proxy-image` (corp SSL proxies).
    """
    try:
        r = requests.get(
            f"https://api.dexscreener.com/latest/dex/tokens/{address}",
            timeout=10, verify=False,
        )
    except requests.exceptions.RequestException:
        return None, None

    if r.status_code != 200:
        return None, None

    try:
        data = r.json() or {}
    except ValueError:
        return None, None

    for p in (data.get("pairs") or []):
        base = (p.get("baseToken") or {})
        if (base.get("address") or "").lower() != address.lower():
            continue
        url = (p.get("info") or {}).get("imageUrl")
        if not url:
            continue
        return url, (base.get("symbol") or None)
    return None, None


# Backwards-compatible thin wrapper. Kept because earlier code (and any
# external scripts) only need the URL.
def fetch_dexscreener_logo_url(address: str):
    url, _ = fetch_dexscreener_token_info(address)
    return url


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


def lookup_single_token(token_address: str, cookies: dict):
    """Resolve a single token address.

    Returns a tuple ``(results, error_message, http_status)`` where exactly one
    of ``results`` / ``error_message`` is populated. ``http_status`` is the
    suggested HTTP status for a single-address response (the bulk endpoint
    re-uses ``error_message`` and ignores the status).
    """
    token_address = (token_address or "").strip()
    if not token_address:
        return None, "Token address is required.", 400

    params = {"page": 1, "filters.address": token_address}

    try:
        resp = requests.get(
            f"{BASE_URL}/api/resources/onboarding-service-token/actions/list",
            headers=get_headers(),
            cookies=cookies,
            params=params,
            timeout=10,
        )
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {str(e)}", 502

    if resp.status_code == 401:
        return None, "Session expired. Please update your cookie.", 401

    if resp.status_code != 200:
        return None, f"Upstream returned {resp.status_code}", resp.status_code

    try:
        data = resp.json()
    except ValueError:
        return None, "Upstream returned a non-JSON response.", 502

    records = data.get("records", [])
    if not records:
        return None, f"No token found for address: {token_address}", 404

    results = []
    for record in records:
        p = record.get("params", {})
        token_id = p.get("id")

        # The upstream uses snake_case keys (e.g. `network_id`, `network_name`,`is_active`, `state`).
        def first(*keys):
            for k in keys:
                v = p.get(k)
                if v not in (None, ""):
                    return v
            return None

        # The list endpoint also returns a `populated.network_id.params.name`
        # block with the full network object. Use it as a richer fallback when
        # the flat `network_name` isn't present.
        populated_network = (
            (record.get("populated") or {}).get("network_id") or {}
        ).get("params") or {}

        network_id   = first("network_id", "networkId")
        network_name = first("network_name", "networkName") or populated_network.get("name")
        chain_id     = first("chain_id", "chainId") or populated_network.get("chain_id")

        # Source of truth for the badge: the value exposed by the per-record
        # audit-log endpoint. Falls back to the list payload's own
        # `state` / `is_active` / `status` only when the logs endpoint is
        # unreachable.
        log_state = fetch_token_state(token_id, cookies)

        raw_state    = first("state", "status")
        raw_is_active = p.get("is_active")
        if not isinstance(raw_is_active, bool):
            raw_is_active = p.get("isActive")

        if log_state:
            state_label = log_state
            is_active = log_state.strip().upper() == "ACTIVE"
            state_source = "log"
        elif isinstance(raw_state, str) and raw_state.strip():
            state_label = raw_state.strip()
            is_active = state_label.upper() == "ACTIVE"
            state_source = "list"
        elif isinstance(raw_is_active, bool):
            is_active = raw_is_active
            state_label = "ACTIVE" if is_active else "INACTIVE"
            state_source = "list"
        else:
            is_active = False
            state_label = "UNKNOWN"
            state_source = "none"

        results.append({
            "token_id": token_id,
            "name": first("name"),
            "symbol": first("symbol"),
            "address": first("address"),
            "network_id": network_id,
            "network_name": network_name,
            "chain_id": chain_id,
            "is_active": is_active,
            "state": state_label,
            "state_source": state_source,
            "decimals": first("decimals"),
            "coingecko_id": first("coingecko_id", "coingeckoId"),
        })

    return results, None, 200


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/api/proxy-image", methods=["GET"])
def proxy_image():
    """Same-origin proxy for a small allowlist of image CDNs.

    Browsers block reading the raw bytes of cross-origin images unless the
    upstream sends permissive CORS headers (DEX Screener's CDN does not),
    which blocks our "click avatar to copy PNG" flow. This endpoint fetches
    the image server-side and re-emits it from the same origin so the
    frontend's `fetch().blob()` succeeds.

    Hardened against the obvious SSRF abuse cases:
      - Only http(s) URLs are accepted (no `file://`, `gopher://`, etc.).
      - The hostname must be in PROXY_IMAGE_HOSTS.
      - The response is capped at PROXY_IMAGE_MAX_BYTES.
      - Only image/* content types are returned to the caller.
    """
    url = (request.args.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url query param is required"}), 400

    try:
        parsed = urlparse(url)
    except ValueError:
        return jsonify({"error": "invalid url"}), 400

    if parsed.scheme not in ("http", "https"):
        return jsonify({"error": "unsupported scheme"}), 400
    if (parsed.hostname or "").lower() not in PROXY_IMAGE_HOSTS:
        return jsonify({"error": "host not in proxy allowlist"}), 403

    try:
        # SSL verification disabled on purpose for this one endpoint:
        #  - The host is restricted to PROXY_IMAGE_HOSTS so we can't be
        #    redirected to an attacker-controlled server.
        #  - We only return the bytes back to the caller as image data
        #    (no code execution, no auth context attached to the request).
        #  - Many operator laptops sit behind corp SSL-intercepting proxies
        #    whose root CA isn't in Python's certifi bundle; strict
        #    verification would make this endpoint unusable for them.
        # If you're hardening this in the future, install the corp root CA
        # via REQUESTS_CA_BUNDLE and flip verify back to True.
        r = requests.get(url, timeout=10, stream=True, verify=False)
    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"upstream network error: {e}"}), 502

    if r.status_code != 200:
        return jsonify({"error": f"upstream returned {r.status_code}"}), r.status_code

    content_type = (r.headers.get("content-type") or "").lower()
    if not content_type.startswith("image/"):
        return jsonify({"error": f"upstream is not an image (got {content_type or 'unknown'})"}), 415

    # Read with a hard byte cap so a giant or open-ended response can't OOM
    # the process. `+1` lets us detect "exactly at cap" vs "over cap".
    body = r.raw.read(PROXY_IMAGE_MAX_BYTES + 1, decode_content=True)
    if len(body) > PROXY_IMAGE_MAX_BYTES:
        return jsonify({
            "error": f"image larger than {PROXY_IMAGE_MAX_BYTES // (1024*1024)} MB",
        }), 413

    return Response(
        body,
        status=200,
        headers={
            "Content-Type": content_type,
            # A short cache makes repeated copy clicks instant without
            # storing third-party images persistently.
            "Cache-Control": "private, max-age=600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.route("/api/render-banner")
def render_banner():
    """Composite a token's DEX Screener logo onto a banner template and
    replace the baked-in "FARTCOIN:" ticker with the searched token's
    ticker.

    Query params:
      - theme:   "light" | "dark"
      - address: token contract address (passed straight to DEX Screener)
      - symbol:  (optional) ticker to draw, e.g. "PEPE". When omitted we
                 fall back to the symbol DEX Screener reports for the
                 matched pair. Always uppercased and trimmed to a sane
                 length before being drawn.
      - copy:    (optional) override for the green suffix text (defaults
                 to "Trending on DEX"). Hard-capped at
                 BANNER_HEADLINE_CHAR_BUDGET - len(ticker) characters so
                 the combined headline can never exceed the budget the
                 frontend's char counter advertises.

    The response is a PNG with a circular-masked, supersampled logo
    overlaid at BANNER_LOGO_RECT and the new ticker text drawn at
    BANNER_HEADLINE_ORIGIN. Tokens with no DEX Screener logo produce a
    404 so the frontend can silently hide the banner tile.
    """
    theme   = (request.args.get("theme") or "").strip().lower()
    address = (request.args.get("address") or "").strip()
    symbol_override = (request.args.get("symbol") or "").strip()
    copy_override   = (request.args.get("copy") or "").strip()
    if theme not in BANNER_PATHS:
        return jsonify({"error": "theme must be 'light' or 'dark'"}), 400
    if not address:
        return jsonify({"error": "address required"}), 400

    logo_url, ds_symbol = fetch_dexscreener_token_info(address)
    if not logo_url:
        return jsonify({"error": "no DEX Screener logo found for this token"}), 404

    try:
        logo_resp = requests.get(logo_url, timeout=10, verify=False, stream=True)
    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"logo fetch error: {e}"}), 502

    if logo_resp.status_code != 200:
        return jsonify({"error": f"logo upstream {logo_resp.status_code}"}), 502

    logo_bytes = logo_resp.raw.read(PROXY_IMAGE_MAX_BYTES + 1, decode_content=True)
    if len(logo_bytes) > PROXY_IMAGE_MAX_BYTES:
        return jsonify({"error": "logo too large"}), 413

    try:
        template = Image.open(BANNER_PATHS[theme]).convert("RGBA")
        logo     = Image.open(BytesIO(logo_bytes)).convert("RGBA")
    except (FileNotFoundError, OSError) as e:
        return jsonify({"error": f"image decode error: {e}"}), 500

    # --- Logo composite -------------------------------------------------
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

    # --- Headline text replacement --------------------------------------
    # We always repaint the full "FARTCOIN: Trending on DEX" strip and
    # redraw "{TICKER}: Trending on DEX" together. Drawing both pieces in
    # one pass keeps the inter-word gap exactly one space wide regardless
    # of the new ticker length — otherwise a short ticker like "BTC:"
    # leaves a visible hole where "FARTCOIN" used to be.
    raw_symbol = symbol_override or ds_symbol or ""
    # Sanitise to printable ASCII and cap length so a hostile/oddball
    # value can't blow out the text region or sneak control codes into
    # the output. Always uppercased.
    safe_symbol = re.sub(r"[^A-Za-z0-9._\-]", "", raw_symbol)[:16].upper()

    draw = ImageDraw.Draw(template)
    # Repaint the old headline footprint with the flat background colour
    # (band verified uniform via pixel sampling — fill is invisible).
    draw.rectangle(BANNER_HEADLINE_RECT, fill=BANNER_HEADLINE_BG[theme])

    if safe_symbol:
        ticker = f"{safe_symbol}: "
        # Resolve the green suffix: caller-provided copy override (if any),
        # else the canonical "Trending on DEX". Sanitise to printable
        # ASCII + common punctuation so a hostile value can't sneak in
        # control codes, then enforce the same character budget the
        # frontend's counter advertises: total <= BUDGET, so
        # copy <= BUDGET - len(safe_symbol). Going over is silently
        # truncated rather than rejected — operators iterating on copy
        # would rather see a clipped preview than an error toast.
        if copy_override:
            cleaned_copy = re.sub(r"[^\x20-\x7E]", "", copy_override).strip()
            max_copy_len = max(0, BANNER_HEADLINE_CHAR_BUDGET - len(safe_symbol))
            suffix = cleaned_copy[:max_copy_len] or BANNER_HEADLINE_SUFFIX
        else:
            suffix = BANNER_HEADLINE_SUFFIX

        # Pick the largest font size (down to MIN_PT) that still fits the
        # combined "TICKER: Trending on DEX" inside the headline slot.
        # Both pieces are drawn at the same size so they sit on the same
        # baseline; only the ticker length drives the shrink.
        chosen_font = None
        for pt in range(BANNER_HEADLINE_MAX_PT, BANNER_HEADLINE_MIN_PT - 1, -1):
            f = _load_banner_headline_font(pt)
            total_w = draw.textlength(ticker + suffix, font=f)
            if total_w <= BANNER_HEADLINE_MAX_WIDTH:
                chosen_font = f
                break
        if chosen_font is None:
            # Even at MIN_PT the combined string overflows. Shrink the
            # ticker with an ellipsis until the whole headline fits.
            chosen_font = _load_banner_headline_font(BANNER_HEADLINE_MIN_PT)
            while len(ticker) > 3 and draw.textlength(ticker + suffix, font=chosen_font) > BANNER_HEADLINE_MAX_WIDTH:
                ticker = ticker[:-3] + ": "
            ticker = ticker[:-2] + "…: "

        x0, y0 = BANNER_HEADLINE_ORIGIN
        draw.text((x0, y0), ticker, fill=BANNER_HEADLINE_FG[theme], font=chosen_font)
        # Position the green suffix immediately after the ticker (the
        # trailing space inside `ticker` gives the natural single-space
        # gap that matches the original layout).
        ticker_w = draw.textlength(ticker, font=chosen_font)
        draw.text((x0 + ticker_w, y0), suffix, fill=BANNER_HEADLINE_GREEN[theme], font=chosen_font)
    else:
        # No symbol resolved — preserve the original look by redrawing
        # both pieces in their canonical positions at the default size.
        f = _load_banner_headline_font(BANNER_HEADLINE_MAX_PT)
        x0, y0 = BANNER_HEADLINE_ORIGIN
        draw.text((x0, y0), "FARTCOIN: ", fill=BANNER_HEADLINE_FG[theme], font=f)
        ticker_w = draw.textlength("FARTCOIN: ", font=f)
        draw.text((x0 + ticker_w, y0), BANNER_HEADLINE_SUFFIX,
                  fill=BANNER_HEADLINE_GREEN[theme], font=f)

    # Invariant: the headline redraw and logo composite are both in-place
    # mutations, so the canvas must still be at the template's native size.
    # If this ever fires, something added a resize step above and the
    # downloaded PNG would no longer slot into the templates the design
    # team built around.
    if template.size != BANNER_OUTPUT_SIZE:
        return jsonify({
            "error": f"banner size drift: got {template.size}, expected {BANNER_OUTPUT_SIZE}",
        }), 500

    out = BytesIO()
    template.save(out, format="PNG", optimize=True)
    # `no-store` instead of a long max-age: a single Pillow composite takes
    # ~20-50ms once the DEX Screener logo is in OS-level cache, but a stale
    # browser cache here is far more painful — the operator iterates on the
    # template / coords / ticker rendering and absolutely needs the next
    # Generate-banners click to show the latest output, not whatever the
    # browser stashed minutes ago. The frontend also appends a `t=` cache
    # buster as a belt-and-braces guarantee.
    return Response(
        out.getvalue(),
        status=200,
        headers={
            "Content-Type": "image/png",
            "Cache-Control": "no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.route("/api/lookup-token", methods=["POST"])
def lookup_token():
    body = request.json or {}
    token_address = (body.get("address") or "").strip()
    session_cookie = (body.get("session_cookie") or "").strip()

    if not token_address:
        return jsonify({"error": "Token address is required."}), 400
    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    cookies = {"okto-admin": session_cookie}
    results, error, status = lookup_single_token(token_address, cookies)

    if error:
        return jsonify({"error": error}), status

    return jsonify({"results": results, "count": len(results)})


@app.route("/api/bulk-lookup-tokens", methods=["POST"])
def bulk_lookup_tokens():
    body = request.json or {}
    raw_addresses = body.get("addresses") or []
    session_cookie = (body.get("session_cookie") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    if not isinstance(raw_addresses, list) or not raw_addresses:
        return jsonify({"error": "addresses must be a non-empty array."}), 400

    # Normalise, drop empties, dedupe while preserving order.
    seen = set()
    addresses = []
    for a in raw_addresses:
        if not isinstance(a, str):
            continue
        addr = a.strip()
        if not addr or addr in seen:
            continue
        seen.add(addr)
        addresses.append(addr)

    if not addresses:
        return jsonify({"error": "addresses must contain at least one non-empty string."}), 400

    if len(addresses) > MAX_BULK:
        return jsonify({
            "error": f"Too many addresses ({len(addresses)}). Maximum is {MAX_BULK}.",
        }), 400

    cookies = {"okto-admin": session_cookie}

    def run(addr: str):
        results, error, status = lookup_single_token(addr, cookies)
        if error:
            return {
                "address": addr,
                "ok": False,
                "error": error,
                "status": status,
                "tokens": [],
            }
        return {
            "address": addr,
            "ok": True,
            "error": None,
            "status": 200,
            "tokens": results,
        }

    with ThreadPoolExecutor(max_workers=BULK_WORKERS) as pool:
        # Preserve input order by mapping over the addresses list directly.
        rows = list(pool.map(run, addresses))

    ok_count = sum(1 for r in rows if r["ok"])
    error_count = len(rows) - ok_count

    return jsonify({
        "rows": rows,
        "count": len(rows),
        "ok_count": ok_count,
        "error_count": error_count,
    })


def fetch_csrf_token(cookies: dict):
    """Fetch the CSRF token the admin frontend uses for non-GET requests.

    The frontend bundle (/on-load.js) calls /api/v1/auth/csrf-token which
    returns ``{"csrf": "<token>"}``. We replay that exact call here. Returns
    the token string or ``None`` on any failure (network error, non-200,
    bad JSON, missing field).
    """
    try:
        resp = requests.get(
            f"{BASE_URL}/api/v1/auth/csrf-token",
            headers=get_headers("/pages/OnBoard"),
            cookies=cookies,
            timeout=10,
        )
    except requests.exceptions.RequestException:
        return None

    if resp.status_code != 200:
        return None

    try:
        data = resp.json()
    except ValueError:
        return None

    token = data.get("csrf")
    return token if isinstance(token, str) and token.strip() else None


def upload_single_image(theme: str, base_name: str, file_bytes: bytes,
                        cookies: dict, csrf_token: str):
    """Upload one PNG to the OnBoard image-upload endpoint.

    Returns ``(url, error_message, http_status)``. The Okto admin response is
    shaped like ``{"data": "<hosted_url>"}``; we prefer that, falling back to
    a deterministic synthesis ``https://images.okto.tech/<image-type>/<file>``.
    """
    image_type = IMAGE_TYPE_LIGHT if theme == "light" else IMAGE_TYPE_DARK
    filename   = f"{base_name}.png"

    headers = {
        **get_headers("/pages/OnBoard"),
        "origin":       BASE_URL,
        "x-csrf-token": csrf_token,
    }

    try:
        resp = requests.post(
            f"{BASE_URL}/api/pages/OnBoard",
            params={"type": "image-upload"},
            headers=headers,
            cookies=cookies,
            files={"image-file": (filename, file_bytes, "image/png")},
            data={"image-type": image_type},
            timeout=30,
        )
    except requests.exceptions.RequestException as e:
        return None, f"Network error: {e}", 502

    if resp.status_code != 200:
        snippet = (resp.text or "").strip()[:200]
        msg = f"Upstream returned {resp.status_code}"
        if snippet:
            msg += f": {snippet}"
        return None, msg, resp.status_code

    # Try a few likely response shapes; fall back to deterministic URL.
    url = None
    try:
        data = resp.json()
        if isinstance(data, dict):
            for key in ("data", "url", "location"):
                v = data.get(key)
                if isinstance(v, str) and v.strip():
                    url = v.strip()
                    break
            if not url:
                inner = data.get("data")
                if isinstance(inner, dict):
                    v = inner.get("url") or inner.get("location")
                    if isinstance(v, str) and v.strip():
                        url = v.strip()
    except ValueError:
        pass

    return url or f"https://images.okto.tech/{image_type}/{filename}", None, 200


@app.route("/api/upload-token-image", methods=["POST"])
def upload_token_image():
    # Multipart, not JSON.
    session_cookie = (request.form.get("session_cookie") or "").strip()
    base_name      = (request.form.get("base_name") or "").strip()

    if not session_cookie:
        return jsonify({"error": "Session cookie is required."}), 400

    # Normalise base name: strip a trailing .png so users can paste a filename.
    if base_name.lower().endswith(".png"):
        base_name = base_name[:-4]
    if not base_name or not BASE_NAME_RE.match(base_name):
        return jsonify({
            "error": "Invalid base name. Use letters, digits, dot, dash, underscore (max 80 chars).",
        }), 400

    light = request.files.get("light")
    dark  = request.files.get("dark")
    if not light or not dark:
        return jsonify({"error": "Both 'light' and 'dark' image files are required."}), 400

    files_and_themes = [("light", light), ("dark", dark)]
    payloads = {}
    for theme, fs in files_and_themes:
        mime = (fs.mimetype or "").lower()
        if not (mime.startswith("image/") or mime == "application/octet-stream"):
            return jsonify({"error": f"{theme.capitalize()} file is not an image (got {mime or 'unknown'})."}), 400
        blob = fs.read()
        if not blob:
            return jsonify({"error": f"{theme.capitalize()} file is empty."}), 400
        if len(blob) > MAX_IMAGE_BYTES:
            mb = MAX_IMAGE_BYTES // (1024 * 1024)
            return jsonify({"error": f"{theme.capitalize()} file is larger than {mb} MB."}), 400
        payloads[theme] = blob

    cookies = {"okto-admin": session_cookie}

    csrf_token = fetch_csrf_token(cookies)
    if not csrf_token:
        return jsonify({
            "error": "Could not obtain CSRF token; please re-login to the Okto admin and retry.",
        }), 502

    def run(theme):
        url, err, status = upload_single_image(
            theme, base_name, payloads[theme], cookies, csrf_token,
        )
        return theme, url, err, status

    results = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for theme, url, err, status in pool.map(run, ("light", "dark")):
            results[theme] = {
                "ok": err is None and bool(url),
                "url": url,
                "error": err,
                "status": status,
            }

    return jsonify({
        "base_name": base_name,
        "light": results["light"],
        "dark":  results["dark"],
    })


if __name__ == "__main__":
    # Bind to loopback only so the Werkzeug debugger (and the rest of the
    # API) is never reachable from other devices on the LAN. This is a
    # local-only operator tool; never expose it on 0.0.0.0.
    app.run(host="127.0.0.1", port=5050, debug=True)
