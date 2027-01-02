// Lets the app open without internet. Online, the newest version is always used.
const CACHE = 'stock-tracker-v1';
const SHELL = ['./', 'manifest.webmanifest', 'icons/icon-192.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  const own = url.origin === self.location.origin;
  if (e.request.method !== 'GET' || !(own || url.hostname === 'cdn.jsdelivr.net')) return; // Google, prices and news go straight through
  const page = e.request.mode === 'navigate';
  const other = /\/(privacy|terms)\.html$/.test(url.pathname); // must not take the place of the saved app
  const key = page && !other ? './' : e.request;
  e.respondWith((async () => {
    try {
      const res = await fetch(page ? new Request(e.request.url, { cache: 'no-cache' }) : e.request);
      if (res.ok || res.type === 'opaque') { const copy = res.clone(); e.waitUntil(caches.open(CACHE).then(c => c.put(key, copy))); }
      return res;
    } catch (err) {
      return (await caches.match(key)) || Response.error();
    }
  })());
});
