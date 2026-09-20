/**
 * The tool registry — one source of truth for the sidebar nav, the index
 * landing view, and the router. Adding a panel means adding one entry here.
 *
 * `order` drives the editorial 01–08 numbering the sidebar and index share.
 */

export const INDEX_ROUTE = "index";

export const GROUPS = [
  { id: "tokens", label: "Tokens" },
  { id: "sdui", label: "SDUI · Alpha" },
  { id: "homepage", label: "SDUI · Carousels" },
  { id: "assets", label: "Assets" },
];

export const TOOLS = [
  {
    id: "token-lookup",
    group: "tokens",
    title: "Token Lookup",
    desc: "Resolve a single contract address to its internal token ID and metadata.",
    tag: "Lookup",
  },
  {
    id: "bulk",
    group: "tokens",
    title: "Bulk Lookup",
    desc: "Resolve up to 200 addresses in one pass and export the results as CSV or JSON.",
    tag: "Lookup · Export",
  },
  {
    id: "alpha-screens",
    group: "sdui",
    title: "SDUI Screens",
    desc: "Browse labelled screens, their slots, and the widget tagged to each slot.",
    tag: "Browse · Edit",
  },
  {
    id: "alpha-create-screens",
    group: "sdui",
    title: "Create Screens",
    desc: "Bulk-create earn detail screens from a list of names, with config auto-built.",
    tag: "Create",
  },
  {
    id: "alpha-create-widgets",
    group: "sdui",
    title: "Create Widgets",
    desc: "Bulk-create earnings bottomsheet widgets from a table, a CSV, or a Google Sheet.",
    tag: "Create",
  },
  {
    id: "alpha-update",
    group: "sdui",
    title: "Earnings Update",
    desc: "Edit bodyImageUrl across every custom_earnings_bottomsheet widget.",
    tag: "Update",
  },
  {
    id: "homepage",
    group: "homepage",
    title: "Carousels",
    desc: "Edit HomePage Cards, On the Radar, and Top Story carousel cards — preview URLs, routes, and dimensions.",
    tag: "Browse · Edit",
  },
  {
    id: "image-upload",
    group: "assets",
    title: "Image Upload",
    desc: "Push paired light and dark PNGs to the admin image bucket and get hosted URLs.",
    tag: "Upload",
  },
];

TOOLS.forEach((tool, i) => {
  tool.order = String(i + 1).padStart(2, "0");
});

export const TOOLS_BY_ID = new Map(TOOLS.map((t) => [t.id, t]));

export function toolsInGroup(groupId) {
  return TOOLS.filter((t) => t.group === groupId);
}
