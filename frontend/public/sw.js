/* UniClubs service worker (PWA, doküman §14: "ana ekrana ekle").
 * Strateji:
 *  - /api ve /media hiç önbelleğe alınmaz (oturum, yoklama tokeni, kişisel veri: NFR-05).
 *  - Sayfa gezintisi: önce ağ; ağ yoksa önbellekteki uygulama kabuğu, o da yoksa offline.html.
 *  - /assets/* (Vite, adında içerik özeti olan dosyalar): önce önbellek.
 *  - Diğer statik dosyalar (ikonlar, manifest): önce ağ, yoksa önbellek.
 * Yeni sürümde CACHE adını değiştirmek yeterli; eski önbellekler activate'te silinir.
 */
const CACHE = "uniclubs-v10";
const PRECACHE = [
  "/",
  "/offline.html",
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/brand/uniclubs-logo-56.webp",
  "/brand/uniclubs-logo-112.webp",
  "/brand/birlikte-daha-fazlasi-48.webp",
  "/brand/birlikte-daha-fazlasi-96.webp",
  "/brand/firat-logo-320.png",
  "/backgrounds/kampus.jpg",
  "/backgrounds/kampus-telefon.jpg",
  "/backgrounds/kampus-gunbatimi.jpg",
  "/backgrounds/kampus-gunbatimi-telefon.jpg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

function put(request, response) {
  if (response && response.ok && response.type === "basic") {
    const copy = response.clone();
    caches.open(CACHE).then((cache) => cache.put(request, copy));
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/media/")) return;
  // Arka plan videosu parça parça (206) gelir ve önbelleğe konamaz; tarayıcı kendi yönetir.
  if (request.destination === "video" || /\.(mp4|webm)$/.test(url.pathname)) return;

  if (request.mode === "navigate") {
    // SPA: her rota aynı index.html'i kullanır; güncel kabuk "/" anahtarıyla saklanır.
    event.respondWith(
      fetch(request)
        .then((response) => put(new Request("/"), response))
        .catch(() =>
          caches.match("/").then((shell) => shell || caches.match("/offline.html")),
        ),
    );
    return;
  }

  if (url.pathname.startsWith("/assets/")) {
    event.respondWith(
      caches.match(request).then((hit) => hit || fetch(request).then((response) => put(request, response))),
    );
    return;
  }

  event.respondWith(
    fetch(request)
      .then((response) => put(request, response))
      .catch(() => caches.match(request).then((hit) => hit || Response.error())),
  );
});
