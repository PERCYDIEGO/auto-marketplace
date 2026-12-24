# Landing pública de ModaTexStore (claude, 2026-12-23)
Maquetas: `D:\proyectos\licares-solutions\propuestas_webs\landing_modatexstore` (v1 perchero, v2 catálogo, v3 pasarela; `capturar.py` regenera las láminas).
- [x] Validación: producción (rama firma-licares, 1fbcedf) 108/108 pruebas OK; carpeta principal 108/109, falla `test_aprobaciones_aparecen_en_la_vista_de_la_vendedora` (401: el primer /entrar no simula `nube.entrar`; causa leída, no probada).
- [x] Council UX, UI, accesibilidad/seguridad y correcciones en las maquetas
- [x] Percy eligió la VERSIÓN 1 (23-12-2026), sin filtros. PENDIENTE: número de WhatsApp de la tienda
- [ ] En curso en worktree `.claude/worktrees/landing`, rama `landing-clientes`
- [ ] Implementar DESDE firma-licares (main no tiene el nombre/logo nuevos)
## Lista para implementar
- `/` = landing; panel de carga pasa a `/cargar`; con sesión `/` va a `_inicio_sesion()`; en la PC `/entrar` → `/cargar`.
- LIBRES: solo `/`, `/api/publico/prendas`, foto pública (autorizar por url_rule) y estáticos. NO liberar `/api/catalogo` ni `/foto/`.
- Filtro público: estado publicado Y vendible(); excluir si hay `precio_pendiente`. Foto: mismo filtro y `nombre in fotos` antes de leer.
- Lista blanca de campos: id público, título, precio, talla, tipo, condición, fotos. NO reutilizar `tarjeta()`.
- Enlaces a `/cargar`: index, inventario, mensajes, inventario.js (`/?editar=`), app.js; manifest `start_url` + `id:"/"`; service-worker (versión, SHELL, respaldo; no cachear landing).
- `/ui` rechaza .ttf; preparar.py lista blanca; prueba de `/` → `/entrar` cambia; probar como anónimo borrador, en cola, vendida, foto ajena.
- Landing: autoescape, filtros reales con contador y vacío, URL por prenda con vista previa, mensaje de WhatsApp con la prenda, caché corta.
- Unir el aviso «Falta N aprobación» de la carpeta principal (ui/vender.js) y corregir su prueba.
## Datos que Percy debe corregir
Guess negro 20261112-224658-d1eba8: precio S/ 250, descripción S/ 120. Fotos con «HXT STORE», logos ZARA, «Marca original»; abrigo rotulado «CHALECO». 5 prendas sin talla.

## Estado 2026-12-23 13:08
Hecho y con commit 06097bf (rama landing-clientes). Falta: OK para publicar; tras publicar, comprobar x-vercel-cache: HIT y capturas en vivo.
