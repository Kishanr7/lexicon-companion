// Service worker: keeps the app itself (not your data) available offline so you can
// open it and save words with no connection. Network first, so updates show at once.
const CACHE = "lexicon-shell-v0.2.0";
const SHELL = ["/", "/static/library.webp", "/static/journal.webp", "/static/recall.js?v=0.2.0", "/static/app.js?v=0.2.0", "/static/pagetext.js?v=0.2.0", "/static/camera.js?v=0.2.0", "/static/styles.css?v=0.2.0", "/static/fonts/literata-latin-400-normal.woff2", "/static/fonts/literata-latin-600-normal.woff2", "/static/fonts/atkinson-hyperlegible-latin-400-normal.woff2", "/static/fonts/atkinson-hyperlegible-latin-700-normal.woff2", "/static/fonts/noto-sans-devanagari-devanagari-400-normal.woff2", "/static/fonts/noto-sans-devanagari-devanagari-600-normal.woff2", "/manifest.webmanifest",
  "/static/icons/icon.svg?v=0.2.0", "/static/icons/icon-192.png?v=0.2.0", "/static/icons/icon-512.png?v=0.2.0", "/static/icons/icon-maskable-512.png?v=0.2.0"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith("lexicon-shell-v") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); }
        return res;
      })
      .catch(() => caches.match(e.request).then((hit) => hit || (e.request.mode === "navigate" ? caches.match("/") : Response.error())))
  );
});
