/**
 * Token Lookup — resolve one address to its Okto token records.
 */

import { $, escapeAttr, escapeHtml, plural } from "../dom.js";
import { errorMessage, postJson } from "../api.js";
import { badge, copyButton, emptyState, ICON_COPY, setLoading, toastError } from "../ui.js";
import { pushHistory } from "../store.js";
import { renderHistory, setHistoryHandler } from "../shell.js";
import { navigate } from "../router.js";
import { copyRemoteImage } from "../clipboard-image.js";
import { fetchTokenLogo } from "./dexscreener.js";
import { attachBannerGenerator } from "./banner.js";

const EMPTY = emptyState("Awaiting input", "Enter a token address above to resolve it.");

function fieldRow(key, valueHtml, { full = false } = {}) {
  return `<div class="field-entry${full ? " field-entry--full" : ""}">
    <div class="field-key">${escapeHtml(key)}</div>
    <div class="field-val">${valueHtml}</div>
  </div>`;
}

function renderCard(token) {
  const card = document.createElement("div");
  card.className = "token-card";

  const sym = escapeHtml((token.symbol || "?").slice(0, 4).toUpperCase());

  // `state` is the authoritative field; fall back to `status`, then to the
  // boolean, so a card never renders a blank status.
  const rawState =
    typeof token.state === "string" && token.state.trim()
      ? token.state.trim()
      : typeof token.status === "string"
        ? token.status.trim()
        : "";
  const isActive = rawState ? rawState.toUpperCase() === "ACTIVE" : token.is_active === true;
  const statusLabel = rawState ? rawState.toUpperCase() : isActive ? "ACTIVE" : "INACTIVE";

  // CoinDCX Go deeplink, derived from the token_id when there is one.
  const deeplink = token.token_id
    ? `dcxgo://go.coindcx.com/defi_trade_buy_bs?target=web3&tokenId=${encodeURIComponent(token.token_id)}`
    : null;

  const chainSuffix = token.chain_id
    ? ` <span class="dim">· chain ${escapeHtml(String(token.chain_id))}</span>`
    : "";

  card.innerHTML = `
    <div class="token-card-header">
      <div class="token-avatar">${sym}</div>
      <div>
        <div class="token-name">${escapeHtml(token.name || "Unknown")}</div>
        <div class="token-symbol">${escapeHtml(token.symbol || "—")}</div>
      </div>
      ${badge(statusLabel, isActive ? "on" : "off")}
    </div>
    <div class="token-fields">
      ${fieldRow(
        "Token ID",
        `<span class="mono">${escapeHtml(token.token_id || "—")}</span>${copyButton(token.token_id, "Copy token ID")}`,
        { full: true },
      )}
      ${
        deeplink
          ? fieldRow(
              "Deeplink",
              `<span class="deeplink-val" data-deeplink="${escapeAttr(deeplink)}"></span>${copyButton(deeplink, "Copy deeplink")}`,
              { full: true },
            )
          : ""
      }
      ${fieldRow(
        "Address",
        `<span class="mono">${escapeHtml(token.address || "—")}</span>${copyButton(token.address, "Copy address")}`,
        { full: true },
      )}
      ${fieldRow("Network", `<span>${escapeHtml(token.network_name || "—")}${chainSuffix}</span>`)}
      ${fieldRow("Decimals", escapeHtml(token.decimals == null ? "—" : String(token.decimals)))}
      ${
        token.network_id
          ? fieldRow(
              "Network ID",
              `<span class="mono">${escapeHtml(token.network_id)}</span>${copyButton(token.network_id, "Copy network ID")}`,
              { full: true },
            )
          : ""
      }
      ${token.coingecko_id ? fieldRow("CoinGecko ID", escapeHtml(token.coingecko_id)) : ""}
    </div>`;

  // Progressive enhancement: swap the letter avatar for the real logo when
  // DEX Screener has one. Non-blocking, silent fallback on any failure.
  const avatarEl = card.querySelector(".token-avatar");
  if (avatarEl && token.address) {
    fetchTokenLogo(token.address).then((url) => {
      if (!url) return;
      const img = new Image();
      img.referrerPolicy = "no-referrer";
      img.alt = "";
      img.onload = () => {
        avatarEl.classList.add("has-image");
        avatarEl.innerHTML = "";
        avatarEl.appendChild(img);

        const overlay = document.createElement("div");
        overlay.className = "avatar-overlay";
        overlay.innerHTML = ICON_COPY;
        avatarEl.appendChild(overlay);

        avatarEl.title = "Click to copy this logo to the clipboard";
        avatarEl.setAttribute("role", "button");
        avatarEl.setAttribute("tabindex", "0");
        avatarEl.setAttribute("aria-label", "Copy token logo to clipboard");
        avatarEl.addEventListener("click", () => copyRemoteImage(url, avatarEl));
        avatarEl.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            copyRemoteImage(url, avatarEl);
          }
        });

        requestAnimationFrame(() => img.classList.add("loaded"));
      };
      img.onerror = () => {
        /* keep the letter avatar */
      };
      img.src = url;
    });
  }

  attachBannerGenerator(card, token);
  return card;
}

function renderResults(results) {
  const area = $("#lookupResults");
  area.innerHTML = "";

  if (!results || !results.length) {
    area.innerHTML = emptyState("No match", "No tokens found for that address.");
    return;
  }

  const meta = document.createElement("div");
  meta.className = "results-meta";
  meta.innerHTML = `<span class="count count--strong">${plural(results.length, "result")}</span><span>found</span>`;
  area.appendChild(meta);

  results.forEach((token) => area.appendChild(renderCard(token)));
}

async function doLookup() {
  const input = $("#addressInput");
  const btn = $("#lookupBtn");
  const address = input.value.trim();

  if (!address) {
    input.setAttribute("aria-invalid", "true");
    toastError("Enter a token address.");
    input.focus();
    return;
  }
  input.removeAttribute("aria-invalid");

  const area = $("#lookupResults");
  area.setAttribute("aria-busy", "true");
  setLoading(btn, true, "Looking up…");

  try {
    const data = await postJson("/api/lookup-token", { address });
    renderResults(data.results);
    pushHistory(address, data.results);
    renderHistory();
  } catch (err) {
    toastError(errorMessage(err));
    area.innerHTML = emptyState("Lookup failed", errorMessage(err));
  } finally {
    setLoading(btn, false);
    area.removeAttribute("aria-busy");
  }
}

export function initTokenLookup() {
  const area = $("#lookupResults");
  if (area) area.innerHTML = EMPTY;

  // A real <form> so Enter submits, rather than a hand-wired keydown listener
  // on one input.
  $("#lookupForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    doLookup();
  });

  // Recent lookups re-run through the same path as a manual submit.
  setHistoryHandler((address) => {
    const input = $("#addressInput");
    if (input) input.value = address;
    navigate("token-lookup");
    doLookup();
  });
}
