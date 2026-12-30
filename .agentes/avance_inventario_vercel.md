# Corrección de Inventario y Publicar (27-12-2026)

- [x] Recuperar el paquete v20 y respaldar los archivos originales.
- [x] Corregir el JavaScript y renovar la caché del panel local.
- [x] Integrar la corrección en la base con tienda, carga, logo y firma.
- [x] Verificar 63 fichas por la API local en una prueba de solo lectura.
- [x] Probar Publicar → Aprobar → Hacerlo ahora con una sola ficha simulada.
- [x] Validar roles, fuentes vencidas, aprobación repetida y cola vacía.
- [x] Validar el paquete y preparar las capturas antes/después de escritorio y celular.
- [x] Restablecer sesión obligatoria para catálogo y PDF en modo remoto local.
- [x] Preparar y vincular una copia del paquete fuera de Git.
- [ ] Desplegar el paquete con acceso a Vercel.
- [ ] Probar la publicación real autorizada de una sola prenda desde Publicar, con acceso al Monitor.
- [ ] Entregar por Telegram los diez pares de capturas preparados.

El paquete aislado pasa 118/118 y el panel local final pasa 109/109. El catálogo y su PDF devuelven 401 sin sesión ni rol en modo remoto, y 200 para administración y ventas. El panel de la PC conserva el acceso. Respaldos app.py.bak.20261227b y test_auto_marketplace.py.bak.20261227.

Código preparado en work/vercel-inventario-20261227. Despliegue en work/qa-inventario-20261227/paquete-vercel. Capturas, resultados y respaldos en work/qa-inventario-20261227. Respaldos locales ui/inventario.js.bak.20261227b y ui/service-worker.js.bak.20261227.

PENDIENTE: la sesión no pudo conectarse con Vercel, Monitor :8095 ni Telegram. Al retomar, verificar el despliegue más reciente, preparar una copia del paquete fuera del repositorio, validar las rutas en vivo y probar desde Publicar con una sola prenda aprobada en la cola.

Copia fuera de Git vinculada a auto-marketplace: C:\Users\percy\AppData\Local\Temp\automp-vercel-listo-8owphvou. El CLI oficial no pudo conectar con la API de Vercel. El Monitor escucha en :8095, pero la sesión no se pudo conectar. Telegram no confirmó ningún par. Las comparativas del acceso al catálogo están en capturas/catalogo_despues_*.marcado.comparacion.png.
2026-12-27 09:12. Producción observada en Chrome con 9TmtTHnTM3Xh1PHNv9xuXegjrpro y caché v14-modastore. Inventario se queda en Cargando y Tienda devuelve 404. El dashboard del proyecto percy-s-projects1/auto-marketplace ofrece publicar en el mismo dominio arrastrando el paquete. PENDIENTE: autorización para usar Vercel Drop como alternativa al script mientras la terminal tenga bloqueada la red.
ZIP preparado para Vercel Drop: work/qa-inventario-20261227/Auto-Marketplace-v21-inventario.zip. Se verificaron sus 45 archivos contra el paquete probado. El proyecto existente es https://vercel.com/percy-s-projects1/auto-marketplace.
