/**
 * The shared UI layer: toasts, dialogs, button loading, copy buttons, and
 * empty states.
 *
 * Every panel talks to these instead of owning its own error banner, spinner,
 * or confirm() call — that duplication is what let the panels drift apart.
 */

import { escapeAttr, escapeHtml } from "./dom.js";
import { errorMessage } from "./api.js";

/* ── Icons ───────────────────────────────────────────────────────────────── */

export const ICON_COPY =
  '<svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="5" y="5" width="8" height="8"/><path d="M3 11V3h8"/></svg>';
export const ICON_CHECK =
  '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 8l3.5 3.5L13 4.5"/></svg>';
export const ICON_CROSS =
  '<svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>';
export const ICON_DOWNLOAD =
  '<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M8 2v8M4.5 6.5L8 10l3.5-3.5M3 13h10"/></svg>';

/* ── Toasts ──────────────────────────────────────────────────────────────── */

let toastRoot = null;

function toastContainer() {
  if (!toastRoot) toastRoot = document.getElementById("toasts");
  return toastRoot;
}

/**
 * Shows a transient message in the single app-wide live region.
 * `kind` is "info" | "ok" | "error"; errors persist until dismissed so a
 * failure can't scroll away unnoticed.
 */
export function toast(message, { kind = "info", timeout } = {}) {
  const root = toastContainer();
  if (!root) return () => {};

  const labels = { info: "Notice", ok: "Done", error: "Error" };
  const node = document.createElement("div");
  node.className = "toast" + (kind === "error" ? " toast--error" : "");
  node.setAttribute("role", kind === "error" ? "alert" : "status");
  node.innerHTML = `
    <div>
      <div class="toast__kind">${escapeHtml(labels[kind] || labels.info)}</div>
      <div class="toast__body">${escapeHtml(message)}</div>
    </div>
    <button type="button" class="toast__close" aria-label="Dismiss">${ICON_CROSS}</button>`;

  const dismiss = () => {
    if (!node.isConnected) return;
    node.dataset.leaving = "true";
    setTimeout(() => node.remove(), 200);
  };

  node.querySelector(".toast__close").addEventListener("click", dismiss);
  root.appendChild(node);

  const ms = timeout ?? (kind === "error" ? 0 : 3600);
  if (ms > 0) setTimeout(dismiss, ms);
  return dismiss;
}

export const toastOk = (msg) => toast(msg, { kind: "ok" });
export const toastError = (err) => toast(errorMessage(err), { kind: "error" });

/* ── Button loading ─────────────────────────────────────────────────────── */

/**
 * Single loading contract for every button. Stashes the original label so
 * callers never have to remember and restore it themselves.
 */
export function setLoading(btn, loading, label) {
  if (!btn) return;
  if (loading) {
    if (btn.dataset.idleLabel === undefined) btn.dataset.idleLabel = btn.innerHTML;
    btn.dataset.loading = "true";
    btn.disabled = true;
    btn.setAttribute("aria-busy", "true");
    if (label) btn.textContent = label;
  } else {
    delete btn.dataset.loading;
    btn.disabled = false;
    btn.removeAttribute("aria-busy");
    if (btn.dataset.idleLabel !== undefined) {
      btn.innerHTML = btn.dataset.idleLabel;
      delete btn.dataset.idleLabel;
    }
  }
}

/* ── Copy ────────────────────────────────────────────────────────────────── */

/**
 * Buttons carry the literal value on `data-copy` and one delegated handler
 * reads it back, rather than interpolating a JS string into an onclick
 * attribute (which breaks the moment the value contains a quote).
 */
export function copyButton(text, title = "Copy") {
  if (text === null || text === undefined || text === "") return "";
  return `<button type="button" class="copy-btn" data-copy="${escapeAttr(text)}" title="${escapeAttr(title)}" aria-label="${escapeAttr(title)}">${ICON_COPY}</button>`;
}

export async function copyText(text, btn) {
  if (text === null || text === undefined) return false;
  try {
    await navigator.clipboard.writeText(String(text));
    if (btn) {
      btn.dataset.copied = "true";
      btn.innerHTML = ICON_CHECK;
      setTimeout(() => {
        delete btn.dataset.copied;
        btn.innerHTML = ICON_COPY;
      }, 1400);
    }
    return true;
  } catch {
    toastError("Clipboard write was blocked by the browser.");
    return false;
  }
}

function initCopyDelegate() {
  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".copy-btn[data-copy]");
    if (!btn) return;
    // Keep copy clicks inside <summary> from toggling the config fold.
    e.preventDefault();
    e.stopPropagation();
    copyText(btn.getAttribute("data-copy"), btn);
  });
}

/* ── Markup helpers ─────────────────────────────────────────────────────── */

export function emptyState(label, text) {
  return `<div class="empty">
    <div class="empty__label">${escapeHtml(label)}</div>
    <div class="empty__text">${escapeHtml(text)}</div>
  </div>`;
}

export function hint(text) {
  return `<div class="hint">${escapeHtml(text)}</div>`;
}

export function badge(text, kind = "off") {
  return `<span class="badge badge--${kind}">${escapeHtml(text)}</span>`;
}

/** Status badge for an upstream enable/disable string. */
export function statusBadge(status) {
  if (!status) return "";
  const on = String(status).toLowerCase() === "enable";
  return badge(status, on ? "on" : "off");
}

/* ── Dialogs ─────────────────────────────────────────────────────────────── */

let dialogEl = null;
let dialogCard = null;
let lastFocused = null;
let activeClose = null;

