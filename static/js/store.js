/**
 * Client-side persistence.
 *
 * The session cookie lives in sessionStorage rather than memory (so a reload
 * doesn't cost a re-paste) but deliberately not in localStorage: it is a live
 * credential for the Okto admin, and sessionStorage drops it when the tab
 * closes instead of leaving it on disk indefinitely.
 */

const COOKIE_KEY = "okto-admin-tool.session-cookie.v1";
const HISTORY_KEY = "okto-token-fetcher.recent-searches.v2";
const ROUTE_KEY = "okto-admin-tool.last-route.v1";
const THEME_KEY = "okto-admin-tool.ui-theme.v1";

const HISTORY_LIMIT = 10;

/** Storage can throw in private mode or when quota is exhausted. */
function safeGet(store, key) {
  try {
    return store.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(store, key, value) {
  try {
    store.setItem(key, value);
  } catch {
    /* Ignore — the app still works for the current session. */
  }
}

function safeRemove(store, key) {
  try {
    store.removeItem(key);
  } catch {
    /* Ignore. */
  }
}

/* ── Session cookie ──────────────────────────────────────────────────────── */

let cookieValue = safeGet(sessionStorage, COOKIE_KEY) || "";
const cookieListeners = new Set();

export function isCookieValid(val) {
  return typeof val === "string" && val.trim().length > 20;
}

export function getCookie() {
  return cookieValue.trim();
}

export function hasCookie() {
  return isCookieValid(cookieValue);
}

export function setCookie(val) {
  cookieValue = typeof val === "string" ? val : "";
  if (cookieValue.trim()) safeSet(sessionStorage, COOKIE_KEY, cookieValue);
  else safeRemove(sessionStorage, COOKIE_KEY);
  cookieListeners.forEach((fn) => fn(cookieValue));
}

export function onCookieChange(fn) {
  cookieListeners.add(fn);
  return () => cookieListeners.delete(fn);
}

/* ── Recent lookups ─────────────────────────────────────────────────────── */

function loadHistory() {
  const raw = safeGet(localStorage, HISTORY_KEY);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    // Shape-check defensively so one bad entry can't break the sidebar.
    return parsed
      .filter((h) => h && typeof h.address === "string" && h.address.trim())
      .slice(0, HISTORY_LIMIT);
  } catch {
    return [];
  }
}

let history = loadHistory();

export function getHistory() {
  return history;
}

export function pushHistory(address, results) {
  const now = new Date();
  const first = Array.isArray(results) && results.length ? results[0] : null;
  const entry = {
    address,
    short: address.slice(0, 8) + "…" + address.slice(-6),
    time: now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    ts: now.getTime(),
    count: Array.isArray(results) ? results.length : 0,
    name: first?.name || null,
    symbol: first?.symbol || null,
  };
  // Drop any earlier entry for the same address so re-lookups bubble to top.
  history = history.filter((h) => h.address !== address);
  history.unshift(entry);
  if (history.length > HISTORY_LIMIT) history.length = HISTORY_LIMIT;
  safeSet(localStorage, HISTORY_KEY, JSON.stringify(history));
  return history;
}

export function clearHistory() {
  history = [];
  safeRemove(localStorage, HISTORY_KEY);
  return history;
}

/* ── Route + theme ──────────────────────────────────────────────────────── */

export function getLastRoute() {
  return safeGet(localStorage, ROUTE_KEY) || "";
}

export function setLastRoute(route) {
  safeSet(localStorage, ROUTE_KEY, route);
}

/**
 * Dark is the default rather than a mirror of prefers-color-scheme: the
 * gradient-and-grain backdrop is designed against black, and light is the
 * opt-out.
 */
export function getTheme() {
  const stored = safeGet(localStorage, THEME_KEY);
  return stored === "light" || stored === "dark" ? stored : "dark";
}

export function setTheme(theme) {
  safeSet(localStorage, THEME_KEY, theme);
}
