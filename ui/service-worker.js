const CACHE = "auto-marketplace-shell-v34";
const VERSION = "20261228modatexstore37";
const SHELL = ["/cargar", "/vender", `/ui/vender.js?v=${VERSION}`, `/ui/estilo.css?v=${VERSION}`, `/ui/iconos.css?v=${VERSION}`, "/ui/fuentes/Phosphor.woff2", "/ui/fuentes/Phosphor-Fill.woff2", `/ui/app.js?v=${VERSION}`, `/ui/tema.js?v=${VERSION}`, `/ui/instalar.js?v=${VERSION}`, "/ui/icon-192.png", "/ui/licares.svg", "/ui/logo.svg", "/manifest.json"];
self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => Promise.all(SHELL.map(async ruta => {
    const r = await fetch(ruta, { cache: "reload" });
    // Una cuenta de ventas recibe un redirect en "/cargar": no se guarda.
    if (r.ok && !r.redirected) await cache.put(ruta, r);
  }))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const claves = await caches.keys();
    await Promise.all(claves.filter(clave => clave.startsWith("auto-marketplace-shell-") && clave !== CACHE)
      .map(clave => caches.delete(clave)));
    await self.clients.claim();
  })());
});
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  if (url.pathname === "/" || url.pathname === "/tienda" || url.pathname.startsWith("/prenda/") || url.pathname.startsWith("/tienda/foto/")) return;
  event.respondWith(fetch(event.request).then(response => {
    if (response.ok && !response.redirected && response.status !== 206) {
      const copy = response.clone();
      event.waitUntil(caches.open(CACHE).then(cache => cache.put(event.request, copy)).catch(() => {}));
    }
    return response;
  }).catch(async () => {
    const cache = await caches.open(CACHE);
    const guardada = await cache.match(event.request);
    if (guardada) return guardada;
    if (event.request.mode === "navigate") return (await cache.match(url.pathname === "/vender" ? "/vender" : "/cargar")) || Response.error();
    return Response.error();
  }));
});
