/**
 * One browser, two panels.
 *
 * Screens and Homepage were near-identical clones sharing a split layout, an
 * edit-card renderer, and a preview flow, but they had drifted: only one
 * disabled its refresh button while loading, and their empty and error states
 * were worded differently. Both now render from this factory, so a fix to one
 * is a fix to both.
 */

import { $, escapeAttr, escapeHtml, plural } from "../dom.js";
import { errorMessage, getJson, postJson } from "../api.js";
import {
  badge,
  copyButton,
  copyText,
  emptyState,
  hint,
  setLoading,
  statusBadge,
  toastError,
} from "../ui.js";
import { hasCookie } from "../store.js";
import {
  prettyConfig,
  registerWidgetRefresh,
  renderConfigFold,
  renderWidgetEdit,
} from "./widget-edit.js";
import { collectScreenImages, openImagePreview } from "./image-preview.js";

/** Toolbar above the detail pane: item count plus the preview-images action. */
function toolbar(countLabel, imageCount) {
  return `<div class="detail-toolbar">
    <span class="count count--strong">${escapeHtml(countLabel)}</span>
    <span class="spacer"></span>
    ${
      imageCount
        ? `<button type="button" class="btn btn--ghost btn--sm" data-preview-images>
             Preview images (${imageCount})
           </button>`
        : `<span class="count">No preview images</span>`
    }
  </div>`;
}

export function createBrowser(config) {
  const {
    kind,
    listEndpoint,
    listKey,
    idKey,
    detailEndpoint,
    listEl,
    detailEl,
    refreshEl,
    itemNoun,
    renderDetail,
    collectImages,
    previewLabel,
  } = config;

  let items = [];
  let selectedId = null;
  let currentDetail = null;

  function renderList() {
    const root = $(listEl);
    if (!root) return;

    if (!items.length) {
      root.innerHTML = hint(`No ${itemNoun}s configured.`);
      return;
    }

    root.innerHTML = items
      .map(
        (item) => `<button type="button" class="screen-row" data-id="${escapeAttr(item[idKey])}"
            aria-selected="${item[idKey] === selectedId ? "true" : "false"}">
          <span class="screen-row__label">
            <span>${escapeHtml(item.label)}</span>
            <span class="screen-row__hint">copy id</span>
          </span>
          <span class="screen-row__id">${escapeHtml(item[idKey])}</span>
        </button>`,
      )
      .join("");
  }

  async function load() {
    try {
      const data = await getJson(listEndpoint);
      items = Array.isArray(data[listKey]) ? data[listKey] : [];
    } catch {
      // The list endpoint reads static config, so a failure here means the
      // backend is down — the detail pane will say so on first selection.
      items = [];
    }
    renderList();
  }

  async function select(id) {
    selectedId = id;
    renderList();

    const detail = $(detailEl);
    if (!hasCookie()) {
      detail.innerHTML = emptyState(
        "Cookie required",
        `Paste your session cookie in the header to load ${itemNoun} details.`,
      );
      return;
    }

    detail.setAttribute("aria-busy", "true");
    detail.innerHTML = hint(`Loading ${itemNoun}…`);

    try {
      const data = await postJson(detailEndpoint, { [idKey]: id });
      currentDetail = data;
      detail.innerHTML = renderDetail(data, { toolbar });
    } catch (err) {
      currentDetail = null;
      toastError(err);
      detail.innerHTML = emptyState(`Could not load this ${itemNoun}`, errorMessage(err));
    } finally {
      detail.removeAttribute("aria-busy");
    }
  }

  async function refresh() {
    const btn = $(refreshEl);
    setLoading(btn, true, "Refreshing…");
    try {
      await load();
      if (selectedId) await select(selectedId);
    } finally {
      setLoading(btn, false);
    }
  }

  function openPreview() {
    if (!currentDetail) return;
    const imgs = collectImages(currentDetail);
    if (!imgs.length) return;
    openImagePreview(imgs, previewLabel(currentDetail, items), currentDetail[idKey]);
  }

  function init() {
    const detail = $(detailEl);
    if (detail) {
      detail.innerHTML = emptyState(
        "Nothing selected",
        `Choose a ${itemNoun} from the list to inspect and edit it.`,
      );
      detail.addEventListener("click", (e) => {
        if (e.target.closest("[data-preview-images]")) openPreview();
      });
    }

    $(listEl)?.addEventListener("click", (e) => {
      const row = e.target.closest(".screen-row");
      if (!row) return;
      // Selecting also copies the id, which is what the operator almost always
      // wants it for next.
      copyText(row.dataset.id);
      select(row.dataset.id);
    });

    $(refreshEl)?.addEventListener("click", refresh);

    // Saves and card mutations repaint from the server rather than patching
    // the DOM, so the inputs always reflect the live record.
    registerWidgetRefresh(kind, () => (selectedId ? select(selectedId) : Promise.resolve()));

    load();
  }

  /** Called by the router each time the panel becomes visible. */
  function onEnter() {
    if (!items.length) {
      load().then(() => {
        if (items.length && !selectedId) select(items[0][idKey]);
      });
      return;
    }
    if (!selectedId) select(items[0][idKey]);
  }

  return { init, onEnter, refresh };
}

