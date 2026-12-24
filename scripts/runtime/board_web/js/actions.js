import { state, rerender, todayIso, NAMES, assigneeOptions } from "./state.js";
import { post, patch, del, enc } from "./api.js";
import { toast, openSheet, closeSheet, sheetIsOpen, confirmDelete, withTransition, fieldsHtml, escapeHtml } from "./ui.js";
import { haptic, openExternal } from "./tg.js";
import { refreshState, loadWeekEvents } from "./sync.js";
import { addDays, mondayOf, nextMonday, longDay, ago, nowTime } from "./dates.js";
import {
  SCOPE_LABEL, KIND_LABEL, scopeOf, taskDue, taskTime, taskMeta, eventStartDate, eventTime, eventEnd,
  eventState, eventTitle, sharedDay, sharedTime, avatars, whenLabel, listItemsHtml,
} from "./rows.js";
import { icon } from "./icons.js";

const DONE_DELAY = 5000;
const SCOPES = [["personal", "Personal"], ["professional", "Work"]];

export const MUTATING = new Set([
  "add", "task-done", "task-move", "task-edit", "task-delete",
  "event-done", "event-edit", "block-edit", "block-delete",
  "shared-done", "shared-edit", "shared-delete", "shared-list-check", "shared-list-add",
  "list-check", "list-item-add", "list-delete", "note-edit", "note-delete",
]);

/* ---------- Lookups and small helpers ---------- */
const findTask = (id) => (state.data?.tasks || []).find((t) => t.id === id);
const findShared = (id) => (state.data?.shared || []).find((s) => s.id === id);
const findBlock = (id) => (state.data?.blocks || []).find((b) => b.id === id);
const findNote = (id) => (state.data?.notes || []).find((n) => n.id === id);
const findList = (id) => (state.data?.lists || []).find((l) => l.id === id);
const findEvent = (id, mailbox) => (state.events || []).find((e) => e.id === id && (e.mailbox || "personal") === mailbox);

function gone() {
  toast("That item is no longer on the board.");
  refreshState({ force: true });
}
function requireTitle(value) {
  const t = String(value || "").trim();
  if (!t) throw new Error("Add a title.");
  return t;
}
function noteAuth(result) {
  if (result?.error === "auth_needed") {
    toast(`Saved. The ${SCOPE_LABEL[result.mailbox] || ""} calendar is not connected, so it was not added there. Ask the bot to run the calendar auth command.`, { timeout: 8000 });
  }
  return result;
}
function after({ calendar = false } = {}) {
  refreshState({ force: true }).then(async () => {
    if (calendar) {
      await loadWeekEvents({ force: true });
      rerender();
    }
  });
}

export function handleError(err) {
  haptic("error");
  if (err?.code === 409) {
    toast("Changed by the other person. Reloaded.");
    refreshState({ force: true });
    return;
  }
  toast(err?.message || String(err), { tone: "error", timeout: 6000 });
}

/* ---------- Done with Undo (no undo endpoint, so the request waits 5 s) ---------- */
export function scheduleDone(kind, id, title) {
  const key = `${kind}:${id}`;
  if (!id || state.pendingDone.has(key)) return;
  if (sheetIsOpen()) closeSheet();
  const run = async () => {
    state.pendingDone.delete(key);
    try {
      await post(`api/${kind === "task" ? "tasks" : "shared"}/${enc(id)}/done`);
    } catch (err) {
      handleError(err);
    }
    after({ calendar: true });
  };
  const timer = setTimeout(run, DONE_DELAY);
  state.pendingDone.set(key, { timer, run });
  haptic("light");
  rerender();
  toast(`Done: ${title}`, {
    actionLabel: "Undo",
    timeout: DONE_DELAY,
    onAction: () => {
      const pending = state.pendingDone.get(key);
      if (!pending) return;
      clearTimeout(pending.timer);
      state.pendingDone.delete(key);
      haptic("select");
      rerender();
    },
  });
}
export function flushPendingDone() {
  for (const pending of [...state.pendingDone.values()]) {
    clearTimeout(pending.timer);
    pending.run();
  }
}

