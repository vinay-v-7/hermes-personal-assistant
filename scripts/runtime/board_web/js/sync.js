import { state, rerender, todayIso, setPeople } from "./state.js";
import { api, clientLog } from "./api.js";
import { escapeHtml } from "./ui.js";
import { addDays, mondayOf, zoneTime } from "./dates.js";
import { icon } from "./icons.js";

const SNAPSHOT_KEY = "snapshot";

function saveSnapshot(data) {
  try {
    localStorage.setItem(SNAPSHOT_KEY, JSON.stringify({ at: new Date().toISOString(), data }));
  } catch {
    /* quota */
  }
}
function loadSnapshot() {
  try {
    const raw = localStorage.getItem(SNAPSHOT_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function setOffline(on, atIso = null) {
  state.offline = on;
  if (atIso) state.offlineAt = atIso;
  document.body.classList.toggle("offline", on);
  const notice = document.getElementById("offline-notice");
  if (!on) {
    notice.hidden = true;
    return;
  }
  const at = zoneTime(state.offlineAt || new Date().toISOString());
  notice.innerHTML = `${icon("offline", "icon icon-sm")}<span>Computer offline. Showing the copy from ${escapeHtml(at)}. View only.</span>`;
  notice.hidden = false;
}

const LOAD_HINTS = {
  auth: "Open the board from the Board button in Telegram.",
  network: "Can't reach the computer. Check that Tailscale is on and the computer is awake.",
  timeout: "The computer is slow to answer. Check that it is awake and Tailscale is on.",
  server: "The board server hit an error. It has been logged on the computer.",
};

function renderLoadError() {
  const el = document.getElementById("view-today");
  el.removeAttribute("aria-busy");
  document.getElementById("view-title").textContent = "Board";
  document.getElementById("view-sub").textContent = "";
  const hint = LOAD_HINTS[state.loadKind] || "The computer may be asleep, or the board was opened outside Telegram.";
  el.innerHTML = `<div class="block-error" role="alert"><p>Could not load the board.</p><p class="hint">${escapeHtml(hint)}</p><button type="button" class="btn" data-act="retry">Try again</button></div>`;
}

let inflight = null;
let failures = 0;

export function refreshState(opts = {}) {
  if (inflight) {
    if (opts.force) inflight = inflight.then(() => doRefresh(opts)); // queue one forced run behind the current one
    return inflight;
  }
  const run = doRefresh(opts).finally(() => {
    if (inflight === run) inflight = null;
  });
  inflight = run;
  return run;
}

async function doRefresh({ force = false } = {}) {
  const wasOffline = state.offline;
  try {
    const revPayload = await api("api/rev");
    state.syncedAt = new Date().toISOString();
    failures = 0;
    state.live = true;
    if (!force && !wasOffline && revPayload.rev === state.rev && state.data) {
      setOffline(false);
      return;
    }
    const data = await api("api/state");
    state.data = data;
    setPeople(data.people, data.timezone);
    state.rev = data.rev;
    state.loadError = null;
    saveSnapshot(data);
    setOffline(false);
  } catch (err) {
    failures += 1;
    state.loadKind = err.kind || "network";
    state.loadError = err.message || "";
    clientLog(`refresh failed kind=${state.loadKind} n=${failures}: ${err.message}`);
    const snap = loadSnapshot();
    const unreachable = err.kind === "network" || err.kind === "timeout";
    if (snap?.data) {
      if (!state.data) {
        state.data = snap.data;
        setPeople(snap.data.people, snap.data.timezone);
        state.rev = snap.data.rev;
      }
      // Only a computer that stays unreachable counts as offline. Auth and server errors do not.
      if (unreachable && failures >= 2) setOffline(true, snap.at);
    } else if (!state.data) {
      if (failures < 5 && err.kind !== "auth") {
        await new Promise((r) => setTimeout(r, Math.min(8000, 1000 * 2 ** (failures - 1))));
        return doRefresh({ force: true });
      }
      renderLoadError();
      return;
    }
  }
  try {
    rerender();
  } catch (e) {
    clientLog(`render failed: ${e?.message}`);
  }
}

// Loads both calendars for the visible week. One failing or unauthorised calendar never hides the other.
export async function loadWeekEvents({ force = false } = {}) {
  if (!state.data || state.offline) return;
  const week = state.weekStart || mondayOf(state.day || todayIso());
  if (!force && state.eventsWeek === week && Date.now() - state.eventsAt < 120000) return;
  const from = week;
  const to = addDays(week, 6);
  const results = await Promise.allSettled(
    ["personal", "professional"].map((mb) =>
      api(`api/calendar?mailbox=${mb}&from=${from}&to=${to}`).then((p) => ({ mb, p })),
    ),
  );
  const events = [];
  const auth = { personal: false, professional: false };
  let failed = 0;
  for (const r of results) {
    if (r.status !== "fulfilled") {
      failed += 1;
      continue;
    }
    const { mb, p } = r.value;
    if (p.error === "auth_needed") {
      auth[mb] = true;
      continue;
    }
    for (const e of p.events || []) events.push({ ...e, mailbox: e.mailbox || mb });
  }
  state.events = events;
  state.calAuth = auth;
  state.calError = failed === 2 ? "The calendars did not load." : failed === 1 ? "One calendar did not load." : null;
  state.eventsWeek = week;
  state.eventsAt = Date.now();
}

export function startPolling() {
  const poll = () => {
    if (document.visibilityState === "visible") refreshState();
  };
  const tick = () => {
    poll();
    setTimeout(tick, state.offline ? 60000 : 15000);
  };
  setTimeout(tick, 15000);
  window.addEventListener("focus", poll);
  document.addEventListener("visibilitychange", poll);
  setInterval(async () => {
    if (state.view !== "today" || document.visibilityState !== "visible" || state.offline) return;
    await loadWeekEvents({ force: true });
    rerender();
  }, 120000);
  // Keeps the now line current without stealing keyboard focus.
  setInterval(() => {
    const view = document.getElementById("view-today");
    if (state.view === "today" && document.visibilityState === "visible" && !view.contains(document.activeElement)) rerender();
  }, 60000);
}
