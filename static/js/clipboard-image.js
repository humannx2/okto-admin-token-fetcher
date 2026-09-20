/**
 * Copying real image bytes to the clipboard.
 *
 * Three details make this work where the obvious implementation fails:
 *
 *  1. Token logos are fetched through the local /api/proxy-image endpoint.
 *     DEX Screener's CDN doesn't send `Access-Control-Allow-Origin: *` on raw
 *     images, so a direct cross-origin fetch().blob() fails.
 *  2. Whatever the upstream returned is canvas-re-encoded into a real PNG.
 *     DEX Screener often ignores `format=png` and returns JPEG, and Chrome's
 *     ClipboardItem rejects MIME/byte mismatches — you cannot relabel JPEG
 *     bytes as "image/png".
 *  3. A *Promise<Blob>* is passed into ClipboardItem rather than an awaited
 *     blob. Chrome enforces a strict user-gesture window around
 *     navigator.clipboard.write, and any await before the ClipboardItem is
 *     constructed risks tripping it.
 */

import { ICON_CHECK, ICON_COPY, ICON_CROSS } from "./ui.js";

/** Flashes the hover overlay on any element carrying an `.avatar-overlay`. */
export function flashOverlay(el, state) {
  const overlay = el?.querySelector(".avatar-overlay");
  if (!overlay) return;
  if (state === "copied") {
    overlay.innerHTML = ICON_CHECK;
    el.classList.add("copied");
  } else {
    overlay.innerHTML = ICON_CROSS;
    el.classList.add("copy-error");
  }
  setTimeout(() => {
    el.classList.remove("copied", "copy-error");
    overlay.innerHTML = ICON_COPY;
  }, 1500);
}

/**
 * Decodes any image blob into a real PNG blob via a canvas re-encode. Safe
 * here because the source is same-origin, so the canvas is not tainted.
 */
async function blobToPng(srcBlob) {
  const url = URL.createObjectURL(srcBlob);
  try {
    const img = await new Promise((resolve, reject) => {
      const i = new Image();
      i.onload = () => resolve(i);
      i.onerror = reject;
      i.src = url;
    });
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth || 256;
    canvas.height = img.naturalHeight || 256;
    canvas.getContext("2d").drawImage(img, 0, 0);
    return await new Promise((resolve, reject) => {
      canvas.toBlob(
        (b) => (b ? resolve(b) : reject(new Error("toBlob failed"))),
        "image/png",
      );
    });
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function writePng(fetchUrl, fallbackText, el) {
  try {
    if (!navigator.clipboard || !window.ClipboardItem) {
      throw new Error("Clipboard image API unavailable");
    }
    const pngBlobPromise = fetch(fetchUrl, { cache: "force-cache" })
      .then((r) => {
        if (!r.ok) throw new Error(`fetch ${r.status}`);
        return r.blob();
      })
      .then(blobToPng);

    await navigator.clipboard.write([new ClipboardItem({ "image/png": pngBlobPromise })]);
    flashOverlay(el, "copied");
  } catch {
    // Best-effort fallback: at least put the URL on the clipboard so the
    // operator can paste-and-fetch elsewhere.
    try {
      await navigator.clipboard.writeText(fallbackText);
      flashOverlay(el, "copied");
    } catch {
      flashOverlay(el, "error");
    }
  }
}

/** Copies a remote token logo, routed through the same-origin image proxy. */
export function copyRemoteImage(url, el) {
  return writePng(`/api/proxy-image?url=${encodeURIComponent(url)}`, url, el);
}

/** Copies a same-origin render (e.g. /api/render-banner) with no proxy hop. */
export function copyLocalImage(url, el) {
  return writePng(url, new URL(url, location.origin).toString(), el);
}