/* ---------- Navigation ---------- */
export function navigate(view) {
  if (!["today", "tasks", "shared", "library", "brief"].includes(view)) return;
  haptic("select");
  if (view === state.view) {
    window.scrollTo({ top: 0, behavior: "smooth" });
    return;
  }
  withTransition(
    () => {
      state.view = view;
      rerender();
      window.scrollTo(0, 0);
    },
    () => document.getElementById("view-title")?.focus({ preventScroll: true }),
  );
  if (view === "today") loadWeekEvents().then(rerender);
}
export async function goToday() {
  withTransition(() => {
    state.day = null;
    state.weekStart = null;
    rerender();
  });
  await loadWeekEvents();
  rerender();
}
async function shiftWeek(delta) {
  const d = addDays(state.day || todayIso(), delta);
  withTransition(() => {
    state.day = d === todayIso() ? null : d;
    state.weekStart = mondayOf(d);
    rerender();
  });
  await loadWeekEvents();
  rerender();
}

/* ---------- Quick add ---------- */
const FAMILY_PRIVATE = [["task", "Task"], ["event", "Event"], ["block", "Block"], ["shared", "Shared"]];
const FAMILY_LIBRARY = [["list", "List"], ["note", "Note"], ["block", "Block"]];

function defaultDate() {
  const today = todayIso();
  return state.view === "today" && state.day && state.day > today ? state.day : today;
}

const ADD = {
  task: {
    title: "New task",
    fields: ({ keep, today, date }) => [
      { kind: "title", name: "title", label: "What needs doing?", required: true, value: keep, autofocus: true },
      { kind: "datechips", name: "date", label: "When", value: date, min: today, allowNone: true },
      { kind: "time", name: "time", label: "Time (optional)" },
      { kind: "segment", name: "scope", label: "Scope", value: "personal", options: SCOPES },
      { kind: "toggle", name: "priority", value: "high", label: "High priority" },
    ],
    submit: async (d) => {
      const title = requireTitle(d.title);
      const date = d.date || (d.time ? todayIso() : "");
      noteAuth(await post("api/tasks", { title, scope: d.scope || "personal", date, time: d.time || "", priority: d.priority === "high" ? "high" : "normal" }));
      haptic("success");
      toast("Task added.");
      after({ calendar: Boolean(date) });
    },
  },
  event: {
    title: "New event",
    fields: ({ keep, today, date }) => [
      { kind: "title", name: "title", label: "Event title", required: true, value: keep, autofocus: true },
      { kind: "segment", name: "mailbox", label: "Calendar", value: "personal", options: SCOPES },
      { kind: "datechips", name: "date", label: "Day", value: date, min: today, required: true },
      { kind: "row", fields: [{ kind: "time", name: "time", label: "Starts" }, { kind: "time", name: "end", label: "Ends" }] },
    ],
    submit: async (d) => {
      const title = requireTitle(d.title);
      if (d.time && d.end && d.end <= d.time) throw new Error("End must be after start.");
      noteAuth(await post("api/events", { title, mailbox: d.mailbox || "personal", date: d.date, time: d.time || "", end: d.end || "" }));
      haptic("success");
      toast("Event added.");
      after({ calendar: true });
    },
  },
  block: {
    title: "New time block",
    fields: ({ keep, today, date }) => [
      { kind: "title", name: "title", label: "What is the block for?", required: true, value: keep, autofocus: true },
      { kind: "datechips", name: "date", label: "Day", value: date, min: today, required: true },
      { kind: "row", fields: [{ kind: "time", name: "start", label: "Starts", required: true }, { kind: "time", name: "end", label: "Ends", required: true }] },
      { kind: "segment", name: "scope", label: "Scope", value: "personal", options: SCOPES },
      { kind: "toggle", name: "repeat", value: "weekly", label: "Repeat every week" },
      { kind: "text", name: "notes", label: "Notes (optional)" },
    ],
    submit: async (d) => {
      const title = requireTitle(d.title);
      if (d.end <= d.start) throw new Error("End must be after start.");
      noteAuth(await post("api/blocks", { title, date: d.date, start: d.start, end: d.end, scope: d.scope || "personal", repeat: d.repeat === "weekly" ? "weekly" : "none", notes: d.notes || "" }));
      haptic("success");
      toast("Block added.");
      after({ calendar: true });
    },
  },
  shared: {
    title: "Add to the shared board",
    fields: ({ keep, today }) => [
      { kind: "title", name: "title", label: "What is it?", required: true, value: keep, autofocus: true },
      { kind: "segment", name: "kind", label: "Type", value: "task", options: [["task", "To do"], ["note", "Note"], ["list", "List"]] },
      { kind: "segment", name: "assignee", label: "For", value: "both", options: assigneeOptions() },
      { kind: "datechips", name: "date", label: "When (to do only)", value: "", min: today, allowNone: true },
      { kind: "time", name: "time", label: "Time (optional)" },
      { kind: "textarea", name: "body", label: "Notes (optional)" },
    ],
    submit: async (d) => {
      const title = requireTitle(d.title);
      const isTask = d.kind === "task";
      const time = isTask ? d.time || "" : "";
      const date = isTask ? d.date || (time ? todayIso() : "") : "";
      const kind = isTask && time ? "reminder" : d.kind || "task";
      await post("api/shared", { kind, title, assignee: d.assignee || "both", date, time, body: d.body || "" });
      haptic("success");
      toast("Added to the shared board.");
      after({ calendar: Boolean(date) });
    },
  },
  note: {
    title: "New note",
    fields: ({ keep }) => [
      { kind: "title", name: "title", label: "Note title", required: true, value: keep, autofocus: true },
      { kind: "textarea", name: "body", label: "Note" },
    ],
    submit: async (d) => {
      await post("api/notes", { title: requireTitle(d.title), body: d.body || "" });
      haptic("success");
      toast("Note added.");
      after();
    },
  },
  list: {
    title: "New list",
    fields: ({ keep }) => [{ kind: "title", name: "title", label: "List name", required: true, value: keep, autofocus: true }],
    submit: async (d) => {
      await post("api/lists", { title: requireTitle(d.title) });
      haptic("success");
      toast("List added.");
      after();
    },
  },
};

