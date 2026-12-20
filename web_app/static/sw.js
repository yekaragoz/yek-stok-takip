const CACHE_NAME = "yek-stok-pwa-v13";
const STATIC_ASSETS = [
  "/static/style.css?v=50",
  "/static/app.js?v=50",
  "/static/pages_pro.js?v=50",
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

  // Ana HTML (/) için her zaman Network-First: yeni sürüm anında görünür, çevrimdışında önbellekten açılır
  if (u.pathname === "/" || e.request.mode === "navigate") {
    e.respondWith(
      fetch(e.request, { cache: "no-store" })
        .then((r) => {
          if (r.ok) {
            const c = r.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(e.request, c)).catch(() => {});
          }
          return r;
        })
        .catch(() => caches.match(e.request))
    );
    return;
  }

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

  // Versiyonlu /static/* dosyaları için Stale-While-Revalidate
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
