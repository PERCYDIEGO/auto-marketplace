# Restaurar ModaTexStore sobre la última revisión de producción

- [x] Identificar la base del despliegue de las 15:40 y la versión histórica con la marca correcta.
- [ ] Conservar evidencia del estado anterior en escritorio y móvil.
- [x] Recuperar la marca y los logos aprobados en los archivos fuente de la revisión más reciente.
- [x] Regenerar el paquete y comprobar las rutas y los permisos de acceso.
- [ ] Desplegar el paquete verificado al proyecto Vercel Auto Marketplace.
- [ ] Verificar el dominio, registrar el resultado y entregar capturas.

La base es 696988e. Usar una rama independiente para conservar el trabajo de otras sesiones. Las operaciones de prueba usan datos simulados.

Commit c36fa98. Empaquetado con vercel\preparar.py en work\qa-restaurar-modatexstore-20261227\fuente-verificada. ZIP Auto-Marketplace-ModaTexStore-v22.zip, 42 archivos, SHA-256 c5504b23cdec95d63f16064c1c55a68db88d866fe1326cc423969606c8dd5dcd. El panel Vercel recibió autorización de Percy para desplegar en el mismo proyecto. La terminal no accede a la API con las restricciones vigentes.

Validación posterior de Inventario. Usar b1c7753 y el ZIP Auto-Marketplace-ModaTexStore-v23.zip en work\qa-inventario-publicado-20261227. Chromium: 63 en Publicar y 0 en Inventario con borradores. Se comprobaron publicaciones confirmadas sin enlace, anuncios de otra plataforma, cola, publicaciones en curso e historial de ventas. Evidencia 1440 por 900 y 390 por 844 en capturas. PENDIENTE el despliegue de v23 y el envío de capturas. Telegram devolvió WinError 10013.
