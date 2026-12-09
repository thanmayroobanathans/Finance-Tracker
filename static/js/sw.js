/* Sanctum service worker: opens offline with what you have already seen.
   Static files are cached for speed. Pages are cached so they can be read offline, and are cleared on sign out.
   Nothing that changes data (POST) is ever cached or replayed here; the focus timer keeps its own queue. */
const STATIC = 'sanctum-static-v1';
const PAGES = 'sanctum-pages-v1';
const SHELL = ['/offline/', '/static/css/tokens.css', '/static/css/app.css', '/static/css/cinema.css', '/static/js/app.js', '/static/js/cosmos.js', '/static/img/icon.svg'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(STATIC).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => ![STATIC, PAGES].includes(k)).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== location.origin) return;
  if (/export|\.csv|\.json$|\/admin\//.test(url.pathname)) return; // downloads and admin go straight to the network
  if (url.pathname.startsWith('/static/')) {
    e.respondWith(caches.open(STATIC).then(async (c) => {
      const hit = await c.match(req);
      const net = fetch(req).then((r) => { if (r.ok) c.put(req, r.clone()); return r; }).catch(() => hit);
      return hit || net;
    }));
    return;
  }
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then((r) => {
      if (r.ok && !r.redirected) { const copy = r.clone(); caches.open(PAGES).then((c) => c.put(req, copy)); }
      return r;
    }).catch(async () => (await caches.match(req)) || (await caches.match('/offline/'))));
  }
});
