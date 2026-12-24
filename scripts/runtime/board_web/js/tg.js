export const tg = window.Telegram?.WebApp ?? null;

// initData from the SDK, or from the launch hash when telegram.org's script is slow or blocked.
export function initData() {
  if (tg?.initData) return tg.initData;
  try {
    const cached = sessionStorage.getItem("tgInit");
    if (cached) return cached;
    const raw = new URLSearchParams(location.hash.slice(1)).get("tgWebAppData");
    if (raw) {
      sessionStorage.setItem("tgInit", raw);
      return raw;
    }
  } catch {
    /* storage blocked */
  }
  return "";
}

export function tgAtLeast(version) {
  return Boolean(tg && typeof tg.isVersionAtLeast === "function" && tg.isVersionAtLeast(version));
}

function rgbToHex(rgb) {
  const m = String(rgb).match(/\d+(\.\d+)?/g);
  if (!m || m.length < 3) return null;
  return "#" + m.slice(0, 3).map((n) => Math.round(Number(n)).toString(16).padStart(2, "0")).join("");
}

// Paints Telegram's own header, background and bottom bar with our ground colour.
// Custom properties hold unresolved light-dark() text, so read the body's computed colour instead.
export function syncChromeColors() {
  if (!tg) return;
  const ground = rgbToHex(getComputedStyle(document.body).backgroundColor);
  if (!ground) return;
  try {
    if (tgAtLeast("6.9")) tg.setHeaderColor(ground);
    if (tgAtLeast("6.1")) tg.setBackgroundColor(ground);
    if (tgAtLeast("7.10")) tg.setBottomBarColor(ground);
  } catch {
    /* older clients */
  }
}

function applyTheme() {
  // Outside Telegram the Telegram script still reports "light"; keep the system setting then.
  if (tg?.platform && tg.platform !== "unknown" && (tg.colorScheme === "dark" || tg.colorScheme === "light")) {
    document.documentElement.dataset.theme = tg.colorScheme;
  }
  syncChromeColors();
}

export function initTelegram() {
  if (!tg) return;
  try {
    tg.ready();
    tg.expand();
  } catch {
    /* ignore */
  }
  applyTheme();
  tg.onEvent?.("themeChanged", applyTheme);
}

export function haptic(kind = "light") {
  const h = tg?.HapticFeedback;
  if (!h || !tgAtLeast("6.1")) return;
  try {
    if (kind === "success" || kind === "error" || kind === "warning") h.notificationOccurred(kind);
    else if (kind === "select") h.selectionChanged();
    else h.impactOccurred("light");
  } catch {
    /* ignore */
  }
}

let backHandler = null;
export function setBackButton(handler) {
  const bb = tg?.BackButton;
  if (!bb || !tgAtLeast("6.1")) return;
  if (backHandler) bb.offClick(backHandler);
  backHandler = handler || null;
  if (backHandler) {
    bb.onClick(backHandler);
    bb.show();
  } else {
    bb.hide();
  }
}

export function setVerticalSwipes(enabled) {
  if (!tgAtLeast("7.7")) return;
  try {
    if (enabled) tg.enableVerticalSwipes();
    else tg.disableVerticalSwipes();
  } catch {
    /* ignore */
  }
}

// Resolves true or false from Telegram's native popup, or null when it is not available.
export function tgConfirm(title, message) {
  if (!tg || !tgAtLeast("6.2")) return Promise.resolve(null);
  return new Promise((resolve) => {
    try {
      tg.showPopup(
        {
          title: String(title).slice(0, 64),
          message: String(message).slice(0, 256),
          buttons: [
            { id: "yes", type: "destructive", text: "Delete" },
            { id: "no", type: "cancel" },
          ],
        },
        (id) => resolve(id === "yes"),
      );
    } catch {
      resolve(null);
    }
  });
}

export function openExternal(url) {
  if (!/^https:\/\//.test(url)) return;
  if (tg && tgAtLeast("6.1")) tg.openLink(url);
  else window.open(url, "_blank", "noopener");
}