function typeSwitch(type) {
  if (type === "shared" && state.view === "shared") return "";
  const fam = state.view === "library" ? FAMILY_LIBRARY : FAMILY_PRIVATE;
  const buttons = fam
    .map(([id, label]) => `<button type="button" data-act="add-type" data-value="${id}" aria-pressed="${id === type}">${label}</button>`)
    .join("");
  return `<div class="segment" role="group" aria-label="What to add">${buttons}</div>`;
}

export function openQuickAdd(type, keep = "") {
  const spec = ADD[type] || ADD.task;
  const today = todayIso();
  openSheet({
    title: spec.title,
    body: typeSwitch(type) + fieldsHtml(spec.fields({ keep, today, date: defaultDate() })),
    submitLabel: "Add",
    onSubmit: spec.submit,
  });
}
export function openAddFor(view) {
  if (view === "shared") return openQuickAdd("shared");
  if (view === "library") return openQuickAdd({ lists: "list", notes: "note", timetable: "block" }[state.libraryTab] || "list");
  return openQuickAdd("task");
}

/* ---------- Detail sheets ---------- */
function footButtons(buttons) {
  return buttons.filter(Boolean).join("");
}

function openTaskSheet(id) {
  const t = findTask(id);
  if (!t) return gone();
  const today = todayIso();
  const due = taskDue(t);
  const eid = escapeHtml(t.id);
  const etitle = escapeHtml(t.title || "Task");
  const moves = [[today, "Today"], [addDays(today, 1), "Tomorrow"], [nextMonday(today), "Next Monday"]]
    .filter(([d]) => d !== due)
    .map(([d, l]) => `<button type="button" class="chip" data-act="task-move" data-id="${eid}" data-date="${d}">${l}</button>`)
    .join("");
  openSheet({
    title: t.title || "Task",
    body: `<div class="detail" data-scope="${scopeOf(t)}"><p class="row-meta">${taskMeta(t, today)}${t.priority === "high" ? `<span class="meta-item">${icon("flag", "icon icon-sm")}High priority</span>` : ""}</p></div>
      <div class="field"><span>Move to</span><div class="chips">${moves}</div></div>`,
    foot: footButtons([
      `<button type="button" class="btn btn-danger" data-act="task-delete" data-id="${eid}" data-title="${etitle}">Delete</button>`,
      `<button type="button" class="btn" data-act="task-edit" data-id="${eid}">Edit</button>`,
      `<button type="button" class="btn btn-primary" data-act="task-done" data-id="${eid}" data-title="${etitle}">Done</button>`,
    ]),
  });
}

