/**
 * Banner generation for a token card.
 *
 * Opt-in per card: /api/render-banner costs a logo fetch plus a Pillow
 * composite, which is fine on demand and wasteful for every lookup.
 */

import { downloadBlob, escapeAttr, escapeHtml } from "../dom.js";
import { ICON_COPY, ICON_CROSS, ICON_DOWNLOAD, setLoading, promptDialog, toastError } from "../ui.js";
import { copyLocalImage } from "../clipboard-image.js";
import { fetchTokenLogo } from "./dexscreener.js";

/**
 * Mirrors the backend symbol sanitiser (`[^A-Za-z0-9._\-]` stripped) so we can
 * tell before calling the API whether a symbol survives cleanup or gets
 * stripped to nothing.
 */
function sanitizeSymbolLikeBackend(s) {
  return (s || "").replace(/[^A-Za-z0-9._\-]/g, "").slice(0, 16).toUpperCase();
}

function bannerUrl(theme, address, symParam, nameParam, copyParam, logoParam, cacheBuster) {
  return (
    `/api/render-banner?theme=${theme}&address=${encodeURIComponent(address)}` +
    `${symParam}${nameParam}${copyParam}${logoParam}${cacheBuster}`
  );
}

/**
 * Saves a same-origin PNG to disk. `cache: "default"` because the banner
 * endpoint sends `Cache-Control: no-store`, so force-cache would never hit.
 */
async function downloadBannerPng(url, filename, btnEl) {
  const safeName = filename.replace(/[^A-Za-z0-9._-]+/g, "_");
  const prev = btnEl ? btnEl.innerHTML : "";
  try {
    const r = await fetch(url, { cache: "default" });
    if (!r.ok) throw new Error(`render ${r.status}`);
    const raw = await r.blob();
    // Coerce the type explicitly so the file saves as PNG even on browsers
    // that hand back an empty blob type.
    const blob = raw.type === "image/png" ? raw : new Blob([raw], { type: "image/png" });
    downloadBlob(blob, "image/png", safeName);

    if (btnEl) {
      btnEl.classList.add("downloaded");
      btnEl.innerHTML = ICON_DOWNLOAD;
      setTimeout(() => {
        btnEl.classList.remove("downloaded");
        btnEl.innerHTML = prev;
      }, 1500);
    }
  } catch (err) {
    toastError(`Banner download failed: ${err?.message || err}`);
    if (btnEl) {
      btnEl.innerHTML = ICON_CROSS;
      setTimeout(() => {
        btnEl.innerHTML = prev;
      }, 2000);
    }
  }
}

/**
 * Builds the "generate banners" affordance for one token card: a copy-override
 * field plus the CTA. On success the whole block is replaced by the rendered
 * light and dark tiles.
 */
export function attachBannerGenerator(card, token) {
  if (!token.address) return;

  const slot = document.createElement("div");
  slot.className = "banner-generate";

  // Hard cap shared with the backend: the headline budget is 28 characters,
  // of which the identifier eats len(id) and the rest is copy budget.
  const headlineId =
    (token.symbol || "").trim().toUpperCase() ||
    (token.name || "").trim().slice(0, 24) ||
    "";
  const maxCopy = Math.max(0, 28 - headlineId.length);

  slot.innerHTML = `
    <div class="banner-copy-row">
      <input type="text" class="banner-copy-input" maxlength="${maxCopy}"
             aria-label="Banner copy"
             placeholder="Banner copy (optional — defaults to “Trending on DEX”)" />
      <span class="banner-copy-count">0 / ${maxCopy}</span>
    </div>
    <button type="button" class="btn btn--ghost">${ICON_COPY}<span>Generate banners · light + dark</span></button>`;

  const input = slot.querySelector(".banner-copy-input");
  const count = slot.querySelector(".banner-copy-count");
  const btn = slot.querySelector("button");

  input.addEventListener("input", () => {
    const n = input.value.length;
    count.textContent = `${n} / ${maxCopy}`;
    count.classList.toggle("over", n > maxCopy);
  });

  btn.addEventListener("click", () =>
    generateBanners(token.address, token.symbol || "", token.name || "", input.value.trim(), slot, btn),
  );

  card.appendChild(slot);
}