/* ── Screens ─────────────────────────────────────────────────────────────── */

function renderTargeting(t) {
  const w = t.widget;
  const typeBadge = t.targeting_type ? badge(t.targeting_type, "off") : "";

  if (!w) {
    return `<div class="widget">
      <div class="widget__head"><span class="missing">Widget not found in catalog</span>${typeBadge}</div>
      <div class="kv"><span>widget id: ${escapeHtml(t.widget_id ?? "—")}</span>${copyButton(t.widget_id, "Copy widget ID")}</div>
    </div>`;
  }

  return `<div class="widget">
    <div class="widget__head">
      <span class="widget__name">${escapeHtml(w.name || "widget")}</span>
      ${typeBadge}
      ${statusBadge(w.status)}
    </div>
    <div class="kv"><span>id: ${escapeHtml(w.id ?? "—")}</span>${copyButton(w.id, "Copy widget ID")}</div>
    ${renderWidgetEdit(w, "alpha")}
    ${renderConfigFold(prettyConfig(w.config))}
  </div>`;
}

function renderSlot(slot) {
  const targeting = Array.isArray(slot.targeting) ? slot.targeting : [];
  return `<div class="slot">
    <div class="slot__head">
      <span class="slot__name">${escapeHtml(slot.slot_name || slot.slot_id || "slot")}</span>
      ${statusBadge(slot.status)}
      ${copyButton(slot.slot_id, "Copy slot ID")}
    </div>
    <div class="slot__body">
      ${
        targeting.length
          ? targeting.map(renderTargeting).join("")
          : `<div class="missing">No widget targeting on this slot.</div>`
      }
    </div>
  </div>`;
}

export function createScreensBrowser() {
  return createBrowser({
    kind: "alpha",
    listEndpoint: "/api/alpha/screens",
    listKey: "screens",
    idKey: "screen_id",
    detailEndpoint: "/api/alpha/screen-detail",
    listEl: "#screensList",
    detailEl: "#screensDetail",
    refreshEl: "#screensRefresh",
    itemNoun: "screen",
    collectImages: collectScreenImages,
    previewLabel: (detail, items) =>
      items.find((s) => s.screen_id === detail.screen_id)?.label || detail.screen_id,
    renderDetail: (detail, { toolbar: bar }) => {
      const slots = Array.isArray(detail.slots) ? detail.slots : [];
      if (!slots.length) {
        return emptyState("Empty screen", "This screen has no slots configured.");
      }
      const imageCount = collectScreenImages(detail).length;
      return bar(plural(slots.length, "slot"), imageCount) + slots.map(renderSlot).join("");
    },
  });
}

/* ── Homepage ────────────────────────────────────────────────────────────── */

export function createHomepageBrowser() {
  return createBrowser({
    kind: "homepage",
    listEndpoint: "/api/homepage/widgets",
    listKey: "widgets",
    idKey: "widget_id",
    detailEndpoint: "/api/homepage/widget-detail",
    listEl: "#homepageList",
    detailEl: "#homepageDetail",
    refreshEl: "#homepageRefresh",
    itemNoun: "widget",
    collectImages: (detail) =>
      Array.isArray(detail?.widget?.preview_images) ? detail.widget.preview_images : [],
    previewLabel: (detail, items) =>
      items.find((w) => w.widget_id === detail.widget_id)?.label ||
      detail.widget?.name ||
      detail.widget_id,
    renderDetail: (detail, { toolbar: bar }) => {
      const w = detail.widget;
      if (!w) return emptyState("Not found", "This widget could not be resolved.");
      const imgs = Array.isArray(w.preview_images) ? w.preview_images : [];

      return (
        bar("1 widget", imgs.length) +
        `<div class="slot">
          <div class="slot__head">
            <span class="slot__name">${escapeHtml(w.name || "widget")}</span>
            ${statusBadge(w.status)}
          </div>
          <div class="slot__body">
            <div class="widget">
              <div class="kv"><span>id: ${escapeHtml(w.id ?? "—")}</span>${copyButton(w.id, "Copy widget ID")}</div>
              ${w.widget_type ? `<div class="kv"><span>type: ${escapeHtml(w.widget_type)}</span></div>` : ""}
              ${renderWidgetEdit(w, "homepage")}
              ${renderConfigFold(prettyConfig(w.config))}
            </div>
          </div>
        </div>`
      );
    },
  });
}
