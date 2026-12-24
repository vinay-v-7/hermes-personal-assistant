import { todayIso } from "./state.js";
import { addDays } from "./dates.js";
import { haptic, setBackButton, setVerticalSwipes, tgConfirm } from "./tg.js";
import { icon, hydrateIcons } from "./icons.js";

export function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

/* ---------- View transitions (modern-web-guidance: same-document-transitions) ---------- */
let currentTransition = null;

export function withTransition(update, after) {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!document.startViewTransition || reduce) {
    update();
    after?.();
    return;
  }
  // Publish a thenable before update() runs so afterPaint inside render can await it.
  // (startViewTransition invokes update synchronously before returning the transition.)
  let settle;
  const finished = new Promise((resolve) => {
    settle = resolve;
  });
  currentTransition = { finished };
  const t = document.startViewTransition(update);
  t.finished.finally(() => {
    settle();
    if (currentTransition?.finished === finished) currentTransition = null;
    after?.();
  });
}

// Run after any in-flight view transition and two animation frames (layout settled).
export function afterPaint(fn) {
  const frames = () => requestAnimationFrame(() => requestAnimationFrame(fn));
  if (currentTransition) currentTransition.finished.finally(frames);
  else frames();
}

/* ---------- Announcements and toasts ---------- */
export function announce(text) {
  const s = document.getElementById("announce");
  s.textContent = "";
  requestAnimationFrame(() => {
    s.textContent = text;
  });
}

const queued = [];
// Toasts never show while a modal sheet is open (the page behind it is inert); they wait for it to close.
export function toast(message, { actionLabel = "", onAction = null, timeout = 4000, tone = "info" } = {}) {
  if (sheetIsOpen()) {
    queued.push([message, { actionLabel, onAction, timeout, tone }]);
    return;
  }
  const region = document.getElementById("toasts");
  const el = document.createElement("div");
  el.className = "toast";
  el.dataset.tone = tone;
  const text = document.createElement("span");
  text.className = "toast-text";
  text.textContent = message;
  el.append(text);
  let timer = 0;
  const remove = () => {
    clearTimeout(timer);
    el.remove();
  };
  if (actionLabel && onAction) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "toast-action";
    b.textContent = actionLabel;
    b.addEventListener("click", () => {
      onAction();
      remove();
    });
    el.append(b);
  }
  const close = document.createElement("button");
  close.type = "button";
  close.className = "icon-btn";
  close.setAttribute("aria-label", "Dismiss");
  close.innerHTML = icon("close");
  close.addEventListener("click", remove);
  el.append(close);
  region.append(el);
  while (region.children.length > 3) region.firstElementChild.remove();
  announce(actionLabel ? `${message}. Actions available.` : message);
  const tryRemove = () => {
    if (el.contains(document.activeElement)) {
      timer = setTimeout(tryRemove, 1000);
      return;
    }
    remove();
  };
  timer = setTimeout(tryRemove, timeout);
}
export function drainToasts() {
  while (queued.length && !sheetIsOpen()) toast(...queued.shift());
}

/* ---------- Bottom sheet (modern-web-guidance: dialog, light-dismiss-a-dialog) ---------- */
const sheetEl = () => document.getElementById("sheet");
let submitHandler = null;
let closeHook = () => {};

export function setSheetCloseHook(fn) {
  closeHook = fn;
}
export function sheetIsOpen() {
  return Boolean(sheetEl()?.open);
}
export function closeSheet() {
  if (sheetIsOpen()) sheetEl().close();
}
export function setSheetError(message) {
  const err = document.getElementById("sheet-error");
  err.textContent = message;
  err.hidden = !message;
}

// body: HTML string (already escaped). foot: HTML string of type="button" actions.
// With onSubmit, the footer becomes Cancel + submit, and onSubmit(data) runs on submit.
export function openSheet({ title, body, foot = "", onSubmit = null, submitLabel = "Save" }) {
  const d = sheetEl();
  document.getElementById("sheet-title").textContent = title;
  document.getElementById("sheet-body").innerHTML = body;
  setSheetError("");
  submitHandler = onSubmit;
  const footEl = document.getElementById("sheet-foot");
  footEl.innerHTML = onSubmit
    ? `<button type="submit" class="btn" value="cancel" formnovalidate>Cancel</button><button type="submit" class="btn btn-primary" value="save">${escapeHtml(submitLabel)}</button>`
    : foot;
  footEl.hidden = !onSubmit && !foot;
  hydrateIcons(d);
  d.returnValue = "";
  if (!d.open) d.showModal();
  setBackButton(closeSheet);
  setVerticalSwipes(false);
  d.querySelector("#sheet-body [autofocus]")?.focus();
}

