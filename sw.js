/* Offline shell for دليل الدوا السعودي. Static assets only; no third-party requests.
   Bump CACHE when publishing new data or assets so returning visitors get the update. */
var PREFIX = 'dawa-sa:';
var CACHE = PREFIX + 'shell-v1';
var ASSETS = [
  './',
  './index.html',
  './assets/app.css',
  './assets/fonts/Almarai-400-arabic.woff2',
  './assets/fonts/Almarai-400-latin.woff2',
  './assets/fonts/Almarai-700-arabic.woff2',
  './assets/fonts/Almarai-700-latin.woff2',
  './assets/fonts/Almarai-800-arabic.woff2',
  './assets/fonts/Almarai-800-latin.woff2',
  './assets/app.js',
  './manifest.webmanifest',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './data/drugs.json'
];

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(CACHE).then(function (c) { return c.addAll(ASSETS); }).then(function () {
      return self.skipWaiting();
    })
  );
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k.indexOf(PREFIX) === 0 && k !== CACHE; }).map(function (k) {
        return caches.delete(k);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET' || new URL(req.url).origin !== self.location.origin) return;
  var url = new URL(req.url).pathname;
  var isData = url.indexOf('/data/') !== -1;
  var isShell = isData || req.mode === 'navigate' || /\.(?:js|css|webmanifest)$/.test(url) || url.endsWith('/');

  if (isShell) {
    // network first so a new version lands, cache when offline
    e.respondWith(
      fetch(req).then(function (res) {
        if (res && res.ok) {
          var copy = res.clone();
          caches.open(CACHE).then(function (c) { c.put(req, copy); });
        }
        return res;
      }).catch(function () {
        return caches.match(req, { ignoreSearch: true }).then(function (hit) {
          return hit || (req.mode === 'navigate' ? caches.match('./index.html') : new Response('', { status: 504 }));
        });
      })
    );
    return;
  }

  e.respondWith(
    caches.match(req, { ignoreSearch: true }).then(function (hit) {
      if (hit) return hit;
      return fetch(req).then(function (res) {
        if (res && res.ok) {
          var copy = res.clone();
          caches.open(CACHE).then(function (c) { c.put(req, copy); });
        }
        return res;
      });
    })
  );
});
