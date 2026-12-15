# Publish Cards Implementation Plan (rev. 1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command (`/publish-cards`) that takes Claude-generated HP / On the Radar light+dark PNGs, uploads them through the local Okto tool, and replaces the image link and tap deeplink of a chosen existing card in the HomePage Cards / On the Radar carousels. Preview first, live only on approval.

**Architecture:** A `publish/` Python package plus `publish_cards.py` CLI in the repo root of `okto-admin-token-fetcher`. It talks only to the running local Flask tool (`http://127.0.0.1:5050`) through endpoints that already exist. No server changes. A Claude Code slash command (`.claude/commands/publish-cards.md`) drives it: write manifest → `plan` → ask → `apply`.

**Tech Stack:** Python 3.10+, `requests`, `Pillow` (already in `requirements.txt`), `pytest` (new, dev only).

**Spec:** `docs/superpowers/specs/2026-12-15-publish-cards-design.md` (read "Revision 1" — it overrides the earlier sections).

## Global Constraints

- Endpoints used (all existing): `POST /api/upload-token-image`, `POST /api/lookup-token`, `POST /api/homepage/widget-detail`, `POST /api/homepage/update-widget`. Base URL default `http://127.0.0.1:5050`, `--bff` overrides.
- Carousel keys → `config.HOMEPAGE_WIDGETS` labels: `hp` → `"HomePage Cards"`, `radar` → `"On the Radar"`. Widget IDs are read from `config.HOMEPAGE_WIDGETS` by label, never duplicated.
- Placement = **replace**. Card position is 1-based in the order the Carousels tab shows cards (`groupIntoCards` in `static/js/panels/widget-edit.js`). Nothing is inserted or removed.
- Fields replaced per card: its `preview_url` and its `on_tap route`. Width/height never written.
- SDUI image link: `f"https://images.okto.tech/app_images/{config.SDUI_THEME_TOKEN}/{base}.png"`; the app expands it with `config.SDUI_THEME_MAP` (`light_defi_sdk_dcx` / `dark_defi_sdk_dcx`), the same folders as `IMAGE_TYPE_LIGHT` / `IMAGE_TYPE_DARK`.
- Token deeplink: `dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=<token_id>`.
- Images: PNG only, ≤ `config.MAX_IMAGE_BYTES`, light and dark identical pixel size. Base name `<carousel>_<symbol>_<yyyymmdd>` lowercased, must match `config.BASE_NAME_RE`.
- Cookie only from env `OKTO_ADMIN_COOKIE`; never printed, logged, written to backups, or put on the command line.
- No upload or widget save without the `apply` subcommand. `apply` re-plans from scratch.
- One `update-widget` call per carousel per run, carrying every card for that carousel; backup written first to `backups/<widget_id>/<UTC %Y%m%dT%H%M%SZ>.json`.
- Card-level problems exclude that card only; the carousel's other cards still go in the same save.

## Review Focus

1. **Carousel changed between preview and apply** (someone reordered or edited it in the admin) → `apply` re-reads, any target path whose value differs from the plan's `old_value` → whole carousel refused, nothing uploaded for it. Test: Task 6 `test_apply_refuses_when_carousel_moved`.
2. **Position out of range or card has no `on_tap route`** (e.g. a Top-Story-style card with empty routes, or position 9 of 6) → card refused in `plan` with the carousel's actual card count. Test: Task 5 `test_card_at_out_of_range`, `test_card_without_on_tap`.
3. **Cookie expires mid-run** (after upload, before save) → `uploaded_not_wired` with both URLs, stop, exit 3; rerun is safe because identical hosted bytes skip the upload. Test: Task 6 `test_apply_stops_on_401_after_upload`.
4. **Same-day re-run with changed artwork** (hosted `<base>.png` exists with different bytes) → refused unless `--overwrite`. Test: Task 6 planner tests `test_plan_collision_*`.
5. **Address on two networks** → refused unless the card names `network`. Test: Task 4 `test_resolve_deeplink_ambiguous_requires_network`.

---

## File Structure

