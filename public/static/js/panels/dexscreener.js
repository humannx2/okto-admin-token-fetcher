/**
 * DEX Screener logo lookup, called directly from the browser.
 *
 * Misses are cached as null too, so we don't re-hit the API for tokens DEX
 * Screener simply doesn't index.
 */

const LOGO_CACHE = new Map();

export async function fetchTokenLogo(address) {
  if (!address) return null;
  const key = address.toLowerCase();
  if (LOGO_CACHE.has(key)) return LOGO_CACHE.get(key);

  try {
    const resp = await fetch(
      `https://api.dexscreener.com/latest/dex/tokens/${encodeURIComponent(address)}`,
    );
    if (!resp.ok) {
      LOGO_CACHE.set(key, null);
      return null;
    }
    const data = await resp.json();
    // Pairs where the queried address is the *quote* token would expose the
    // base token's logo instead. Filter to base-side matches only.
    const pair = (data.pairs || []).find(
      (p) => p?.baseToken?.address?.toLowerCase() === key && p?.info?.imageUrl,
    );
    const url = pair?.info?.imageUrl || null;
    LOGO_CACHE.set(key, url);
    return url;
  } catch {
    LOGO_CACHE.set(key, null);
    return null;
  }
}
