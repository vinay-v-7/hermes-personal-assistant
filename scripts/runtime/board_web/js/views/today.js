import { state, todayIso } from "../state.js";
import { escapeHtml } from "../ui.js";
import { icon } from "../icons.js";
import { addDays, mondayOf, weekdayShort, dayNum, longDay, minutesOf, nowTime } from "../dates.js";
import {
  SCOPE_LABEL, scopeOf, openTasks, taskDue, taskTime, taskRow, taskMeta, isPendingDone,
  eventStartDate, eventTime, eventEnd, eventState, eventTitle, linkedEventIds,
  sharedForMe, sharedDay, sharedTime, sharedRow, avatars, section, emptyBlock, addChip, freshness,
} from "../rows.js";

function selectedDay() {
  return state.day || todayIso();
}

// Every item for one day. Each entry: { type, scope, row, start?, end? }.
export function collectDay(day) {
  const linked = linkedEventIds();
  const anytime = [];
  const timed = [];
  for (const t of openTasks()) {
    if (taskDue(t) !== day) continue;
    const start = taskTime(t);
    const item = { type: "task", scope: scopeOf(t), row: t, start, end: "" };
    (start ? timed : anytime).push(item);
  }
  for (const b of state.data?.blocks || []) {
    if (b.date !== day) continue;
    timed.push({ type: "block", scope: scopeOf(b), row: b, start: b.start || "", end: b.end || "" });
  }
  for (const e of state.events || []) {
    if (eventStartDate(e) !== day || linked.has(e.id) || eventState(e) === "cancelled") continue;
    const start = eventTime(e);
    const item = { type: "event", scope: scopeOf(e), row: e, start, end: eventEnd(e) };
    (start ? timed : anytime).push(item);
  }
  for (const s of state.data?.shared || []) {
    if (s.done || s.deleted_at || !sharedForMe(s) || sharedDay(s) !== day) continue;
    if (!["task", "reminder", "block", "event"].includes(s.kind)) continue;
    const start = sharedTime(s);
    const item = { type: "shared", scope: scopeOf(s), row: s, start, end: s.end && !String(s.end).includes("T") ? s.end : "" };
    (start ? timed : anytime).push(item);
  }
  timed.sort((a, b) => a.start.localeCompare(b.start));
  return { anytime, timed };
}

function titleOf(it) {
  return it.type === "event" ? eventTitle(it.row) : it.row.title || "";
}

function overdueTasks(today) {
  return openTasks()
    .filter((t) => {
      const d = taskDue(t);
      return d && d < today;
    })
    .sort((a, b) => taskDue(a).localeCompare(taskDue(b)));
}

function weekStrip(week, day, today) {
  const cells = Array.from({ length: 7 }, (_, i) => addDays(week, i))
    .map((d) => {
      const { anytime, timed } = collectDay(d);
      const all = [...timed, ...anytime];
      const dots = all.slice(0, 3).map((it) => `<span class="dot" data-scope="${it.scope}"></span>`).join("");
      const label = `${longDay(d)}, ${all.length} ${all.length === 1 ? "item" : "items"}`;
      return `<button type="button" class="day${d === today ? " is-today" : ""}" data-act="day" data-day="${d}" aria-pressed="${d === day}" aria-label="${escapeHtml(label)}"><span class="day-name">${weekdayShort(d)}</span><span class="day-num">${dayNum(d)}</span><span class="day-dots">${dots}</span></button>`;
    })
    .join("");
  return `<div class="week" role="group" aria-label="Week of ${escapeHtml(longDay(week))}"><button type="button" class="week-nav" data-act="week-prev" aria-label="Previous week">${icon("chevronLeft")}</button>${cells}<button type="button" class="week-nav" data-act="week-next" aria-label="Next week">${icon("chevronRight")}</button></div>`;
}

function eventAllDayRow(it) {
  const e = it.row;
  const done = eventState(e) === "done";
  return `<li class="row${done ? " is-done" : ""}" data-scope="${it.scope}"><span class="row-icon">${icon("calendar")}</span><button type="button" class="row-main" data-act="event-open" data-id="${escapeHtml(e.id)}" data-mailbox="${escapeHtml(e.mailbox || "personal")}"><span class="row-title">${escapeHtml(eventTitle(e))}</span><span class="row-meta"><span class="meta-item">All day</span><span class="meta-item scope-tag">${SCOPE_LABEL[it.scope]} calendar</span></span></button></li>`;
}

function anytimeRow(it, today) {
  if (it.type === "task") return taskRow(it.row, today, { dayKnown: true });
  if (it.type === "shared") return sharedRow(it.row, today);
  return eventAllDayRow(it);
}

function durClass(start, end) {
  if (!start || !end) return "";
  const m = minutesOf(end) - minutesOf(start);
  if (m >= 120) return " dur-l";
  if (m >= 45) return " dur-m";
  return "";
}

function nowLine(now) {
  return `<li class="tl-now" aria-label="Now, ${now}"><span>${now}</span></li>`;
}

