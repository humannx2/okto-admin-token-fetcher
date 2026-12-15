/**
 * Scroll reveals, matching the reference's section entrance: every block
 * starts at `opacity: 0; translateY(24px)` and settles when it first comes
 * into view.
 *
 * Panels are display:none while inactive, so an observed element inside a
 * hidden panel simply reports as not intersecting; it settles the moment the
 * router activates its panel. That is exactly the behaviour we want, and it
 * means the router needs to know nothing about this module.
 */

import { $$ } from "./dom.js";

/* Block-level children of a panel, plus the overview cards, which stagger
   individually the way the reference's gallery does. */
const TARGETS = [
  ".panel > .hero",
  ".panel > .panel__head",
  ".panel > .card",
  ".panel > .results",
  ".panel > .browser",
  ".tool-card",
].join(", ");

const STAGGER_MS = 60;
const MAX_STAGGER = 8;

let observer = null;

function scanReveals() {
  $$(TARGETS).forEach((el) => {
    el.dataset.reveal = "pending";
    observer.observe(el);
  });
}

export function initReveal() {
  // Reduced motion opts out entirely rather than shortening the animation:
  // content simply starts settled, with no class ever applied.
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  if (!("IntersectionObserver" in window)) return;

  observer = new IntersectionObserver(
    (entries) => {
      // Stagger by position among the batch that crossed together, so a grid
      // cascades instead of popping in as one block.
      entries
        .filter((entry) => entry.isIntersecting)
        .forEach((entry, i) => {
          const el = entry.target;
          el.style.setProperty(
            "--reveal-delay",
            `${Math.min(i, MAX_STAGGER) * STAGGER_MS}ms`,
          );
          el.dataset.reveal = "in";
          observer.unobserve(el);
        });
    },
    // Fire slightly before the element is fully on screen, and treat anything
    // 10% visible as revealed so tall cards don't wait for their own bottom.
    { rootMargin: "0px 0px -8% 0px", threshold: 0.1 },
  );

  scanReveals();
}
