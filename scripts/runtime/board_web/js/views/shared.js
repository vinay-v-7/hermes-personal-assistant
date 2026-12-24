import { state, todayIso, NAMES, me, other } from "../state.js";
import { escapeHtml } from "../ui.js";
import { icon } from "../icons.js";
import { scopeOf, sharedRow, avatars, listItemsHtml, segmentHtml, chipsHtml, emptyBlock, freshness } from "../rows.js";

const TABS = [["task", "To do"], ["list", "Lists"], ["note", "Notes"], ["plan", "Plans"]];
const KINDS = { task: ["task", "reminder"], list: ["list"], note: ["note"], plan: ["block", "event"] };
const EMPTY = {
  task: "Nothing to do together right now.",
  list: "No shared lists yet.",
  note: "No shared notes yet.",
  plan: "No shared plans yet.",
};

function whoOk(s) {
  const w = state.sharedWho;
  if (w === "mine") return s.assignee === me();
  if (w === "theirs") return s.assignee === other();
  if (w === "both") return s.assignee === "both";
  return true;
}

function listCard(s) {
  const items = s.items || [];
  const n = items.filter((i) => i.checked).length;
  return `<article class="card" data-scope="${scopeOf(s)}">
    <div class="card-head"><h3>${escapeHtml(s.title)}</h3><span class="count">${n} of ${items.length}</span>${avatars(s.assignee)}</div>
    <progress class="progress" max="${Math.max(items.length, 1)}" value="${n}" aria-label="${n} of ${items.length} done"></progress>
    ${listItemsHtml(items, "shared-list-check", s.id)}
    <div class="card-actions"><button type="button" class="link-btn" data-act="shared-list-add" data-id="${escapeHtml(s.id)}">${icon("plus", "icon icon-sm")}Add item</button><button type="button" class="link-btn" data-act="shared-open" data-id="${escapeHtml(s.id)}">Details</button></div>
  </article>`;
}

export function renderShared(root) {
  const today = todayIso();
  const who = [["all", "Everyone"], ["mine", "Mine"], ["theirs", `${NAMES[other()]}'s`], ["both", "Both"]];
  const items = (state.data.shared || []).filter((s) => !s.deleted_at && KINDS[state.sharedTab].includes(s.kind) && whoOk(s));
  const open = items.filter((s) => !s.done);
  const done = items.filter((s) => s.done);
  let html = segmentHtml(TABS, state.sharedTab, "shared-tab", "Shared type") + chipsHtml(who, state.sharedWho, "shared-who", "Whose items");
  if (!open.length) {
    html += emptyBlock(EMPTY[state.sharedTab]);
  } else if (state.sharedTab === "list") {
    html += `<div class="cards">${open.map(listCard).join("")}</div>`;
  } else {
    html += `<ul class="rows" role="list">${open.map((s) => sharedRow(s, today)).join("")}</ul>`;
  }
  if (done.length) {
    html += `<details class="done-group"><summary>Done (${done.length})</summary><ul class="rows" role="list">${done.map((s) => sharedRow(s, today)).join("")}</ul></details>`;
  }
  html += freshness();
  root.innerHTML = html;
}

export function sharedHeader() {
  const openCount = (state.data.shared || []).filter((s) => !s.deleted_at && !s.done).length;
  return { title: "Shared", sub: `${escapeHtml(NAMES.person1)} and ${escapeHtml(NAMES.person2)} · ${openCount} open`, display: false };
}
