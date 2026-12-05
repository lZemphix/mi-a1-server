const CACHE = "music-v1";
const ASSETS = ["/", "/static/style.css", "/static/app.js", "/manifest.webmanifest", "/static/icon.svg"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS)).then(()=>self.skipWaiting())); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim())); });
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if(u.pathname.startsWith("/api/") || u.pathname.startsWith("/media/") || u.pathname.startsWith("/temp/")) return;
  e.respondWith(caches.match(e.request).then(r => r || fetch(e.request)));
});