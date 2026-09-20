/**
 * The app shell: header, cookie affordance, UI theme switch, sidebar index,
 * recent-lookups list, and the editorial index landing view.
 *
 * The sidebar is a flat grouped list where every tool is always visible. The
 * old Alpha submenu collapsed the whole tool list on entry and dumped you back
 * on Token Lookup on exit, which made the app feel like it had lost your
 * place.
 */

import { $, escapeAttr, escapeHtml } from "./dom.js";
import { GROUPS, INDEX_ROUTE, TOOLS, toolsInGroup } from "./routes.js";
import {
  clearHistory,
  getCookie,
  getHistory,
  getTheme,
  hasCookie,
  isCookieValid,
  onCookieChange,
  setCookie,
  setTheme,
} from "./store.js";
import { showDialog, toastOk } from "./ui.js";
import { navigate } from "./router.js";

/* ── UI theme ────────────────────────────────────────────────────────────── */

function applyTheme(theme) {
  document.documentElement.setAttribute("data-ui", theme);
  const toggle = $("#uiToggle");
  if (toggle) {
    toggle.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    const label = toggle.querySelector("[data-theme-label]");
    if (label) label.textContent = theme === "dark" ? "Dark" : "Light";
  }
}

function initTheme() {
  applyTheme(getTheme());

  $("#uiToggle")?.addEventListener("click", () => {
    const next =
      document.documentElement.getAttribute("data-ui") === "dark" ? "light" : "dark";
    applyTheme(next);
    setTheme(next);
  });
}

/* ── Session cookie ─────────────────────────────────────────────────────── */

function renderCookieState() {
  const btn = $("#cookieState");
  if (!btn) return;
  const value = getCookie();
  const label = btn.querySelector("[data-cookie-label]");

  let state = "empty";
  let text = "No cookie";
  if (isCookieValid(value)) {
    state = "set";
    text = "Cookie set";
  } else if (value.length > 0) {
    state = "invalid";
    text = "Cookie too short";
  }
  btn.dataset.state = state;
  if (label) label.textContent = text;
  btn.setAttribute(
    "title",
    state === "set" ? "Session cookie is set — click to replace" : "Click to paste your okto-admin session cookie",
  );
}

function openCookieDialog() {
  const close = showDialog(
    `<div role="dialog" aria-modal="true" aria-labelledby="dialogTitle">
      <div class="dialog__kind">Authentication</div>
      <h2 class="dialog__title" id="dialogTitle">Session cookie</h2>
      <p class="dialog__body">
        Paste the value of your <strong>okto-admin</strong> session cookie. It is kept in this
        tab only and is cleared when the tab closes. Every upstream request is made on your behalf.
      </p>
      <div class="field dialog__field">
        <label for="cookieInput">Cookie value</label>
        <textarea id="cookieInput" rows="5" placeholder="Paste okto-admin cookie value here…"
                  autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"
                  data-autofocus></textarea>
        <div class="field__hint" data-cookie-hint>Nothing pasted yet.</div>
      </div>
      <div class="dialog__actions">
        <button type="button" class="btn btn--danger" data-act="clear">Clear</button>
        <span class="spacer"></span>
        <button type="button" class="btn btn--ghost" data-act="cancel">Cancel</button>
        <button type="button" class="btn" data-act="save">Save</button>
      </div>
    </div>`,
  );

  const card = $("#dialog .dialog__card");
  const input = card.querySelector("#cookieInput");
  const hintEl = card.querySelector("[data-cookie-hint]");
  const saveBtn = card.querySelector('[data-act="save"]');

  input.value = getCookie();

  const sync = () => {
    const v = input.value.trim();
    if (!v) {
      hintEl.textContent = "Nothing pasted yet.";
      hintEl.className = "field__hint";
    } else if (!isCookieValid(v)) {
      hintEl.textContent = `Looks too short (${v.length} characters). Expected a long session value.`;
      hintEl.className = "field__hint field__hint--bad";
    } else {
      hintEl.textContent = `${v.length} characters — looks like a session value.`;
      hintEl.className = "field__hint field__hint--ok";
    }
    saveBtn.disabled = !isCookieValid(v);
  };
  input.addEventListener("input", sync);
  sync();

  card.querySelector('[data-act="cancel"]').addEventListener("click", close);
  card.querySelector('[data-act="clear"]').addEventListener("click", () => {
    setCookie("");
    close();
    toastOk("Session cookie cleared.");
  });
  saveBtn.addEventListener("click", () => {
    setCookie(input.value.trim());
    close();
    toastOk("Session cookie saved for this tab.");
  });
}

function initCookie() {
  $("#cookieState")?.addEventListener("click", openCookieDialog);
  onCookieChange(renderCookieState);
  renderCookieState();
}

/* ── Sidebar nav ─────────────────────────────────────────────────────────── */