```
publish/
  __init__.py
  models.py       # Card, CarouselCard, PlannedCard, CardResult, PublishError
  manifest.py     # load_manifest()
  bff_client.py   # BffClient, BffError
  hosted.py       # fetch_hosted()
  images.py       # validate_pair()
  links.py        # make_base_name(), sdui_image_url(), theme_urls(), resolve_deeplink()
  carousel.py     # carousel_widget_id(), list_cards(), card_at()
  planner.py      # build_plan(), render_table()
  apply.py        # apply_plan(), restore_backup()
publish_cards.py
.claude/commands/publish-cards.md
tests/publish/    # conftest.py + test_<module>.py per module
requirements-dev.txt
.gitignore        # + backups/
```

---

### Task 1: Models and manifest

**Files:** Create `publish/__init__.py`, `publish/models.py`, `publish/manifest.py`, `requirements-dev.txt`, `tests/publish/conftest.py`, `tests/publish/test_manifest.py`

**Interfaces — Produces:**
- `class PublishError(Exception)`
- `@dataclass(frozen=True) Card(carousel: Literal["hp", "radar"], position: int, light: Path, dark: Path, symbol: str | None = None, address: str | None = None, network: str | None = None, deeplink: str | None = None)`
- `load_manifest(path: Path) -> list[Card]` — JSON `{"cards": [...]}`; `light`/`dark` relative to the manifest folder.
- `conftest.py`: fixture `make_png(tmp_path) -> Callable[[str, int, int], Path]`; `FakeBff` (configurable returns for the four client methods, records calls).

- [ ] **Step 1: Failing tests:** `test_load_manifest_resolves_relative_paths`; `test_requires_address_or_deeplink` (error names the card index); `test_rejects_unknown_carousel` (`"top_story"`); `test_rejects_position_below_1`; `test_rejects_duplicate_slot` (two cards `hp`/2 → error contains `"hp"` and `"2"`).
- [ ] **Step 2:** `pytest tests/publish/test_manifest.py -v` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3:** Implement. `requirements-dev.txt` = `-r requirements.txt` + `pytest>=8`.
- [ ] **Step 4:** Re-run → 5 passed.
- [ ] **Step 5:** Commit `publish: card model and manifest loading`.

### Task 2: Local tool client

**Files:** Create `publish/bff_client.py`, `publish/hosted.py`, `tests/publish/test_bff_client.py`

