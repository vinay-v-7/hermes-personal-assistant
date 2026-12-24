import { state, todayIso } from "../state.js";
import { escapeHtml } from "../ui.js";
import { section, emptyBlock, freshness } from "../rows.js";

const WAITING = "Today's brief arrives at 06:30.";

function metaChips(meta) {
  if (!meta?.length) return "";
  return `<span class="row-meta">${meta
    .map((m) => `<span class="meta-item">${escapeHtml(String(m))}</span>`)
    .join("")}</span>`;
}

function briefItem(row) {
  const title = escapeHtml(row.title || row.url || "Item");
  const url = String(row.url || "").trim();
  const summary = row.summary
    ? `<span class="row-preview">${escapeHtml(String(row.summary).slice(0, 240))}</span>`
    : "";
  const tags = row.new ? `<span class="tag">New</span>` : "";
  const titleHtml = url
    ? `<button type="button" class="row-main" data-act="open-link" data-url="${escapeHtml(url)}"><span class="row-title">${title}</span>${summary}${metaChips(row.meta)}${tags}</button>`
    : `<span class="row-main"><span class="row-title">${title}</span>${summary}${metaChips(row.meta)}${tags}</span>`;
  return `<li class="row">${titleHtml}</li>`;
}

function summaryBlock(block) {
  const items = block.items || [];
  const rows = items
    .map((it) => {
      const meta = metaChips(it.meta);
      return `<li class="row"><span class="row-main"><span class="row-title">${escapeHtml(it.text || "")}</span>${meta}</span></li>`;
    })
    .join("");
  return section(block.title || "Today", `<ul class="rows" role="list">${rows}</ul>`);
}

function digestSection(sec) {
  const items = sec.items || [];
  if (!items.length) {
    return section(sec.title || sec.key || "Section", emptyBlock(sec.empty || "none"));
  }
  return section(
    sec.title || sec.key || "Section",
    `<ul class="rows" role="list">${items.map(briefItem).join("")}</ul>`,
    { count: items.length },
  );
}

export function renderBrief(root) {
  const brief = state.data?.brief;
  const today = todayIso();
  if (!brief || brief.date !== today) {
    root.innerHTML = emptyBlock(WAITING) + freshness();
    return;
  }
  let html = "";
  if (brief.greeting) {
    html += `<p class="brief-greeting">${escapeHtml(brief.greeting)}</p>`;
  }
  for (const block of brief.summary || []) {
    html += summaryBlock(block);
  }
  for (const note of brief.notes || []) {
    if (note) html += `<p class="hint">${escapeHtml(String(note))}</p>`;
  }
  for (const sec of brief.sections || []) {
    html += digestSection(sec);
  }
  html += freshness();
  root.innerHTML = html;
}

export function briefHeader() {
  return { title: "Brief", sub: "This morning's digest", display: false };
}
