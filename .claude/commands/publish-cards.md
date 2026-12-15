---
description: Publish HP / On the Radar cards (light + dark PNGs) to the homepage carousels
argument-hint: "[folder with the card PNGs]"
---

Publish the HP ("HomePage Cards") and On the Radar cards to the live app by replacing
existing carousel cards. Use `publish_cards.py` in this repo; never call the Okto admin
directly. Writes go to production, so follow every step.

Preconditions (check, don't assume):
- The local tool is running (`python3 app.py`, http://127.0.0.1:5050). If not, ask the
  operator to start it.
- The cookie is in `.okto_cookie` at the repo root (git-ignored; read on every run, so
  it can be refreshed without restarting Claude). If it's missing or expired, ask the
  operator to save it there themselves from their own terminal (for example
  `pbpaste > .okto_cookie && chmod 600 .okto_cookie`). Never ask them to paste the cookie
  into chat, never read or print that file.

Steps:
1. Collect the card pairs: the light/dark PNGs just generated in this conversation, or the
   files in `$ARGUMENTS`. Each card needs a light PNG, a dark PNG, its carousel (`hp` or
   `radar`), the position it replaces, a symbol, and either the token contract address or
   an explicit deeplink (add `network` when the address exists on several chains).
2. If the operator hasn't said which positions to replace, run
   `python3 publish_cards.py cards --carousel hp` (and/or `radar`), show the table, and ask.
3. Copy the PNGs into `cards/<yyyymmdd>/` and write `cards/<yyyymmdd>/manifest.json`:
   `{"cards": [{"carousel": "hp", "position": 2, "light": "<file>", "dark": "<file>",
   "symbol": "BIPOLAR", "address": "<contract>"}]}`.
4. Run `python3 publish_cards.py plan --manifest cards/<yyyymmdd>/manifest.json`. Show the
   table and both images of each card. If any card is REFUSED, explain why and fix the
   manifest or images; don't work around a refusal.
5. Ask the operator, in one plain sentence naming each carousel and card position, whether
   to replace those cards. `plan` saved what it showed next to the manifest; `apply`
   refuses any card whose carousel, images or values changed since, so re-run `plan` and
   ask again if the operator edits anything. Only on a clear yes run
   `python3 publish_cards.py apply --manifest cards/<yyyymmdd>/manifest.json`.
6. Report each card's result and the backup path. On exit 3 (cookie expired), ask the
   operator to refresh `.okto_cookie` and run `apply` again (hosted images are reused).
   To undo: `python3 publish_cards.py restore --backup <path>`.

Never add `--overwrite` (to `plan`) or `--only-ok` (to `apply`) unless the operator asks for it.
