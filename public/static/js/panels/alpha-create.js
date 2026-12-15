/**
 * Bulk creators — screens from a name list, widgets from a table, CSV, or
 * Google Sheet.
 */

import { $, escapeAttr, escapeHtml, plural, setStatus } from "../dom.js";
import { errorMessage, getJson, postJson } from "../api.js";
import { badge, copyButton, setLoading, toastError, toastOk } from "../ui.js";

const SCREEN_NAME_RE = /^us_perps_earn_details_(.+)_bs$/;
const WIDGET_ROW_KEYS = ["ticker", "imageUrl", "eventTime", "eventType", "bodyImageUrl", "buttonDeeplink"];
/** Mirrors config.WIDGET_EVENT_TIME_RE — e.g. "22 May, 2:30AM". */
const EVENT_TIME_RE =
  /^(?:[1-9]|[12]\d|3[01]) (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec), (?:[1-9]|1[0-2]):[0-5]\d(?:AM|PM)$/;
const DEEPLINK_TEMPLATE =
  "dcxgo://go.coindcx.com/usperps?market=xyz:{market_ticker}&tab=trade&side=long";
const MAX_SHEET_ROWS = 100;

const PLACEHOLDERS = {
  ticker: "Ticker",
  imageUrl: "Logo URL",
  eventTime: "22 May, 2:30AM",
  eventType: "Event Type",
  bodyImageUrl: "Bottomsheet URL",
  buttonDeeplink: "auto from ticker",
};

function deeplinkForTicker(ticker) {
  const market = (ticker || "").trim().toUpperCase();
  return market ? DEEPLINK_TEMPLATE.replace("{market_ticker}", market) : "";
}

function nameLines(el) {
  return (el?.value || "")
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
}

function dedupe(arr) {
  const seen = new Set();
  return arr.filter((x) => (seen.has(x) ? false : (seen.add(x), true)));
}

function renderResults(el, data, idLabel) {
  const rows = Array.isArray(data.rows) ? data.rows : [];
  el.innerHTML = rows
    .map((r) => {
      if (r.ok) {
        const id = r.id || r.screen_id || "";
        return `<div class="create-row">
          ${badge("ok", "on")}
          <span class="cr-name">${escapeHtml(r.name)}</span>
          <span class="cr-id">${escapeHtml(id)}</span>
          ${id ? copyButton(id, `Copy ${idLabel}`) : "<span></span>"}
        </div>`;
      }
      return `<div class="create-row">
        ${badge("fail", "err")}
        <span class="cr-name">${escapeHtml(r.name)}</span>
        <span class="cr-err">${escapeHtml(r.error || "error")}</span>
        <span></span>
      </div>`;
    })
    .join("");
}

/** Summarises a bulk result the same way for both creators. */
function summarize(statusEl, data, noun) {
  const kind = data.error_count ? (data.ok_count ? "warn" : "err") : "ok";
  const msg = `Created ${data.ok_count}/${data.count}${data.error_count ? ` · ${data.error_count} failed` : ""}.`;
  setStatus(statusEl, msg, kind);
  if (kind === "ok") toastOk(`Created ${plural(data.ok_count, noun)}.`);
  else toastError(msg);
}

/* ── Options ─────────────────────────────────────────────────────────────── */

function fillSelect(el, values, preferred) {
  if (!el) return;
  el.innerHTML = values
    .map(
      (v) =>
        `<option value="${escapeAttr(v)}"${v === preferred ? " selected" : ""}>${escapeHtml(v)}</option>`,
    )
    .join("");
}

async function loadOptions() {
  const tenantEl = $("#createTenant");
  const statusEl = $("#createStatus");
  const widgetStatusEl = $("#widgetStatus");

  try {
    const data = await getJson("/api/alpha/create-options");

    if (tenantEl && Array.isArray(data.tenants)) {
      const preferred = data.default_tenant_id || data.tenants[0]?.tenant_id;
      tenantEl.innerHTML = data.tenants
        .map(
          (t) =>
            `<option value="${escapeAttr(t.tenant_id)}"${t.tenant_id === preferred ? " selected" : ""}>${escapeHtml(t.label)}</option>`,
        )
        .join("");
    }
    fillSelect(
      statusEl,
      data.screen_statuses?.length ? data.screen_statuses : ["enable", "disable"],
      data.default_status || "enable",
    );
    fillSelect(
      widgetStatusEl,
      data.widget_statuses?.length ? data.widget_statuses : ["enable", "disable"],
      data.default_widget_status || data.default_status || "enable",
    );
  } catch {
    // Fall back to the known tenants and statuses so the panel is still
    // usable when the options endpoint is unreachable.
    if (tenantEl && !tenantEl.options.length) {
      tenantEl.innerHTML = `
        <option value="ee461674-3881-5896-9ea7-b93a92c553c1" selected>COINDCX</option>
        <option value="3c877819-3edf-4a57-82af-0ae5d0833eb6">OKTO</option>`;
    }
    if (statusEl && !statusEl.options.length) fillSelect(statusEl, ["enable", "disable"], "enable");
    if (widgetStatusEl && !widgetStatusEl.options.length) {
      fillSelect(widgetStatusEl, ["enable", "disable"], "enable");
    }
  }
}

