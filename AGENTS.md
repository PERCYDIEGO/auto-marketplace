# Auto Marketplace: guía para agentes

Responde en español. Proyecto propio (prendas → Facebook Marketplace, puerto 8090). No es parte de la Central de Hipertex.

## Coordinación entre agentes (OBLIGATORIO)
Claude, Hermes y OpenCode trabajan en este proyecto. Antes de editar, sigue `D:\proyectos\COORDINACION_AGENTES.md`:
1. Lee `.agentes\en_curso.md` y el final de `.agentes\bitacora.md`. Si otro agente está con los mismos archivos
   (menos de 3 h), no los toques: pregunta a Percy.
2. Anota tu línea en `en_curso.md`, deja respaldo `.bak.AAAAMMDD` antes de editar y no reviertas ni reinicies
   lo que hizo o lanzó otro agente.
3. Al terminar, escribe en `bitacora.md` qué cambiaste y borra tu línea de `en_curso.md`.

## Cambios web: ANTES y DESPUÉS al Telegram (OBLIGATORIO)
Todo cambio web que se vea (texto, CSS, botones, precios…) se muestra en **@Pc_percy_bot** con captura de cómo
estaba y cómo queda, marcado (recuadro rojo + `CAMBIO` numerado), en escritorio 1440×900 y móvil 390×844.
Envía dos fotos + comparación (`--comparar`) y zoom (`--zoom`) si es pequeño o hay varios:
`python D:\proyectos\herramientas\enviar_telegram.py --antes ... --despues ... --marca x,y,ancho,alto --comparar --zoom`.
Sin captura el cambio no está terminado. Regla completa: `D:\proyectos\AGENTS.md`.