function openTaskForm(t) {
  const due = taskDue(t);
  const time = taskTime(t);
  openSheet({
    title: "Edit task",
    submitLabel: "Save",
    body: fieldsHtml([
      { kind: "title", name: "title", label: "Title", required: true, value: t.title, autofocus: true },
      { kind: "datechips", name: "date", label: "When", value: due },
      { kind: "time", name: "time", label: "Time", value: time },
      { kind: "segment", name: "scope", label: "Scope", value: scopeOf(t), options: SCOPES },
      { kind: "toggle", name: "priority", value: "high", label: "High priority", checked: t.priority === "high" },
    ]),
    onSubmit: async (d) => {
      const body = { title: requireTitle(d.title), scope: d.scope || scopeOf(t), priority: d.priority === "high" ? "high" : "normal" };
      const dateChanged = (d.date || "") !== due;
      const timeChanged = (d.time || "") !== time;
      if (timeChanged && d.time) {
        body.date = d.date || due || todayIso();
        body.time = d.time;
      } else if (dateChanged && d.date) {
        body.date = d.date;
        if (time) body.time = time;
      }
      noteAuth(await patch(`api/tasks/${enc(t.id)}`, body));
      haptic("success");
      toast("Task saved.");
      after({ calendar: true });
    },
  });
}

function openEventSheet(id, mailbox) {
  const e = findEvent(id, mailbox);
  if (!e) return gone();
  const st = eventState(e);
  const date = eventStartDate(e);
  const start = eventTime(e);
  const end = eventEnd(e);
  const when = start ? `${longDay(date)}, ${start}${end ? ` to ${end}` : ""}` : `${longDay(date)}, all day`;
  const body = [
    `<p class="row-meta"><span class="meta-item">${icon("calendar", "icon icon-sm")}${escapeHtml(when)}</span><span class="meta-item scope-tag">${SCOPE_LABEL[scopeOf(e)]} calendar</span>${st === "done" ? '<span class="meta-item">Done</span>' : ""}</p>`,
  ];
  if (e.location) body.push(`<p class="detail-text">${escapeHtml(e.location)}</p>`);
  if (e.description) body.push(`<p class="detail-text">${escapeHtml(String(e.description).slice(0, 600))}</p>`);
  if (!e.editable) body.push(`<p class="hint">Organised by someone else. View only here.</p>`);
  const eid = escapeHtml(e.id);
  const emb = escapeHtml(e.mailbox || "personal");
  openSheet({
    title: eventTitle(e),
    body: `<div class="detail" data-scope="${scopeOf(e)}">${body.join("")}</div>`,
    foot: footButtons([
      e.htmlLink ? `<button type="button" class="btn" data-act="open-link" data-url="${escapeHtml(e.htmlLink)}">Open in Calendar</button>` : "",
      e.editable && st === "open" ? `<button type="button" class="btn" data-act="event-edit" data-id="${eid}" data-mailbox="${emb}">Edit</button>` : "",
      e.editable && st === "open" ? `<button type="button" class="btn btn-primary" data-act="event-done" data-id="${eid}" data-mailbox="${emb}">Done</button>` : "",
    ]),
  });
}

function openEventForm(e) {
  openSheet({
    title: "Edit event",
    submitLabel: "Save",
    body: fieldsHtml([
      { kind: "title", name: "title", label: "Event title", required: true, value: eventTitle(e), autofocus: true },
      { kind: "date", name: "date", label: "Day", value: eventStartDate(e), required: true },
      { kind: "row", fields: [{ kind: "time", name: "time", label: "Starts", value: eventTime(e) }, { kind: "time", name: "end", label: "Ends", value: eventEnd(e) }] },
    ]),
    onSubmit: async (d) => {
      const title = requireTitle(d.title);
      if (d.time && d.end && d.end <= d.time) throw new Error("End must be after start.");
      noteAuth(await patch(`api/events/${enc(e.mailbox || "personal")}/${enc(e.id)}`, { title, date: d.date, time: d.time || "", end: d.end || "" }));
      haptic("success");
      toast("Event saved.");
      after({ calendar: true });
    },
  });
}

