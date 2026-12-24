import { zoneToday, setZone } from "./dates.js";

// Names come from /api/state. Only the people in assistant.toml are listed.
export const NAMES = { both: "Both" };
let peopleSlugs = [];
export function setPeople(list, zone) {
  if (zone) setZone(zone);
  for (const key of Object.keys(NAMES)) if (key !== "both") delete NAMES[key];
  peopleSlugs = [];
  for (const p of list || []) {
    NAMES[p.slug] = p.name;
    peopleSlugs.push(p.slug);
  }
}
export function hasTwoPeople() {
  return peopleSlugs.length === 2;
}
export function assigneeOptions() {
  const opts = peopleSlugs.map((s) => [s, NAMES[s]]);
  return peopleSlugs.length === 2 ? [["both", "Both"], ...opts] : opts;
}

export const state = {
  data: null,
  rev: null,
  offline: false,
  offlineAt: null,
  syncedAt: null,
  loadError: null,
  loadKind: null,
  live: false,
  view: "today",
  day: null, // ISO date when a day other than today is selected
  weekStart: null, // ISO Monday of the visible week; null means the week of `day` or today
  events: [],
  eventsWeek: null,
  eventsAt: 0,
  calAuth: { personal: false, professional: false },
  calError: null,
  taskFilter: "all",
  sharedTab: "task",
  sharedWho: "all",
  libraryTab: "lists",
  pendingDone: new Map(), // key "task:<id>" or "shared:<id>" -> { timer, run }
};

let renderFn = () => {};
export function setRenderer(fn) {
  renderFn = fn;
}
export function rerender() {
  renderFn();
}
export function me() {
  return state.data?.profile || "";
}
export function other() {
  return me() === "person1" ? "person2" : "person1";
}
// Always the live date in the person's zone, so the board rolls over at midnight even from an offline copy.
export function todayIso() {
  return zoneToday();
}
