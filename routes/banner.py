"""Banner generation endpoint."""

from flask import Blueprint, Response, jsonify, request

from services.banner import render_banner_png

banner_bp = Blueprint("banner", __name__)


@banner_bp.route("/api/render-banner")
def render_banner():
    """Composite a token's DEX Screener logo onto a banner template and
    replace the baked-in "FARTCOIN:" ticker with the searched token's
    ticker.

    Query params:
      - theme:   "light" | "dark"
      - address: token contract address (passed straight to DEX Screener)
      - symbol:  (optional) ticker to draw, e.g. "PEPE". When omitted we
                 fall back to the symbol DEX Screener reports for the
                 matched pair, then to `name` (below). Uppercased and
                 stripped to A-Z 0-9 . _ - before being drawn.
      - name:    (optional) human-readable token name, used as a fallback
                 when no usable ticker symbol exists (e.g. "The Chubby
                 Elephant"). Allows spaces and preserves case so the
                 banner stays readable. Falls back to DEX Screener's
                 `baseToken.name` when omitted.
      - copy:    (optional) override for the green suffix text (defaults
                 to "Trending on DEX"). Hard-capped at
                 BANNER_HEADLINE_CHAR_BUDGET - len(ticker) characters so
                 the combined headline can never exceed the budget the
                 frontend's char counter advertises.
      - logo_url:(optional) DEX Screener CDN image URL already resolved
                 by the browser. When present, skips the server-side
                 api.dexscreener.com lookup (which often times out behind
                 corp proxies). Host must be in PROXY_IMAGE_HOSTS.

    The response is a PNG with a circular-masked, supersampled logo
    overlaid at BANNER_LOGO_RECT and the new ticker text drawn at
    BANNER_HEADLINE_ORIGIN. Tokens with no DEX Screener logo produce a
    404 so the frontend can silently hide the banner tile.
    """
    theme   = (request.args.get("theme") or "").strip().lower()
    address = (request.args.get("address") or "").strip()
    symbol_override = (request.args.get("symbol") or "").strip()
    name_override   = (request.args.get("name") or "").strip()
    copy_override   = (request.args.get("copy") or "").strip()
    logo_url        = (request.args.get("logo_url") or "").strip()

    png, error, status = render_banner_png(
        theme=theme,
        address=address,
        symbol_override=symbol_override,
        name_override=name_override,
        copy_override=copy_override,
        logo_url=logo_url,
    )
    if error:
        return jsonify({"error": error}), status

    # `no-store` instead of a long max-age: a single Pillow composite takes
    # ~20-50ms once the DEX Screener logo is in OS-level cache, but a stale
    # browser cache here is far more painful — the operator iterates on the
    # template / coords / ticker rendering and absolutely needs the next
    # Generate-banners click to show the latest output, not whatever the
    # browser stashed minutes ago. The frontend also appends a `t=` cache
    # buster as a belt-and-braces guarantee.
    return Response(
        png,
        status=200,
        headers={
            "Content-Type": "image/png",
            "Cache-Control": "no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
            "X-Content-Type-Options": "nosniff",
        },
    )
