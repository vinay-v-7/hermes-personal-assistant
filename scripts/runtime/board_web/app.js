import { state, setRenderer, todayIso, setPeople, hasTwoPeople } from "./js/state.js";
import { initTelegram, setBackButton, haptic } from "./js/tg.js";
import { hydrateIcons } from "./js/icons.js";
import { initSheet, setSheetCloseHook, sheetIsOpen, closeSheet, toast, afterPaint } from "./js/ui.js";
import { refreshState, loadWeekEvents, startPolling } from "./js/sync.js";
import { ACTIONS, MUTATING, handleError, flushPendingDone, navigate, goToday, scheduleDone } from "./js/actions.js";
import { enhanceSwipe, clearSwipe } from "./js/swipe.js";
import { taskDue } from "./js/rows.js";
import { clientLog } from "./js/api.js";
import { renderToday, todayHeader } from "./js/views/today.js";
import { renderTasks, tasksHeader } from "./js/views/tasks.js";
import { renderShared, sharedHeader } from "./js/views/shared.js";
import { renderLibrary, libraryHeader } from "./js/views/library.js";
import { renderBrief, briefHeader } from "./js/views/brief.js";

const VIEWS = {
  today: { render: renderToday, header: todayHeader },
  tasks: { render: renderTasks, header: tasksHeader },
  shared: { render: renderShared, header: sharedHeader },
  library: { render: renderLibrary, header: libraryHeader },
  brief: { render: renderBrief, header: briefHeader },
};

function updateBackButton() {
  if (sheetIsOpen()) return setBackButton(closeSheet);
  if (state.view !== "today") return setBackButton(() => navigate("today"));
  if (state.day && state.day !== todayIso()) return setBackButton(() => goToday());
  return setBackButton(null);
}

function updateBadges() {
  const today = todayIso();
  const n = (state.data?.tasks || []).filter((t) => {
    if (t.done === true || state.pendingDone.has(`task:${t.id}`)) return false;
    const d = taskDue(t);
    return d && d < today;
  }).length;
  const badge = document.getElementById("badge-tasks");
  badge.hidden = n === 0;
  badge.textContent = String(n);
  badge.closest(".tab").setAttribute("aria-label", n ? `Tasks, ${n} overdue` : "Tasks");
}

// Rebuilding a view with innerHTML loses focus; put it back on the same control.
function focusKey(el) {
  const d = el?.dataset;
  if (!d?.act || el.closest(".tabbar") || el.closest("dialog")) return null;
  let key = `[data-act="${CSS.escape(d.act)}"]`;
  if (d.value) key += `[data-value="${CSS.escape(d.value)}"]`;
  if (d.id) key += `[data-id="${CSS.escape(d.id)}"]`;
  if (d.day) key += `[data-day="${CSS.escape(d.day)}"]`;
  if (d.item) key += `[data-item="${CSS.escape(d.item)}"]`;
  return key;
}

function render() {
  if (!state.data) return;
  const root = document.documentElement;
  if (root.dataset.owner !== state.data.profile) {
    root.dataset.owner = state.data.profile;
    try {
      localStorage.setItem("owner", state.data.profile);
    } catch {
      /* ignore */
    }
  }
  document.getElementById("mark").textContent = String(state.data.name || "?").slice(0, 1);
  document.getElementById("demo-badge").hidden = !state.data.demo;
  const key = focusKey(document.activeElement);
  const view = VIEWS[state.view];
  const head = view.header();
  const h1 = document.getElementById("view-title");
  h1.textContent = head.title;
  h1.classList.toggle("display", Boolean(head.display));
  document.getElementById("view-sub").innerHTML = head.sub; // names are escaped in each header
  // Drop swipe observers before hiding Tasks; a [hidden] track reports ratio 0 and would commit Done.
  clearSwipe();
  for (const section of document.querySelectorAll(".view")) section.hidden = section.dataset.view !== state.view;
  for (const tab of document.querySelectorAll(".tab")) {
    if (tab.dataset.value === "shared") tab.hidden = !hasTwoPeople();
    if (tab.dataset.value === state.view) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  const addBtn = document.getElementById("add-btn");
  if (addBtn) addBtn.hidden = state.view === "brief";
  const el = document.getElementById(`view-${state.view}`);
  el.removeAttribute("aria-busy");
  view.render(el);
  // Re-arm after paint / view-transition so a mid-transition empty intersection is ignored.
  if (state.view === "tasks") {
    const target = el;
    afterPaint(() => {
      if (state.view !== "tasks") return;
      if (document.getElementById("view-tasks") !== target) return;
      enhanceSwipe(target, (id, title) => scheduleDone("task", id, title));
    });
  }
  if (key) el.querySelector(key)?.focus({ preventScroll: true });
  updateBackButton();
  updateBadges();
}

document.addEventListener("click", async (ev) => {
  const el = ev.target.closest("[data-act]");
  if (!el) return;
  const act = el.dataset.act;
  const handler = ACTIONS[act];
  if (!handler) return;
  if (MUTATING.has(act) && state.offline) {
    ev.preventDefault(); // also reverts a checkbox toggle
    haptic("warning");
    toast("Computer offline. View only.");
    return;
  }
  try {
    await handler(el, ev);
  } catch (err) {
    if (el.type === "checkbox") el.checked = !el.checked; // the request failed: undo the visual toggle
    handleError(err);
  }
});

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") flushPendingDone();
});
window.addEventListener("pagehide", flushPendingDone);

setRenderer(render);
setSheetCloseHook(updateBackButton);
hydrateIcons(document);
initSheet();
initTelegram();
startPolling();

// Paint the saved copy at once, then replace it with live state. Calendar loads after first paint.
function paintFromSnapshot() {
  try {
    const raw = localStorage.getItem("snapshot");
    const snap = raw ? JSON.parse(raw) : null;
    if (snap?.data) {
      state.data = snap.data;
      setPeople(snap.data.people, snap.data.timezone);
      state.rev = snap.data.rev;
      render();
    }
  } catch {
    /* no usable snapshot */
  }
}
paintFromSnapshot();
refreshState({ force: true }).then(() => {
  render();
  loadWeekEvents().then(render).catch(() => {});
});

window.addEventListener("error", (e) => clientLog(`js error: ${e.message} @${e.filename}:${e.lineno}`));
window.addEventListener("unhandledrejection", (e) => clientLog(`unhandled: ${e.reason?.message || e.reason}`));

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}
window.__boardBooted = true;
