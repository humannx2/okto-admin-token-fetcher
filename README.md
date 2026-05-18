# Okto Admin Token Fetcher

A lightweight Flask + vanilla-JS web tool that wraps the Okto admin console's
internal HTTP API and turns raw contract addresses into resolved token records
(token ID, name, symbol, network, on-chain state, etc.). It supports both
single-address lookups and a fan-out bulk mode with CSV / JSON export, plus a
paired light/dark image-upload flow that pushes assets to the Okto admin's
image bucket and returns the hosted URLs.

The Okto admin UI itself is an [AdminJS](https://adminjs.co/) app sitting at
`https://okto-admin.okto.tech`. There is no public, documented JSON API; this
project reverse-engineers the calls the admin UI's React frontend makes
(captured from the browser's network tab and replayed via the user's own
session cookie). Nothing here bypasses auth — the user must paste a valid
`okto-admin` session cookie into the sidebar, and every upstream request is
made on that user's behalf.

---

## Table of contents

- [Quickstart](#quickstart)
- [Repository layout](#repository-layout)
- [System design](#system-design)
- [Architecture](#architecture)
- [End-to-end flow](#end-to-end-flow)
- [Data model](#data-model)
- [Token state resolution](#token-state-resolution)
- [Bulk lookup design](#bulk-lookup-design)
- [Image upload design](#image-upload-design)
- [HTTP API reference](#http-api-reference)
- [Frontend module map](#frontend-module-map)
- [Configuration](#configuration)
- [Known limitations and trade-offs](#known-limitations-and-trade-offs)
- [Extending the project](#extending-the-project)
- [Security notes](#security-notes)

---

## Quickstart

Prerequisites: Python 3.10+ and a valid Okto admin session cookie
(`okto-admin` cookie from `https://okto-admin.okto.tech`).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

The Flask dev server boots on `http://127.0.0.1:5050`. Open it in a browser,
paste your `okto-admin` cookie into the sidebar, and use **Token Lookup**,
**Bulk Operations**, or **Image Upload**.

To fetch the cookie:
1. Open `https://okto-admin.okto.tech` and log in normally.
2. DevTools -> Application -> Cookies -> `okto-admin` -> copy the Value.
3. Paste it into the sidebar input. The dot turns green once the cookie looks
   plausible (length > 20).

There is also a CLI sibling, `okto_token_lookup.py`, which performs a single
lookup from the shell using a hard-coded cookie at the top of the file.

---

## Repository layout

```
.
├── app.py                  # Flask backend: wraps Okto admin API
├── okto_token_lookup.py    # Standalone CLI variant (single lookup, no Flask)
├── requirements.txt        # flask, flask-cors, requests
├── static/
│   └── index.html          # Single-file frontend (HTML + CSS + JS, ~1.4k lines)
└── README.md
```

Everything else is incidental (`__pycache__`, `.git`, `.gitignore`). The
frontend is intentionally one HTML file with embedded `<style>` and `<script>`
to keep the dev loop trivial — no build step, no bundler, just refresh.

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

- No persistence. There is no DB; recent lookups live in `searchHistory` in
  the browser only (with the 10-entry list mirrored to `localStorage` so it
  survives refreshes).
- No background jobs. Every request is synchronous and bounded by request
  timeouts.
- No write actions on token records. The only write action exposed is the
  Image Upload flow, which pushes assets to the admin's image bucket — it
  does not mutate any token or network record itself.

---

## Architecture

```mermaid
flowchart LR
    user["Operator (browser)"]
    spa["static/index.html<br/>vanilla JS SPA"]
    flask["Flask BFF<br/>app.py"]
    listApi["Okto admin:<br/>actions/list"]
    logApi["Okto admin:<br/>getLogsForRecord"]
    csrfApi["Okto admin:<br/>v1/auth/csrf-token"]
    uploadApi["Okto admin:<br/>pages/OnBoard?type=image-upload"]
    imageHost["images.okto.tech<br/>(hosted asset)"]

    user --> spa
    spa -- "POST /api/lookup-token<br/>POST /api/bulk-lookup-tokens<br/>POST /api/upload-token-image" --> flask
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

- **Presentation** — `static/index.html`. A single-page app with a sidebar
  (cookie input, navigation, recent lookups) and four panels: Token Lookup,
  Bulk Operations, Image Upload, Export (placeholder). UI state is in-memory
  except Recent Lookups, which is mirrored to `localStorage`.
- **BFF / adapter** — `app.py`. Exposes four endpoints (`/`,
  `/api/lookup-token`, `/api/bulk-lookup-tokens`, `/api/upload-token-image`)
  and contains the normalization, concurrency, and CSRF-bootstrap logic.
- **Upstream** — `https://okto-admin.okto.tech`. Four endpoints are
  consumed: list (token search), getLogsForRecord (state-from-audit-log),
  v1/auth/csrf-token (CSRF bootstrap for image upload), and
  pages/OnBoard?type=image-upload (the multipart asset upload, which writes
  to `images.okto.tech`).

---

## End-to-end flow

### Single-token lookup

```mermaid
sequenceDiagram
    autonumber
    participant U as User (browser)
    participant SPA as static/index.html
    participant API as Flask /api/lookup-token
    participant L as Okto list endpoint
    participant LOG as Okto logs endpoint

    U->>SPA: paste address, click Lookup
    SPA->>API: POST { address, session_cookie }
    API->>L: GET actions/list?filters.address=<addr>
    L-->>API: { records: [{ params, populated }] }
    loop per record (usually 1)
        API->>LOG: GET getLogsForRecord?id=<token_id>
        LOG-->>API: { records: [{ difference, ... }] }
        API->>API: regex extract state.after<br/>+ normalize snake_case fields
    end
    API-->>SPA: { results: [...], count }
    SPA->>SPA: render token card,<br/>push to Recent Lookups
```

### Bulk lookup

```mermaid
sequenceDiagram
    autonumber
    participant SPA as static/index.html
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
    SPA->>SPA: render compact table,<br/>enable CSV / JSON download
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

The backend pulls the latest `state.after` value out of that blob:

```python
STATE_AFTER_RE = re.compile(
    r"\bstate\s*=\s*\{[^{}]*?after\s*=\s*([A-Za-z][A-Za-z0-9_-]*)",
    re.IGNORECASE,
)
```

Resolution algorithm (`lookup_single_token` -> `fetch_token_state`):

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

`POST /api/bulk-lookup-tokens` is a server-side fan-out, **not** an upstream
batch. The Okto admin API only filters by a single `filters.address`, so we
have to issue one list call per address.

Algorithm:

1. Validate cookie and the `addresses[]` array.
2. Strip empties, dedupe while preserving order.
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
  abuse signal to the upstream. Constants are tunable at the top of `app.py`.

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

Backend constants (`app.py`):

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

So the BFF replays that exact call before every upload request:

```python
def fetch_csrf_token(cookies: dict) -> str | None:
    resp = requests.get(
        f"{BASE_URL}/api/v1/auth/csrf-token",
        headers=get_headers("/pages/OnBoard"),
        cookies=cookies, timeout=10,
    )
    if resp.status_code != 200:
        return None
    token = resp.json().get("csrf")
    return token if isinstance(token, str) and token.strip() else None
```

This is why **no extra UI input is needed for CSRF** — the user only ever
pastes their `okto-admin` cookie; the CSRF token is bootstrapped server-side
on every upload request.

If the CSRF fetch fails (cookie expired, parser miss, etc.) the endpoint
returns `502 { error: "Could not obtain CSRF token; please re-login..." }`.

### Per-upload algorithm

```mermaid
sequenceDiagram
    autonumber
    participant SPA as static/index.html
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

## HTTP API reference

All endpoints are JSON over HTTP. Errors come back as
`{ "error": "<message>" }` with an appropriate status code.

### `POST /api/lookup-token`

Resolve a single address.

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

Resolve many addresses concurrently.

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

### `GET /`

Serves `static/index.html`.

---

## Frontend module map

`static/index.html` is a single document but is conceptually split into:

| Section | Purpose | Approx. location |
|--------|--------|-----------------|
| `<style>` design tokens | CSS variables for colours, surfaces, etc. | top |
| Sidebar | Cookie input + nav + Recent Lookups | `<aside>` block |
| Token Lookup panel | Single-address form, token card | `#panel-token-lookup` |
| Bulk Operations panel | Textarea, file picker, results table, CSV/JSON download | `#panel-bulk` |
| Image Upload panel | Base-name input, light + dark drop zones (side-by-side), results rows with Copy + Open | `#panel-image-upload` |
| Export panel | Placeholder | `#panel-export` |
| `<script>` Cookie wiring | `cookieInput` + status dot | top of script |
| `<script>` Navigation | `switchPanel(name, el)` (accepts element to avoid `event.currentTarget`) | mid script |
| `<script>` Single lookup | `doLookup`, `renderResults`, `addHistory`, `renderHistory` | mid script |
| `<script>` Bulk lookup | `doBulkLookup`, `parseBulkAddresses`, `renderBulkResults`, file upload | bottom |
| `<script>` Exports | `downloadBulkCsv`, `downloadBulkJson`, `downloadBlob`, `csvEscape` | bottom |
| `<script>` Image upload | `validateImgBaseName`, `setImgFile`, `renderDropZone`, `wireDropZone`, `doImageUpload`, `renderImageResults` | bottom |

Conventions worth noting:

- All user-controlled strings interpolated into HTML go through `escapeHtml` /
  `escapeAttr`. The two helpers are intentionally tiny and side-effect free.
- The Recent Lookups history dedupes by address and surfaces the resolved
  `name` (with `SYMBOL · short-address` as the muted subtitle) instead of
  just the truncated address. Click re-runs the lookup.
- The bulk table flattens addresses-with-multiple-tokens into one row per
  token, and renders failed addresses as a single row with the upstream
  error pill.

---

## Configuration

All knobs live near the top of `app.py`:

| Constant | Default | Meaning |
|----------|---------|---------|
| `BASE_URL` | `https://okto-admin.okto.tech` | Upstream root |
| `MAX_BULK` | `200` | Hard cap on bulk addresses per request |
| `BULK_WORKERS` | `5` | Concurrent upstream calls during bulk fan-out |
| `IMAGE_TYPE_LIGHT` | `app_images/light_defi_sdk_dcx` | Multipart `image-type` value for light-theme uploads |
| `IMAGE_TYPE_DARK` | `app_images/dark_defi_sdk_dcx` | Multipart `image-type` value for dark-theme uploads |
| `MAX_IMAGE_BYTES` | `5 * 1024 * 1024` | Per-file size cap (5 MB) for image upload |
| `BASE_NAME_RE` | `^[A-Za-z0-9._\-]{1,80}$` | Allowed characters / length for the shared base filename |

There is no `.env`. The session cookie is supplied per-request from the
frontend; the server is stateless w.r.t. the user.

The Flask dev server binds to `0.0.0.0:5050` with `debug=True` — fine for
local use, do **not** expose this to a network you don't control.

---

## Known limitations and trade-offs

- **No real bulk upstream call.** Okto admin doesn't expose one for tokens.
  See [Bulk lookup design](#bulk-lookup-design). If a multi-value
  `filters.address` ever ships upstream, the BFF can be collapsed.
- **In-memory only.** Recent Lookups vanish on refresh. There is no
  request-result cache, so repeated lookups re-hit the upstream.
- **No upstream rate-limit handling.** A 429 from Okto becomes a generic
  `Upstream returned 429` per row. Re-running the bulk operation is the
  current workaround.
- **No streaming progress.** The bulk endpoint returns once every row is
  done. For long runs (>10s) the UI shows a spinner without an item-by-item
  counter.
- **Cookie passed through request body.** It never goes into a cookie jar
  set on the browser for `okto-admin.okto.tech`, which is good for isolation
  but means the cookie sits in request payloads in memory.
- **No tests yet.** The end-to-end behavior was validated by curling the
  live admin API; there are no unit tests for the regex or normalization
  layer.
- **Frontend is one file.** Intentional for hackability, but it does mean
  large refactors mean editing one large HTML file rather than separate JS
  modules.
- **Image upload is PNG-only and capped at 5 MB per file.** No client- or
  server-side conversion / resizing; oversized or non-PNG files are
  rejected. The pair is sent two-wide; there's no batch endpoint for more
  than one light/dark pair per request.
- **Image upload overwrites on filename collision.** Two uploads with the
  same `base_name` resolve to the same hosted URL — the second one wins
  silently, same as the manual admin UI.
- **CSRF bootstrap is fetched on every upload request.** Cheap (one extra
  GET) but not cached. If you upload many pairs in quick succession, every
  request still does one CSRF round-trip first.

---

## Extending the project

Common follow-ups, with the right surfaces to touch:

- **Resolve `address -> token` from a cached token list.** Add a one-shot
  warm-cache load against `actions/list?perPage=500` in `app.py`, then have
  `lookup_single_token` consult the cache before hitting the upstream. Make
  the cache TTL'd (e.g. 60s) and shared across the process.
- **Per-address state in bulk mode could be optional.** Add a
  `include_state: bool` field to the bulk request and skip
  `fetch_token_state` when false to halve upstream traffic.
- **Real export panel.** The `#panel-export` placeholder can host saved
  bulk results, a sticky cookie test, or last-run replay.
- **Auth UX.** Surface a clear "session expired" toast and pre-fill the
  cookie field with the last good value (in-memory only).
- **Tests.** A `tests/test_state_extraction.py` covering the regex and the
  snake_case / camelCase / populated fallback chain would be high value.

---

## Security notes

- **Session cookie handling.** The cookie is treated as a bearer token. The
  Flask process forwards it on the user's behalf to the Okto admin host and
  never persists it. Don't deploy this with `debug=True` exposed to the
  internet — the Werkzeug debugger is a remote code execution surface.
- **CORS.** `flask_cors.CORS(app)` is permissive (default allow-all) because
  this tool is intended for `localhost` use. Lock it down if you ever
  reverse-proxy this onto a real domain.
- **Limited write surface.** Three of the four endpoints
  (`/api/lookup-token`, `/api/bulk-lookup-tokens`, `GET /`) are read-only
  relative to Okto. The fourth, `/api/upload-token-image`, is the only
  write — it pushes files into the admin's image bucket
  (`images.okto.tech`). It does **not** mutate any token, network, or user
  record. The worst it can do upstream is overwrite a previously uploaded
  image at the same `<base>.png` path under the hardcoded
  `app_images/<theme>_defi_sdk_dcx` prefixes.
- **CSRF token handling.** The Okto admin requires `x-csrf-token` for
  state-changing requests. The BFF fetches it server-side via
  `/api/v1/auth/csrf-token` using the operator's session cookie; the token
  never appears in client code or the browser UI.
