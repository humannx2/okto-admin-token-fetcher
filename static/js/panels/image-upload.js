/**
 * SDUI Image Upload — paired light and dark PNGs under one base name.
 */

import { $, escapeAttr, escapeHtml } from "../dom.js";
import { errorMessage, postForm, requireCookie } from "../api.js";
import { badge, copyButton, emptyState, setLoading, toastError } from "../ui.js";

const BASE_NAME_RE = /^[A-Za-z0-9._\-]{1,80}$/;
const MAX_BYTES = 5 * 1024 * 1024;

const files = { light: null, dark: null };

function normalizeBaseName(raw) {
  let s = (raw || "").trim();
  if (s.toLowerCase().endsWith(".png")) s = s.slice(0, -4);
  return s;
}

/** Returns the valid base name, or null while also updating the hint line. */
function validateBaseName() {
  const hintEl = $("#imgNameHint");
  const input = $("#imgBaseName");
  const norm = normalizeBaseName(input.value);

  if (!norm) {
    hintEl.textContent = "Type a base name to see the resulting filename.";
    hintEl.className = "field__hint";
    input.removeAttribute("aria-invalid");
    return null;
  }
  if (!BASE_NAME_RE.test(norm)) {
    hintEl.textContent = "Use letters, digits, dot, dash, or underscore (max 80 characters).";
    hintEl.className = "field__hint field__hint--bad";
    input.setAttribute("aria-invalid", "true");
    return null;
  }
  hintEl.textContent = `Will upload as ${norm}.png`;
  hintEl.className = "field__hint field__hint--ok";
  input.removeAttribute("aria-invalid");
  return norm;
}

function refresh() {
  const n = (files.light ? 1 : 0) + (files.dark ? 1 : 0);
  const pill = $("#imgFilesCount");
  if (pill) {
    pill.textContent = `${n} / 2 files chosen`;
    pill.classList.toggle("count--strong", n === 2);
  }
  const btn = $("#imgUploadBtn");
  if (btn) btn.disabled = !(validateBaseName() && files.light && files.dark);
}

function renderZone(theme) {
  const pane = $(theme === "light" ? "#imgPaneLight" : "#imgPaneDark");
  if (!pane) return;
  const file = files[theme];
  const label = theme === "light" ? "Light" : "Dark";

  if (!file) {
    pane.innerHTML = `<label class="drop-zone" data-zone="${theme}">
      <span class="micro">Drop or browse</span>
      <span>Drop the ${label} PNG here, or click to choose a file</span>
      <input type="file" accept="image/png" data-theme="${theme}"
             aria-label="${escapeAttr(`${label} mode PNG`)}" />
    </label>`;
  } else {
    const url = URL.createObjectURL(file);
    pane.innerHTML = `<div class="drop-zone has-file" data-zone="${theme}">
      <img class="img-thumb" src="${url}" alt="${escapeAttr(`${label} preview`)}" data-revoke />
      <div class="img-meta">
        <span class="img-filename">${escapeHtml(file.name)}</span>
        <span class="img-size">${(file.size / 1024).toFixed(1)} KB · ${escapeHtml(file.type || "image/png")}</span>
      </div>
      <button type="button" class="btn-text btn-text--danger" data-remove="${theme}">Remove</button>
    </div>`;
    pane.querySelector("[data-revoke]").addEventListener("load", (e) =>
      URL.revokeObjectURL(e.target.src),
    );
  }

  wireZone(theme);
  refresh();
}

function setFile(theme, file) {
  if (!file) return;
  const looksPng =
    /^image\/(png|x-png|octet-stream)?$/.test(file.type) ||
    file.name.toLowerCase().endsWith(".png");
  if (!looksPng) {
    toastError(`Only PNG files are accepted (got ${file.type || "unknown"}).`);
    return;
  }
  if (file.size > MAX_BYTES) {
    toastError(`The ${theme} file is larger than ${MAX_BYTES / (1024 * 1024)} MB.`);
    return;
  }
  files[theme] = file;
  renderZone(theme);
}