async function generateBanners(address, symbol, name, copy, slot, btn) {
  // If the reported symbol is non-empty but the backend would strip it to
  // nothing (e.g. DEX Screener returning non-Latin script), ask the operator
  // for a name rather than silently falling back to a possibly equally
  // unusable human name. Symbols that survive cleanup skip the prompt.
  const rawSym = (symbol || "").trim();
  const needsPrompt = rawSym.length > 0 && sanitizeSymbolLikeBackend(rawSym).length === 0;

  let effectiveSymbol = symbol;
  let effectiveName = name;

  if (needsPrompt) {
    const chosen = await promptDialog({
      title: "Name this banner",
      body: `The reported ticker <strong>${escapeHtml(rawSym)}</strong> contains characters the banner renderer cannot draw. Enter the name to print instead.`,
      label: "Banner name",
      value: name || "",
      placeholder: "e.g. CHUBBY",
      maxLength: 24,
      confirmLabel: "Generate",
      hintText: "letters, digits, dot, dash",
    });
    // Cancelled — leave the CTA untouched so they can retry or walk away.
    if (chosen === null) return;
    // Clear the symbol so the backend's symbol > name priority picks the
    // override instead of re-resolving the unusable ticker.
    effectiveSymbol = "";
    effectiveName = chosen;
  }

  setLoading(btn, true, "Generating banners…");

  // Resolve the logo in the browser first: api.dexscreener.com often times out
  // from the Flask host behind a corp proxy while the browser reaches it fine.
  // The server then only has to fetch image bytes from the URL we pass.
  const logoUrl = await fetchTokenLogo(address);
  if (!logoUrl) {
    setLoading(btn, false);
    toastError("No DEX Screener logo for this token, so there is nothing to composite.");
    return;
  }

  const symParam = effectiveSymbol ? `&symbol=${encodeURIComponent(effectiveSymbol)}` : "";
  const nameParam = effectiveName ? `&name=${encodeURIComponent(effectiveName)}` : "";
  const copyParam = copy ? `&copy=${encodeURIComponent(copy)}` : "";
  const logoParam = `&logo_url=${encodeURIComponent(logoUrl)}`;
  // Per-click cache buster so each press renders fresh — without it a stale
  // browser cache silently serves the previous session's PNG.
  const cacheBuster = `&t=${Date.now()}`;

  const themes = ["light", "dark"];
  const urlFor = (theme) =>
    bannerUrl(theme, address, symParam, nameParam, copyParam, logoParam, cacheBuster);

  // Probe the first render so a failure surfaces before the CTA is replaced.
  // The <img> below reuses the same cache-busted URL, so the browser cache
  // satisfies it without a second server-side composite.
  try {
    const probe = await fetch(urlFor(themes[0]), { cache: "no-store" });
    if (!probe.ok) {
      let detail = "";
      try {
        const body = await probe.json();
        detail = body?.error ? `: ${body.error}` : "";
      } catch {
        /* non-JSON error body */
      }
      setLoading(btn, false);
      toastError(
        probe.status === 404
          ? "No DEX Screener logo for this token."
          : `Banner render failed (${probe.status}${detail}).`,
      );
      return;
    }
  } catch {
    setLoading(btn, false);
    toastError("Network error while rendering the banner.");
    return;
  }

  const banners = document.createElement("div");
  banners.className = "token-banners";
  banners.innerHTML = themes
    .map(
      (theme) => `<div class="token-banner" data-theme="${theme}" role="button" tabindex="0"
          title="Click to copy the ${theme} banner">
        <img alt="${escapeAttr(`${theme} banner`)}" referrerpolicy="no-referrer" />
        <div class="avatar-overlay">${ICON_COPY}</div>
        <button class="banner-download" type="button"
                aria-label="Download the ${theme} banner as PNG">${ICON_DOWNLOAD}</button>
      </div>`,
    )
    .join("");
  slot.replaceWith(banners);

  banners.querySelectorAll(".token-banner").forEach((el) => {
    const theme = el.dataset.theme;
    const url = urlFor(theme);
    const img = el.querySelector("img");

    img.onload = () => img.classList.add("loaded");
    img.onerror = () => {
      el.remove();
      if (!banners.querySelector(".token-banner")) banners.remove();
    };
    img.src = url;

    const copyTile = () => copyLocalImage(url, el);
    el.addEventListener("click", copyTile);
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        copyTile();
      }
    });

    const dlBtn = el.querySelector(".banner-download");
    dlBtn.addEventListener("click", (e) => {
      // Don't let the click bubble into the tile's copy-to-clipboard.
      e.stopPropagation();
      // Use the *effective* values so a name override propagates into the
      // filename instead of resurrecting the unusable ticker.
      const fileLabel = effectiveSymbol || effectiveName || "token";
      downloadBannerPng(url, `${fileLabel}-${theme}-banner.png`, dlBtn);
    });
  });
}