import { state, todayIso } from "../state.js";
import { addDays, mondayOf } from "../dates.js";
import { scopeOf, openTasks, taskDue, taskTime, taskRow, section, emptyBlock, chipsHtml, freshness } from "../rows.js";

const FILTERS = [
  ["all", "All"],
  ["personal", "Personal"],
  ["professional", "Work"],
  ["email", "From email"],
  ["high", "High"],
];

function matches(t, f) {
  if (f === "personal" || f === "professional") return scopeOf(t) === f;
  if (f === "email") return t.source === "email";
  if (f === "high") return t.priority === "high";
  return true;
}

function byWhen(a, b) {
  const da = taskDue(a) || "9999";
  const db = taskDue(b) || "9999";
  if (da !== db) return da.localeCompare(db);
  const pa = a.priority === "high" ? 0 : 1;
  const pb = b.priority === "high" ? 0 : 1;
  if (pa !== pb) return pa - pb;
  return (taskTime(a) || "99").localeCompare(taskTime(b) || "99");
}

export function renderTasks(root) {
  const today = todayIso();
  const tomorrow = addDays(today, 1);
  const weekEnd = addDays(mondayOf(today), 6);
  const open = openTasks();
  const filters = FILTERS.map(([id, label]) => [id, label, open.filter((t) => matches(t, id)).length]);
  const rows = open.filter((t) => matches(t, state.taskFilter)).sort(byWhen);
  const groups = [["Overdue", []], ["Today", []], ["Tomorrow", []], ["This week", []], ["Later", []], ["No date", []]];
  const g = Object.fromEntries(groups);
  for (const t of rows) {
    const d = taskDue(t);
    if (!d) g["No date"].push(t);
    else if (d < today) g.Overdue.push(t);
    else if (d === today) g.Today.push(t);
    else if (d === tomorrow) g.Tomorrow.push(t);
    else if (d <= weekEnd) g["This week"].push(t);
    else g.Later.push(t);
  }
  let html = chipsHtml(filters, state.taskFilter, "filter", "Filter tasks");
  if (!rows.length) {
    html += emptyBlock(state.taskFilter === "all" ? "No open tasks. Add one with the Add button." : "No open tasks match this filter.");
  }
  for (const [name, list] of groups) {
    if (!list.length) continue;
    const items = list.map((t) => taskRow(t, today, { dayKnown: name === "Today", swipe: true })).join("");
    html += section(name, `<ul class="rows" role="list">${items}</ul>`, { count: list.length, cls: name === "Overdue" ? "is-overdue" : "" });
  }
  html += freshness();
  root.innerHTML = html;
}

export function tasksHeader() {
  const today = todayIso();
  const open = openTasks();
  const overdue = open.filter((t) => {
    const d = taskDue(t);
    return d && d < today;
  }).length;
  return { title: "Tasks", sub: `${open.length} open${overdue ? ` · <span class="late">${overdue} overdue</span>` : ""}`, display: false };
}