function wireZone(theme) {
  const zone = document.querySelector(`[data-zone="${theme}"]`);
  if (!zone) return;

  zone.querySelector('input[type="file"]')?.addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) setFile(theme, f);
  });

  zone.querySelector(`[data-remove="${theme}"]`)?.addEventListener("click", () => {
    files[theme] = null;
    renderZone(theme);
  });

  ["dragenter", "dragover"].forEach((ev) =>
    zone.addEventListener(ev, (e) => {
      e.preventDefault();
      e.stopPropagation();
      zone.classList.add("is-drag");
    }),
  );
  ["dragleave", "drop"].forEach((ev) =>
    zone.addEventListener(ev, (e) => {
      e.preventDefault();
      e.stopPropagation();
      zone.classList.remove("is-drag");
    }),
  );
  zone.addEventListener("drop", (e) => {
    const f = e.dataTransfer?.files?.[0];
    if (f) setFile(theme, f);
  });
}

function resultRow({ label, caption, url, error }) {
  const isError = !url;
  return `<div class="img-result-row${isError ? " is-error" : ""}">
    <div class="res-theme">${badge(label, isError ? "err" : "on")}</div>
    <div class="res-caption">${escapeHtml(caption)}</div>
    <div class="res-link-line">
      ${
        url
          ? `<span class="res-url"><a href="${escapeAttr(url)}" target="_blank" rel="noopener">${escapeHtml(url)}</a></span>
             ${copyButton(url, "Copy URL")}
             <a class="res-open" href="${escapeAttr(url)}" target="_blank" rel="noopener">Open</a>`
          : `<span class="res-url">${escapeHtml(error || "Upload failed.")}</span>`
      }
    </div>
  </div>`;
}

function renderResults(data) {
  const area = $("#imgResults");
  const okCount = (data.light?.ok ? 1 : 0) + (data.dark?.ok ? 1 : 0);

  let html = `<div class="bulk-summary">
    <span class="count count--strong">${escapeHtml(data.base_name)}.png</span>
    <span class="ok">${okCount} ok</span>
    <span class="fail">${2 - okCount} failed</span>
  </div>`;

  ["light", "dark"].forEach((theme) => {
    const r = data[theme] || {};
    html += resultRow({
      label: theme === "light" ? "Light mode" : "Dark mode",
      caption: r.ok && r.url ? "Final link" : "Upload error",
      url: r.ok ? r.url : null,
      error: r.error,
    });
  });

  // The SDUI templated link leaves the theme folder as an @{theme} placeholder
  // for the runtime to substitute. Only offered when both uploads landed,
  // otherwise one side would point at a non-existent asset.
  if (data.light?.ok && data.dark?.ok) {
    const sduiUrl = `https://images.okto.tech/app_images/@{theme}/${data.base_name}.png`;
    html += `<div class="img-result-row">
      <div class="res-theme">${badge("SDUI", "solid")}<span class="micro">theme substituted at runtime</span></div>
      <div class="res-caption">SDUI link</div>
      <div class="res-link-line">
        <span class="res-url">${escapeHtml(sduiUrl)}</span>
        ${copyButton(sduiUrl, "Copy SDUI URL")}
      </div>
    </div>`;
  }

  area.innerHTML = html;
}

async function upload() {
  const base = validateBaseName();
  const btn = $("#imgUploadBtn");
  const area = $("#imgResults");

  if (!base) {
    toastError("Provide a valid base name.");
    return;
  }
  if (!files.light || !files.dark) {
    toastError("Pick both the light and dark PNGs before uploading.");
    return;
  }

  area.setAttribute("aria-busy", "true");
  setLoading(btn, true, "Uploading…");

  try {
    const fd = new FormData();
    fd.append("session_cookie", requireCookie());
    fd.append("base_name", base);
    fd.append("light", files.light, files.light.name);
    fd.append("dark", files.dark, files.dark.name);

    renderResults(await postForm("/api/upload-token-image", fd));
  } catch (err) {
    toastError(errorMessage(err));
    area.innerHTML = emptyState("Upload failed", errorMessage(err));
  } finally {
    setLoading(btn, false);
    area.removeAttribute("aria-busy");
    refresh();
  }
}

export function initImageUpload() {
  const area = $("#imgResults");
  if (area) {
    area.innerHTML = emptyState(
      "Awaiting input",
      "Pick a base name and both PNGs to start uploading.",
    );
  }

  $("#imgBaseName")?.addEventListener("input", refresh);
  $("#imgForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    upload();
  });

  renderZone("light");
  renderZone("dark");
}