function openBlockSheet(id) {
  const b = findBlock(id);
  if (!b) return gone();
  const eid = escapeHtml(b.id);
  const lines = [
    `<p class="row-meta"><span class="meta-item">${icon("block", "icon icon-sm")}${escapeHtml(longDay(b.date))}, ${escapeHtml(b.start)} to ${escapeHtml(b.end)}</span><span class="meta-item scope-tag">${SCOPE_LABEL[scopeOf(b)]}</span>${b.repeat === "weekly" ? '<span class="meta-item">Every week</span>' : ""}</p>`,
  ];
  if (b.notes) lines.push(`<p class="detail-text">${escapeHtml(b.notes)}</p>`);
  openSheet({
    title: b.title || "Time block",
    body: `<div class="detail" data-scope="${scopeOf(b)}">${lines.join("")}</div>`,
    foot: footButtons([
      `<button type="button" class="btn btn-danger" data-act="block-delete" data-id="${eid}" data-title="${escapeHtml(b.title)}">Delete</button>`,
      `<button type="button" class="btn btn-primary" data-act="block-edit" data-id="${eid}">Edit</button>`,
    ]),
  });
}

function openBlockForm(b) {
  openSheet({
    title: "Edit time block",
    submitLabel: "Save",
    body: fieldsHtml([
      { kind: "title", name: "title", label: "Title", required: true, value: b.title, autofocus: true },
      { kind: "date", name: "date", label: "Day", value: b.date, required: true },
      { kind: "row", fields: [{ kind: "time", name: "start", label: "Starts", value: b.start, required: true }, { kind: "time", name: "end", label: "Ends", value: b.end, required: true }] },
      { kind: "text", name: "notes", label: "Notes", value: b.notes || "" },
    ]),
    onSubmit: async (d) => {
      const title = requireTitle(d.title);
      if (d.end <= d.start) throw new Error("End must be after start.");
      noteAuth(await patch(`api/blocks/${enc(b.id)}`, { title, date: d.date, start: d.start, end: d.end, notes: d.notes || "" }));
      haptic("success");
      toast("Block saved.");
      after({ calendar: true });
    },
  });
}

function openSharedSheet(id) {
  const s = findShared(id);
  if (!s) return gone();
  const today = todayIso();
  const eid = escapeHtml(s.id);
  const day = sharedDay(s);
  const time = sharedTime(s);
  const parts = [
    `<p class="row-meta">${avatars(s.assignee)}<span class="meta-item">For ${escapeHtml(NAMES[s.assignee] || s.assignee)}</span><span class="meta-item">${escapeHtml(KIND_LABEL[s.kind] || s.kind)}</span>${day || time ? `<span class="meta-item">${whenLabel(day, time, today)}</span>` : ""}</p>`,
  ];
  if (s.body) parts.push(`<p class="note-body">${escapeHtml(s.body)}</p>`);
  if (s.kind === "list") {
    parts.push(listItemsHtml(s.items || [], "shared-list-check", s.id));
    parts.push(`<div><button type="button" class="link-btn" data-act="shared-list-add" data-id="${eid}">${icon("plus", "icon icon-sm")}Add item</button></div>`);
  }
  const changed = s.updated_by ? `Changed by ${escapeHtml(NAMES[s.updated_by] || s.updated_by)}${s.updated_at ? `, ${escapeHtml(ago(s.updated_at))}` : ""}.` : "";
  const doneBy = s.done ? ` Done by ${escapeHtml(NAMES[s.done_by] || "someone")}.` : "";
  if (changed || doneBy) parts.push(`<p class="hint">${changed}${doneBy}</p>`);
  const canDone = !s.done && !["note", "list"].includes(s.kind);
  openSheet({
    title: s.title || "Shared",
    body: `<div class="detail" data-scope="${scopeOf(s)}">${parts.join("")}</div>`,
    foot: footButtons([
      `<button type="button" class="btn btn-danger" data-act="shared-delete" data-id="${eid}" data-title="${escapeHtml(s.title)}">Delete</button>`,
      `<button type="button" class="btn" data-act="shared-edit" data-id="${eid}">Edit</button>`,
      canDone ? `<button type="button" class="btn btn-primary" data-act="shared-done" data-id="${eid}" data-title="${escapeHtml(s.title)}">Done</button>` : "",
    ]),
  });
}

