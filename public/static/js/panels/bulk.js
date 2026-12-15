/**
 * Bulk Lookup — fan out many addresses in one request, then export.
 *
 * Export lives here rather than in a separate tab: the data only exists in
 * this panel, and the old standalone Export tab was a permanent placeholder
 * advertising functionality that already shipped under this button.
 */

import {
  $,
  downloadBlob,
  escapeAttr,
  escapeHtml,
  plural,
  shortMid,
  timestampSlug,
} from "../dom.js";
import { errorMessage, postJson } from "../api.js";
import { badge, copyButton, emptyState, setLoading, toastError } from "../ui.js";

const BULK_MAX = 200;
let lastResponse = null;

function parseAddresses(raw) {
  if (!raw) return [];
  const seen = new Set();
  const out = [];
  raw.split(/[\s,]+/).forEach((tok) => {
    const t = tok.trim();
    if (!t || seen.has(t)) return;
    seen.add(t);
    out.push(t);
  });
  return out;
}

function updateCount() {
  const el = $("#bulkAddresses");
  const pill = $("#bulkCount");
  if (!el || !pill) return;
  const n = parseAddresses(el.value).length;
  pill.textContent = `${plural(n, "address", "es")} detected`;
  pill.classList.toggle("count--strong", n > 0);
}

function stateCell(stateRaw, ok) {
  if (!ok) return badge(stateRaw || "ERROR", "err");
  const state = (stateRaw || "").trim();
  if (!state) return badge("Unknown", "off");
  return badge(state.toUpperCase(), state.toUpperCase() === "ACTIVE" ? "on" : "off");
}

function renderResults(data) {
  const area = $("#bulkResults");
  area.innerHTML = "";

  const rows = data.rows || [];
  if (!rows.length) {
    area.innerHTML = emptyState("No results", "The backend returned no rows for that input.");
    return;
  }

  const summary = document.createElement("div");
  summary.className = "bulk-summary";
  summary.innerHTML = `
    <span class="count count--strong">${plural(data.count, "address", "es")}</span>
    <span class="ok">${data.ok_count} ok</span>
    <span class="fail">${data.error_count} failed</span>
    <span class="bulk-actions">
      <button type="button" class="btn btn--ghost btn--sm" data-export="json">Download JSON</button>
      <button type="button" class="btn btn--sm" data-export="csv">Download CSV</button>
    </span>`;
  area.appendChild(summary);

  // Flatten so each token gets a row, while failed addresses still appear
  // once with their error inline.
  const flat = [];
  rows.forEach((row) => {
    if (row.ok && row.tokens && row.tokens.length) {
      row.tokens.forEach((tok) => flat.push({ row, tok }));
    } else {
      flat.push({ row, tok: null });
    }
  });

  const body = flat
    .map(({ row, tok }, i) => {
      const ok = row.ok && !!tok;
      const tokenId = tok?.token_id || "";
      const state = ok ? tok.state || "" : row.error || "ERROR";
      return `<tr${ok ? "" : ' data-error="true"'}>
        <td class="cell-num">${i + 1}</td>
        <td class="cell-mono" title="${escapeAttr(row.address)}">
          <span class="cell-flex"><span>${escapeHtml(shortMid(row.address, 10, 6))}</span>${copyButton(row.address, "Copy address")}</span>
        </td>
        <td>${escapeHtml(tok?.symbol || (ok ? "—" : ""))}</td>
        <td>${escapeHtml(tok?.name || (ok ? "—" : ""))}</td>
        <td class="cell-mono" title="${escapeAttr(tokenId)}">
          ${tokenId ? `<span class="cell-flex"><span>${escapeHtml(shortMid(tokenId, 8, 6))}</span>${copyButton(tokenId, "Copy token ID")}</span>` : "—"}
        </td>
        <td title="${escapeAttr(tok?.network_id || "")}">${escapeHtml(tok?.network_name || (ok ? "—" : "")) || "—"}</td>
        <td>${stateCell(state, ok)}</td>
      </tr>`;
    })
    .join("");

  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  wrap.innerHTML = `<table class="table">
    <thead><tr>
      <th>#</th><th>Address</th><th>Symbol</th><th>Name</th>
      <th>Token ID</th><th>Network</th><th>State</th>
    </tr></thead>
    <tbody>${body}</tbody>
  </table>`;
  area.appendChild(wrap);
}