/* ── Screens ─────────────────────────────────────────────────────────────── */

function updateScreenCount() {
  const btn = $("#createScreensBtn");
  if (!btn) return;
  const n = dedupe(nameLines($("#createNames"))).length;
  btn.textContent = n ? `Create ${plural(n, "screen")}` : "Create screens";
}

async function createScreens() {
  const statusEl = $("#createScreensStatus");
  const resultsEl = $("#createScreensResults");
  const btn = $("#createScreensBtn");
  resultsEl.innerHTML = "";

  const names = dedupe(nameLines($("#createNames")));
  if (!names.length) {
    setStatus(statusEl, "Add at least one screen name.", "err");
    return;
  }
  const invalid = names.find((n) => !SCREEN_NAME_RE.test(n));
  if (invalid) {
    setStatus(
      statusEl,
      `Invalid name '${invalid}'. Expected us_perps_earn_details_{asset_name}_bs.`,
      "err",
    );
    return;
  }

  setLoading(btn, true, "Creating…");
  setStatus(statusEl, `Creating ${plural(names.length, "screen")}…`, "warn");

  try {
    const data = await postJson("/api/alpha/create-screens", {
      names,
      tenant_id: $("#createTenant")?.value || "",
      status: ($("#createStatus")?.value || "").trim(),
      description: ($("#createDesc")?.value || "").trim(),
    });
    renderResults(resultsEl, data, "screen id");
    summarize(statusEl, data, "screen");
  } catch (err) {
    setStatus(statusEl, errorMessage(err), "err");
    toastError(err);
  } finally {
    setLoading(btn, false);
    updateScreenCount();
  }
}

/* ── Widget rows ─────────────────────────────────────────────────────────── */

function renumberRows() {
  document.querySelectorAll("#widgetRows tr").forEach((tr, i) => {
    const cell = tr.querySelector(".aw-idx");
    if (cell) cell.textContent = String(i + 1);
  });
}

function updateWidgetCount() {
  const btn = $("#createWidgetsBtn");
  if (!btn) return;
  const n = document.querySelectorAll("#widgetRows tr").length;
  btn.textContent = n ? `Create ${plural(n, "widget")}` : "Create widgets";
}

function addRow(prefill) {
  const tbody = $("#widgetRows");
  if (!tbody) return;
  const vals = prefill || {};

  const tr = document.createElement("tr");
  tr.innerHTML =
    `<td class="aw-idx">${tbody.children.length + 1}</td>` +
    WIDGET_ROW_KEYS.map((k) => {
      // The deeplink is always derived, never typed.
      const readonly = k === "buttonDeeplink" ? ' readonly tabindex="-1"' : "";
      return `<td><input type="text" class="input input--boxed" data-field="${k}"
        value="${escapeAttr(vals[k] || "")}" placeholder="${escapeAttr(PLACEHOLDERS[k] || k)}"
        aria-label="${escapeAttr(PLACEHOLDERS[k] || k)}" autocomplete="off"${readonly} /></td>`;
    }).join("") +
    `<td><button type="button" class="btn-text btn-text--danger" data-remove-row
      aria-label="Remove this row">Remove</button></td>`;

  tbody.appendChild(tr);

  const ticker = tr.querySelector('input[data-field="ticker"]');
  const deeplink = tr.querySelector('input[data-field="buttonDeeplink"]');
  if (ticker && deeplink) {
    const sync = () => {
      deeplink.value = deeplinkForTicker(ticker.value);
    };
    ticker.addEventListener("input", sync);
    sync();
  }

  renumberRows();
  updateWidgetCount();
}

