/**
 * Hash router.
 *
 * Replaces the old switchPanel() call, which had no URL state at all: panels
 * weren't linkable, the back button did nothing, and per-panel data loading
 * was hardcoded into the switch itself. Panels now register an `onEnter` hook
 * and the router owns navigation.
 */

import { $$ } from "./dom.js";
import { INDEX_ROUTE, TOOLS_BY_ID } from "./routes.js";
import { getLastRoute, setLastRoute } from "./store.js";

const hooks = new Map();
let currentRoute = null;

/** Registers a callback fired every time `route` becomes active. */
export function onEnter(route, fn) {
  const list = hooks.get(route) || [];
  list.push(fn);
  hooks.set(route, list);
}

export function getRoute() {
  return currentRoute;
}

function isKnown(route) {
  return route === INDEX_ROUTE || TOOLS_BY_ID.has(route);
}

function routeFromHash() {
  const raw = (window.location.hash || "").replace(/^#\/?/, "").trim();
  return isKnown(raw) ? raw : null;
}

export function navigate(route, { replace = false } = {}) {
  const target = isKnown(route) ? route : INDEX_ROUTE;
  const hash = `#/${target}`;
  if (window.location.hash === hash) {
    activate(target);
    return;
  }
  if (replace) window.history.replaceState(null, "", hash);
  else window.location.hash = hash;
  // replaceState doesn't fire hashchange, so drive activation directly.
  if (replace) activate(target);
}

function activate(route) {
  const panels = $$(".panel");
  panels.forEach((p) => {
    p.classList.toggle("is-active", p.id === `panel-${route}`);
  });

  $$(".nav__item").forEach((item) => {
    const isCurrent = item.dataset.route === route;
    if (isCurrent) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });

  const tool = TOOLS_BY_ID.get(route);
  document.title = tool
    ? `${tool.title} — Aditya Admin Dashboard`
    : "Aditya Admin Dashboard";

  const changed = currentRoute !== route;
  currentRoute = route;
  setLastRoute(route);

  // Fresh panels start at the top rather than inheriting the last scroll.
  if (changed) window.scrollTo({ top: 0, behavior: "auto" });

  (hooks.get(route) || []).forEach((fn) => {
    try {
      fn();
    } catch (err) {
      console.error(`[router] onEnter(${route}) failed`, err);
    }
  });
}

export function initRouter() {
  window.addEventListener("hashchange", () => {
    activate(routeFromHash() || INDEX_ROUTE);
  });

  // Nav links are real anchors, so the browser handles the hash change; this
  // only needs to cover programmatic route links rendered inside panels.
  document.addEventListener("click", (e) => {
    const link = e.target.closest("[data-route-link]");
    if (!link) return;
    e.preventDefault();
    navigate(link.dataset.routeLink);
  });

  const fromHash = routeFromHash();
  if (fromHash) {
    activate(fromHash);
    return;
  }
  // No hash: resume where the operator left off, defaulting to the index.
  const remembered = getLastRoute();
  navigate(isKnown(remembered) ? remembered : INDEX_ROUTE, { replace: true });
}