**Interfaces — Produces:**
- `class BffError(PublishError)` with `.status: int`, `.expired` (`status == 401`).
- `BffClient(base_url: str, cookie: str, session: requests.Session | None = None)`:
  - `lookup_token(address) -> list[dict]` (404 → `[]`)
  - `upload_pair(base_name, light: bytes, dark: bytes) -> dict[str, str]` (`{"light": url, "dark": url}`; either theme `ok: false` → `BffError` naming the theme)
  - `widget_detail(widget_id) -> dict` (the route's JSON: `{"widget_id", "widget": {..., "editables"}}`)
  - `update_widget(widget_id, edits: list[dict]) -> dict`
  - non-2xx → `BffError(status, body["error"])`; `requests.ConnectionError` → `PublishError` containing `"app.py"`; `repr` never contains the cookie.
- `fetch_hosted(url, session=None) -> bytes | None` (404 → `None`; other non-200 → `PublishError`).

- [ ] **Step 1: Failing tests** with a `FakeSession`: `test_cookie_sent_as_session_cookie`; `test_lookup_404_empty`; `test_upload_partial_failure_names_theme`; `test_401_expired`; `test_repr_hides_cookie`; `test_connection_error_mentions_app_py`; `test_fetch_hosted_404_none`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → 7 passed.
- [ ] **Step 5:** Commit `publish: local tool client`.

### Task 3: Image pair validation

**Files:** Create `publish/images.py`, `tests/publish/test_images.py`

**Interfaces — Produces:** `validate_pair(light: Path, dark: Path, expect_w: float | None, expect_h: float | None) -> list[str]` — exists; Pillow `format == "PNG"`; ≤ `MAX_IMAGE_BYTES`; light size == dark size; if both expected dims given, aspect ratio within 1% (cards store display dims, artwork is @2x/@3x).

- [ ] **Step 1: Failing tests:** `test_valid_pair`; `test_size_mismatch_mentions_both_sizes`; `test_jpeg_renamed_png_rejected`; `test_oversize_rejected`; `test_aspect_mismatch`; `test_no_dims_skips_aspect`.
- [ ] **Step 2–4:** Run → FAIL; implement; run → 6 passed.
- [ ] **Step 5:** Commit `publish: light/dark pair validation`.

### Task 4: Names and links

**Files:** Create `publish/links.py`, `tests/publish/test_links.py`

**Interfaces — Consumes:** `Card`, `BffClient.lookup_token`. **Produces:**
- `make_base_name(carousel: str, symbol: str | None, day: date) -> str` (drop chars outside `[a-z0-9._-]`, omit missing symbol, cap 80, validate against `BASE_NAME_RE`)
- `sdui_image_url(base: str) -> str`
- `theme_urls(sdui_url: str) -> dict[str, str]` (expand `SDUI_THEME_TOKEN` via `SDUI_THEME_MAP`)
- `resolve_deeplink(card: Card, bff) -> str` (explicit wins; 0 results → error; >1 → filter `network_name` case-insensitively by `card.network`; still ≠1 → error listing networks)

- [ ] **Step 1: Failing tests:** `test_base_name_format` (`("hp","BIPOLAR",2026-12-15)` → `"hp_bipolar_20261215"`); `test_base_name_strips_bad_chars`; `test_sdui_url_matches_upload_folders` (`theme_urls(sdui_image_url("x"))["dark"] == "https://images.okto.tech/app_images/dark_defi_sdk_dcx/x.png"`); `test_resolve_deeplink_from_token` (exact deeplink string); `test_resolve_deeplink_explicit_wins` (no lookup call); `test_resolve_deeplink_ambiguous_requires_network`.
- [ ] **Step 2–4:** Run → FAIL; implement; run → 6 passed.
- [ ] **Step 5:** Commit `publish: base names, SDUI links, deeplinks`.

### Task 5: Carousel card locator

**Files:** Create `publish/carousel.py`, `tests/publish/test_carousel.py`

**Interfaces — Produces:**
- `carousel_widget_id(carousel: str) -> str` — looks up `HOMEPAGE_WIDGETS` by label.
- `@dataclass(frozen=True) CarouselCard(position: int, component_path: tuple, preview: dict | None, routes: tuple[dict, ...])` (in `models.py`)
- `list_cards(editables: list[dict]) -> list[CarouselCard]` — **must mirror `groupIntoCards` in `static/js/panels/widget-edit.js`**: component key = path prefix before `"data"` (else before `"commands"`, else all but last); first appearance creates a card; a second `preview_url` on the same key becomes its own card appended at that point; positions 1-based in that order.
- `card_at(editables, position) -> CarouselCard` — out of range → `PublishError("position 9 — carousel has 6 cards")`; no preview → error; the route is the single entry with `label == "on_tap route"`; none or several → error.

- [ ] **Step 1: Failing tests** (fixture editables for 3 cards under `["children", i]`): `test_list_cards_order_and_positions`; `test_second_preview_same_component_is_own_card`; `test_card_at_out_of_range`; `test_card_without_on_tap`; `test_card_with_two_on_tap_routes_refused`; `test_carousel_widget_id_reads_config` (`hp` → `"48762b08-edf6-4ed1-8d63-973c7c859a94"`).
- [ ] **Step 2–4:** Run → FAIL; implement; run → 6 passed.
- [ ] **Step 5:** Commit `publish: carousel card locator`.

### Task 6: Planner, apply, restore

**Files:** Create `publish/planner.py`, `publish/apply.py`, `tests/publish/test_planner.py`, `tests/publish/test_apply.py`

**Interfaces — Consumes:** Tasks 1–5. **Produces:**
- `@dataclass PlannedCard(card, widget_id, base_name, sdui_url, deeplink, edits: list[dict], old_values: dict[tuple, str], upload_needed: bool, problems: list[str])`, `.ok`
- `build_plan(cards, bff, day: date, overwrite=False, fetch=fetch_hosted) -> list[PlannedCard]` — one `widget_detail` per carousel; per card: `card_at` → `validate_pair` (dims from the preview's `dimensions`) → `resolve_deeplink` → collision check on both `theme_urls` (`None` → upload; same bytes → skip; different → problem unless `overwrite`) → `edits = [{"path": preview.path, "value": sdui_url}, {"path": route.path, "value": deeplink}]`, `old_values` from current values. Expired `BffError` propagates.
- `render_table(plan) -> str` — Markdown: carousel, position, old → new image, old → new deeplink, status; plus both theme URLs per card.
- `@dataclass CardResult(carousel, position, status: Literal["published","uploaded_not_wired","failed","skipped"], sdui_url, backup: Path | None, error: str | None)`
- `apply_plan(plan, bff, backup_dir: Path, now: datetime, fetch=fetch_hosted) -> list[CardResult]` — per carousel (ok cards only): re-read widget; any `old_values` mismatch → all its cards `failed` ("carousel changed since preview"); write backup `{widget_id, label, taken_at, old: [{path, value}], new: edits}`; upload where needed; one `update_widget` with all edits; `skipped` non-empty → `failed`; verify by re-reading values and fetching every theme URL. Expired at any point → `uploaded_not_wired` for uploaded cards, rest `skipped`, stop.
- `restore_backup(path, bff) -> dict` — posts `old` as edits.

- [ ] **Step 1: Failing planner tests:** `test_plan_happy_path` (exact `edits` and `old_values`); `test_plan_collision_same_bytes_skips_upload`; `test_plan_collision_different_bytes_refused`; `test_plan_collision_overwrite_allows`; `test_plan_one_widget_fetch_per_carousel`; `test_plan_isolates_failures`; `test_plan_expired_raises`; `test_render_table_has_old_and_new`.
- [ ] **Step 2: Failing apply tests:** `test_apply_happy_path` (one `update_widget` call with both cards' edits; backup has no cookie); `test_backup_before_upload`; `test_apply_refuses_when_carousel_moved`; `test_apply_stops_on_401_after_upload`; `test_apply_treats_skipped_as_failure`; `test_verify_detects_missing_dark_image`; `test_restore_reposts_old_values`.
- [ ] **Step 3:** `pytest tests/publish/test_planner.py tests/publish/test_apply.py -v` → FAIL.
- [ ] **Step 4:** Implement both modules.
- [ ] **Step 5:** Re-run → 15 passed. Commit `publish: plan, apply with backup and verify, restore`.

### Task 7: CLI and slash command

**Files:** Create `publish_cards.py`, `.claude/commands/publish-cards.md`, `tests/publish/test_cli.py`; Modify `.gitignore` (`backups/`), `README.md` (short "Publish cards" section)

**Interfaces — Produces:** `main(argv=None) -> int` with subcommands:
- `plan --manifest M [--overwrite] [--bff URL]` → table; exit 0 all ok, 1 otherwise.
- `apply --manifest M [--overwrite] [--only-ok] [--bff URL]` → refuses (exit 1, no writes) if any card has problems unless `--only-ok`; exit 0 only if all `published`.
- `cards --carousel hp|radar` → lists positions with current image link, deeplink and size (to choose a position).
- `restore --backup FILE`.
- Exit 2 `"Set OKTO_ADMIN_COOKIE (copy the okto-admin cookie value)."`; exit 3 `"Cookie expired — paste a fresh okto-admin cookie and rerun."` plus any `uploaded_not_wired` rows.

Slash command tells Claude to: gather the just-made card pairs (or folder `$ARGUMENTS`); ask which carousel and position each replaces if not stated (show `cards` output); write `cards/<yyyymmdd>/manifest.json`; run `plan` and show table + images; ask the operator to approve replacing exactly those positions; run `apply`; report results and backup paths. Never echo the cookie; never add `--overwrite`/`--only-ok` unasked.

- [ ] **Step 1: Failing tests:** `test_missing_cookie_exit_2`; `test_plan_exit_codes`; `test_apply_refuses_with_problems` (no `update_widget`, no upload); `test_expired_exit_3`; `test_cookie_never_in_output`; `test_cards_lists_positions`.
- [ ] **Step 2–3:** Run → FAIL; implement CLI with `argparse` and write the command file.
- [ ] **Step 4:** `pytest tests/publish -v` → 51 passed.
- [ ] **Step 5:** Commit `publish: CLI and /publish-cards command`.

### Task 8: First live run (operator's machine)

- [ ] **Step 1:** `python3 app.py`, `export OKTO_ADMIN_COOKIE=...`, `python3 publish_cards.py cards --carousel hp` → positions match the Carousels tab's Card 1…N.
- [ ] **Step 2:** One real card pair → `plan`; old values match the admin.
- [ ] **Step 3:** With the operator's go-ahead, `apply`; check the card in the app in light and dark mode and tap it; keep the backup path.
