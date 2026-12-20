const CACHE_NAME = "yek-stok-pwa-v10";
const STATIC_ASSETS = [
  "/",
  "/static/style.css?v=47",
  "/static/app.js?v=47",
  "/static/pages_pro.js?v=47",
  "/manifest.json",
  "/assets/yek_logo_256.png",
  "/assets/hero_banner.webp",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(STATIC_ASSETS)).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (u.pathname.startsWith("/api/") || e.request.method !== "GET") return;

  // Görsellerde Cache-First (sıfır bekleme)
  if (u.pathname.startsWith("/assets/")) {
    e.respondWith(
      caches.match(e.request).then((cached) => cached || fetch(e.request).then((r) => {
        if (r.ok) {
          const c = r.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(e.request, c)).catch(() => {});
        }
        return r;
      }))
    );
    return;
  }

  // App-Shell (/ ve /static/*) için Stale-While-Revalidate (anında açılış + arka planda güncelleme)
  e.respondWith(
    caches.match(e.request).then((cached) => {
      const net = fetch(e.request).then((r) => {
        if (r.ok) {
          const c = r.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(e.request, c)).catch(() => {});
        }
        return r;
      }).catch(() => cached);
      return cached || net;
    })
  );
});
