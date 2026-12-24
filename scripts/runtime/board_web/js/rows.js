import { state, NAMES, me } from "./state.js";
import { escapeHtml } from "./ui.js";
import { icon } from "./icons.js";
import { zoneDate, zoneTime, relativeDay, lateLabel, ago } from "./dates.js";

export const SCOPE_LABEL = { personal: "Personal", professional: "Work" };
export const KIND_LABEL = { task: "To do", reminder: "Reminder", note: "Note", list: "List", block: "Time block", event: "Event" };

/* ---------- Data helpers ---------- */
export function scopeOf(row) {
  return (row?.scope || row?.mailbox) === "professional" ? "professional" : "personal";
}
export function taskDue(t) {
  return t.due || (t.at ? zoneDate(t.at) : "");
}
export function taskTime(t) {
  return t.at ? zoneTime(t.at) : "";
}
export function openTasks() {
  return (state.data?.tasks || []).filter((t) => t.done !== true);
}
export function isPendingDone(kind, id) {
  return state.pendingDone.has(`${kind}:${id}`);
}
export function eventStartDate(e) {
  return e.start?.date || (e.start?.dateTime ? zoneDate(e.start.dateTime) : "");
}
export function eventTime(e) {
  return e.start?.dateTime ? zoneTime(e.start.dateTime) : "";
}
export function eventEnd(e) {
  return e.end?.dateTime ? zoneTime(e.end.dateTime) : "";
}
export function eventState(e) {
  const s = String(e.summary || "");
  if (s.startsWith("Cancelled: ")) return "cancelled";
  if (s.startsWith("Done: ")) return "done";
  return "open";
}
export function eventTitle(e) {
  return String(e.summary || "(no title)").replace(/^(Done|Cancelled): /, "");
}
// Calendar copies of my own tasks, blocks and shared items. Today hides these events so nothing shows twice.
export function linkedEventIds() {
  const ids = new Set();
  for (const t of state.data?.tasks || []) if (t.calendar_event_id) ids.add(t.calendar_event_id);
  for (const b of state.data?.blocks || []) if (b.calendar_event_id) ids.add(b.calendar_event_id);
  for (const s of state.data?.shared || []) {
    const id = s.per_person?.[me()]?.calendar_event_id;
    if (id) ids.add(id);
  }
  return ids;
}
export function sharedForMe(s) {
  return s.assignee === "both" || s.assignee === me();
}
export function sharedDay(s) {
  return s.date || s.due || (s.at ? zoneDate(s.at) : "");
}
export function sharedTime(s) {
  if (s.start) return String(s.start).includes("T") ? zoneTime(s.start) : String(s.start);
  return s.at ? zoneTime(s.at) : "";
}

/* ---------- Small pieces ---------- */
export function avatar(person) {
  const name = NAMES[person] || person || "?";
  return `<span class="avatar" data-person="${escapeHtml(person)}" title="${escapeHtml(name)}">${escapeHtml(name.slice(0, 1))}</span>`;
}
export function avatars(assignee) {
  const people = assignee === "both" ? ["person1", "person2"] : [assignee];
  return `<span class="avatars" role="img" aria-label="For ${escapeHtml(NAMES[assignee] || assignee)}">${people.map(avatar).join("")}</span>`;
}
export function whenLabel(due, time, today, { dayKnown = false, hideTime = false } = {}) {
  const t = hideTime ? "" : time;
  if (!due) return t ? escapeHtml(t) : dayKnown ? "" : "No date";
  if (due < today) return `<span class="late">${escapeHtml(lateLabel(due, today))}</span>`;
  return escapeHtml([dayKnown ? "" : relativeDay(due, today), t].filter(Boolean).join(" "));
}
let sectionSeq = 0;
export function section(title, inner, { count = null, cls = "" } = {}) {
  const id = `sec-${++sectionSeq}`;
  const countHtml = count === null ? "" : `<span class="count">${count}</span>`;
  return `<section class="section ${cls}" aria-labelledby="${id}"><div class="section-head"><h2 id="${id}">${escapeHtml(title)}</h2>${countHtml}</div>${inner}</section>`;
}
export function emptyBlock(text, actions = "") {
  return `<div class="empty"><p>${escapeHtml(text)}</p>${actions}</div>`;
}
export function addChip(label) {
  return `<div class="chips"><button type="button" class="chip" data-act="add">${icon("plus", "icon icon-sm")}${escapeHtml(label)}</button></div>`;
}
export function freshness() {
  const when = state.offline ? state.offlineAt : state.syncedAt;
  if (!when) return "";
  return `<p class="fresh">${state.offline ? "Offline copy from" : "Synced"} ${escapeHtml(zoneTime(when))}</p>`;
}
export function segmentHtml(options, current, act, label) {
  const buttons = options
    .map(([id, text]) => `<button type="button" data-act="${act}" data-value="${escapeHtml(id)}" aria-pressed="${id === current}">${escapeHtml(text)}</button>`)
    .join("");
  return `<div class="segment" role="group" aria-label="${escapeHtml(label)}">${buttons}</div>`;
}
export function chipsHtml(options, current, act, label) {
  const buttons = options
    .map(([id, text, count]) => {
      const c = count === undefined ? "" : ` <span class="count">${count}</span>`;
      return `<button type="button" class="chip" data-act="${act}" data-value="${escapeHtml(id)}" aria-pressed="${id === current}">${escapeHtml(text)}${c}</button>`;
    })
    .join("");
  return `<div class="chips" role="group" aria-label="${escapeHtml(label)}">${buttons}</div>`;
}
export function listItemsHtml(items, act, ownerId) {
  if (!items.length) return `<p class="hint">No items yet.</p>`;
  const rows = items
    .map((i) => `<label class="check-item"><input type="checkbox" data-act="${act}" data-id="${escapeHtml(ownerId)}" data-item="${escapeHtml(i.id)}"${i.checked ? " checked" : ""}><span>${escapeHtml(i.text)}</span></label>`)
    .join("");
  return `<div class="check-list">${rows}</div>`;
}

