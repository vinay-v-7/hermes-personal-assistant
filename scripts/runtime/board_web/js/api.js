import { state } from "./state.js";
import { initData } from "./tg.js";

export const enc = encodeURIComponent;

const GET_TIMEOUT_MS = 8000;
const MUTATE_TIMEOUT_MS = 25000;

function fail(message, kind, extra = {}) {
  const err = new Error(message);
  err.kind = kind; // network | timeout | auth | server | client
  return Object.assign(err, extra);
}

export async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("Authorization", `tma ${initData()}`);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const isGet = !options.method || options.method === "GET";
  const signal = AbortSignal.timeout(isGet ? GET_TIMEOUT_MS : MUTATE_TIMEOUT_MS);
  let res;
  try {
    res = await fetch(path, { ...options, headers, signal });
  } catch (e) {
    if (e?.name === "TimeoutError" || e?.name === "AbortError") throw fail("The computer took too long to answer.", "timeout");
    throw fail("Can't reach the computer.", "network");
  }
  let payload = null;
  try {
    payload = await res.json();
  } catch {
    payload = { error: "bad response" };
  }
  if (res.status === 409) {
    throw fail("Changed by the other person. Reloaded.", "client", { code: 409, status: 409, item: payload?.item });
  }
  if (!res.ok) {
    const kind = res.status === 401 ? "auth" : res.status >= 500 ? "server" : "client";
    throw fail(payload?.error || `HTTP ${res.status}`, kind, { status: res.status });
  }
  return payload;
}

export function mutate(path, options = {}) {
  if (state.offline) return Promise.reject(new Error("Computer offline. View only."));
  return api(path, options);
}
export const post = (path, body = {}) => mutate(path, { method: "POST", body: JSON.stringify(body) });
export const patch = (path, body = {}) => mutate(path, { method: "PATCH", body: JSON.stringify(body) });
export const del = (path) => mutate(`${path}?confirm=1`, { method: "DELETE" });

// Best effort: lets the computer's board.log see phone-side failures.
export function clientLog(message) {
  try {
    fetch("api/clientlog", {
      method: "POST",
      headers: { Authorization: `tma ${initData()}`, "Content-Type": "application/json" },
      body: JSON.stringify({ message: String(message).slice(0, 500) }),
      signal: AbortSignal.timeout(5000),
      keepalive: true,
    }).catch(() => {});
  } catch {
    /* ignore */
  }
}
