/**
 * Entry point. Boots the shell, registers every panel with the router, and
 * hands off. Panels load their own data through router `onEnter` hooks rather
 * than all firing on page load.
 */

import { initShell } from "./shell.js";
import { initRouter, onEnter } from "./router.js";
import { initUi } from "./ui.js";
import { initBackdrop } from "./backdrop.js";
import { initReveal } from "./reveal.js";
import { initImageUpload } from "./panels/image-upload.js";
import { initWidgetEdit } from "./panels/widget-edit.js";
import { createHomepageBrowser, createScreensBrowser } from "./panels/widget-browser.js";
import { initAlphaCreate } from "./panels/alpha-create.js";
import { initAlphaUpdate } from "./panels/alpha-update.js";
import { initNotionPublish } from "./panels/notion-publish.js";

function boot() {
  initUi();
  initBackdrop();
  initShell();
  initWidgetEdit();
  initNotionPublish();

  initImageUpload();
  initAlphaCreate();

  const screens = createScreensBrowser();
  const homepage = createHomepageBrowser();
  screens.init();
  homepage.init();

  const update = initAlphaUpdate();

  onEnter("alpha-screens", screens.onEnter);
  onEnter("homepage", homepage.onEnter);
  onEnter("alpha-update", update.onEnter);

  // After the shell has rendered the nav and the overview grid, so the cards
  // are present to observe. Reveals must be armed before the first route
  // activates, or the landing panel would settle without animating.
  initReveal();

  initRouter();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot, { once: true });
} else {
  boot();
}
