# Okto Admin Dashboard

A lightweight Flask + vanilla-JS tool for the Okto admin console. The
dashboard browses and edits Server-Driven UI (SDUI), builds earnings
widgets, and uploads paired light/dark images. It can also run on
[Vercel](#deploying-on-vercel).

The sidebar tools, in order, are:

- **SDUI Screens** — labelled screens, their slots, and the widget on each slot. Edit `preview_url`, navigation routes, and image `width` / `height`, and save them back to the live widget record. Preview images include `@{theme}` light/dark variants.
- **Create Screens** — bulk-create earn detail screens from a list of names.
- **Create Widgets** — bulk-create `custom_earnings_bottomsheet` widgets from a table, a CSV, or a public Google Sheet. The trade deeplink is filled from the ticker.
- **Earnings Update** — edit `bodyImageUrl` across every earnings bottomsheet widget.
- **Carousels** — HomePage Cards, On the Radar, Top Story, and Whale Trades. Edit cards in place: duplicate or discard a placement, set `preview_url`, optionally override size or the `on_tap` route. A ticker box next to **on_tap route** writes the US perps deeplink; leave it blank to keep the current link.
- **Image Upload** — push a light/dark PNG pair to the admin image bucket and copy the hosted URLs.

**Token Lookup** and **Bulk Lookup** are deprecated. They are not in the
nav. The `/api/lookup-token` and `/api/bulk-lookup-tokens` routes, and the
unused `token-lookup.js` / `bulk.js` modules, are still in the repo.
`publish_cards.py` still calls `/api/lookup-token`.

The Okto admin UI itself is an [AdminJS](https://adminjs.co/) app sitting at
`https://okto-admin.okto.tech`. There is no public, documented JSON API; this
project reverse-engineers the calls the admin UI's React frontend makes
(captured from the browser's network tab and replayed via the user's own
session cookie). Nothing here bypasses auth — the user pastes a valid
`okto-admin` session cookie into the header, and every upstream request is
made on that user's behalf.

---

## Table of contents

- [Quickstart](#quickstart)
- [Deploying on Vercel](#deploying-on-vercel)
- [Repository layout](#repository-layout)
- [System design](#system-design)
- [Architecture](#architecture)
- [End-to-end flow](#end-to-end-flow)
- [Data model](#data-model)
- [Token state resolution](#token-state-resolution)
- [Bulk lookup design](#bulk-lookup-design)
- [Image upload design](#image-upload-design)
- [US perps deeplinks](#us-perps-deeplinks)
- [Token enrichment (DEX Screener logo, deeplink, image copy)](#token-enrichment-dex-screener-logo-deeplink-image-copy)
- [Banner generator](#banner-generator)
- [Alpha SDUI browser and editor](#alpha-sdui-browser-and-editor)
- [Carousels browser and editor](#carousels-browser-and-editor)
- [Publishing HP / On the Radar cards](#publishing-hp--on-the-radar-cards)
- [HTTP API reference](#http-api-reference)
- [Frontend module map](#frontend-module-map)
- [Configuration](#configuration)
- [Known limitations and trade-offs](#known-limitations-and-trade-offs)
- [Extending the project](#extending-the-project)
- [Security notes](#security-notes)

---

## Quickstart

Prerequisites: Python 3.12 (see `.python-version`) and a valid Okto admin
session cookie (`okto-admin` cookie from `https://okto-admin.okto.tech`).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

The Flask dev server boots on `http://127.0.0.1:5050` (loopback only —
the server is not reachable from other devices on the LAN). Open it, click
the **Cookie** pill in the header, and paste the `okto-admin` value. The
pill turns green once the value looks plausible (length > 20). The cookie
stays in `sessionStorage` for this tab and is cleared when the tab closes.

`requirements.txt` pins Flask, flask-cors, requests, Pillow, and urllib3.
Pillow is used by the banner renderer (`/api/render-banner`), which is no
longer wired into the dashboard.

To fetch the cookie:
1. Open `https://okto-admin.okto.tech` and log in normally.
2. DevTools -> Application -> Cookies -> `okto-admin` -> copy the Value.
3. Paste it into the header cookie dialog.

`okto_token_lookup.py` is a standalone CLI for a single address lookup. It
uses a hard-coded cookie at the top of the file and is separate from the
dashboard.

---

## Deploying on Vercel

Vercel detects the Flask `app` exported from `app.py` and runs it as one
Python function. No build command and no environment variables are required:
the session cookie is pasted in the browser, not stored on the server.

1. Push this repo and import it at [vercel.com/new](https://vercel.com/new).
2. Leave the framework preset on the auto-detected Flask app.
3. Deploy. Python 3.12 comes from `.python-version`.

`public/` is served from the CDN at the same URLs the local server uses
(`/` and `/static/…`). API routes (`/api/…`) hit the Flask function.
`vercel.json` sets that function's `maxDuration` to 60 seconds, so a large
bulk create can still time out.

`python3 app.py` is only the local dev server (`debug=True`, loopback).
Vercel does not run that block.

---

## Repository layout

```
.
├── app.py                       # Flask entrypoint: create_app(); loopback only under __main__
├── config.py                    # Module-level constants (URLs, deeplink, banner geometry, caps)
├── vercel.json                  # Function maxDuration for the Vercel deploy
├── .python-version              # 3.12
├── http_utils.py                # Shared helpers: get_headers, looks_like_login_page, extract_state_after
├── clients/                     # Thin upstream HTTP clients (no Flask, no app context)
│   ├── okto.py                  # Okto admin: list, audit log, CSRF, image POST,
│   │                            #   SDUI screen/widget reads, widget edit, screen create
│   └── dexscreener.py           # DEX Screener: token info + logo URL
├── services/                    # Orchestration over clients; returns plain Python data
│   ├── token_lookup.py          # lookup_single_token + record normaliser (API still used by publish)
│   ├── banner.py                # render_banner_png pipeline (Pillow composite + headline draw)
│   ├── image_upload.py          # upload_single_image + parallel light/dark fan-out
│   └── sdui.py                  # get_screen_detail, get_widget_detail,
│                                #   update_widget, mutate_widget_card,
│                                #   bulk create screens/widgets, earnings list
├── routes/                      # Flask blueprints, one per concern
│   ├── __init__.py              # register_blueprints(app)
│   ├── pages.py                 # GET /  (local fallback; Vercel CDN serves public/index.html)
│   ├── tokens.py                # POST /api/lookup-token, /api/bulk-lookup-tokens (deprecated UI)
│   ├── proxy.py                 # GET /api/proxy-image
│   ├── banner.py                # GET /api/render-banner
│   ├── images.py                # POST /api/upload-token-image
│   ├── alpha.py                 # Alpha SDUI screens / create / earnings update
│   └── homepage.py              # Carousels: list / detail / update / mutate-card
├── publish/                     # publish_cards.py helpers (manifest, plan, apply)
├── publish_cards.py             # CLI: replace an HP / On the Radar card
├── tests/publish/               # pytest for the publish package
├── okto_token_lookup.py         # Standalone CLI variant (single lookup, no Flask)
├── requirements.txt             # Pinned: flask, flask-cors, requests, Pillow, urllib3
├── public/
│   ├── index.html               # Shell markup + panel scaffolding (served at /)
│   └── static/
│       ├── css/                 # Design tokens, base, components, panels, backdrop
│       ├── js/                  # Modular ES modules (router, panels, shared UI)
│       │   ├── main.js          # Boot: wire panels + router
│       │   ├── routes.js        # Sidebar / index tool registry
│       │   ├── panels/          # Mounted tools, plus unmounted token-lookup.js / bulk.js
│       │   └── …                # api, store, ui, shell, dom helpers
│       └── banners/
│           ├── light.png        # 1005x156 "Trending on DEX" template (light variant)
│           └── dark.png         # 1005x156 "Trending on DEX" template (dark variant)
└── README.md
```

The frontend is vanilla ES modules loaded from `public/index.html` — no
build step, no bundler, just refresh. On Vercel those files are CDN assets;
locally Flask serves the same tree.

Dependency direction is strictly `routes -> services -> clients -> http_utils -> config`.
Services never import routes; clients never import services; this is what keeps
the package free of circular imports and lets every service function be unit-tested
without a Flask app context.

---

## System design

This is a thin **client-side BFF** (Backend-For-Frontend). The browser never
talks to `okto-admin.okto.tech` directly; the Flask process does, for three
reasons:

1. **CORS.** The Okto admin's APIs don't allow cross-origin requests from
   arbitrary localhost frontends. A same-origin Flask proxy sidesteps this.
2. **Cookie hygiene.** The admin session cookie lives in the request body
   for each call and stays scoped to the Flask process; the browser never
   sets the `okto-admin` cookie on the admin domain from this tool.
3. **Schema normalization.** The Okto admin API returns nested AdminJS
   "record" shapes with snake_case keys, populated sub-records, and
   stringified change-diffs. The backend normalizes all of that into a flat,
   stable JSON shape the frontend can render directly.

Out-of-scope by design:

- No persistence. There is no DB. The session cookie lives in
  `sessionStorage` for the tab. Last route and UI theme live in
  `localStorage`. The old Recent Lookups list is not shown.
- No background jobs. Every request is synchronous and bounded by request
  timeouts.
- No write actions on token records. Write surfaces that exist today none of
  which mutate a token or network record: the Image Upload flow (pushes
  assets to the admin's image bucket), the Alpha / Carousels widget editors
  (update `preview_url` / deeplink / `width` / `height` inside an SDUI
  widget's `config`, and duplicate/discard carousel cards, via the AdminJS
  `engagement-service-widgets` edit endpoint), and the Alpha tab's bulk
  screen / widget creators (create SDUI records via AdminJS `actions/new`).

---

## Architecture

```mermaid
flowchart LR
    user["Operator (browser)"]
    spa["public/index.html<br/>vanilla JS SPA"]
    flask["Flask BFF<br/>app.py + routes/* + services/* + clients/*"]
    listApi["Okto admin:<br/>actions/list"]
    logApi["Okto admin:<br/>getLogsForRecord"]
    csrfApi["Okto admin:<br/>v1/auth/csrf-token"]
    uploadApi["Okto admin:<br/>pages/OnBoard?type=image-upload"]
    imageHost["images.okto.tech<br/>(hosted asset)"]

    user --> spa
    spa -- "SDUI + carousel edits<br/>POST /api/upload-token-image<br/>deprecated token lookup" --> flask
    flask -- "GET ?filters.address=..." --> listApi
    flask -- "GET ?id=<token_id>" --> logApi
    flask -- "GET (read csrf)" --> csrfApi
    flask -- "POST multipart (image-file, image-type)" --> uploadApi
    listApi -. records[] .-> flask
    logApi -. records[] (audit log) .-> flask
    csrfApi -. csrf .-> flask
    uploadApi -. "{data: hosted url}" .-> flask
    uploadApi -. writes .-> imageHost
    flask -- "{ results | rows | light+dark urls }" --> spa
```

Three logical layers:

- **Presentation** — `public/index.html` + `public/static/js/` +
  `public/static/css/`. A modular SPA. The header holds the cookie pill and
  the theme toggle; the sidebar is grouped navigation (SDUI Screens, Create
  Screens, Create Widgets, Earnings Update, Carousels, Image Upload). Token
  Lookup and Bulk Lookup are not registered. Last route and theme are
  mirrored to `localStorage`; the cookie stays in `sessionStorage`.
- **BFF / adapter** — the Flask package (`app.py` factory + `routes/`
  blueprints + `services/` + `clients/`). Exposes token, image, banner,
  Alpha, and Carousels (`routes/homepage.py`) endpoints — see
  [HTTP API reference](#http-api-reference).
- **Upstream** — two external surfaces:
  - `https://okto-admin.okto.tech` — list (token search),
    getLogsForRecord (state-from-audit-log), v1/auth/csrf-token (CSRF
    bootstrap for image upload and widget edits), pages/OnBoard?type=image-upload
    (the multipart asset upload, which writes to `images.okto.tech`),
    pages/SDUIPage?type=get-screen-slots / get-all-widgets (SDUI reads),
    resources/engagement-service-widgets/records/<id>/edit (widget-config
    write), and resources/engagement-service-screens/actions/new (screen
    create). All isolated in `clients/okto.py`.
  - `https://api.dexscreener.com` + `https://cdn.dexscreener.com` —
    optional, used by `/api/render-banner` and `/api/proxy-image`. Those
    routes are not called by the mounted dashboard. No auth, no cookies.
    Isolated in `clients/dexscreener.py`.

---

## End-to-end flow

### Single-token lookup

The dashboard no longer has a Token Lookup panel. `POST /api/lookup-token`
is still what `publish_cards.py` calls, and the sequence below is that
endpoint.

```mermaid
sequenceDiagram
    autonumber
    participant CLI as publish_cards.py
    participant API as Flask /api/lookup-token
    participant L as Okto list endpoint
    participant LOG as Okto logs endpoint

    CLI->>API: POST { address, session_cookie }
    API->>L: GET actions/list?filters.address=<addr>
    L-->>API: { records: [{ params, populated }] }
    loop per record (usually 1)
        API->>LOG: GET getLogsForRecord?id=<token_id>
        LOG-->>API: { records: [{ difference, ... }] }
        API->>API: regex extract state.after<br/>+ normalize snake_case fields
    end
    API-->>CLI: { results: [...], count }
```

### Bulk lookup

The Bulk Lookup panel is not mounted. The route is unchanged.

```mermaid
sequenceDiagram
    autonumber
    participant SPA as public/index.html
    participant API as Flask /api/bulk-lookup-tokens
    participant Pool as ThreadPoolExecutor (5 workers)
    participant Up as Okto admin (list + logs)

    SPA->>API: POST { addresses[N], session_cookie }
    API->>API: dedupe + cap at MAX_BULK
    API->>Pool: pool.map(lookup_single_token, addresses)
    par per address (5 at a time)
        Pool->>Up: list + logs (same as single lookup)
        Up-->>Pool: normalized row
    end
    Pool-->>API: rows[] (order preserved)
    API-->>SPA: { rows, count, ok_count, error_count }
```

---

## Data model

The Okto admin API returns this kind of shape for a single token record (this
is the actual response, trimmed):

```jsonc
{
  "records": [
    {
      "params": {
        "id": "32a2440b-abfc-38d7-9d56-086909883b3c",
        "name": "BIPOLAR",
        "symbol": "BIPOLAR",
        "address": "ijz345R9TGPuN7Pck5TFFgNb3ZpXmZnwBZodYnupump",
        "network_id": "47465814-da77-3518-84d4-4502fdfce00a",
        "network_name": "SOLANA",
        "chain_id": "101",
        "is_active": true,
        "state": "ACTIVE",
        "decimals": "6"
        // ...~30 more fields
      },
      "populated": {
        "network_id": {
          "params": {
            "name": "SOLANA",
            "chain_id": "101",
            "type": "SVM"
            // ...full network record
          }
        }
      }
    }
  ]
}
```

The BFF flattens this into:

```jsonc
{
  "token_id":     "32a2440b-...",
  "name":         "BIPOLAR",
  "symbol":       "BIPOLAR",
  "address":      "ijz345R9...",
  "network_id":   "47465814-...",
  "network_name": "SOLANA",
  "chain_id":     "101",
  "is_active":    true,
  "state":        "ACTIVE",
  "state_source": "log",    // "log" | "list" | "none"
  "decimals":     "6",
  "coingecko_id": null
}
```

Notes:
- All field reads go through a `first(*keys)` helper that tries snake_case
  first, falls back to camelCase. This is important — earlier code that read
  only camelCase silently returned `None` for every networked field.
- `network_name` and `chain_id` use the flat fields when present, otherwise
  fall back to `populated.network_id.params.*`.
- `state_source` records *where* the state value came from for debugging
  ("log" means the audit log endpoint, "list" means the list endpoint's own
  `state`/`is_active`, "none" means we couldn't determine it).

---

## Token state resolution

The interesting part of this project is that the list endpoint's `state`
field can lag the real on-chain state. The source of truth is the per-record
audit log endpoint:

```
GET /api/resources/Log/actions/getLogsForRecord
    ?resource=onboarding-service-token&id=<token_id>
    &pageNumber=1&limit=10
    &references[0][resource]=Users&references[0][attribute]=userId
```

It returns the last N edits to the record. Each entry has a `difference`
field which is **not** JSON — it's a stringified Java-toString-ish blob:

```
"{is_tradable={before=false, after=true},
  updated_at={before=2026-05-17T..., after=2026-05-17T...},
  state={before=FUNCTIONAL_PAUSED, after=ACTIVE}, ...}"
```

The backend pulls the latest `state.after` value out of that blob via a
regex defined in `config.py`:

```python
STATE_AFTER_RE = re.compile(
    r"\bstate\s*=\s*\{[^{}]*?after\s*=\s*([A-Za-z][A-Za-z0-9_-]*)",
    re.IGNORECASE,
)
```

Resolution algorithm (`services/token_lookup.lookup_single_token` ->
`clients/okto.fetch_token_state`):

1. Sort the log records most-recent-first using `updatedAt`/`createdAt`.
2. For each record, regex-search the `difference` blob for `state={..., after=X}`.
3. Return the first `X` found — that's the token's current state.
4. If no log entry ever changed `state`, fall back through:
   `params.state` (string) -> `params.is_active` (bool) -> `"UNKNOWN"`.

The badge mapping in the UI:
- `state.upper() == "ACTIVE"` -> green `ACTIVE` pill.
- Anything else (`FUNCTIONAL_PAUSED`, `DISABLED`, `ONBOARDED`, `UNKNOWN`,
  ...) -> red pill with the literal state string preserved.

This means rare non-binary states surface meaningfully instead of being
flattened to "INACTIVE".

---

## Bulk lookup design

The dashboard no longer shows Bulk Lookup. This section describes the
route that is still registered.

`POST /api/bulk-lookup-tokens` is a server-side fan-out, **not** an upstream
batch. The Okto admin API only filters by a single `filters.address`, so we
have to issue one list call per address.

Algorithm:

1. Validate cookie and the `addresses[]` array (`routes/tokens.py`).
2. Strip empties, dedupe while preserving order
   (`routes/tokens._normalise_addresses`).
3. Reject if `> MAX_BULK` (default 200) — cheap guard against accidents.
4. Build a `ThreadPoolExecutor(max_workers=BULK_WORKERS)` (default 5).
5. `pool.map(lookup_single_token, addresses)` -> preserves input order.
6. Return:
   ```jsonc
   {
     "rows": [
       { "address", "ok", "error", "status", "tokens": [...] }
     ],
     "count": N, "ok_count": M, "error_count": K
   }
   ```

Why 5 workers? It's a balance:

- Sequential would take `~N * (list_rt + log_rt)` ≈ ~600ms per address on a
  warm cookie. 200 addresses = ~2 minutes.
- Unbounded fan-out risks tripping Okto's rate limits and shares a single
  session cookie that could get throttled at the edge.
- 5 workers gives roughly a 5x speedup with low risk of looking like an
  abuse signal to the upstream. Constants are tunable in `config.py`.

Worst-case upstream traffic per bulk run: `2 * N` HTTP calls (one list + one
log per address). For `N=200`, that's up to 400 requests, throttled 5-wide.

Per-row error isolation is intentional: a missing/expired/typo address
becomes `{ ok: false, error: "..." }` in its row; the surrounding rows still
succeed.

---

## Image upload design

The **Image Upload** panel solves a very specific operator task: push the
same logo (under one shared filename) into the Okto admin's image bucket
twice — once for light-mode skins, once for dark-mode skins — and hand back
both hosted URLs ready to paste into a token record or design hand-off.

### Decoded upstream contract

Both themes hit the same endpoint with the same payload shape; only the
`image-type` form value differs.

```
POST https://okto-admin.okto.tech/api/pages/OnBoard?type=image-upload
Content-Type: multipart/form-data
Cookie: okto-admin=<session>
x-csrf-token: <token>
origin:  https://okto-admin.okto.tech
referer: https://okto-admin.okto.tech/pages/OnBoard

multipart fields:
  image-file = <PNG bytes> ; filename="<base>.png" ; Content-Type: image/png
  image-type = "app_images/light_defi_sdk_dcx"   (or "..._dark_defi_sdk_dcx")
```

Successful response: `{ "data": "https://images.okto.tech/<image-type>/<filename>" }`

Backend constants (`config.py`):

```python
IMAGE_TYPE_LIGHT = "app_images/light_defi_sdk_dcx"
IMAGE_TYPE_DARK  = "app_images/dark_defi_sdk_dcx"
MAX_IMAGE_BYTES  = 5 * 1024 * 1024
BASE_NAME_RE     = re.compile(r"^[A-Za-z0-9._\-]{1,80}$")
```

### CSRF discovery (the interesting part)

The upload endpoint rejects any POST without an `x-csrf-token` header
(`403 Forbidden`). The CSRF token is **not** in the OnBoard page HTML, **not**
in any `<meta>` tag, and **not** in any cookie. It comes from a dedicated
endpoint that the admin's JS bundle discovers via this snippet in
`/on-load.js`:

```js
// /on-load.js — fetched by every admin page on first paint
async function getCsrfToken() {
  const response = await fetch("/api/v1/auth/csrf-token").then(r => r.json());
  return response.csrf;          // -> "fUc4zFAj-peWtMwJ6TTB_cPrn00GNhxx8ri8"
}
```

The BFF replays that exact call before every upload request. The replay
lives in `clients/okto.fetch_csrf_token`; `routes/images.py` calls it
right before fanning out the two uploads.

This is why **no extra UI input is needed for CSRF** — the user only ever
pastes their `okto-admin` cookie; the CSRF token is bootstrapped server-side
on every upload request.

If the CSRF fetch fails (cookie expired, parser miss, etc.) the endpoint
returns `502 { error: "Could not obtain CSRF token; please re-login..." }`.

### Per-upload algorithm

```mermaid
sequenceDiagram
    autonumber
    participant SPA as public/index.html
    participant API as Flask /api/upload-token-image
    participant CSRF as GET /api/v1/auth/csrf-token
    participant Pool as ThreadPoolExecutor (2 workers)
    participant Up as POST /api/pages/OnBoard?type=image-upload
    participant Host as images.okto.tech

    SPA->>API: multipart { base_name, session_cookie, light, dark }
    API->>API: validate (regex, mime, size cap = 5 MB)
    API->>CSRF: GET (with okto-admin cookie)
    CSRF-->>API: { "csrf": "<token>" }
    API->>Pool: submit upload_single_image x2
    par light theme
        Pool->>Up: POST multipart, image-type=app_images/light_defi_sdk_dcx,<br/>filename=<base>.png
        Up-->>Host: writes file
        Up-->>Pool: 200 { data: "https://images.okto.tech/.../<base>.png" }
    and dark theme
        Pool->>Up: POST multipart, image-type=app_images/dark_defi_sdk_dcx,<br/>filename=<base>.png
        Up-->>Host: writes file
        Up-->>Pool: 200
    end
    Pool-->>API: { light, dark }
    API-->>SPA: { base_name, light: {ok,url,error,status}, dark: {...} }
    SPA->>SPA: render two rows<br/>(Copy + Open per URL)
```

### Why fan out 2-wide instead of just doing two sequential calls

- The two uploads share a single CSRF token (one fetch) and a single
  session cookie. Doing them in parallel halves wall-clock for a flow
  whose total latency is dominated by upstream RTT.
- Two is the natural width for this task; there's nothing else to do
  concurrently. The bigger `BULK_WORKERS=5` pool used by bulk lookup would
  be over-engineering here.
- Per-theme error isolation: if light succeeds and dark fails, the response
  still returns both rows with their independent `ok`/`error` fields, so
  the user can retry just the broken side without redoing the whole flow.

### Filename rename semantics

The user types a base name (e.g. `bipolar_logo`). On the backend:

1. Strip a trailing `.png` if the user pasted a filename.
2. Validate against `BASE_NAME_RE` (`[A-Za-z0-9._-]{1,80}`).
3. For each theme, build `filename = f"{base_name}.png"` and pass that as
   the multipart filename. The original filename of the dropped file is
   discarded.

Result URL is then deterministic:

```
https://images.okto.tech/app_images/<theme>_defi_sdk_dcx/<base>.png
```

The backend prefers a URL from the response body if one is present (the
admin actually returns `{"data": "<url>"}`) but synthesizes the same URL as
a fallback so the contract holds even if the response format changes.

### Frontend wiring (`#panel-image-upload`)

- One base-name input with a live `Will upload as: <name>.png` preview
  (green when valid, red when invalid).
- Two drop zones side-by-side (responsive: collapses to one column under
  720 px), each accepting drag-and-drop or click-to-browse. Files are
  validated client-side for `image/png` and the same 5 MB cap.
- Both files persist in `imgState` independently, so you can pick light,
  scroll around, then pick dark without losing the first one.
- "Upload both" button stays disabled until base name is valid AND both
  files are picked; a `N / 2 files chosen` pill mirrors progress.
- Results region renders two rows after the response: green `LIGHT` /
  `DARK` rows with the hosted URL, a Copy button, and an Open link
  (target=`_blank`); failed themes show a red error pill with the upstream
  message inline so partial success is preserved.

### Failure modes

- **CSRF fetch fails** (cookie expired, endpoint redirects): `502` with
  `"Could not obtain CSRF token; please re-login to the Okto admin and retry."`
- **One theme succeeds, one fails**: HTTP 200; the response carries both
  rows independently. UI shows one green + one red row.
- **Filename collision upstream** (uploading `<base>.png` twice): no
  dedupe — the second upload overwrites the first, matching how the Okto
  admin behaves when used manually.
- **File too large / not a PNG**: rejected client-side first (clear inline
  error), then again server-side at the validation gate before any upstream
  call is made.

---

## US perps deeplinks

The trade deeplink used by earnings widgets and carousel cards is:

```
dcxgo://go.coindcx.com/usperps?market=xyz:{market_ticker}&tab=trade&side=long
```

`{market_ticker}` is the ticker uppercased (`btc` → `BTC`). The template
lives in `config.WIDGET_DEEPLINK_TEMPLATE` and is mirrored in
`public/static/js/panels/alpha-create.js` and
`public/static/js/panels/widget-edit.js`.

- **Create Widgets.** The Deeplink column is read-only. Typing a ticker, or
  importing a sheet, fills
  `dcxgo://go.coindcx.com/usperps?market=xyz:TICKER&tab=trade&side=long`.
  The server stamps the same string into `buttonDeeplink` when the widget
  is created.
- **Carousels.** Each card's **on_tap route** has a Ticker box beside it.
  A ticker writes that deeplink into the route field, and Save sends it.
  Leave the ticker empty and the stored route is unchanged. A route you
  type by hand is kept if you then clear the ticker.
- **Publish cards** still resolves a token address to the older buy link
  `dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=<token_id>`.
  Pass an explicit `"deeplink"` in the manifest to use the US perps URL
  instead.

---

## Token enrichment (DEX Screener logo, deeplink, image copy)

> The token card that used this is not mounted. Token Lookup was removed
> from the dashboard. The behaviour below still describes
> `public/static/js/panels/token-lookup.js` and `/api/proxy-image` if that
> panel is wired back in. Publish cards is the live caller of
> `/api/lookup-token`.

Beyond the raw Okto fields, each rendered token card layers three
extras sourced or derived on the frontend after the lookup returns:

### 1. DEX Screener logo swap

A non-blocking `fetchTokenLogo(address)` runs after the card renders,
calls `https://api.dexscreener.com/latest/dex/tokens/<addr>`, and walks
the response's `pairs[]` for the first `info.imageUrl` whose
`baseToken.address` matches (case-insensitively).

- Results are cached in a module-level `Map` (`DEXSCREENER_LOGO_CACHE`)
  so repeat lookups inside a session are free.
- On success the gradient+letters avatar is replaced with an `<img>`
  using `referrerpolicy="no-referrer"` and a `loaded` class fade-in.
- On failure (no pair, no logo, network error) the text avatar stays —
  the swap is silent.

### 2. Click-to-copy avatar (image bytes, not URL)

Clicking the swapped avatar puts the actual PNG bytes on the clipboard
so it pastes as an image into Figma / Notion / Slack — not as a URL
string. This required three pieces of plumbing:

1. **`/api/proxy-image` (server-side fetch, `routes/proxy.py`).** DEX
   Screener's CDN does not send `Access-Control-Allow-Origin: *` on
   raw image responses, so a direct cross-origin `fetch().blob()` from
   the browser is blocked. The proxy fetches it server-side and
   re-emits it as same-origin. Hardened with:
   - `PROXY_IMAGE_HOSTS` allowlist
     (`cdn.dexscreener.com`, `dd.dexscreener.com`).
   - HTTP / HTTPS schemes only.
   - `PROXY_IMAGE_MAX_BYTES = 5 MB` hard cap (returns 413 above).
   - Content-Type must start with `image/`.
   - `verify=False` on the upstream `requests.get` because corp
     SSL-intercepting proxies break strict cert verification; the host
     allowlist makes this acceptable (see the comment block in
     `routes/proxy.py`).
2. **`blobToPng(blob)` (canvas re-encode).** DEX Screener often returns
   JPEG even when asked for `format=png`. Chrome's `ClipboardItem`
   rejects MIME/byte mismatches, so the frontend draws the fetched
   image into a `<canvas>` and re-exports it as a real
   `image/png` blob.
3. **`Promise<Blob>` ClipboardItem.** Chrome enforces a strict
   user-gesture window around `navigator.clipboard.write`. Awaiting
   the fetch before constructing the `ClipboardItem` risks tripping
   that check, so we pass the unresolved promise straight into the
   `ClipboardItem` constructor — keeping the call synchronous inside
   the click handler.

The avatar overlay flashes a sage checkmark on success and a red X on
hard failure (e.g. clipboard API unavailable). Hard failures fall back
to copying the image URL as text.

### 3. CoinDCX Go deeplink

When the Okto record has a `token_id`, the card renders a "Deeplink"
field with:

```
dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=<token_id>
```

The deeplink text is rendered via a CSS `::before` pseudo-element on a
`.deeplink-val` span that carries the URL in a `data-deeplink`
attribute. The visible text comes from `content: attr(data-deeplink)`,
which (a) cannot be selected with the mouse and (b) is invisible to
the browser's find-in-page search in Chrome / Safari / Firefox — the
field is for click-to-copy, not for reading. The real URL still lives
on the `data-` attribute and is consumed by the same delegated
`.copy-btn[data-copy]` handler used elsewhere.

---

## Banner generator

> Not mounted in the dashboard. `/api/render-banner` and
> `public/static/js/panels/banner.js` are still in the repo; nothing in
> `main.js` calls them. Templates live in `public/static/banners/`.

The old Token Lookup card grew an optional **Generate banners** CTA at the
bottom. Clicking it produces a paired light/dark PNG banner with the
token's DEX Screener logo composited onto a standard "Trending on DEX"
template, the ticker text swapped in, and optionally a custom marketing
copy in place of "Trending on DEX". Each rendered tile is click-to-copy
(image bytes to clipboard) with a corner button that downloads the PNG.

### Pipeline

```mermaid
sequenceDiagram
    autonumber
    participant SPA as Token card
    participant BE as Flask /api/render-banner
    participant DS as api.dexscreener.com
    participant CDN as cdn.dexscreener.com
    participant PIL as Pillow compositor

    SPA->>BE: GET /api/render-banner?theme=light<br/>&address=<addr>&symbol=<TICKER>&copy=<optional>
    BE->>DS: GET /latest/dex/tokens/<addr>
    DS-->>BE: { pairs: [{ baseToken, info.imageUrl, ... }] }
    BE->>CDN: GET imageUrl  (verify=False)
    CDN-->>BE: PNG / JPEG bytes
    BE->>PIL: open template (public/static/banners/<theme>.png)<br/>+ supersample 4x + circular mask<br/>+ alpha_composite logo onto BANNER_LOGO_RECT
    BE->>PIL: rectangle-fill BANNER_HEADLINE_RECT<br/>+ draw "<TICKER>: <COPY>"<br/>(ticker fg, copy in theme-green)
    PIL-->>BE: 1005x156 RGBA composite
    BE-->>SPA: Content-Type: image/png<br/>Cache-Control: no-store
    SPA->>SPA: <img src=...> + click-to-copy + download
```

### Template asset contract

Templates are pre-designed 1005x156 RGBA PNGs that ship in
`public/static/banners/{light,dark}.png`. They contain the iPhone illustration,
the "FARTCOIN" coin face, the "FARTCOIN: Trending on DEX" headline, the
"Save ~80% on fees using Quick Trade" subline, the "Highly traded on
DEX" badge, and the blue "Trade" pill — all baked into the PNG. The
renderer only ever modifies two regions:

- **`BANNER_LOGO_RECT = (24, 24, 108, 108)`** — the coin face. A
  circular mask is inscribed in this rect and the logo composited on top
  at 4x supersample + LANCZOS downsample for clean anti-aliased edges.
- **`BANNER_HEADLINE_RECT = (163, 35, 660, 71)`** — the headline strip.
  The whole strip is repainted with the surrounding background colour
  (sampled and stored in `BANNER_HEADLINE_BG`) and `"<TICKER>: <COPY>"`
  is drawn in one pass — `<TICKER>:` in the theme's foreground colour
  followed by `<COPY>` in the theme's green
  (`BANNER_HEADLINE_GREEN`).

The fonts used for the ticker + copy are bold sans (Arial Bold on
macOS, with Helvetica / DejaVu Sans / Windows Arial Bold fallbacks).
The renderer picks the largest point size in
`[BANNER_HEADLINE_MIN_PT, BANNER_HEADLINE_MAX_PT]` that fits the
combined `"<TICKER>: <COPY>"` width inside the headline slot, and
ellipsis-truncates the ticker as a last resort. The green suffix is
positioned immediately after the ticker via `draw.textlength()`, so the
inter-word gap is always exactly one space wide regardless of ticker
length.

### Character budget

A shared 28-character budget governs the headline:

```
BANNER_HEADLINE_CHAR_BUDGET = 28
copy_max_chars = BUDGET - len(ticker)
```

The frontend reflects this in the **Banner copy (optional)** input's
`maxlength` and live `N / max` counter; the backend re-enforces it by
silently truncating anything over the limit (operators iterating on
wording would rather see a clipped preview than an error toast). When
no copy is provided the renderer falls through to the canonical
`BANNER_HEADLINE_SUFFIX = "Trending on DEX"`.

### Dimension invariant

All three pixel operations (`alpha_composite`, `rectangle`, `text`) are
in-place mutations on the loaded template, so the canvas never resizes.
An explicit assertion in `services/banner.render_banner_png` makes that
contract loud:

```python
if template.size != BANNER_OUTPUT_SIZE:  # (1005, 156)
    return None, f"banner size drift: ...", 500
```

The route ([routes/banner.py](routes/banner.py)) wraps this into a 500
JSON response. The frontend tiles set `aspect-ratio: 1005 / 156`, so any
silent resize would also visibly break layout.

### Caching

The endpoint deliberately sends `Cache-Control: no-store, must-revalidate`
(plus `Pragma: no-cache`, `Expires: 0`). Renders are cheap (~50 ms once
the DEX Screener logo is in OS-level cache) and a stale browser cache
during template / copy iteration is far more painful than re-rendering.
The frontend also appends a `&t=<Date.now()>` cache buster on every
"Generate banners" click as a belt-and-braces guarantee — the same `t=`
is reused across the probe, `<img>` hydration, copy, and download
fetches within a single click so they all share one server render.

### Frontend wiring

Each token card renders a `.banner-generate` slot with:

- A `.banner-copy-row` containing the optional copy input and live
  `N / max` counter (turns red if `maxlength` is bypassed somehow).
- The full-width dashed "Generate banners (light + dark)" CTA.

On click, `generateBanners(address, symbol, copy, slot, btn)`:

1. Disables the button and shows a spinner.
2. Probes the first banner URL — on 404 (no DEX Screener logo) or
   non-200, restores the button with an inline retry message.
3. Replaces the slot with a `.token-banners` container holding two
   `.token-banner` tiles (one per theme).
4. Wires each tile:
   - `<img>` hydration with silent `el.remove()` on `img.onerror`.
   - Tile click → `copyBannerToClipboard(url, el)` (re-uses the
     `blobToPng` round-trip; same-origin so it skips `/api/proxy-image`).
   - Hover-revealed corner button → `downloadBannerPng(url, name)`
     which streams the PNG into an `<a download>` named
     `<SYMBOL>-<theme>-banner.png`.

Failure modes per tile are isolated: a failed light render removes only
the light tile and leaves dark intact; if both fail the container is
removed entirely so the card doesn't keep an empty bottom padding.

---

## Alpha SDUI browser and editor

The **Alpha** tab (`#panel-alpha`) is a read-and-edit view over the Okto
admin's **Server-Driven UI**. In SDUI, a client screen is not hard-coded in
the app — the backend serves a tree of *slots*, each slot targets a *widget*,
and each widget carries a stringified `config` JSON that fully describes what
to render (images, text, `on_tap` navigation commands, dimensions, etc.). The
Alpha tab lets an operator inspect that tree for a small set of curated
screens and safely tweak the parts that change most often (image URLs,
deeplinks, sizes) without opening the raw AdminJS forms.

### Curated screens

Rather than expose the whole SDUI catalogue, the tab pins two hand-labelled
screens in `config.ALPHA_SCREENS`:

```python
ALPHA_SCREENS = [
    {"label": "Header", "screen_id": "e06c0300-2999-4608-8be3-2cd840c24e05"},
    {"label": "Body",   "screen_id": "6799ed69-2b0f-4812-8be1-8d8a403d76b8"},
]
```

The list renders as clickable rows; **tapping a screen's name copies its
`screen_id`** to the clipboard (via the same delegated `data-copy` handler
used elsewhere) and loads its detail.

### Decoded upstream contract

Two SDUI reads and one AdminJS write back the tab. All three require the
`okto-admin` cookie; the two POSTs also carry an `x-csrf-token` bootstrapped
server-side (same mechanism as image upload — see
[CSRF discovery](#csrf-discovery-the-interesting-part)).

```
POST /api/pages/SDUIPage?type=get-screen-slots   { screen_id }   -> slots[]
POST /api/pages/SDUIPage?type=get-all-widgets     {}             -> widgets[]

GET  /api/resources/engagement-service-widgets/records/<id>/edit -> full record
POST /api/resources/engagement-service-widgets/records/<id>/edit  (form-encoded)
     name, description, status, widget_type, config=<mutated JSON string>
```

`get-screen-slots` returns the screen's slots and, per slot, a `targeting`
that names a `widget_id`. `get-all-widgets` returns the whole widget catalogue.
The BFF indexes the catalogue by id and joins each slot's `widget_id` to its
full widget so the frontend gets a self-contained tree in one round-trip.

### Screen-detail resolution (`services/sdui.get_screen_detail`)

```mermaid
sequenceDiagram
    autonumber
    participant SPA as Alpha panel
    participant API as Flask /api/alpha/screen-detail
    participant CSRF as GET /api/v1/auth/csrf-token
    participant S as SDUIPage?type=get-screen-slots
    participant W as SDUIPage?type=get-all-widgets

    SPA->>API: POST { screen_id, session_cookie }
    API->>CSRF: GET (with okto-admin cookie)
    CSRF-->>API: { csrf }
    par
        API->>S: POST { screen_id }
        S-->>API: slots[] (each -> targeting.widget_id)
    and
        API->>W: POST {}
        W-->>API: widgets[]
    end
    API->>API: index widgets by id, then for each widget:<br/>parse config JSON, collect preview_images,<br/>collect editables (preview_url / deeplink / w-h)
    API-->>SPA: { screen_id, slots:[{ ..., targeting:[{ widget:{ config, preview_images, editables } }] }] }
    SPA->>SPA: render slots -> widgets -> config JSON + edit boxes
```

For every widget, `_normalise_widget` parses the stringified `config` and
walks it twice:

- `_collect_preview_images` finds every image URL and classifies it as a
  plain S3 URL or an `@{theme}`-templated URL, resolving the template to its
  `light_okto` / `dark_okto` variants (via `SDUI_THEME_MAP` /
  `SDUI_THEME_TOKEN`) and attaching any `width` / `height` alongside.
- `_collect_editables` records each editable field's `kind`
  (`preview_url` | `deeplink` | dimension), a human label, the current
  `value`, and — crucially — the JSON **path** (a list of keys/indices) back
  to that value inside `config`. Deeplinks are the navigation routes pulled
  out of `on_tap` command lists.

### Image preview (new tab)

When a screen's widgets carry any images, the detail toolbar shows a
**Preview images (N)** button. It aggregates and de-dupes every
`preview_url` across the screen's widgets and opens an in-app dialog
(`public/static/js/panels/image-preview.js`), not a new tab:

- **Direct images** — plain URLs as `<img>` tiles.
- **Themed images** — each `@{theme}` URL rendered as a light/dark pair
  (`light_defi_sdk_dcx` / `dark_defi_sdk_dcx`, from `SDUI_THEME_MAP`).
- **Unresolved images** — any URL with a placeholder we don't know how to
  resolve is listed as plain text so nothing is silently dropped.

Every tile/URL carries a copy button.

### Widget editing

Under each widget the tab renders an edit block (`renderWidgetEdit` in
`public/static/js/panels/widget-edit.js`):

- one text input per `preview_url`,
- a compact, left-bordered **width / height** number group beneath each
  `preview_url` (only when the config carries those dimensions),
- one text input per **deeplink**.

Each input shows the current value as its placeholder/tooltip and carries its
JSON `path` on a `data-path` attribute. Saving is **per widget**:

1. Save gathers only the **non-empty** inputs — a blank box means
   "leave this value untouched", so you can edit one field without disturbing
   the rest.
2. It POSTs `{ widget_id, session_cookie, edits:[{ path, value }] }` to
   `/api/alpha/update-widget`.
3. `services/sdui.update_widget` re-fetches the widget's current record,
   parses `config`, and applies each edit by walking its `path`
   (`_apply_edit`). Values are **type-coerced to match the existing value**
   (`_coerce_like`), so `width`/`height` save as numbers rather than strings.
4. It reconstructs the full record (`name`, `description`, `status`,
   `widget_type`, mutated `config`) and POSTs it form-encoded to the AdminJS
   `.../edit` endpoint with the CSRF token.
5. On success the frontend re-loads that screen's detail so the boxes reflect
   the persisted source of truth.

### Refresh without a full reload

The panel header has a **Refresh** button that
re-fetches the screen list and the currently-selected screen's detail in
place. It never reloads the page — the button spins and disables while the
fetch is in flight, then re-renders.

### Bulk screen creator

**Create Screens** (`#panel-alpha-create-screens`) stamps out many SDUI
screens from a list of names. Config is not typed in: each name must match
`us_perps_earn_details_{asset}_bs`, and the server fills
`DEFAULT_SCREEN_CONFIG` with that asset. **Create Widgets** is a separate
panel that also creates records.

Decoded upstream contract (the AdminJS **resource-level** create action, as
opposed to the record-level `edit` used by the widget editor):

```
POST /api/resources/engagement-service-screens/actions/new
Content-Type: multipart/form-data          (not urlencoded — verified from a browser capture)
x-csrf-token: <token>

multipart fields:
  name        = "<per-screen name>"
  description = "<optional, shared>"
  status      = "enable"                    (config.DEFAULT_SCREEN_STATUS)
  tenantId    = "<tenant uuid>"             (OKTO / COINDCX — config.SCREEN_TENANTS)
  config      = "<DEFAULT_SCREEN_CONFIG, asset substituted>"
```

Two upstream quirks worth knowing, both handled in `services/sdui.py`:

- **Success envelope** is the familiar AdminJS shape
  (`{notice:{type:"success"}, record:{params}, redirectUrl}`); field-level
  problems come back as `record.errors` / `notice.type == "error"`.
- **The new id is spread across numeric keys.** On create, AdminJS returns
  the fresh screen id as `{"0":"c","1":"2","2":"7",…}` in `record.params`
  rather than a single `id` field. `_extract_new_id` reassembles those chars
  (falling back to a plain `id` if one ever appears) so each result row can
  show and copy the real `screen_id`.

`bulk_create_screens(names, tenant_id, cookies, status=…, description=…)`:

1. Trims names, drops blanks, and de-dupes (order preserved); rejects an empty
   list, a name that does not match `us_perps_earn_details_{asset}_bs`, or
   more than `MAX_SCREEN_CREATE` (100).
2. Builds each screen's config from `DEFAULT_SCREEN_CONFIG`, substituting
   the asset into `screen_name`.
3. Bootstraps one CSRF token, then fans the creates out over a
   `ThreadPoolExecutor(max_workers=SCREEN_CREATE_WORKERS)` (5), with
   **per-name error isolation**: one rejected name becomes an `ok: false`
   row, the rest still create.
4. Returns `{rows:[{name, ok, id, error, status}], count, ok_count,
   error_count}`.

The form is a names textarea (one name per line), tenant, status, and an
optional description. Results render as one badge row per name.

> **Note:** the `engagement-service-screens` resource exposes only `show` and
> `edit` record actions — there is **no delete**. Created screens persist;
> the only way to retire one is to `edit` its `status` to a disabled value.

---

## Carousels browser and editor

The **Carousels** tab (`#panel-homepage`, nav group **SDUI · Carousels**) is
the same preview-URL / deeplink / dimension edit flow as Alpha Screens, but
pinned **directly to widget records** — no screen → slots join. Operators
open a labelled carousel, edit its cards, and save back to the live
`engagement-service-widgets` record.

Shared UI lives in `public/static/js/panels/widget-edit.js` (used by both
Alpha Screens and Carousels). Each card groups `preview_url` + optional
`width`/`height` + `on_tap` route. Empty inputs mean **keep the current
value** (Top Story and similar cards often ship with an empty route; leave
it blank unless you want a deeplink).

On Carousels only, the `on_tap route` row also has a **Ticker** box. Filling
it writes the [US perps deeplink](#us-perps-deeplinks) into that route
field. Clearing the ticker clears a link it generated, so Save leaves the
stored route alone. Alpha Screens does not show the ticker box.

### Curated widgets

Pinned in `config.HOMEPAGE_WIDGETS` (extend here without touching
routes/services):

```python
HOMEPAGE_WIDGETS = [
    {"label": "HomePage Cards",      "widget_id": "48762b08-edf6-4ed1-8d63-973c7c859a94"},
    {"label": "On the Radar",        "widget_id": "817c7384-1872-4497-8eec-4aeeb3b4594a"},
    {"label": "Top Story",           "widget_id": "995a96c6-d61c-4619-9b6e-9d87b07e5dee"},
    {"label": "Whale Trades Header", "widget_id": "efd03dee-31ae-4275-abdb-4fa738f5d67c"},
    {"label": "Whale Trades Body",   "widget_id": "a0aae8de-048d-4a19-9f5a-ba32cbe1f18a"},
]
```

| Label | Upstream widget | Notes |
|-------|-----------------|-------|
| HomePage Cards | `hp_us_earnings_carousel` | Horizontal earnings cards |
| On the Radar | `on_the_radar_carousel` | Radar banner cards + trade deeplinks |
| Top Story | `top_story_carousel` | News cards; route defaults empty; `banner_position` analytics |
| Whale Trades Header | `new_whale_header` | Single header banner (`335×40`) |
| Whale Trades Body | `whale_trade_carousel` | Whale trade cards + deeplinks |

### Card actions

- **Save changes** — primary CTA; POSTs non-empty edits to
  `/api/homepage/update-widget` (same `update_widget` service as Alpha).
- **Duplicate / Discard** — `/api/homepage/mutate-card` clones or removes one
  list entry under `children[]`. After mutate, `_renumber_banner_positions`
  rewrites any `banner_position` analytics on sibling cards so Top Story /
  Whale Trades stay 1-based and in order.
- **Preview images** — same themed light/dark preview dialog as Alpha.

### Backend surface (`routes/homepage.py`)

| Method | Path | Role |
|--------|------|------|
| `GET` | `/api/homepage/widgets` | Static list from `HOMEPAGE_WIDGETS` (no cookie) |
| `POST` | `/api/homepage/widget-detail` | Resolve one widget via AdminJS edit GET |
| `POST` | `/api/homepage/update-widget` | Path-scoped `config` edits |
| `POST` | `/api/homepage/mutate-card` | `duplicate` or `discard` one card |

---

## Publishing HP / On the Radar cards

`publish_cards.py` (plus the `publish/` package) replaces an existing card in
the **HomePage Cards** or **On the Radar** carousel with a new light/dark image
pair and a token deeplink, in one command. Claude Code drives it through the
`/publish-cards` slash command (`.claude/commands/publish-cards.md`).

It is a client of this tool, not of the Okto admin: it calls
`/api/upload-token-image`, `/api/lookup-token`, `/api/homepage/widget-detail`
and `/api/homepage/update-widget` on `http://127.0.0.1:5050`, so `app.py`
must be running. The cookie is read on every run from `.okto_cookie` next to
`publish_cards.py` (git-ignored; override the path with `OKTO_ADMIN_COOKIE_FILE`),
else from the `OKTO_ADMIN_COOKIE` environment variable. It is never printed or
stored elsewhere.

```bash
pbpaste > .okto_cookie && chmod 600 .okto_cookie         # okto-admin cookie value
python3 publish_cards.py cards --carousel hp            # Card 1..N, as in the Carousels tab
python3 publish_cards.py plan  --manifest cards/20261215/manifest.json
python3 publish_cards.py apply --manifest cards/20261215/manifest.json
python3 publish_cards.py restore --backup backups/<widget_id>/<time>.json
```

Manifest (`light`/`dark` relative to the manifest file):

```json
{"cards": [{"carousel": "hp", "position": 2,
            "light": "bipolar_light.png", "dark": "bipolar_dark.png",
            "symbol": "BIPOLAR", "address": "<contract address>"}]}
```

Use `"deeplink": "dcxgo://..."` instead of `address` for non-token cards, and
add `"network"` when an address exists on more than one chain.

For each card, `plan` (no writes) checks:
- the light and dark PNGs match in size and keep the card's aspect ratio;
- the position exists and has exactly one `on_tap` route;
- the file name `<carousel>_<symbol>_<yyyymmdd>.png` isn't already hosted with
  different bytes (identical bytes are reused; `--overwrite` replaces);
- and it resolves the deeplink
  `dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=<token_id>`.

The new image link is `https://images.okto.tech/app_images/@{theme}/<name>.png`,
which the app expands to the same `light_defi_sdk_dcx` / `dark_defi_sdk_dcx`
folders the upload writes to.

`plan` saves what it showed as `<manifest>.approved.json`. `apply` requires it,
uses its date, and refuses any card whose carousel values, images, file name or
new values differ from that preview. Then, per carousel, it re-reads the
carousel, writes a backup under `backups/` (with `--overwrite`, also a copy of
each hosted image it replaces), uploads, checks both theme images serve exactly
the local files, saves every card of that carousel in **one** `update-widget`
call, and verifies again. An expired cookie stops the run (exit 3); cards
already uploaded are reported as `uploaded_not_wired`, and rerunning `apply`
after refreshing the cookie is safe. `restore` puts back each card's old image
link and deeplink if the card still shows what was published, and lists the
cards it left alone.

Exit codes: `0` ok, `1` some cards refused or failed (or no plan yet), `2` no cookie,
`3` cookie expired, `4` other error (for example `app.py` not running).
Tests: `pip install -r requirements-dev.txt && python -m pytest tests/publish`.

---

## HTTP API reference

All endpoints are JSON over HTTP. Errors come back as
`{ "error": "<message>" }` with an appropriate status code.

### `POST /api/lookup-token`

Resolve a single address. Deprecated in the dashboard; still used by
`publish_cards.py`.

Request:
```json
{
  "address": "ijz345R9TGPuN7Pck5TFFgNb3ZpXmZnwBZodYnupump",
  "session_cookie": "s%3A..."
}
```

200 OK:
```json
{
  "results": [{ "token_id": "...", "name": "BIPOLAR", "state": "ACTIVE", ... }],
  "count": 1
}
```

Errors: `400` (missing fields), `401` (session expired), `404` (no token
matched the address), `502` (upstream network error or non-JSON response),
or the upstream status code passed through.

### `POST /api/bulk-lookup-tokens`

Resolve many addresses concurrently. The Bulk Lookup panel is deprecated
and is not mounted; the route remains.

Request:
```json
{
  "addresses": ["addr1", "addr2", "addr3"],
  "session_cookie": "s%3A..."
}
```

200 OK:
```json
{
  "rows": [
    { "address": "addr1", "ok": true, "error": null, "status": 200,
      "tokens": [{ "token_id": "...", "state": "ACTIVE", ... }] },
    { "address": "addr2", "ok": false, "error": "No token found for address: addr2",
      "status": 404, "tokens": [] }
  ],
  "count": 2, "ok_count": 1, "error_count": 1
}
```

Errors: `400` (missing cookie, empty/non-list addresses, over `MAX_BULK`).
Individual address failures are *not* HTTP errors — they show up as
`ok: false` rows so partial success is preserved.

### `POST /api/upload-token-image`

Upload paired light + dark PNGs under a single base filename. The only
endpoint that takes `multipart/form-data` instead of JSON.

Request (multipart form fields):

| Field | Type | Notes |
|-------|------|-------|
| `session_cookie` | string | Required. The `okto-admin` cookie value. |
| `base_name`      | string | Required. Letters / digits / `._-`, max 80 chars. A trailing `.png` is stripped. |
| `light`          | file   | Required. PNG, ≤ 5 MB. |
| `dark`           | file   | Required. PNG, ≤ 5 MB. |

200 OK:

```json
{
  "base_name": "bipolar_logo",
  "light": {
    "ok": true,
    "url": "https://images.okto.tech/app_images/light_defi_sdk_dcx/bipolar_logo.png",
    "error": null,
    "status": 200
  },
  "dark": {
    "ok": true,
    "url": "https://images.okto.tech/app_images/dark_defi_sdk_dcx/bipolar_logo.png",
    "error": null,
    "status": 200
  }
}
```

Errors:
- `400` — missing cookie, missing files, invalid `base_name`, oversized
  file, or non-image mime.
- `502` — CSRF bootstrap failed (cookie likely expired) or upstream network
  failure.

Per-theme failures inside a 200 response surface as
`{ ok: false, error: "...", status: <upstream-code> }` for that theme; the
other theme's row still reports its own outcome independently.

### `GET /api/proxy-image`

Same-origin proxy for a small allowlist of image CDNs. Backs the
click-to-copy avatar so the browser can `fetch().blob()` a DEX Screener
image without tripping CORS.

Query params:

| Param | Type | Notes |
|-------|------|-------|
| `url` | string | Required. Must be `http(s)://`. Hostname must be in `PROXY_IMAGE_HOSTS` (`cdn.dexscreener.com`, `dd.dexscreener.com`). |

Response: streams up to `PROXY_IMAGE_MAX_BYTES` (5 MB) of the upstream
body with the original `Content-Type` (must start with `image/`), plus
`Cache-Control: private, max-age=600` and `X-Content-Type-Options: nosniff`.

Errors: `400` (missing / invalid URL or unsupported scheme), `403`
(host not in allowlist), `413` (body exceeds the 5 MB cap), `415`
(upstream returned non-image), `502` (upstream network error), or the
upstream status passed through.

### `GET /api/render-banner`

Composite a DEX Screener token logo + custom ticker + custom copy onto
one of the standard 1005x156 banner templates. Returns a PNG image.

Query params:

| Param | Type | Notes |
|-------|------|-------|
| `theme`   | string | Required. `"light"` or `"dark"`. |
| `address` | string | Required. Token contract address (passed straight to DEX Screener). |
| `symbol`  | string | Optional ticker override. Letters / digits / `._-`, capped at 16 chars, uppercased. Falls back to the DEX Screener-reported `baseToken.symbol`. |
| `copy`    | string | Optional override for the green suffix text (defaults to `"Trending on DEX"`). Sanitised to printable ASCII and silently truncated to `28 - len(ticker)` chars. |
| `t`       | string | Ignored by the backend; the frontend uses it as a per-click cache buster. |

200 OK: `image/png` (always exactly 1005x156 RGBA).

Errors: `400` (invalid theme or missing address), `404` (no DEX Screener
logo for this token — frontend uses this signal to hide the banner
tile), `413` (logo exceeds 5 MB), `500` (internal Pillow decode error
or dimension drift), `502` (logo fetch error or non-200 from CDN).

Response always carries `Cache-Control: no-store, must-revalidate` plus
`Pragma: no-cache` / `Expires: 0` — banners are designed to always
re-render so coord / template / copy iteration shows up immediately.

### `GET /api/alpha/screens`

Return the curated SDUI screens the Alpha tab pins (from
`config.ALPHA_SCREENS`). No cookie required — this is static config.

200 OK:
```json
{
  "screens": [
    { "label": "Header", "screen_id": "e06c0300-2999-4608-8be3-2cd840c24e05" },
    { "label": "Body",   "screen_id": "6799ed69-2b0f-4812-8be1-8d8a403d76b8" }
  ]
}
```

### `POST /api/alpha/screen-detail`

Resolve a screen into its slots, joined widgets, parsed `config`, preview
images, and editable fields.

Request:
```json
{
  "screen_id": "e06c0300-2999-4608-8be3-2cd840c24e05",
  "session_cookie": "s%3A..."
}
```

200 OK (trimmed). Each slot carries a `targeting` **list**; every targeting
entry joins its `widget_id` to the resolved widget (or `null` if the widget
isn't in the catalogue):
```jsonc
{
  "screen_id": "e06c0300-2999-4608-8be3-2cd840c24e05",
  "slots": [
    {
      "id": "...", "slot_id": "...", "slot_name": "...",
      "slot_description": "...", "status": "...",
      "targeting": [
        {
          "id": "...", "widget_id": "...", "targeting_type": "...",
          "targeted_value": "...", "status": "...", "weightage": 1,
          "widget": {
            "id": "...", "name": "...", "description": "...",
            "status": "...", "widget_type": "...",
            "config": { /* parsed widget config (or raw string if unparseable) */ },
            "preview_images": [
              { "raw": "https://images.okto.tech/.../a.png", "themed": false,
                "resolvable": true,
                "variants": [{ "theme": null, "url": "https://.../a.png" }] },
              { "raw": "https://.../@{theme}/b.png", "themed": true,
                "resolvable": true, "variants": [
                  { "theme": "light", "url": "https://.../light_okto/b.png" },
                  { "theme": "dark",  "url": "https://.../dark_okto/b.png" }
                ] }
            ],
            "editables": [
              { "kind": "preview_url", "label": "preview_url",
                "path": ["child", 0, "data", "bindings", 0, "mappings", "preview_url"],
                "value": "https://...", "dimensions": [
                  { "label": "width",  "path": ["...", "mappings", "width"],  "value": 100 },
                  { "label": "height", "path": ["...", "mappings", "height"], "value": 100 }
                ] },
              { "kind": "deeplink", "label": "on_tap route",
                "path": ["...", "commands", "on_tap", 0, "data", "route"],
                "value": "dcxgo://..." }
            ]
          }
        }
      ]
    }
  ]
}
```

Errors: `400` (missing `screen_id` / `session_cookie`), `401` (session
expired or expired-cookie login HTML), `502` (CSRF bootstrap failed, upstream
network error, or non-JSON upstream response), or the upstream status passed
through.

### `POST /api/alpha/update-widget`

Apply a set of path-scoped edits to one widget's `config` and save it back to
the AdminJS `engagement-service-widgets` record.

Request:
```json
{
  "widget_id": "...",
  "session_cookie": "s%3A...",
  "edits": [
    { "path": ["...", 0, "preview_url"], "value": "https://images.okto.tech/.../new.png" },
    { "path": ["...", "width"], "value": "120" }
  ]
}
```

Empty-string `value`s are filtered out server-side (a blank box means "keep
the existing value"). Each surviving edit is applied at its JSON `path` and
type-coerced to match the existing value (so numeric dimensions persist as
numbers). The whole live record is re-fetched first, so untouched config
values are preserved.

200 OK. `skipped` lists any paths that could not be applied (stale/bad path):
```json
{ "widget_id": "...", "updated": 2, "skipped": [] }
```

Errors: `400` (missing `widget_id` / `session_cookie`, `edits` not an array,
or no non-empty edits), `401` (session expired), `409` (none of the edits
could be applied — paths are stale, refresh and retry), `422` (AdminJS
rejected the save with a field-level validation error), `502` (CSRF bootstrap
failed, upstream network error, non-JSON response, or the config isn't valid
JSON).

### `GET /api/alpha/create-options`

Return the static options the bulk screen creator renders (no cookie
required).

200 OK:
```json
{
  "tenants": [
    { "label": "OKTO",    "tenant_id": "3c877819-3edf-4a57-82af-0ae5d0833eb6" },
    { "label": "COINDCX", "tenant_id": "ee461674-3881-5896-9ea7-b93a92c553c1" }
  ],
  "default_status": "enable",
  "max_screens": 100
}
```

### `POST /api/alpha/create-screens`

Create one SDUI screen per name, all sharing the same `config` JSON.

Request:
```json
{
  "session_cookie": "s%3A...",
  "names": ["home_hero", "profile_banner"],
  "config": { "id": "column", "data": {}, "children": [] },
  "tenant_id": "3c877819-3edf-4a57-82af-0ae5d0833eb6",
  "status": "enable",
  "description": "created via bulk tool"
}
```

`config` may be a JSON object/array **or** a JSON string; either way it is
validated and sent identically for every screen. `status` defaults to
`enable` and `description` is optional. Names are trimmed, de-duped, and
capped at `MAX_SCREEN_CREATE` (100).

200 OK (per-name error isolation — one bad name doesn't fail the batch):
```json
{
  "rows": [
    { "name": "home_hero", "ok": true, "screen_id": "c27fc1da-…", "error": null, "status": 200 },
    { "name": "profile_banner", "ok": false, "screen_id": null,
      "error": "Rejected: name already exists", "status": 422 }
  ],
  "count": 2, "ok_count": 1, "error_count": 1
}
```

Errors (whole-batch): `400` (missing cookie, `names` not an array, empty
names, invalid/empty `config`, missing tenant, or over the cap), `502` (CSRF
bootstrap failed). Individual upstream failures are **not** HTTP errors — they
surface as `ok: false` rows.

### `GET /api/homepage/widgets`

Return the curated carousel widgets the Carousels tab pins (from
`config.HOMEPAGE_WIDGETS`). No cookie required.

200 OK:
```json
{
  "widgets": [
    { "label": "HomePage Cards", "widget_id": "48762b08-…" },
    { "label": "On the Radar", "widget_id": "817c7384-…" },
    { "label": "Top Story", "widget_id": "995a96c6-…" },
    { "label": "Whale Trades Header", "widget_id": "efd03dee-…" },
    { "label": "Whale Trades Body", "widget_id": "a0aae8de-…" }
  ]
}
```

### `POST /api/homepage/widget-detail`

Fetch one widget record and normalise it for the Carousels editor
(`config`, `preview_images`, `editables`). Same shape as a widget nested
under Alpha screen-detail.

Request:
```json
{ "widget_id": "995a96c6-…", "session_cookie": "s%3A..." }
```

Errors: `400` (missing fields), `401` / `502` as for other AdminJS reads.

### `POST /api/homepage/update-widget`

Same contract as [`POST /api/alpha/update-widget`](#post-apialphaupdate-widget)
— path-scoped edits to `preview_url` / route / `width` / `height`. Empty
values are dropped (keep existing).

### `POST /api/homepage/mutate-card`

Duplicate or discard one card component inside a carousel widget's `config`.

Request:
```json
{
  "widget_id": "995a96c6-…",
  "session_cookie": "s%3A...",
  "action": "duplicate",
  "component_path": ["children", 0]
}
```

`action` is `"duplicate"` (deep-copy insert after the source) or
`"discard"` (remove that list entry). `component_path` must end at a list
index. After a successful mutate, any `banner_position` analytics on sibling
cards are renumbered to match list order.

200 OK:
```json
{
  "widget_id": "…",
  "action": "duplicate",
  "component_path": ["children", 0],
  "index": 0
}
```

Errors: `400` (bad args), `409` (path not a mutable list entry), `422`
(AdminJS rejected the save), `502` (CSRF / upstream).

### `GET /`

Serves `public/index.html`. On Vercel the CDN serves that file directly;
`routes/pages.py` is the local fallback.

---

## Frontend module map

The SPA lives under `public/`: `index.html` (markup), `static/css/`, and
`static/js/` ES modules. URLs stay `/` and `/static/…`.

| Module | Purpose |
|--------|---------|
| `js/main.js` | Boot: init the mounted panels, router, and shell |
| `js/routes.js` | Tool registry (sidebar groups + index cards). Token Lookup and Bulk Lookup are not registered |
| `js/router.js` / `js/shell.js` | Hash routing, header cookie pill, theme toggle |
| `js/panels/widget-browser.js` | Shared list/detail browser for SDUI Screens + Carousels |
| `js/panels/widget-edit.js` | Card editor: preview_url / dims / route, carousel ticker box, Save, Duplicate, Discard |
| `js/panels/alpha-create.js` | Create Screens and Create Widgets; widget deeplink from ticker |
| `js/panels/alpha-update.js` | Earnings Update (`bodyImageUrl`) |
| `js/panels/image-upload.js` | Paired light/dark upload |
| `js/panels/token-lookup.js`, `bulk.js`, `banner.js` | Present, not imported by `main.js` |
| `js/api.js`, `store.js`, `ui.js`, `dom.js` | Shared fetch, cookie state, toasts, escaping |

Conventions worth noting:

- All user-controlled strings interpolated into HTML go through `escapeHtml` /
  `escapeAttr`.
- **No `onclick=` attributes.** Copy buttons use `data-copy` + a delegated
  listener.
- The session cookie is pasted in a header dialog and kept in `sessionStorage`.
- Carousel / Alpha save: empty inputs mean keep; Save is a primary CTA in
  `.edit__actions`. A filled carousel ticker counts as a route edit.

---

## Configuration

All knobs live in [config.py](config.py):

| Constant | Default | Meaning |
|----------|---------|---------|
| `BASE_URL` | `https://okto-admin.okto.tech` | Upstream root for the Okto admin API |
| `SDUI_PAGE` | `SDUIPage` | AdminJS page name backing the SDUI reads (`get-screen-slots`, `get-all-widgets`) |
| `WIDGETS_RESOURCE` | `engagement-service-widgets` | AdminJS resource id whose `/edit` action persists widget-config changes |
| `SCREENS_RESOURCE` | `engagement-service-screens` | AdminJS resource id whose `actions/new` creates SDUI screens |
| `SDUI_THEME_MAP` | `{ light: light_defi_sdk_dcx, dark: dark_defi_sdk_dcx }` | `@{theme}` → asset-folder expansion for themed preview images |
| `SDUI_THEME_TOKEN` | `@{theme}` | The placeholder token expanded by `SDUI_THEME_MAP` |
| `ALPHA_SCREENS` | `[{Header, …}, {Body, …}]` | Labelled SDUI screens the Alpha tab pins |
| `HOMEPAGE_WIDGETS` | HomePage Cards, On the Radar, Top Story, Whale Trades Header/Body | Labelled widgets the Carousels tab pins |
| `SCREEN_TENANTS` | `[{COINDCX, …}, {OKTO, …}]` | Tenants the bulk screen creator offers |
| `DEFAULT_SCREEN_STATUS` | `enable` | `status` value stamped on freshly-created screens |
| `MAX_SCREEN_CREATE` | `100` | Hard cap on screens per bulk-create request |
| `SCREEN_CREATE_WORKERS` | `5` | Concurrent upstream creates during the bulk-create fan-out |
| `WIDGET_DEEPLINK_TEMPLATE` | `dcxgo://go.coindcx.com/usperps?market=xyz:{market_ticker}&tab=trade&side=long` | Trade deeplink stamped onto created earnings widgets and written by the carousel ticker box |
| `MAX_BULK` | `200` | Hard cap on bulk addresses per request (deprecated Bulk Lookup API) |
| `BULK_WORKERS` | `5` | Concurrent upstream calls during bulk fan-out |
| `IMAGE_TYPE_LIGHT` | `app_images/light_defi_sdk_dcx` | Multipart `image-type` value for light-theme uploads |
| `IMAGE_TYPE_DARK` | `app_images/dark_defi_sdk_dcx` | Multipart `image-type` value for dark-theme uploads |
| `MAX_IMAGE_BYTES` | `5 * 1024 * 1024` | Per-file size cap (5 MB) for image upload |
| `BASE_NAME_RE` | `^[A-Za-z0-9._\-]{1,80}$` | Allowed characters / length for the shared base filename |
| `PROXY_IMAGE_HOSTS` | `{"cdn.dexscreener.com", "dd.dexscreener.com"}` | Hostname allowlist for `/api/proxy-image` (SSRF guard) |
| `PROXY_IMAGE_MAX_BYTES` | `5 * 1024 * 1024` | Streamed-body cap for `/api/proxy-image` and the banner logo fetch |
| `BANNER_PATHS` | `{ light, dark }` | Paths to the 1005x156 RGBA banner templates |
| `BANNER_OUTPUT_SIZE` | `(1005, 156)` | Asserted output canvas size; renderer 500s on drift |
| `BANNER_LOGO_RECT` | `(24, 24, 108, 108)` | `(x, y, w, h)` where the circular-masked token logo is composited |
| `BANNER_HEADLINE_RECT` | `(160, 35, 660, 77)` | Erase rect for the baked-in headline |
| `BANNER_HEADLINE_ORIGIN` | `(165, 38)` | Top-left where `"<TICKER>: <COPY>"` is drawn |
| `BANNER_HEADLINE_SUFFIX` | `"Trending on DEX"` | Default green suffix when no `copy` param is provided |
| `BANNER_HEADLINE_CHAR_BUDGET` | `28` | Total headline char budget; copy max = budget − len(ticker) |
| `BANNER_HEADLINE_MAX_PT` / `MIN_PT` | `32` / `18` | Font-size auto-shrink bounds for the headline |
| `BANNER_HEADLINE_FONT_CANDIDATES` | macOS Arial Bold, Helvetica, DejaVu Sans Bold, Windows Arial Bold | First candidate that opens wins |

There is no `.env`. The session cookie is supplied per-request from the
frontend; the server is stateless w.r.t. the user.

`python3 app.py` binds to `127.0.0.1:5050` with `debug=True`. The
loopback bind is intentional — the Werkzeug debugger is a remote code
execution surface. Do **not** rebind to `0.0.0.0` without first
disabling `debug=True`. A Vercel deploy does not run that block; see
[Deploying on Vercel](#deploying-on-vercel).

---

## Known limitations and trade-offs

- **No real bulk upstream call.** Okto admin doesn't expose one for tokens.
  See [Bulk lookup design](#bulk-lookup-design). If a multi-value
  `filters.address` ever ships upstream, the BFF can be collapsed.
- **No server-side session.** The cookie is `sessionStorage` for the tab.
  There is no request-result cache, so repeated lookups re-hit the upstream.
- **Token Lookup and Bulk Lookup are not in the UI.** The routes still
  exist. Bulk Lookup has no progress stream: the response returns when
  every row is done.
- **No upstream rate-limit handling.** A 429 from Okto becomes a generic
  `Upstream returned 429` per row. Re-running the bulk operation is the
  current workaround.
- **Vercel function limit.** `vercel.json` allows 60 seconds. A large
  screen or widget create can still hit that cap.
- **Cookie passed through request body.** It never goes into a cookie jar
  set on the browser for `okto-admin.okto.tech`, which is good for isolation
  but means the cookie sits in request payloads in memory.
- **Publish package is tested.** `pip install -r requirements-dev.txt &&
  python -m pytest tests/publish`. The token-lookup normaliser and the
  dashboard JS are not covered by that suite.
- **Frontend is modular ES modules, still no bundler.** Refresh to pick up
  changes. Source is under `public/static/js/`; URLs stay `/static/js/`.
- **Image upload is PNG-only and capped at 5 MB per file.** No client- or
  server-side conversion / resizing; oversized or non-PNG files are
  rejected. The pair is sent two-wide; there's no batch endpoint for more
  than one light/dark pair per request.
- **Image upload overwrites on filename collision.** Two uploads with the
  same `base_name` resolve to the same hosted URL — the second one wins
  silently, same as the manual admin UI.
- **CSRF bootstrap is fetched on every upload / widget-save request.** Cheap
  (one extra GET) but not cached.
- **Banner renders are not memoised.** The endpoint deliberately serves
  `Cache-Control: no-store` so coord / template / copy iteration always
  shows the latest output.
- **Banner ticker length cap.** The headline character budget is shared
  between the ticker and the copy override (28 chars total).
- **No DEX Screener logo, no banner.** Tokens missing from DEX Screener's
  index produce a 404 from `/api/render-banner`.
- **Banner templates are pre-built PNGs, not code-generated.** Updating
  the artwork means dropping new `public/static/banners/{light,dark}.png` files
  and re-tuning rect constants if layout drifts.
- **Carousel Duplicate copies the source card.** Width/height/route come
  along unless you edit them after; Top Story routes typically stay empty.
  `banner_position` is renumbered automatically after duplicate/discard.

---

## Extending the project

Common follow-ups, with the right surfaces to touch:

- **Add another carousel to the Carousels tab.** Append
  `{ "label", "widget_id" }` to `config.HOMEPAGE_WIDGETS` — no route or
  frontend changes required.
- **Resolve `address -> token` from a cached token list.** Add a one-shot
  warm-cache load against `actions/list?perPage=500` as a new function in
  `clients/okto.py`, then have `services/token_lookup.lookup_single_token`
  consult the cache before hitting the upstream.
- **Per-address state in bulk mode could be optional.** Add a
  `include_state: bool` field to the bulk request (`routes/tokens.py`)
  and skip the `clients/okto.fetch_token_state` call when false to halve
  upstream traffic.
- **Auth UX.** Surface a clear "session expired" toast and pre-fill the
  cookie field with the last good value (in-memory only).
- **Tests.** A `tests/test_state_extraction.py` covering
  `http_utils.extract_state_after` and the snake_case / camelCase /
  populated fallback chain in `services/token_lookup._normalise_record`
  would be high value. Services already return plain `(data, error,
  status)` tuples, so they unit-test cleanly without a Flask context.
- **New endpoints.** Add a blueprint file under `routes/`, register it
  in `routes/__init__.register_blueprints`, and put the orchestration in
  a new `services/` module. Keep raw upstream HTTP calls in `clients/`
  so the call surface stays mockable.

---

## Security notes

- **Session cookie handling.** The cookie is treated as a bearer token. The
  Flask process forwards it on the user's behalf to the Okto admin host and
  never persists it. The header pill opens a dialog; after save the value
  lives in `sessionStorage` and the pill shows only "Cookie set".
- **Loopback bind by default.** `app.run(host="127.0.0.1", debug=True)` —
  the Werkzeug debugger remains a remote code execution surface, but the
  loopback bind means it can only be reached from the operator's own
  machine. Do **not** flip this back to `0.0.0.0` or reverse-proxy without
  also disabling `debug`.
- **No `onclick=` interpolation, no `innerHTML` of upstream strings.**
  Every upstream-controlled string is run through `escapeHtml` /
  `escapeAttr` before being inserted, and every copy button uses a
  `data-copy` attribute with a single delegated `document` listener.
- **SSRF guards on `/api/proxy-image`.** Host allowlist + scheme check +
  body size + `Content-Type: image/*`. See earlier notes in this README.
- **CORS.** `flask_cors.CORS(app)` is permissive. That is fine on
  localhost. A public Vercel URL should lock this down, because the API
  forwards whatever session cookie the caller puts in the body.
- **Limited write surface upstream.** Image upload, Alpha/Carousels widget
  edit + card mutate, and Alpha bulk create (screens/widgets) write to Okto.
  Widget saves re-fetch the live record and mutate only named JSON paths
  inside `config`; blank inputs are dropped. Card mutate only clones or
  removes one list entry. None of these writes touch token, network, or
  user records, or mutate on-chain state.
- **CSRF token handling.** The Okto admin requires `x-csrf-token` for
  state-changing requests. The BFF fetches it server-side via
  `/api/v1/auth/csrf-token` using the operator's session cookie; the token
  never appears in client code or the browser UI.

