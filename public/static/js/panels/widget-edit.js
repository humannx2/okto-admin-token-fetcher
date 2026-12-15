/**
 * Editable widget cards, shared by the Screens and Homepage browsers.
 *
 * One SDUI component's editables (preview_url + width/height + on_tap and any
 * sibling navigation routes) are grouped into a single card so the operator
 * edits a placement rather than a flat list of JSON paths.
 */

import { escapeAttr, escapeHtml, plural, setStatus } from "../dom.js";
import { errorMessage, postJson } from "../api.js";
import { badge, confirmDialog, copyButton, setLoading, toastError, toastOk } from "../ui.js";

/** Mirrors config.WIDGET_DEEPLINK_TEMPLATE. */
const DEEPLINK_TEMPLATE =
  "dcxgo://go.coindcx.com/usperps?market=xyz:{market_ticker}&tab=trade&side=long";

function deeplinkForTicker(ticker) {
  const market = (ticker || "").trim().toUpperCase();
  return market ? DEEPLINK_TEMPLATE.replace("{market_ticker}", market) : "";
}

/** Per-kind endpoints and the repaint hook registered by each browser. */
const KINDS = {
  alpha: { update: "/api/alpha/update-widget", mutate: "/api/alpha/mutate-card", refresh: null },
  homepage: {
    update: "/api/homepage/update-widget",
    mutate: "/api/homepage/mutate-card",
    refresh: null,
  },
};

export function registerWidgetRefresh(kind, fn) {
  if (KINDS[kind]) KINDS[kind].refresh = fn;
}

/**
 * Component key = the path prefix before `data` or a top-level `commands`.
 * Everything sharing that prefix belongs to the same on-screen placement.
 */
function componentKey(path) {
  if (!Array.isArray(path)) return "";
  const dataIdx = path.indexOf("data");
  if (dataIdx >= 0) return JSON.stringify(path.slice(0, dataIdx));
  const cmdIdx = path.indexOf("commands");
  if (cmdIdx >= 0) return JSON.stringify(path.slice(0, cmdIdx));
  return JSON.stringify(path.slice(0, Math.max(0, path.length - 1)));
}

function parsePath(key) {
  try {
    return JSON.parse(key);
  } catch {
    return null;
  }
}

function groupIntoCards(editables) {
  const order = [];
  const byKey = new Map();

  for (const e of editables) {
    const key = componentKey(e.path);
    let card = byKey.get(key);
    if (!card) {
      card = { preview: null, deeplinks: [], componentPath: parsePath(key) };
      byKey.set(key, card);
      order.push(card);
    }
    if (e.kind === "preview_url") {
      if (!card.preview) {
        card.preview = e;
      } else {
        // Extra preview_urls on one component become their own card via a
        // synthetic key, so nothing is silently dropped.
        order.push({
          preview: e,
          deeplinks: [],
          componentPath: parsePath(componentKey(e.path)),
        });
      }
    } else {
      // Deeplinks and any unknown kinds ride along as deeplink-shaped rows.
      card.deeplinks.push(e);
    }
  }
  return order;
}

/** Only list entries (a numeric trailing index) can be duplicated or discarded. */
function canMutate(path) {
  return Array.isArray(path) && path.length > 0 && Number.isInteger(path[path.length - 1]);
}

