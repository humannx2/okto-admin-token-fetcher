/**
 * Backdrop lifecycle.
 *
 * The gradient itself is pure CSS — see css/backdrop.css. This module only
 * suspends it, because an animation running behind a hidden tab is pure cost.
 * Everything else about the backdrop is declarative on purpose: the router
 * never touches it, so tool switches cost nothing.
 */

import { $ } from "./dom.js";

export function initBackdrop() {
  const root = $("#backdrop");
  if (!root) return;

  const sync = () => {
    root.dataset.anim = document.hidden ? "paused" : "running";
  };

  document.addEventListener("visibilitychange", sync);
  sync();
}
