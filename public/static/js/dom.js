/**
 * Escaping and small DOM helpers.
 *
 * Every value that reaches innerHTML passes through escapeHtml/escapeAttr.
 * Token names, widget configs, and error strings all originate upstream from
 * the Okto admin and are not trustworthy as HTML — a token named "<script>…"
 * would otherwise execute in the operator's browser.
 */

export function escapeHtml(s) {
  if (s === null || s === undefined) return "";
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export const escapeAttr = escapeHtml;

/** Minimal CSS.escape fallback for attribute selectors. */
export function cssEscape(s) {
  return window.CSS && CSS.escape
    ? CSS.escape(s)
    : String(s).replace(/["\\\]]/g, "\\$&");
}

export function shortMid(s, head = 6, tail = 4) {
  if (!s) return "—";
  if (s.length <= head + tail + 1) return s;
  return s.slice(0, head) + "…" + s.slice(-tail);
}

export function plural(n, word, suffix = "s") {
  return `${n} ${word}${n === 1 ? "" : suffix}`;
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/** Sets textContent and an optional status modifier class in one call. */
export function setStatus(el, msg, kind) {
  if (!el) return;
  el.textContent = msg || "";
  el.className = "status" + (kind ? ` status--${kind}` : "");
}

/** Saves a Blob-able payload to disk via a synthetic <a download> click. */
export function downloadBlob(content, mime, filename) {
  const blob = content instanceof Blob ? content : new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

export function timestampSlug(d = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return (
    `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}` +
    `-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
  );
}
