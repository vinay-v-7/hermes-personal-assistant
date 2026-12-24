// Sets the theme and owner accent before first paint. Classic script: no imports.
(function () {
  var root = document.documentElement;
  var tg = window.Telegram && window.Telegram.WebApp;
  // Outside Telegram the Telegram script still reports "light", so only trust it inside the app.
  var inTelegram = tg && tg.platform && tg.platform !== "unknown";
  if (inTelegram && (tg.colorScheme === "dark" || tg.colorScheme === "light")) {
    root.dataset.theme = tg.colorScheme;
  }
  if (!root.dataset.theme && window.matchMedia) {
    root.dataset.theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  try {
    var owner = localStorage.getItem("owner");
    if (owner === "person1" || owner === "person2") root.dataset.owner = owner;
  } catch (e) {
    /* storage blocked */
  }

  // Boot watchdog: if the app never starts (module failed to load), say so instead of a silent skeleton.
  setTimeout(function () {
    if (window.__boardBooted) return;
    var v = document.getElementById("view-today");
    if (!v) return;
    v.removeAttribute("aria-busy");
    v.innerHTML = '<div class="block-error" role="alert"><p>The board is taking too long to start.</p>' +
      '<p class="hint">Check that Tailscale is on and the computer is awake.</p>' +
      '<button type="button" class="btn">Reload</button></div>';
    v.querySelector("button").addEventListener("click", function () { location.reload(); });
  }, 12000);
})();