/* ---------- Rows ---------- */
export function taskMeta(t, today, opts = {}) {
  const parts = [];
  const when = whenLabel(taskDue(t), taskTime(t), today, opts);
  if (when) parts.push(`<span class="meta-item">${when}</span>`);
  if (t.source === "email") parts.push(`<span class="meta-item">${icon("mail", "icon icon-sm")}${escapeHtml(t.counterpart || "Email")}</span>`);
  if (t.source === "handoff") parts.push(`<span class="meta-item">${icon("handoff", "icon icon-sm")}from ${escapeHtml(NAMES[t.from] || "the other board")}</span>`);
  parts.push(`<span class="meta-item scope-tag">${SCOPE_LABEL[scopeOf(t)]}</span>`);
  return parts.join("");
}

// opts: { dayKnown, hideTime, trailing (HTML), swipe (bool) }
export function taskRow(t, today, opts = {}) {
  const id = escapeHtml(t.id);
  const title = escapeHtml(t.title || "Task");
  const done = isPendingDone("task", t.id);
  const cls = `row${done ? " is-done" : ""}`;
  const inner = `
    <button type="button" class="check" data-act="task-done" data-id="${id}" data-title="${title}" aria-label="Mark done: ${title}"${done ? ' aria-disabled="true"' : ""}>${icon("check")}</button>
    <button type="button" class="row-main" data-act="task-open" data-id="${id}">
      <span class="row-title">${title}</span>
      <span class="row-meta">${taskMeta(t, today, opts)}</span>
    </button>
    ${t.priority === "high" ? `<span class="flag">${icon("flag")}<span class="visually-hidden">High priority</span></span>` : ""}
    ${opts.trailing || ""}`;
  if (opts.swipe && !done) {
    return `<li class="row-swipe" data-id="${id}" data-title="${title}"><div class="swipe-track"><div class="swipe-spacer" aria-hidden="true">${icon("check")}<span>Done</span></div><div class="${cls} swipe-content" data-scope="${scopeOf(t)}">${inner}</div></div></li>`;
  }
  return `<li class="${cls}" data-scope="${scopeOf(t)}">${inner}</li>`;
}

const KIND_ICON = { task: "tasks", reminder: "bell", note: "note", list: "list", block: "block", event: "calendar" };

export function sharedRow(s, today) {
  const id = escapeHtml(s.id);
  const title = escapeHtml(s.title || "Shared");
  const done = Boolean(s.done) || isPendingDone("shared", s.id);
  const kindIcon = KIND_ICON[s.kind] || "tasks";
  const day = sharedDay(s);
  const time = sharedTime(s);
  const meta = [`<span class="meta-item">${icon(kindIcon, "icon icon-sm")}${escapeHtml(KIND_LABEL[s.kind] || s.kind)}</span>`];
  if (day || time) meta.push(`<span class="meta-item">${whenLabel(day, time, today)}</span>`);
  if (s.updated_by) meta.push(`<span class="meta-item">${escapeHtml(NAMES[s.updated_by] || s.updated_by)}${s.updated_at ? ` · ${escapeHtml(ago(s.updated_at))}` : ""}</span>`);
  const lead = ["task", "reminder"].includes(s.kind)
    ? `<button type="button" class="check" data-act="shared-done" data-id="${id}" data-title="${title}" aria-label="Mark done: ${title}"${done ? ' aria-disabled="true"' : ""}>${icon("check")}</button>`
    : `<span class="row-icon">${icon(kindIcon)}</span>`;
  return `<li class="row${done ? " is-done" : ""}" data-scope="${scopeOf(s)}">
    ${lead}
    <button type="button" class="row-main" data-act="shared-open" data-id="${id}"><span class="row-title">${title}</span><span class="row-meta">${meta.join("")}</span></button>
    ${avatars(s.assignee)}
  </li>`;
}