function timelineItem(it, today) {
  const r = it.row;
  const time = `<div class="tl-time">${escapeHtml(it.start)}${it.end ? `<small>${escapeHtml(it.end)}</small>` : ""}</div>`;
  const dur = durClass(it.start, it.end);
  if (it.type === "task") {
    const id = escapeHtml(r.id);
    const title = escapeHtml(r.title || "Task");
    const done = isPendingDone("task", r.id);
    return `<li class="tl-item">${time}<div class="tl-card${done ? " is-done" : ""}" data-kind="task" data-scope="${it.scope}"><button type="button" class="check" data-act="task-done" data-id="${id}" data-title="${title}" aria-label="Mark done: ${title}"${done ? ' aria-disabled="true"' : ""}>${icon("check")}</button><button type="button" class="tl-body" data-act="task-open" data-id="${id}"><span class="row-title">${title}</span><span class="row-meta">${taskMeta(r, today, { dayKnown: true, hideTime: true })}</span></button></div></li>`;
  }
  if (it.type === "block") {
    return `<li class="tl-item">${time}<button type="button" class="tl-card${dur}" data-kind="block" data-scope="${it.scope}" data-act="block-open" data-id="${escapeHtml(r.id)}"><span class="tl-body"><span class="row-title">${escapeHtml(r.title || "Block")}</span><span class="row-meta"><span class="meta-item">${icon("block", "icon icon-sm")}Time block</span><span class="meta-item scope-tag">${SCOPE_LABEL[it.scope]}</span></span></span></button></li>`;
  }
  if (it.type === "event") {
    const done = eventState(r) === "done";
    return `<li class="tl-item">${time}<button type="button" class="tl-card${dur}${done ? " is-done" : ""}" data-kind="event" data-scope="${it.scope}" data-act="event-open" data-id="${escapeHtml(r.id)}" data-mailbox="${escapeHtml(r.mailbox || "personal")}"><span class="tl-body"><span class="row-title">${escapeHtml(eventTitle(r))}</span><span class="row-meta"><span class="meta-item">${icon("calendar", "icon icon-sm")}${SCOPE_LABEL[it.scope]} calendar</span>${done ? '<span class="meta-item">Done</span>' : ""}</span></span></button></li>`;
  }
  return `<li class="tl-item">${time}<button type="button" class="tl-card${dur}" data-kind="shared" data-scope="${it.scope}" data-act="shared-open" data-id="${escapeHtml(r.id)}"><span class="tl-body"><span class="row-title">${escapeHtml(r.title || "Shared")}</span><span class="row-meta">${avatars(r.assignee)}<span class="meta-item">Shared</span></span></span></button></li>`;
}

function timeline(items, day, today) {
  if (!items.length) return emptyBlock("Nothing scheduled.");
  const now = day === today ? nowTime() : null;
  let placed = now === null;
  const out = [];
  for (const it of items) {
    if (!placed && it.start > now) {
      out.push(nowLine(now));
      placed = true;
    }
    out.push(timelineItem(it, today));
  }
  if (!placed) out.push(nowLine(now));
  return `<ol class="timeline" role="list">${out.join("")}</ol>`;
}

function calendarNotices() {
  const out = [];
  if (state.offline) {
    out.push(`<p class="hint">Calendar events are not part of the offline copy.</p>`);
    return out.join("");
  }
  for (const mb of ["personal", "professional"]) {
    if (state.calAuth[mb]) {
      out.push(`<p class="notice">${icon("calendar", "icon icon-sm")}<span>The ${SCOPE_LABEL[mb]} calendar is not connected. Ask the bot to run the calendar auth command.</span></p>`);
    }
  }
  if (state.calError) {
    out.push(`<div class="block-error"><p>${escapeHtml(state.calError)}</p><button type="button" class="link-btn" data-act="cal-retry">Try again</button></div>`);
  }
  return out.join("");
}

export function renderToday(root) {
  const today = todayIso();
  const day = selectedDay();
  const week = state.weekStart || mondayOf(day);
  const parts = [weekStrip(week, day, today)];
  if (day !== today) {
    parts.push(`<div class="day-bar"><button type="button" class="chip" data-act="go-today">${icon("chevronLeft", "icon icon-sm")}Back to today</button></div>`);
  }
  if (day === today) {
    const overdue = overdueTasks(today);
    if (overdue.length) {
      const rows = overdue
        .map((t) => taskRow(t, today, { trailing: `<button type="button" class="link-btn" data-act="task-move" data-id="${escapeHtml(t.id)}" data-date="${today}">Move to today</button>` }))
        .join("");
      parts.push(section("Overdue", `<ul class="rows" role="list">${rows}</ul>`, { count: overdue.length, cls: "is-overdue" }));
    }
  }
  const { anytime, timed } = collectDay(day);
  if (!anytime.length && !timed.length) {
    parts.push(section(day === today ? "Today" : longDay(day), emptyBlock(`Nothing planned for ${day === today ? "today" : longDay(day)}.`, addChip("Add a task"))));
  } else {
    if (anytime.length) {
      parts.push(section("Anytime", `<ul class="rows" role="list">${anytime.map((it) => anytimeRow(it, today)).join("")}</ul>`, { count: anytime.length }));
    }
    parts.push(section("Schedule", timeline(timed, day, today), { count: timed.length || null }));
  }
  parts.push(calendarNotices());
  parts.push(freshness());
  root.innerHTML = parts.join("");
}

export function todayHeader() {
  const today = todayIso();
  const day = selectedDay();
  const { anytime, timed } = collectDay(day);
  const todo = [...anytime, ...timed].filter(
    (it) => (it.type === "task" && !isPendingDone("task", it.row.id)) || (it.type === "shared" && ["task", "reminder"].includes(it.row.kind)),
  ).length;
  const parts = [`${todo} to do`];
  if (day === today) {
    const overdue = overdueTasks(today).filter((t) => !isPendingDone("task", t.id)).length;
    if (overdue) parts.push(`<span class="late">${overdue} overdue</span>`);
    const now = nowTime();
    const next = timed.find((it) => it.start >= now);
    if (next) parts.push(`next: ${escapeHtml(titleOf(next))} ${escapeHtml(next.start)}`);
  }
  return { title: longDay(day), sub: parts.join(" · "), display: true };
}