function renderNav() {
  const root = $("#nav");
  if (!root) return;
  root.innerHTML = GROUPS.map((group) => {
    const items = toolsInGroup(group.id);
    if (!items.length) return "";
    return `<div class="sidebar__section">
      <span class="sidebar__label">${escapeHtml(group.label)}</span>
      <nav class="nav" aria-label="${escapeAttr(group.label)}">
        ${items
          .map(
            (tool) => `<a class="nav__item" href="#/${tool.id}" data-route="${escapeAttr(tool.id)}">
              <span class="nav__num">${tool.order}</span>
              <span>${escapeHtml(tool.title)}</span>
            </a>`,
          )
          .join("")}
      </nav>
    </div>`;
  }).join("");
}

/* ── Recent lookups ─────────────────────────────────────────────────────── */

let onHistoryPick = null;

export function setHistoryHandler(fn) {
  onHistoryPick = fn;
}

export function renderHistory() {
  const list = $("#historyList");
  const clear = $("#historyClear");
  if (!list) return;

  const items = getHistory();
  if (clear) clear.hidden = items.length === 0;

  if (!items.length) {
    list.innerHTML = `<p class="history__empty">No lookups yet.</p>`;
    return;
  }

  list.innerHTML = items
    .map((h) => {
      const primary = h.name || h.short;
      const secondary = h.name
        ? h.symbol && h.symbol !== h.name
          ? `${h.symbol} · ${h.short}`
          : h.short
        : "";
      return `<button type="button" class="history__item" data-address="${escapeAttr(h.address)}"
                title="${escapeAttr(h.address)}">
        <span class="history__name">
          ${escapeHtml(primary)}
          ${secondary ? `<span class="history__sub">${escapeHtml(secondary)}</span>` : ""}
        </span>
        <span class="history__time">${escapeHtml(h.time)}</span>
      </button>`;
    })
    .join("");
}

function initHistory() {
  $("#historyList")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".history__item");
    if (!btn || !onHistoryPick) return;
    onHistoryPick(btn.dataset.address);
  });

  $("#historyClear")?.addEventListener("click", (e) => {
    e.preventDefault();
    clearHistory();
    renderHistory();
  });
}

/* ── Index view ──────────────────────────────────────────────────────────── */

/**
 * The overview grid, built like the reference's preset gallery: a gradient
 * thumbnail over a title, a one-line description, and the tool's tags as
 * chips. Each card draws a different gradient (`data-thumb`, 1-8) so the grid
 * reads as a set of distinct objects rather than eight identical rows.
 */
function renderIndexView() {
  const list = $("#indexList");
  if (!list) return;

  const THUMBS = 8;

  list.innerHTML = TOOLS.map((tool, i) => {
    const chips = tool.tag
      .split("·")
      .map((t) => t.trim())
      .filter(Boolean)
      .map((t) => `<span class="chip">${escapeHtml(t)}</span>`)
      .join("");

    return `<a class="tool-card" href="#/${tool.id}" data-route="${escapeAttr(tool.id)}">
      <span class="tool-card__thumb" data-thumb="${(i % THUMBS) + 1}" aria-hidden="true">
        <span class="tool-card__num">${tool.order}</span>
      </span>
      <span class="tool-card__body">
        <span class="tool-card__title">${escapeHtml(tool.title)}</span>
        <span class="tool-card__desc">${escapeHtml(tool.desc)}</span>
        <span class="tool-card__chips">${chips}</span>
      </span>
    </a>`;
  }).join("");
}

/* ── Mobile drawer ──────────────────────────────────────────────────────── */

function initDrawer() {
  const sidebar = $("#sidebar");
  const toggle = $("#sidebarToggle");
  if (!sidebar || !toggle) return;

  const setOpen = (open) => {
    sidebar.dataset.open = open ? "true" : "false";
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
  };

  toggle.addEventListener("click", () => {
    setOpen(sidebar.dataset.open !== "true");
  });

  // Any navigation closes the drawer so the panel isn't hidden behind it.
  sidebar.addEventListener("click", (e) => {
    if (e.target.closest("a[href^='#/']")) setOpen(false);
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && sidebar.dataset.open === "true") setOpen(false);
  });
}

/* ── Command shortcut ───────────────────────────────────────────────────── */

function initShortcuts() {
  document.addEventListener("keydown", (e) => {
    // Cmd/Ctrl+K jumps to the index, which is the fastest route to any tool.
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      navigate(INDEX_ROUTE);
    }
  });
}

export function initShell() {
  const badge = $("#envBadge");
  if (badge) badge.textContent = window.location.host || "local";

  initTheme();
  initCookie();
  renderNav();
  renderIndexView();
  renderHistory();
  initHistory();
  initDrawer();
  initShortcuts();
}

export { hasCookie };
