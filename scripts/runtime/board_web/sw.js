// __BOARD_VERSION__ is replaced by the server with a hash of the shell files, so every deploy gets a fresh cache.
const CACHE = "board-shell-__BOARD_VERSION__";
const SHELL = [
  "./", "index.html", "app.css", "app.js", "manifest.webmanifest",
  "js/theme.js", "js/tg.js", "js/dates.js", "js/state.js", "js/icons.js", "js/api.js",
  "js/ui.js", "js/sync.js", "js/rows.js", "js/actions.js", "js/swipe.js",
  "js/views/today.js", "js/views/tasks.js", "js/views/shared.js", "js/views/library.js",
  "js/views/brief.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()),
  );
});

function withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then((v) => { clearTimeout(t); resolve(v); }, (e) => { clearTimeout(t); reject(e); });
  });
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin || url.pathname.includes("/api/") || url.pathname === "/healthz") return;

  // Page loads: network first, but never wait long. Fall back to the cached shell.
  if (req.mode === "navigate") {
    event.respondWith(
      withTimeout(fetch(req), 3000)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put("index.html", copy));
          }
          return res;
        })
        .catch(() => caches.match("index.html").then((hit) => hit || Response.error())),
    );
    return;
  }

  // Shell files: serve from cache at once, refresh in the background. Never answer with index.html.
  event.respondWith(
    caches.match(req).then((hit) => {
      const refresh = fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => hit || Response.error());
      return hit || refresh;
    }),
  );
});
