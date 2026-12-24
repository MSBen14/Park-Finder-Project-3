// Always tries the network first, so alerts are fresh whenever there's a signal.
// Without one, pages opened before are shown from the saved copy; app.js labels
// them with their age. Alerts, checklists and ratings from /api are never saved.
const PAGES = "pages-v1";
const ASSETS = "assets-v1";
const MAX_PAGES = 80;

self.addEventListener("install", event => {
  event.waitUntil(caches.open(ASSETS)
    .then(c => c.addAll(["/offline", "/statics/css/style.css", "/statics/js/app.js"]))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => ![PAGES, ASSETS].includes(k)).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function cacheFor(request) {
  const url = new URL(request.url);
  if (url.origin === location.origin) {
    if (request.mode === "navigate") return PAGES;
    if (url.pathname.startsWith("/statics/")) return ASSETS;
    if (["/api/parks", "/api/campgrounds"].includes(url.pathname)) return ASSETS;
  } else if (url.hostname === "unpkg.com") return ASSETS;  // map library
  return null;
}

async function save(name, request, response) {
  const cache = await caches.open(name);
  await cache.put(request, response);
  if (name === PAGES) {
    const keys = await cache.keys();
    await Promise.all(keys.slice(0, Math.max(0, keys.length - MAX_PAGES)).map(k => cache.delete(k)));
  }
}

self.addEventListener("fetch", event => {
  const { request } = event;
  const name = request.method === "GET" && cacheFor(request);
  if (!name) return;
  event.respondWith((async () => {
    try {
      const response = await fetch(request);
      // "opaque" is a normal result for the map library's cross-site files.
      if ((response.ok && !response.redirected) || response.type === "opaque") {
        event.waitUntil(save(name, request, response.clone()));
      }
      return response;
    } catch (err) {
      const saved = await caches.match(request);
      if (saved) return saved;
      if (request.mode === "navigate") return caches.match("/offline");
      throw err;
    }
  })());
});