function openSharedForm(s) {
  openSheet({
    title: "Edit shared item",
    submitLabel: "Save",
    body: fieldsHtml([
      { kind: "title", name: "title", label: "Title", required: true, value: s.title, autofocus: true },
      { kind: "segment", name: "assignee", label: "For", value: s.assignee || "both", options: assigneeOptions() },
      { kind: "textarea", name: "body", label: "Notes", value: s.body || "" },
    ]),
    onSubmit: async (d) => {
      const fresh = findShared(s.id) || s;
      await patch(`api/shared/${enc(s.id)}`, { title: requireTitle(d.title), assignee: d.assignee || "both", body: d.body || "", version: fresh.version });
      haptic("success");
      toast("Shared item saved.");
      after({ calendar: true });
    },
  });
}

function openNoteSheet(id) {
  const n = findNote(id);
  if (!n) return gone();
  const eid = escapeHtml(n.id);
  const tags = (n.tags || []).map((t) => `<span class="tag">${escapeHtml(t)}</span>`).join("");
  openSheet({
    title: n.title || "Note",
    body: `${tags ? `<p class="row-meta">${tags}</p>` : ""}<p class="note-body">${escapeHtml(n.body || "")}</p>`,
    foot: footButtons([
      `<button type="button" class="btn btn-danger" data-act="note-delete" data-id="${eid}" data-title="${escapeHtml(n.title)}">Delete</button>`,
      `<button type="button" class="btn btn-primary" data-act="note-edit" data-id="${eid}">Edit</button>`,
    ]),
  });
}

function openNoteForm(n) {
  openSheet({
    title: "Edit note",
    submitLabel: "Save",
    body: fieldsHtml([
      { kind: "title", name: "title", label: "Title", required: true, value: n.title, autofocus: true },
      { kind: "textarea", name: "body", label: "Note", value: n.body || "" },
    ]),
    onSubmit: async (d) => {
      await patch(`api/notes/${enc(n.id)}`, { title: requireTitle(d.title), body: d.body || "" });
      haptic("success");
      toast("Note saved.");
      after();
    },
  });
}

function openItemForm(title, onText) {
  openSheet({
    title,
    submitLabel: "Add",
    body: fieldsHtml([{ kind: "title", name: "text", label: "Item", required: true, autofocus: true }]),
    onSubmit: async (d) => {
      await onText(requireTitle(d.text));
      haptic("success");
    },
  });
}