function renderRow(e, { withDims = false, withTicker = false } = {}) {
  const dims = withDims && Array.isArray(e.dimensions) ? e.dimensions : [];
  const dimsHtml = dims.length
    ? `<div class="edit-dims">
        ${dims
          .map(
            (d) => `<label class="edit-dim">
              <span class="edit-dim__label">${escapeHtml(d.label)}</span>
              <input type="number" class="edit-input edit-dim__input"
                     data-path="${escapeAttr(JSON.stringify(d.path))}"
                     placeholder="${escapeAttr(String(d.value))}"
                     title="current: ${escapeAttr(String(d.value))}" autocomplete="off" />
            </label>`,
          )
          .join("")}
      </div>`
    : "";

  const current = e.value === "" || e.value == null ? "(empty)" : e.value;
  const placeholder =
    e.kind === "deeplink"
      ? "leave empty to keep · fill to set route"
      : "leave empty to keep the current value";

  const routeInput = `<input type="text" class="edit-input" data-path="${escapeAttr(JSON.stringify(e.path))}"
           ${withTicker ? 'data-on-tap-route' : ""}
           placeholder="${escapeAttr(placeholder)}"
           aria-label="${escapeAttr(`New value for ${e.label || e.kind}`)}"
           autocomplete="off" spellcheck="false" />`;

  const valueControl = withTicker
    ? `<div class="edit-route-line">
        <label class="edit-ticker">
          <span class="edit-dim__label">Ticker</span>
          <input type="text" class="edit-input edit-ticker__input" data-market-ticker
                 placeholder="BTC"
                 aria-label="${escapeAttr(`Market ticker for ${e.label || "route"}`)}"
                 title="Fills the on_tap route. Leave empty to keep the current link."
                 autocomplete="off" spellcheck="false" />
        </label>
        ${routeInput}
      </div>`
    : routeInput;

  return `<div class="edit-row">
    <div class="edit-row__meta">
      ${badge(e.label || e.kind, e.kind === "deeplink" ? "off" : "on")}
      <code class="edit-row__current" title="${escapeAttr(String(e.value ?? ""))}">${escapeHtml(current)}</code>
    </div>
    ${valueControl}
    ${dimsHtml}
  </div>`;
}

/**
 * Renders the edit block for one widget. An empty input means "keep existing",
 * which is why nothing is pre-filled with the current value.
 */
export function renderWidgetEdit(widget, kind = "alpha") {
  const editables = Array.isArray(widget.editables) ? widget.editables : [];
  if (!editables.length) return "";

  const cards = groupIntoCards(editables);
  const cardsHtml = cards
    .map((card, i) => {
      const parts = [];
      if (card.preview) parts.push(renderRow(card.preview, { withDims: true }));
      card.deeplinks.forEach((d) =>
        parts.push(
          renderRow(d, {
            withTicker: kind === "homepage" && d.label === "on_tap route",
          }),
        ),
      );
      if (!parts.length) return "";

      const mutable = canMutate(card.componentPath);
      const guard = mutable
        ? ""
        : ' disabled title="This card is not a list entry, so it cannot be duplicated or discarded"';
      const hasTicker = kind === "homepage" && card.deeplinks.some((d) => d.label === "on_tap route");

      return `<div class="edit-card" data-component-path="${escapeAttr(JSON.stringify(card.componentPath || []))}">
        <div class="edit-card__head">
          <span class="edit-card__title">Card ${i + 1}</span>
          <span class="edit-card__hint">${hasTicker ? "preview · size · ticker · on_tap" : "preview · size · on_tap"}</span>
          <div class="edit-card__actions">
            <button type="button" class="btn-text" data-widget-action="duplicate"${guard}>Duplicate</button>
            <button type="button" class="btn-text btn-text--danger" data-widget-action="discard"${guard}>Discard</button>
          </div>
        </div>
        ${parts.join("")}
      </div>`;
    })
    .join("");

  return `<div class="edit" data-widget-id="${escapeAttr(widget.id)}" data-kind="${escapeAttr(kind)}">
    <div class="edit__head">Edit preview URLs &amp; deeplinks</div>
    ${cardsHtml}
    <div class="edit__actions">
      <button type="button" class="btn" data-widget-action="save">Save changes</button>
      <span class="status" data-edit-status></span>
    </div>
  </div>`;
}

export function renderConfigFold(pretty) {
  return `<details class="fold">
    <summary>
      <span>Widget config</span>
      <span class="fold__hint">tap to expand</span>
    </summary>
    <div class="fold__tools">${copyButton(pretty, "Copy config JSON")}</div>
    <pre class="json">${escapeHtml(pretty)}</pre>
  </details>`;
}

/** Pretty-prints a config that may arrive as either a string or an object. */
export function prettyConfig(config) {
  try {
    return typeof config === "string" ? config : JSON.stringify(config, null, 2);
  } catch {
    return String(config);
  }
}

/* ── Actions ─────────────────────────────────────────────────────────────── */