function collectRows() {
  return Array.from(document.querySelectorAll("#widgetRows tr")).map((tr) => {
    const row = {};
    WIDGET_ROW_KEYS.forEach((k) => {
      row[k] = (tr.querySelector(`input[data-field="${k}"]`)?.value || "").trim();
    });
    // Re-derive so a hand-edited DOM value can't sneak through.
    row.buttonDeeplink = deeplinkForTicker(row.ticker);
    return row;
  });
}

function validateRows(rows) {
  if (!rows.length) return "Add at least one widget row.";
  const seen = new Set();
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    if (!r.ticker) return `Row ${i + 1}: ticker is required.`;
    const market = r.ticker.toUpperCase();
    if (seen.has(market)) return `Duplicate ticker '${market}'.`;
    seen.add(market);
    if (!r.eventTime) return `Row ${i + 1} (${market}): eventTime is required.`;
    if (!EVENT_TIME_RE.test(r.eventTime)) {
      return `Row ${i + 1} (${market}): eventTime must look like '22 May, 2:30AM'.`;
    }
    for (const k of ["imageUrl", "eventType", "bodyImageUrl"]) {
      if (!r[k]) return `Row ${i + 1} (${market}): ${k} is required.`;
    }
  }
  return null;
}

/* ── Sheet import ────────────────────────────────────────────────────────── */

/** Maps sheet header labels (and raw field keys) onto row field keys. */
const SHEET_HEADERS = {
  ticker: "ticker",
  logo: "imageUrl",
  imageurl: "imageUrl",
  image_url: "imageUrl",
  eventtime: "eventTime",
  "event time": "eventTime",
  event_time: "eventTime",
  eventtype: "eventType",
  "event type": "eventType",
  event_type: "eventType",
  bottomsheet: "bodyImageUrl",
  bodyimageurl: "bodyImageUrl",
  body_image_url: "bodyImageUrl",
  deeplink: "buttonDeeplink",
  buttondeeplink: "buttonDeeplink",
  button_deeplink: "buttonDeeplink",
};

function normalizeHeader(h) {
  return String(h || "").replace(/^\uFEFF/, "").trim().toLowerCase().replace(/\s+/g, " ");
}

/** Minimal RFC4180-ish parser: handles quotes and commas inside quotes. */
function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let i = 0;
  let inQuotes = false;
  const s = String(text || "").replace(/^\uFEFF/, "");

  while (i < s.length) {
    const ch = s[i];
    if (inQuotes) {
      if (ch === '"') {
        if (s[i + 1] === '"') {
          cell += '"';
          i += 2;
          continue;
        }
        inQuotes = false;
        i++;
        continue;
      }
      cell += ch;
      i++;
      continue;
    }
    if (ch === '"') {
      inQuotes = true;
      i++;
      continue;
    }
    if (ch === ",") {
      row.push(cell);
      cell = "";
      i++;
      continue;
    }
    if (ch === "\n") {
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
      i++;
      continue;
    }
    if (ch === "\r") {
      i++;
      continue;
    }
    cell += ch;
    i++;
  }
  if (cell.length || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => String(c).trim() !== ""));
}

function rowsFromCsv(text) {
  const table = parseCsv(text);
  if (!table.length) return { error: "That sheet is empty." };

  const colIndex = {};
  table[0].map(normalizeHeader).forEach((h, i) => {
    const key = SHEET_HEADERS[h] || SHEET_HEADERS[h.replace(/ /g, "")];
    if (key && colIndex[key] == null) colIndex[key] = i;
  });

  const required = ["ticker", "imageUrl", "eventTime", "eventType", "bodyImageUrl"];
  const missing = required.filter((k) => colIndex[k] == null);
  if (missing.length) {
    return {
      error: `Missing required column(s): ${missing.join(", ")}. Expected headers: Ticker, Logo, Event Time, Event Type, Bottomsheet.`,
    };
  }

  const rows = [];
  for (let r = 1; r < table.length; r++) {
    const get = (k) => String(table[r][colIndex[k]] ?? "").trim();
    const ticker = get("ticker");
    if (!ticker) continue; // skip blank lines
    rows.push({
      ticker,
      imageUrl: get("imageUrl"),
      eventTime: get("eventTime"),
      eventType: get("eventType"),
      bodyImageUrl: get("bodyImageUrl"),
      buttonDeeplink: deeplinkForTicker(ticker),
    });
  }
  if (!rows.length) {
    return { error: "No data rows found — need a header row plus at least one ticker." };
  }
  return { rows };
}

