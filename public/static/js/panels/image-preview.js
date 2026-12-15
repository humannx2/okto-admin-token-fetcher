/**
 * SDUI preview-image viewer.
 *
 * Renders in-app rather than in a `window.open` popup. The old popup wrote a
 * whole standalone document into a new tab, which simply failed whenever the
 * browser blocked popups — and blocked popups are the default for a page that
 * opens one without a direct link click.
 */

import { escapeAttr, escapeHtml, plural } from "../dom.js";
import { copyButton, showDialog } from "../ui.js";

/** Flattens every widget's preview_images across a screen's slots, deduped by URL. */
export function collectScreenImages(detail) {
  const out = [];
  const seen = new Set();
  (detail?.slots || []).forEach((slot) => {
    (slot.targeting || []).forEach((t) => {
      const imgs = t.widget?.preview_images;
      if (!Array.isArray(imgs)) return;
      imgs.forEach((img) => {
        if (img && img.raw && !seen.has(img.raw)) {
          seen.add(img.raw);
          out.push(img);
        }
      });
    });
  });
  return out;
}

function urlLine(url) {
  return `<div class="preview-url"><code>${escapeHtml(url)}</code>${copyButton(url, "Copy URL")}</div>`;
}

function imgWrap(url) {
  return `<div class="preview-imgwrap">
    <img src="${escapeAttr(url)}" loading="lazy" alt="" data-preview-img />
  </div>`;
}

function section(title, sub, count, inner) {
  return `<section class="preview-section">
    <h3 class="preview-section__head">
      <span>${escapeHtml(title)}</span>
      ${sub ? `<span>${escapeHtml(sub)}</span>` : ""}
      <span class="count">${count}</span>
    </h3>
    ${inner}
  </section>`;
}

export function openImagePreview(imgs, label, metaId) {
  if (!Array.isArray(imgs) || !imgs.length) return;

  const direct = imgs.filter((i) => !i.themed && i.resolvable);
  const themed = imgs.filter((i) => i.themed && i.resolvable);
  const unresolved = imgs.filter((i) => !i.resolvable);

  const directHtml = direct.length
    ? section(
        "Direct images",
        "",
        direct.length,
        `<div class="preview-grid">
          ${direct
            .map((i) => {
              const url = i.variants[0].url;
              return `<div class="preview-card">${imgWrap(url)}${urlLine(url)}</div>`;
            })
            .join("")}
        </div>`,
      )
    : "";

  const themedHtml = themed.length
    ? section(
        "Themed images",
        "light / dark",
        themed.length,
        themed
          .map((i) => {
            const light = i.variants.find((v) => v.theme === "light") || i.variants[0];
            const dark =
              i.variants.find((v) => v.theme === "dark") || i.variants[1] || i.variants[0];
            return `<div class="preview-card">
              ${urlLine(i.raw)}
              <div class="preview-pair">
                <div class="preview-pane preview-pane--light">
                  <span class="preview-pane__tag">light_defi_sdk_dcx</span>
                  ${imgWrap(light.url)}${urlLine(light.url)}
                </div>
                <div class="preview-pane preview-pane--dark">
                  <span class="preview-pane__tag">dark_defi_sdk_dcx</span>
                  ${imgWrap(dark.url)}${urlLine(dark.url)}
                </div>
              </div>
            </div>`;
          })
          .join(""),
      )
    : "";

  const unresolvedHtml = unresolved.length
    ? section(
        "Unresolved",
        "contain a placeholder we do not resolve",
        unresolved.length,
        `<div class="preview-grid">
          ${unresolved.map((i) => `<div class="preview-card">${urlLine(i.raw)}</div>`).join("")}
        </div>`,
      )
    : "";

  const close = showDialog(
    `<div role="dialog" aria-modal="true" aria-labelledby="dialogTitle">
      <div class="dialog__kind">Preview</div>
      <h2 class="dialog__title" id="dialogTitle">${escapeHtml(label)}</h2>
      <p class="preview-meta">${escapeHtml(metaId)} · ${plural(imgs.length, "image")}</p>
      ${directHtml}${themedHtml}${unresolvedHtml}
      <div class="dialog__actions">
        <button type="button" class="btn" data-act="close" data-autofocus>Close</button>
      </div>
    </div>`,
    { wide: true },
  );

  const card = document.querySelector("#dialog .dialog__card");

  // Broken assets are common while a screen is mid-authoring; mark the frame
  // instead of leaving a silent blank box.
  card.querySelectorAll("[data-preview-img]").forEach((img) => {
    img.addEventListener("error", () => img.closest(".preview-imgwrap")?.classList.add("err"));
  });

  card.querySelector('[data-act="close"]').addEventListener("click", close);
}