async function save(container, btn) {
  const widgetId = container.dataset.widgetId;
  const kind = KINDS[container.dataset.kind] || KINDS.alpha;
  const statusEl = container.querySelector("[data-edit-status]");

  const edits = [];
  container.querySelectorAll(".edit-input").forEach((inp) => {
    const val = inp.value.trim();
    if (!val) return;
    try {
      edits.push({ path: JSON.parse(inp.dataset.path), value: val });
    } catch {
      /* ignore a malformed path rather than aborting the whole save */
    }
  });

  if (!edits.length) {
    setStatus(statusEl, "Nothing to update — every box is empty.", "warn");
    return;
  }

  setLoading(btn, true, "Saving…");
  setStatus(statusEl, "Saving…", "");

  try {
    const data = await postJson(kind.update, { widget_id: widgetId, edits });
    setStatus(statusEl, `Saved ${plural(data.updated, "value")}.`, "ok");
    toastOk(`Saved ${plural(data.updated, "value")}.`);
    // Repaint from the source of truth so the boxes reflect the new state.
    if (kind.refresh) await kind.refresh();
  } catch (err) {
    setStatus(statusEl, errorMessage(err), "err");
    toastError(err);
  } finally {
    setLoading(btn, false);
  }
}

async function mutate(container, cardEl, btn, action) {
  const widgetId = container.dataset.widgetId;
  const kind = KINDS[container.dataset.kind] || KINDS.alpha;
  const statusEl = container.querySelector("[data-edit-status]");

  let componentPath;
  try {
    componentPath = JSON.parse(cardEl.dataset.componentPath || "null");
  } catch {
    setStatus(statusEl, "Invalid card path.", "err");
    return;
  }
  if (!canMutate(componentPath)) {
    setStatus(statusEl, "This card cannot be mutated.", "err");
    return;
  }

  if (action === "discard") {
    const label = cardEl.querySelector(".edit-card__title")?.textContent?.trim() || "this card";
    const ok = await confirmDialog({
      title: `Discard ${label}?`,
      body: "Other cards on this widget are left unchanged. This writes to the live widget record.",
      confirmLabel: "Discard",
      danger: true,
    });
    if (!ok) return;
  }

  const actionBtns = cardEl.querySelectorAll("[data-widget-action]");
  actionBtns.forEach((b) => {
    b.disabled = true;
  });
  setStatus(statusEl, action === "duplicate" ? "Duplicating…" : "Discarding…", "");

  try {
    await postJson(kind.mutate, {
      widget_id: widgetId,
      action,
      component_path: componentPath,
    });
    setStatus(statusEl, action === "duplicate" ? "Card duplicated." : "Card discarded.", "ok");
    toastOk(action === "duplicate" ? "Card duplicated." : "Card discarded.");
    if (kind.refresh) await kind.refresh();
  } catch (err) {
    setStatus(statusEl, errorMessage(err), "err");
    toastError(err);
  } finally {
    actionBtns.forEach((b) => {
      b.disabled = false;
    });
  }
}

/**
 * A filled ticker writes the US perps deeplink into the neighbouring on_tap
 * route. Clearing the ticker clears that generated value, so save leaves the
 * stored link untouched. A route the operator typed by hand is left alone.
 */
function syncTicker(tickerInput) {
  const line = tickerInput.closest(".edit-route-line");
  const route = line?.querySelector("[data-on-tap-route]");
  if (!route) return;

  const generated = deeplinkForTicker(tickerInput.value);
  if (generated) {
    route.value = generated;
    route.dataset.filledByTicker = generated;
    return;
  }
  if (route.dataset.filledByTicker && route.value === route.dataset.filledByTicker) {
    route.value = "";
  }
  delete route.dataset.filledByTicker;
}

/** One delegated listener covers every edit block the browsers ever render. */
export function initWidgetEdit() {
  document.addEventListener("input", (e) => {
    const ticker = e.target.closest("[data-market-ticker]");
    if (ticker) syncTicker(ticker);
  });

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-widget-action]");
    if (!btn || btn.disabled) return;
    const container = btn.closest(".edit");
    if (!container) return;

    const action = btn.dataset.widgetAction;
    if (action === "save") {
      save(container, btn);
      return;
    }
    const cardEl = btn.closest(".edit-card");
    if (cardEl) mutate(container, cardEl, btn, action);
  });
}