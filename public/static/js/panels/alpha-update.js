/**
 * Earnings Update — edit bodyImageUrl across every
 * custom_earnings_bottomsheet_{market} widget in one table.
 */

import { $, escapeAttr, escapeHtml, setStatus } from "../dom.js";
import { errorMessage, postJson } from "../api.js";
import { emptyState, hint, setLoading, statusBadge, toastError, toastOk } from "../ui.js";
import { hasCookie } from "../store.js";

let widgets = [];
let loaded = false;
/** Overwritten by the backend's `body_image_path` when it reports one. */
let bodyPath = [
  "data", "bindings", 0, "mappings", "custom_earnings_bottomsheet_config", "bodyImageUrl",
];

function render() {
  const wrap = $("#updateTable");
  const countEl = $("#updateCount");
  if (!wrap) return;

  const q = ($("#updateSearch")?.value || "").trim().toLowerCase();
  const filtered = widgets.filter((w) => {
    if (!q) return true;
    return `${w.market_name || ""} ${w.name || ""} ${w.bodyImageUrl || ""}`
      .toLowerCase()
      .includes(q);
  });

  if (countEl) {
    countEl.textContent = loaded
      ? `${filtered.length}${q ? ` / ${widgets.length}` : ""} ${filtered.length === 1 ? "widget" : "widgets"}`
      : "";
  }

  if (!loaded) {
    wrap.innerHTML = emptyState(
      "Not loaded",
      "Set your session cookie in the header, then refresh to load widgets.",
    );
    return;
  }
  if (!filtered.length) {
    wrap.innerHTML = widgets.length
      ? hint("No widgets match this filter.")
      : emptyState("Nothing found", "No custom_earnings_bottomsheet_* widgets exist upstream.");
    return;
  }

  const rows = filtered
    .map(
      (w) => `<tr data-widget-id="${escapeAttr(w.id)}">
        <td>
          <div>${escapeHtml(w.market_name || "—")}</div>
          <div class="cell-mono cell-sub">${escapeHtml(w.name || "")}</div>
        </td>
        <td>${statusBadge(w.status)}</td>
        <td>
          <input type="text" class="input input--boxed" data-body-url
                 value="${escapeAttr(w.bodyImageUrl || "")}"
                 placeholder="https://… bodyImageUrl"
                 aria-label="${escapeAttr(`bodyImageUrl for ${w.market_name || w.name || "widget"}`)}"
                 autocomplete="off" />
        </td>
        <td><button type="button" class="btn btn--ghost btn--sm" data-save-row>Save</button></td>
        <td><span class="status" data-row-status></span></td>
      </tr>`,
    )
    .join("");

  wrap.innerHTML = `<div class="table-wrap">
    <table class="table">
      <thead><tr>
        <th>Market</th><th>Status</th><th>bodyImageUrl</th><th></th><th></th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>
  </div>`;
}

async function load() {
  const btn = $("#updateRefresh");
  const wrap = $("#updateTable");

  if (!hasCookie()) {
    toastError("Set your session cookie in the header first.");
    render();
    return;
  }

  setLoading(btn, true, "Loading…");
  wrap.setAttribute("aria-busy", "true");
  wrap.innerHTML = hint("Loading widgets…");

  try {
    const data = await postJson("/api/alpha/earnings-widgets", {});
    widgets = Array.isArray(data.widgets) ? data.widgets : [];
    if (Array.isArray(data.body_image_path) && data.body_image_path.length) {
      bodyPath = data.body_image_path;
    }
    loaded = true;
    render();
  } catch (err) {
    toastError(err);
    wrap.innerHTML = emptyState("Could not load widgets", errorMessage(err));
  } finally {
    setLoading(btn, false);
    wrap.removeAttribute("aria-busy");
  }
}

async function saveRow(tr, btn) {
  const widgetId = tr.dataset.widgetId;
  const input = tr.querySelector("[data-body-url]");
  const statusEl = tr.querySelector("[data-row-status]");
  const value = (input?.value || "").trim();

  setStatus(statusEl, "", "");

  if (!value) {
    input.setAttribute("aria-invalid", "true");
    setStatus(statusEl, "URL required", "err");
    return;
  }
  input.removeAttribute("aria-invalid");

  setLoading(btn, true, "Saving…");
  try {
    await postJson("/api/alpha/update-widget", {
      widget_id: widgetId,
      edits: [{ path: bodyPath, value }],
    });
    // Keep the in-memory copy in step so re-filtering doesn't revert the cell.
    const w = widgets.find((x) => x.id === widgetId);
    if (w) w.bodyImageUrl = value;
    setStatus(statusEl, "Saved", "ok");
    toastOk(`Saved ${w?.market_name || "widget"}.`);
  } catch (err) {
    setStatus(statusEl, "Failed", "err");
    toastError(err);
  } finally {
    setLoading(btn, false);
  }
}

export function initAlphaUpdate() {
  render();

  $("#updateRefresh")?.addEventListener("click", load);
  $("#updateSearch")?.addEventListener("input", render);

  $("#updateTable")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-save-row]");
    if (!btn) return;
    const tr = btn.closest("tr");
    if (tr) saveRow(tr, btn);
  });

  // Enter inside a row's URL field saves that row.
  $("#updateTable")?.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || !e.target.matches("[data-body-url]")) return;
    e.preventDefault();
    const tr = e.target.closest("tr");
    const btn = tr?.querySelector("[data-save-row]");
    if (tr && btn) saveRow(tr, btn);
  });

  return {
    /** Load once on first visit rather than on page boot. */
    onEnter() {
      if (!loaded && hasCookie()) load();
      else render();
    },
  };
}
