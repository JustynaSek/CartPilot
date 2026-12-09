// Minimal pass-through Service Worker enabling native PWA install ("Zainstaluj aplikację")
// without caching stale API responses or outdated Angular bundles.
self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', () => {
  // Always let the browser perform normal network requests.
});