export function initSheet() {
  const d = sheetEl();
  const form = document.getElementById("sheet-form");

  form.addEventListener("submit", async (e) => {
    if (e.submitter?.value !== "save" || !submitHandler) return; // Cancel / Close: method="dialog" closes it
    e.preventDefault();
    const btn = e.submitter;
    const label = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Saving…";
    try {
      const data = Object.fromEntries(new FormData(form).entries());
      await submitHandler(data);
      d.close("saved");
    } catch (err) {
      setSheetError(err.message || String(err));
      haptic("error");
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
  });

  // Date chips set the date input in the same field.
  d.addEventListener("click", (e) => {
    const chip = e.target.closest("[data-set]");
    if (!chip) return;
    const input = form.elements.namedItem(chip.dataset.set);
    if (!input) return;
    input.value = chip.dataset.value;
    syncDateChips(form, chip.dataset.set);
    haptic("select");
  });
  form.addEventListener("input", (e) => {
    if (e.target.type === "date") syncDateChips(form, e.target.name);
  });

  d.addEventListener("close", () => {
    submitHandler = null;
    setVerticalSwipes(true);
    closeHook();
    drainToasts();
  });

  // Light-dismiss fallback where closedby is missing (copied from the dialog guide).
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (ev) => {
      const r = d.getBoundingClientRect();
      return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
    };
    let pressedOutside = false;
    d.addEventListener("pointerdown", (ev) => {
      pressedOutside = outside(ev);
    });
    d.addEventListener("pointerup", (ev) => {
      if (pressedOutside && outside(ev)) d.close();
    });
  }
}

function syncDateChips(form, name) {
  const value = form.elements.namedItem(name)?.value ?? "";
  for (const c of form.querySelectorAll(`[data-set="${name}"]`)) {
    c.setAttribute("aria-pressed", String(c.dataset.value === value));
  }
}

/* ---------- Confirm ---------- */
export async function confirmDelete(label) {
  const short = String(label || "this item").slice(0, 120);
  const viaTelegram = await tgConfirm("Delete?", `Delete '${short}'? This cannot be undone.`);
  if (viaTelegram !== null) return viaTelegram;
  return new Promise((resolve) => {
    const dialog = document.getElementById("confirm-dialog");
    document.getElementById("confirm-message").textContent = `Delete '${short}'? This cannot be undone.`;
    dialog.returnValue = "";
    const onClose = () => {
      dialog.removeEventListener("close", onClose);
      const value = dialog.returnValue;
      dialog.returnValue = "";
      resolve(value === "yes");
    };
    dialog.addEventListener("close", onClose);
    dialog.showModal();
  });
}

/* ---------- Form fields ---------- */
let seq = 0;
export function fieldsHtml(fields) {
  return fields.map(fieldHtml).join("");
}
function fieldHtml(f) {
  const id = `f-${++seq}`;
  const req = f.required ? " required" : "";
  const af = f.autofocus ? " autofocus" : "";
  const val = escapeHtml(f.value ?? "");
  const label = escapeHtml(f.label || "");
  const min = f.min ? ` min="${escapeHtml(f.min)}"` : "";
  switch (f.kind) {
    case "title":
      return `<label class="field field-title" for="${id}"><span class="visually-hidden">${label}</span><input id="${id}" name="${f.name}" type="text" placeholder="${label}" value="${val}" maxlength="${f.maxlength || 200}" autocomplete="off" enterkeyhint="done"${req}${af}></label>`;
    case "text":
      return `<label class="field" for="${id}">${label}<input id="${id}" name="${f.name}" type="text" value="${val}" maxlength="${f.maxlength || 200}"${req}></label>`;
    case "textarea":
      return `<label class="field" for="${id}">${label}<textarea id="${id}" name="${f.name}" rows="5" maxlength="${f.maxlength || 20000}"${req}>${val}</textarea></label>`;
    case "date":
      return `<label class="field" for="${id}">${label}<input id="${id}" name="${f.name}" type="date" value="${val}"${min}${req}></label>`;
    case "time":
      return `<label class="field" for="${id}">${label}<input id="${id}" name="${f.name}" type="time" value="${val}"${req}></label>`;
    case "datechips": {
      const today = todayIso();
      const opts = [[today, "Today"], [addDays(today, 1), "Tomorrow"]];
      if (f.allowNone) opts.push(["", "No date"]);
      const current = f.value ?? "";
      const chips = opts
        .map(([v, l]) => `<button type="button" class="chip" data-set="${f.name}" data-value="${v}" aria-pressed="${v === current}">${l}</button>`)
        .join("");
      return `<div class="field"><span id="${id}-l">${label}</span><div class="chips" role="group" aria-labelledby="${id}-l">${chips}</div><input name="${f.name}" type="date" value="${val}" aria-label="${label}: pick a date"${min}${req}></div>`;
    }
    case "segment": {
      const opts = (f.options || [])
        .map(([v, l]) => `<label><input type="radio" name="${f.name}" value="${escapeHtml(v)}"${v === f.value ? " checked" : ""}><span>${escapeHtml(l)}</span></label>`)
        .join("");
      return `<fieldset class="field seg"><legend>${label}</legend><div class="seg-options">${opts}</div></fieldset>`;
    }
    case "toggle":
      return `<label class="check-item"><input type="checkbox" name="${f.name}" value="${escapeHtml(f.value)}"${f.checked ? " checked" : ""}><span>${label}</span></label>`;
    case "row":
      return `<div class="field-row">${f.fields.map(fieldHtml).join("")}</div>`;
    default:
      return "";
  }
}
