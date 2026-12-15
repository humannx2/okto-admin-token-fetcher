/**
 * Carousels → Publish from Notion.
 *
 * Preview only reads. The Publish button in the dialog is the approval:
 * it is the only caller that sends confirm:true, and cancelling sends nothing.
 */

import { $, escapeAttr, escapeHtml } from "../dom.js";
import { errorMessage, postJson } from "../api.js";
import { setLoading, showDialog, toastError, toastOk } from "../ui.js";

const LIGHT_FOLDER = "light_defi_sdk_dcx";

export function initNotionPublish() {
  const sync = $("#notionSync");
  if (sync) sync.addEventListener("click", () => syncFromTasks(sync));
  const button = $("#notionPublish");
  if (button) button.addEventListener("click", () => openFromNotion(button));
}

async function syncFromTasks(button) {
  setLoading(button, true, "Syncing Tasks…");
  try {
    const result = await postJson("/api/homepage/notion-sync-tasks", {}, { withCookie: false });
    const sections = Array.isArray(result.sections) ? result.sections : [];
    const ready = sections.filter((row) => !(row.problems || []).length);
    const failed = sections.filter((row) => (row.problems || []).length);
    if (!ready.length) {
      const detail = failed.map((row) => `${row.section}: ${row.problems.join(" ")}`).join(" ");
      toastError(detail || result.message || "No card zips on the latest Tasks page.");
      return;
    }
    const names = ready.map((row) => row.section).join(", ");
    toastOk(`Updated ${names} in the SDUI database.`);
    failed.forEach((row) => toastError(`${row.section}: ${row.problems.join(" ")}`));
    await openFromNotion($("#notionPublish"));
  } catch (err) {
    toastError(err);
  } finally {
    setLoading(button, false);
  }
}

async function openFromNotion(button) {
  setLoading(button, true, "Checking Notion…");
  try {
    const preview = await postJson("/api/homepage/notion-preview", {});
    openPreview(preview);
  } catch (err) {
    toastError(err);
  } finally {
    setLoading(button, false);
  }
}

function openPreview(preview) {
  const sections = Array.isArray(preview.sections) ? preview.sections : [];
  const canPublish = Array.isArray(preview.approval?.sections) && preview.approval.sections.length > 0;
  const close = showDialog(
    `<div role="dialog" aria-modal="true" aria-labelledby="dialogTitle">
      <div class="dialog__kind">Production publish</div>
      <h2 class="dialog__title" id="dialogTitle">Approve Notion cards</h2>
      <p class="dialog__body">
        Nothing has been uploaded. Publishing replaces the four live cards in each ready section
        and writes the ticker deeplink from Notion.
      </p>
      ${preview.message ? `<p class="dialog__body">${escapeHtml(preview.message)}</p>` : ""}
      ${sections.map(renderSection).join("")}
      <div class="dialog__actions">
        <button type="button" class="btn btn--ghost" data-act="cancel">Cancel</button>
        <button type="button" class="btn" data-act="publish" data-autofocus ${canPublish ? "" : "disabled"}>
          Publish to production
        </button>
      </div>
      <p class="dialog__body" data-publish-status hidden></p>
    </div>`,
    { wide: true },
  );

  const card = document.querySelector("#dialog .dialog__card");
  card.querySelector('[data-act="cancel"]').addEventListener("click", () => close());
  const publishBtn = card.querySelector('[data-act="publish"]');
  publishBtn.addEventListener("click", async () => {
    if (!canPublish) return;
    const status = card.querySelector("[data-publish-status]");
    setLoading(publishBtn, true, "Publishing…");
    try {
      const result = await postJson("/api/homepage/notion-publish", {
        confirm: true,
        approval: preview.approval,
      });
      const published = result.published || [];
      const refused = result.refused || [];
      if (!published.length) {
        status.hidden = false;
        status.textContent = refused.map(formatRefusal).join(" ") || "Nothing was published.";
        toastError(status.textContent);
        return;
      }
      const names = published.map((row) => row.section).join(", ");
      toastOk(`Published ${names}.`);
      const notionProblem = published.map((row) => row.notion_error).filter(Boolean)[0];
      if (notionProblem) toastError(`Live cards were updated, but Notion was not: ${notionProblem}`);
      close();
      $("#homepageRefresh")?.click();
    } catch (err) {
      status.hidden = false;
      status.textContent = errorMessage(err);
      toastError(err);
    } finally {
      setLoading(publishBtn, false);
    }
  });
}

function renderSection(section) {
  const problems = Array.isArray(section.problems) ? section.problems : [];
  const cards = Array.isArray(section.cards) ? section.cards : [];
  const state = section.ready ? "Ready" : "Refused";
  return `<section class="notion-section">
    <div class="notion-section__title">${escapeHtml(section.section || "Untitled")} — ${state}</div>
    ${problems.length ? `<p class="notion-section__problems">${escapeHtml(problems.join(" "))}</p>` : ""}
    ${cards.length ? renderTable(cards) : ""}
  </section>`;
}

function renderTable(cards) {
  const rows = cards.map((card) => {
    const deeplink = `${card.old_deeplink || "—"} → ${card.deeplink || "—"}`;
    return `<tr>
      <td>${escapeHtml(card.position)}</td>
      <td>${escapeHtml(card.ticker || "—")}</td>
      <td>${imageCell(card.old_image, "Current")}</td>
      <td>${imageCell(card.new_image, "New")}${urlLine(card.sdui_url)}</td>
      <td class="notion-plan__url">${escapeHtml(deeplink)}</td>
      <td class="notion-plan__url">${escapeHtml(card.last_published || "—")}</td>
    </tr>`;
  }).join("");
  return `<table class="notion-plan">
    <thead>
      <tr>
        <th>Card</th><th>Ticker</th><th>Now</th><th>New</th><th>Deeplink</th><th>Last published</th>
      </tr>
    </thead>
    <tbody>${rows}</tbody>
  </table>`;
}

function imageCell(url, label) {
  const src = thumb(url);
  if (!src) return "—";
  return `<img src="${escapeAttr(src)}" alt="${escapeAttr(label)}" />`;
}

function urlLine(url) {
  if (!url) return "";
  return `<div class="notion-plan__url">${escapeHtml(url)}</div>`;
}

function thumb(url) {
  if (!url) return "";
  return String(url).replace("@{theme}", LIGHT_FOLDER);
}

function formatRefusal(row) {
  const problems = (row.problems || []).filter(Boolean).join(" ");
  return `${row.section || "Section"}: ${problems || "was not published."}`;
}