function dialogNodes() {
  if (!dialogEl) {
    dialogEl = document.getElementById("dialog");
    dialogCard = dialogEl?.querySelector(".dialog__card") || null;
  }
  return { dialogEl, dialogCard };
}

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

function trapFocus(e) {
  if (e.key !== "Tab" || !dialogCard) return;
  const items = Array.from(dialogCard.querySelectorAll(FOCUSABLE)).filter(
    (el) => el.offsetParent !== null,
  );
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  if (e.shiftKey && document.activeElement === first) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && document.activeElement === last) {
    e.preventDefault();
    first.focus();
  }
}

/**
 * Opens the single dialog element with the given markup and returns a close
 * function. Focus is trapped inside the card and restored on close.
 */
export function showDialog(html, { wide = false, onClose } = {}) {
  const { dialogEl: overlay, dialogCard: card } = dialogNodes();
  if (!overlay || !card) return () => {};

  if (activeClose) activeClose();

  lastFocused = document.activeElement;
  card.classList.toggle("dialog__card--wide", !!wide);
  card.innerHTML = html;
  overlay.dataset.open = "true";

  const close = () => {
    if (overlay.dataset.open !== "true") return;
    delete overlay.dataset.open;
    card.innerHTML = "";
    document.removeEventListener("keydown", onKeydown, true);
    overlay.removeEventListener("mousedown", onBackdrop);
    activeClose = null;
    if (lastFocused && lastFocused.isConnected) lastFocused.focus();
    if (onClose) onClose();
  };

  function onKeydown(e) {
    if (e.key === "Escape") {
      e.preventDefault();
      close();
      return;
    }
    trapFocus(e);
  }

  function onBackdrop(e) {
    if (e.target === overlay) close();
  }

  document.addEventListener("keydown", onKeydown, true);
  overlay.addEventListener("mousedown", onBackdrop);
  activeClose = close;

  const focusTarget =
    card.querySelector("[data-autofocus]") || card.querySelector(FOCUSABLE);
  if (focusTarget) focusTarget.focus();

  return close;
}

/**
 * Replaces the native confirm(). Resolves true when confirmed, false on
 * cancel, Escape, or backdrop click.
 */
export function confirmDialog({
  title,
  body = "",
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  danger = false,
} = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };

    const close = showDialog(
      `<div role="alertdialog" aria-modal="true" aria-labelledby="dialogTitle">
        <div class="dialog__kind">${danger ? "Destructive" : "Confirm"}</div>
        <h2 class="dialog__title" id="dialogTitle">${escapeHtml(title)}</h2>
        ${body ? `<p class="dialog__body">${escapeHtml(body)}</p>` : ""}
        <div class="dialog__actions">
          <button type="button" class="btn btn--ghost" data-act="cancel">${escapeHtml(cancelLabel)}</button>
          <button type="button" class="btn ${danger ? "btn--danger" : ""}" data-act="ok" data-autofocus>${escapeHtml(confirmLabel)}</button>
        </div>
      </div>`,
      { onClose: () => finish(false) },
    );

    const { dialogCard: card } = dialogNodes();
    card.querySelector('[data-act="cancel"]').addEventListener("click", () => {
      finish(false);
      close();
    });
    card.querySelector('[data-act="ok"]').addEventListener("click", () => {
      finish(true);
      close();
    });
  });
}

/**
 * Single-input dialog. Resolves the trimmed string, or null if dismissed.
 */
export function promptDialog({
  title,
  body = "",
  label = "Value",
  value = "",
  placeholder = "",
  maxLength = 24,
  confirmLabel = "Confirm",
  hintText = "",
} = {}) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (v) => {
      if (settled) return;
      settled = true;
      resolve(v);
    };

    const close = showDialog(
      `<div role="dialog" aria-modal="true" aria-labelledby="dialogTitle">
        <div class="dialog__kind">Input required</div>
        <h2 class="dialog__title" id="dialogTitle">${escapeHtml(title)}</h2>
        ${body ? `<p class="dialog__body">${body}</p>` : ""}
        <div class="field dialog__field">
          <label for="dialogInput">${escapeHtml(label)}</label>
          <input type="text" id="dialogInput" maxlength="${Number(maxLength)}"
                 value="${escapeAttr(value)}" placeholder="${escapeAttr(placeholder)}"
                 autocomplete="off" spellcheck="false" data-autofocus />
          <div class="field__hint"><span data-count>0</span> / ${Number(maxLength)}${hintText ? ` · ${escapeHtml(hintText)}` : ""}</div>
        </div>
        <div class="dialog__actions">
          <button type="button" class="btn btn--ghost" data-act="cancel">Cancel</button>
          <button type="button" class="btn" data-act="ok">${escapeHtml(confirmLabel)}</button>
        </div>
      </div>`,
      { onClose: () => finish(null) },
    );

    const { dialogCard: card } = dialogNodes();
    const input = card.querySelector("#dialogInput");
    const count = card.querySelector("[data-count]");
    const okBtn = card.querySelector('[data-act="ok"]');

    const sync = () => {
      count.textContent = String(input.value.length);
      okBtn.disabled = input.value.trim().length === 0;
    };
    input.addEventListener("input", sync);
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && input.value.trim()) {
        e.preventDefault();
        finish(input.value.trim());
        close();
      }
    });
    sync();
    input.select();

    card.querySelector('[data-act="cancel"]').addEventListener("click", () => {
      finish(null);
      close();
    });
    okBtn.addEventListener("click", () => {
      if (!input.value.trim()) return;
      finish(input.value.trim());
      close();
    });
  });
}

export function initUi() {
  initCopyDelegate();
}
