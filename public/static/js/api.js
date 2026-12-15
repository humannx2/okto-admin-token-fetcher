/**
 * Backend access.
 *
 * The base URL is derived from the page's own origin rather than hardcoded,
 * so the tool works wherever Flask happens to be serving it instead of only
 * on a dev laptop at localhost:5050.
 */

import { getCookie, isCookieValid } from "./store.js";

export const API_BASE = window.location.origin;

/** Carries the upstream message and status so callers can branch on either. */
export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export const NO_COOKIE_MESSAGE = "Paste your session cookie in the header first.";

export function requireCookie() {
  const cookie = getCookie();
  if (!isCookieValid(cookie)) throw new ApiError(NO_COOKIE_MESSAGE, 401);
  return cookie;
}

/**
 * Normalizes every failure mode into an ApiError: non-2xx responses surface
 * the backend's `{error: …}` message, and transport failures become a single
 * readable string instead of a raw TypeError.
 */
async function parse(resp) {
  let data = null;
  try {
    data = await resp.json();
  } catch {
    if (!resp.ok) throw new ApiError(`Request failed (${resp.status})`, resp.status);
    throw new ApiError("Backend returned a malformed response.", resp.status);
  }
  if (!resp.ok) {
    throw new ApiError(data?.error || `Request failed (${resp.status})`, resp.status);
  }
  return data;
}

async function send(path, init) {
  let resp;
  try {
    resp = await fetch(`${API_BASE}${path}`, init);
  } catch {
    throw new ApiError("Could not reach the backend. Is app.py running?", 0);
  }
  return parse(resp);
}

export function getJson(path) {
  return send(path, { method: "GET" });
}

/**
 * POSTs JSON, injecting the session cookie by default. Endpoints that don't
 * authenticate (create-options, fetch-sheet) pass `withCookie: false`.
 */
export function postJson(path, body = {}, { withCookie = true } = {}) {
  const payload = withCookie
    ? { ...body, session_cookie: requireCookie() }
    : body;
  return send(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function postForm(path, formData) {
  return send(path, { method: "POST", body: formData });
}

/** Reads a message out of anything thrown, so callers never print "[object Object]". */
export function errorMessage(err) {
  if (!err) return "Unknown error.";
  if (err instanceof ApiError) return err.message;
  if (err.message) return err.message;
  return String(err);
}
