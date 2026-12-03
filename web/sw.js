const CACHE_NAME = 'nn-remote-v1.1.0';
const ASSETS = [
  '/nn/',
  '/nn/index.html',
  '/nn/styles.css',
  '/nn/pair-store.js',
  '/nn/touch-engine.js',
  '/nn/app.js',
  '/nn/manifest.json',
  '/nn/assets/icons/icon-192.png',
  '/nn/assets/icons/icon-512.png',
  '/nn/assets/icons/apple-touch-icon.png',
];

self.addEventListener('install', (e) => {
  e.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(ASSETS))
      .catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys
          .filter((key) => key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin) return;
  if (
    url.pathname.includes('/api/') ||
    url.pathname.includes('/ws') ||
    url.pathname === '/pair' ||
    url.searchParams.has('token') ||
    url.searchParams.has('pair')
  ) {
    return;
  }

  e.respondWith(
    fetch(e.request)
      .then((resp) => {
        if (resp && resp.ok && resp.type === 'basic') {
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((c) => c.put(e.request, copy)).catch(() => {});
        }
        return resp;
      })
      .catch(() => caches.match(e.request))
  );
});
