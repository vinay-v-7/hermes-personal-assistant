import { state, todayIso } from "../state.js";
import { escapeHtml } from "../ui.js";
import { icon } from "../icons.js";
import { addDays, mondayOf, longDay } from "../dates.js";
import { SCOPE_LABEL, scopeOf, listItemsHtml, segmentHtml, section, emptyBlock, addChip, freshness } from "../rows.js";

const TABS = [["lists", "Lists"], ["notes", "Notes"], ["timetable", "Timetable"]];

function lists() {
  const all = state.data.lists || [];
  if (!all.length) return emptyBlock("No lists yet.", addChip("New list"));
  const cards = all
    .map((l) => {
      const items = l.items || [];
      const n = items.filter((i) => i.checked).length;
      return `<article class="card">
        <div class="card-head"><h3>${escapeHtml(l.title)}</h3><span class="count">${n} of ${items.length}</span></div>
        <progress class="progress" max="${Math.max(items.length, 1)}" value="${n}" aria-label="${n} of ${items.length} done"></progress>
        ${listItemsHtml(items, "list-check", l.id)}
        <div class="card-actions"><button type="button" class="link-btn" data-act="list-item-add" data-id="${escapeHtml(l.id)}">${icon("plus", "icon icon-sm")}Add item</button><button type="button" class="link-btn link-danger" data-act="list-delete" data-id="${escapeHtml(l.id)}" data-title="${escapeHtml(l.title)}">Delete list</button></div>
      </article>`;
    })
    .join("");
  return `<div class="cards">${cards}</div>`;
}

function notes() {
  const all = state.data.notes || [];
  if (!all.length) return emptyBlock("No notes yet.", addChip("New note"));
  const rows = all
    .map((n) => {
      const tags = (n.tags || []).map((t) => `<span class="tag">${escapeHtml(t)}</span>`).join("");
      return `<li class="row"><span class="row-icon">${icon("note")}</span><button type="button" class="row-main" data-act="note-open" data-id="${escapeHtml(n.id)}"><span class="row-title">${escapeHtml(n.title)}</span>${n.body ? `<span class="row-preview">${escapeHtml(String(n.body).slice(0, 240))}</span>` : ""}${tags ? `<span class="row-meta">${tags}</span>` : ""}</button></li>`;
    })
    .join("");
  return `<ul class="rows" role="list">${rows}</ul>`;
}

function blockRow(b) {
  const meta = [`<span class="meta-item scope-tag">${SCOPE_LABEL[scopeOf(b)]}</span>`];
  if (b.repeat === "weekly") meta.push(`<span class="meta-item">Every week</span>`);
  if (b.notes) meta.push(`<span class="meta-item">${escapeHtml(b.notes)}</span>`);
  return `<li class="row" data-scope="${scopeOf(b)}"><span class="row-time">${escapeHtml(b.start)}<small>${escapeHtml(b.end)}</small></span><button type="button" class="row-main" data-act="block-open" data-id="${escapeHtml(b.id)}"><span class="row-title">${escapeHtml(b.title)}</span><span class="row-meta">${meta.join("")}</span></button></li>`;
}

function timetable() {
  const monday = mondayOf(todayIso());
  const blocks = state.data.blocks || [];
  const html = Array.from({ length: 7 }, (_, i) => addDays(monday, i))
    .map((d) => {
      const rows = blocks.filter((b) => b.date === d).sort((a, b) => String(a.start).localeCompare(String(b.start)));
      return rows.length ? section(longDay(d), `<ul class="rows" role="list">${rows.map(blockRow).join("")}</ul>`, { count: rows.length }) : "";
    })
    .join("");
  return html || emptyBlock("No time blocks this week.", addChip("New block"));
}

export function renderLibrary(root) {
  let html = segmentHtml(TABS, state.libraryTab, "library-tab", "Library section");
  if (state.libraryTab === "lists") html += lists();
  else if (state.libraryTab === "notes") html += notes();
  else html += timetable();
  html += freshness();
  root.innerHTML = html;
}

export function libraryHeader() {
  return { title: "Library", sub: "Private to you", display: false };
}