/* ── Export ─────────────────────────────────────────────────────────────── */

function csvEscape(v) {
  if (v === null || v === undefined) return "";
  const s = String(v);
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function downloadCsv() {
  if (!lastResponse) return;
  const cols = [
    "address", "ok", "error",
    "token_id", "name", "symbol",
    "network_name", "network_id", "chain_id",
    "state", "is_active", "decimals", "coingecko_id",
  ];
  const lines = [cols.join(",")];

  (lastResponse.rows || []).forEach((row) => {
    const base = { address: row.address, ok: row.ok, error: row.error || "" };
    const emit = (tok) =>
      lines.push(cols.map((c) => (c in base ? csvEscape(base[c]) : csvEscape(tok?.[c]))).join(","));
    if (row.ok && row.tokens && row.tokens.length) row.tokens.forEach(emit);
    else emit(null);
  });

  downloadBlob(
    lines.join("\n"),
    "text/csv;charset=utf-8",
    `okto-bulk-lookup-${timestampSlug()}.csv`,
  );
}

function downloadJson() {
  if (!lastResponse) return;
  downloadBlob(
    JSON.stringify(lastResponse, null, 2),
    "application/json",
    `okto-bulk-lookup-${timestampSlug()}.json`,
  );
}

/* ── Run ─────────────────────────────────────────────────────────────────── */

async function run() {
  const textarea = $("#bulkAddresses");
  const btn = $("#bulkRunBtn");
  const area = $("#bulkResults");
  const addresses = parseAddresses(textarea.value);

  if (!addresses.length) {
    toastError("Enter at least one token address.");
    textarea.focus();
    return;
  }
  if (addresses.length > BULK_MAX) {
    toastError(`Too many addresses (${addresses.length}). The maximum is ${BULK_MAX}.`);
    return;
  }

  area.setAttribute("aria-busy", "true");
  setLoading(btn, true, `Looking up ${addresses.length}…`);

  try {
    const data = await postJson("/api/bulk-lookup-tokens", { addresses });
    lastResponse = data;
    renderResults(data);
  } catch (err) {
    toastError(errorMessage(err));
    area.innerHTML = emptyState("Bulk lookup failed", errorMessage(err));
  } finally {
    setLoading(btn, false);
    area.removeAttribute("aria-busy");
  }
}

export function initBulk() {
  const area = $("#bulkResults");
  if (area) {
    area.innerHTML = emptyState(
      "Awaiting input",
      "Paste a list of token addresses above to resolve them all at once.",
    );
    area.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-export]");
      if (!btn) return;
      if (btn.dataset.export === "csv") downloadCsv();
      else downloadJson();
    });
  }

  const textarea = $("#bulkAddresses");
  textarea?.addEventListener("input", updateCount);

  // Cmd/Ctrl+Enter submits from inside the textarea, where a bare Enter has
  // to keep inserting newlines.
  textarea?.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      run();
    }
  });

  $("#bulkForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    run();
  });

  $("#bulkClear")?.addEventListener("click", () => {
    textarea.value = "";
    updateCount();
    textarea.focus();
  });

  $("#bulkFile")?.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      // Merge the file into whatever is already typed, deduping.
      const merged = parseAddresses(
        (textarea.value ? textarea.value + "\n" : "") + String(reader.result || ""),
      );
      textarea.value = merged.join("\n");
      updateCount();
      e.target.value = "";
    };
    reader.readAsText(file);
  });

  updateCount();
}
