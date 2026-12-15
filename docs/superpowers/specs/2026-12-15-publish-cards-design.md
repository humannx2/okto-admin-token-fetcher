# Publish HP / On the Radar cards to the Okto SDUI — design

Status: approved (short design), 2026-12-15; revised same day after reading the repo (see Revision 1)
Target codebase: Okto Admin Token Fetcher (Flask BFF on `127.0.0.1:5050`)

## Intent and why
Claude generates HP and On the Radar cards (light + dark PNGs). Today, putting them live
means clicking through the Okto admin. The goal is one command the operator trusts
enough not to recheck in the admin: upload the pair, build the correct theme-aware SDUI
image link, set the correct deeplink, and write both into the right widget.

## Goals
- One command (`/publish-cards`) that publishes one or more cards end to end.
- Light/dark links that resolve correctly in both modes in the app.
- Correct deeplink per card (token cards: `dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=<token_id>`).
- Each card lands in its configured screen/slot/widget field.
- Dry-run preview and explicit approval before any live write.

## Non-goals
- Generating the card artwork itself (input to this flow).
- Creating new SDUI screens or widgets.
- Running anywhere but the operator's own machine.

## Anti-goals (failure even if it "works")
- A write that silently replaces the wrong widget or a different live image.
- A link that works in one theme but 404s in the other.
- Any write without a config backup that can restore the previous state.
- Proceeding with an expired cookie after partial uploads.

## Constraints
- Needs the local Flask tool running and a live `okto-admin` cookie; cannot run from a cloud session.
- All writes go to production; no delete, no upstream history.
- Upload API: PNG only, ≤ 5 MB, base name `[A-Za-z0-9._-]{1,80}`, overwrite on name collision.
- Upload folders are `app_images/{light,dark}_defi_sdk_dcx`; the SDUI preview expands
  `@{theme}` to `{light,dark}_okto`. **Must be reconciled before links are built.**

## Approaches
1. **Claude Code command + Python CLI calling the local BFF endpoints (chosen).** Reuses the
   existing, tested upstream calls (`/api/upload-token-image`, `/api/lookup-token`,
   `/api/alpha/screen-detail`, `/api/alpha/update-widget`). Thin new code, easy dry-run.
2. New "Publish cards" panel in `static/index.html`. Nice UI, but Claude can't drive it
   directly; adds to a 3.3k-line file.
3. Call the Okto admin directly from a new script. Duplicates CSRF/session logic the BFF
   already owns; more breakage surface.

## Design (as approved)
For each card:
1. **Validate pair** — light + dark PNGs exist, identical dimensions, match the slot's
   width/height from screen-detail.
2. **Deterministic name** — `<cardtype>_<symbol>_<yyyymmdd>`; refuse if that hosted name
   already serves a different image.
3. **Upload** both via `/api/upload-token-image`; capture two hosted URLs.
4. **Build image link** — single `@{theme}` URL if the app's theme folders match the upload
   folders; otherwise the per-theme form the widget expects.
5. **Build deeplink** — resolve `token_id` from the contract address via `/api/lookup-token`,
   or use an explicit deeplink for non-token cards.
6. **Locate target** — from a mapping file (`card type → screen_id, slot, widget, field
   label/path`), cross-checked against live `/api/alpha/screen-detail` editables.
7. **Dry-run table** — card, slot, old → new image (both previewed), old → new deeplink.
   Nothing written without approval.
8. **Write and verify** — back up widget config to disk, `/api/alpha/update-widget`, re-read
   the widget, confirm both theme URLs return 200 and the deeplink matches.

Cookie check up front: stop before any upload if the cookie is dead.

## Open inputs (from the operator)
- Dashboard flow: for one existing HP card and one On the Radar card — screen, widget,
  current image URL, current deeplink. Settles the mapping and the theme-folder question.
- How card PNGs are handed over (folder layout / manifest from the generator).

## Left to the builder
File layout inside the repo, manifest format, backup file naming, retry policy.

## Revision 1 — after reading the repo (commit f6bcdcd)
- **Theme folders settled.** `config.SDUI_THEME_MAP` = `light_defi_sdk_dcx` / `dark_defi_sdk_dcx`,
  the same folders uploads go to. SDUI link = `https://images.okto.tech/app_images/@{theme}/<base>.png`
  (the Image Upload panel already shows it). The theme-compat check is dropped.
- **Targets are carousel widgets, not screens.** `config.HOMEPAGE_WIDGETS`: "HomePage Cards"
  (`48762b08-edf6-4ed1-8d63-973c7c859a94`) and "On the Radar" (`817c7384-1872-4497-8eec-4aeeb3b4594a`).
  Reads/writes via `/api/homepage/widget-detail` and `/api/homepage/update-widget`.
  The mapping file is dropped; a card is addressed as `(carousel, position)`.
- **Placement: replace an existing card** (operator's decision). Position is 1-based, in the
  order the Carousels tab shows cards. Nothing is inserted or discarded, so the existing
  `update-widget` endpoint suffices: all cards for one carousel go in **one** save.
- **Fields replaced per card:** the card's `preview_url` and its `on_tap` route. Width/height
  untouched (checked only).
- **Guard against a moved carousel:** just before saving, re-read the widget and require
  every target path to still hold the value shown in the preview; otherwise refuse that carousel.
- **Rollback:** backup holds old values per path; restore re-posts them via `update-widget`
  (valid because replace never changes the card list).
- **Delivery:** this session can read but not push the repo; work goes on a local branch,
  handed back as a zip unless push access is granted.