function populateFromSheet(rows, sourceLabel) {
  const tbody = $("#widgetRows");
  if (!tbody) return;
  const capped = rows.slice(0, MAX_SHEET_ROWS);
  tbody.innerHTML = "";
  capped.forEach((r) => addRow(r));
  if (!capped.length) addRow();

  const skipped = rows.length - capped.length;
  const extra = skipped > 0 ? ` (capped at ${MAX_SHEET_ROWS}; ${skipped} skipped)` : "";
  setStatus(
    $("#createWidgetsStatus"),
    `Loaded ${plural(capped.length, "row")} from ${sourceLabel || "sheet"}${extra}.`,
    "ok",
  );
}

async function onSheetFile(e) {
  const file = e.target?.files?.[0];
  e.target.value = ""; // allow re-uploading the same file
  if (!file) return;
  try {
    const parsed = rowsFromCsv(await file.text());
    if (parsed.error) {
      setStatus($("#createWidgetsStatus"), parsed.error, "err");
      return;
    }
    populateFromSheet(parsed.rows, file.name);
  } catch (err) {
    setStatus($("#createWidgetsStatus"), `Could not read that file: ${errorMessage(err)}`, "err");
  }
}

async function loadSheetUrl() {
  const statusEl = $("#createWidgetsStatus");
  const url = ($("#widgetSheetUrl")?.value || "").trim();
  if (!url) {
    setStatus(statusEl, "Paste a public Google Sheets link first.", "err");
    return;
  }
  const btn = $("#widgetSheetLoad");
  setLoading(btn, true, "Fetching…");
  setStatus(statusEl, "Fetching sheet…", "warn");

  try {
    const data = await postJson("/api/alpha/fetch-sheet", { url }, { withCookie: false });
    const parsed = rowsFromCsv(data.csv || "");
    if (parsed.error) {
      setStatus(statusEl, parsed.error, "err");
      return;
    }
    populateFromSheet(parsed.rows, "Google Sheet");
  } catch (err) {
    setStatus(statusEl, errorMessage(err), "err");
  } finally {
    setLoading(btn, false);
  }
}

/* ── Widgets ─────────────────────────────────────────────────────────────── */

async function createWidgets() {
  const statusEl = $("#createWidgetsStatus");
  const resultsEl = $("#createWidgetsResults");
  const btn = $("#createWidgetsBtn");
  resultsEl.innerHTML = "";

  const rows = collectRows();
  const clientErr = validateRows(rows);
  if (clientErr) {
    setStatus(statusEl, clientErr, "err");
    return;
  }

  setLoading(btn, true, "Creating…");
  setStatus(statusEl, `Creating ${plural(rows.length, "widget")}…`, "warn");

  try {
    const data = await postJson("/api/alpha/create-widgets", {
      rows,
      status: ($("#widgetStatus")?.value || "").trim(),
      description: ($("#widgetDesc")?.value || "").trim(),
    });
    renderResults(resultsEl, data, "widget id");
    summarize(statusEl, data, "widget");
  } catch (err) {
    setStatus(statusEl, errorMessage(err), "err");
    toastError(err);
  } finally {
    setLoading(btn, false);
    updateWidgetCount();
  }
}

/* ── Init ────────────────────────────────────────────────────────────────── */

export function initAlphaCreate() {
  $("#createNames")?.addEventListener("input", updateScreenCount);
  $("#createScreensForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    createScreens();
  });

  $("#createWidgetsForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    createWidgets();
  });
  $("#widgetAddRow")?.addEventListener("click", () => addRow());
  $("#widgetSheetPick")?.addEventListener("click", () => $("#widgetSheetFile")?.click());
  $("#widgetSheetFile")?.addEventListener("change", onSheetFile);
  $("#widgetSheetLoad")?.addEventListener("click", loadSheetUrl);

  $("#widgetRows")?.addEventListener("click", (e) => {
    if (!e.target.closest("[data-remove-row]")) return;
    const tbody = $("#widgetRows");
    // Always leave one row so the table never renders as an empty shell.
    if (tbody.children.length <= 1) return;
    e.target.closest("tr")?.remove();
    renumberRows();
    updateWidgetCount();
  });

  loadOptions();
  addRow(); // start with one empty row
  updateScreenCount();
}