/* ---------- Action table: data-act value -> handler(el, ev) ---------- */
export const ACTIONS = {
  nav: (el) => navigate(el.dataset.value),
  refresh: async () => {
    const b = document.getElementById("sync");
    b?.setAttribute("aria-busy", "true");
    try {
      await refreshState({ force: true });
      await loadWeekEvents({ force: true });
      rerender();
      haptic("select");
    } finally {
      b?.removeAttribute("aria-busy");
    }
  },
  retry: () => ACTIONS.refresh(),
  "cal-retry": async () => {
    await loadWeekEvents({ force: true });
    rerender();
  },
  day: (el) => {
    const d = el.dataset.day;
    haptic("select");
    withTransition(() => {
      state.day = d === todayIso() ? null : d;
      state.weekStart = mondayOf(d);
      rerender();
    });
  },
  "go-today": () => goToday(),
  "week-prev": () => shiftWeek(-7),
  "week-next": () => shiftWeek(7),
  filter: (el) => {
    state.taskFilter = el.dataset.value;
    haptic("select");
    rerender();
  },
  "shared-tab": (el) => {
    state.sharedTab = el.dataset.value;
    haptic("select");
    rerender();
  },
  "shared-who": (el) => {
    state.sharedWho = el.dataset.value;
    haptic("select");
    rerender();
  },
  "library-tab": (el) => {
    state.libraryTab = el.dataset.value;
    haptic("select");
    rerender();
  },
  add: () => openAddFor(state.view),
  "add-type": (el) => openQuickAdd(el.dataset.value, document.querySelector('#sheet-form [name="title"]')?.value || ""),
  "open-link": (el) => openExternal(el.dataset.url || ""),

  "task-open": (el) => openTaskSheet(el.dataset.id),
  "task-done": (el) => {
    if (el.getAttribute("aria-disabled") === "true") return;
    scheduleDone("task", el.dataset.id, el.dataset.title || "Task");
  },
  "task-move": async (el) => {
    const t = findTask(el.dataset.id);
    if (!t) return gone();
    const date = el.dataset.date;
    const time = taskTime(t);
    const body = { date };
    // Keep the time unless it has already passed today (the server rejects past times).
    if (time && !(date === todayIso() && time <= nowTime())) body.time = time;
    noteAuth(await patch(`api/tasks/${enc(t.id)}`, body));
    if (sheetIsOpen()) closeSheet();
    haptic("success");
    toast(`Moved: ${t.title}`);
    after({ calendar: true });
  },
  "task-edit": (el) => {
    const t = findTask(el.dataset.id);
    if (!t) return gone();
    openTaskForm(t);
  },
  "task-delete": async (el) => {
    if (!(await confirmDelete(el.dataset.title))) return;
    await del(`api/tasks/${enc(el.dataset.id)}`);
    closeSheet();
    haptic("success");
    toast("Task deleted.");
    after({ calendar: true });
  },

  "event-open": (el) => openEventSheet(el.dataset.id, el.dataset.mailbox || "personal"),
  "event-edit": (el) => {
    const e = findEvent(el.dataset.id, el.dataset.mailbox || "personal");
    if (!e) return gone();
    openEventForm(e);
  },
  "event-done": async (el) => {
    await post(`api/events/${enc(el.dataset.mailbox || "personal")}/${enc(el.dataset.id)}/done`);
    closeSheet();
    haptic("success");
    toast("Event marked done.");
    await loadWeekEvents({ force: true });
    rerender();
  },

  "block-open": (el) => openBlockSheet(el.dataset.id),
  "block-edit": (el) => {
    const b = findBlock(el.dataset.id);
    if (!b) return gone();
    openBlockForm(b);
  },
  "block-delete": async (el) => {
    if (!(await confirmDelete(el.dataset.title))) return;
    await del(`api/blocks/${enc(el.dataset.id)}`);
    closeSheet();
    haptic("success");
    toast("Block deleted.");
    after({ calendar: true });
  },

  "shared-open": (el) => openSharedSheet(el.dataset.id),
  "shared-done": (el) => {
    if (el.getAttribute("aria-disabled") === "true") return;
    scheduleDone("shared", el.dataset.id, el.dataset.title || "Shared item");
  },
  "shared-edit": (el) => {
    const s = findShared(el.dataset.id);
    if (!s) return gone();
    openSharedForm(s);
  },
  "shared-delete": async (el) => {
    if (!(await confirmDelete(el.dataset.title))) return;
    await del(`api/shared/${enc(el.dataset.id)}`);
    closeSheet();
    haptic("success");
    toast("Removed from the shared board.");
    after({ calendar: true });
  },
  "shared-list-check": async (el) => {
    const s = findShared(el.dataset.id);
    if (!s) return gone();
    const items = (s.items || []).map((i) => (i.id === el.dataset.item ? { ...i, checked: el.checked } : i));
    await patch(`api/shared/${enc(s.id)}`, { items, version: s.version });
    haptic("select");
    await refreshState({ force: true });
  },
  "shared-list-add": (el) => {
    const s = findShared(el.dataset.id);
    if (!s) return gone();
    openItemForm(`Add to ${s.title}`, async (text) => {
      const fresh = findShared(s.id) || s;
      await patch(`api/shared/${enc(s.id)}`, { items: [...(fresh.items || []), { text }], version: fresh.version });
      after();
    });
  },

  "list-check": async (el) => {
    await patch(`api/lists/${enc(el.dataset.id)}/items/${enc(el.dataset.item)}`, { checked: el.checked });
    haptic("select");
    after();
  },
  "list-item-add": (el) => {
    const l = findList(el.dataset.id);
    if (!l) return gone();
    openItemForm(`Add to ${l.title}`, async (text) => {
      await post(`api/lists/${enc(l.id)}/items`, { text });
      after();
    });
  },
  "list-delete": async (el) => {
    if (!(await confirmDelete(el.dataset.title))) return;
    await del(`api/lists/${enc(el.dataset.id)}`);
    haptic("success");
    toast("List deleted.");
    after();
  },

  "note-open": (el) => openNoteSheet(el.dataset.id),
  "note-edit": (el) => {
    const n = findNote(el.dataset.id);
    if (!n) return gone();
    openNoteForm(n);
  },
  "note-delete": async (el) => {
    if (!(await confirmDelete(el.dataset.title))) return;
    await del(`api/notes/${enc(el.dataset.id)}`);
    closeSheet();
    haptic("success");
    toast("Note deleted.");
    after();
  },
};
