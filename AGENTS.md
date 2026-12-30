# Auto Marketplace: guía para agentes

Responde en español. Proyecto propio (prendas → Facebook Marketplace, puerto 8090).

## Coordinación entre agentes (OBLIGATORIO)
Antes de editar, revisa:
- `.agentes\en_curso.md` y `.agentes\bitacora.md`. Si otro agente está activo (< 3h), pregunta a Percy.
- Anota tu línea en `en_curso.md`, crea respaldo `.bak.AAAAMMDD` y no reviertas cambios ajenos.
- Al terminar, actualiza `bitacora.md` y borra tu línea de `en_curso.md`.

## Cambios web: capturas antes/después a @Pc_percy_bot (OBLIGATORIO)
Formato: 2 fotos + comparativa (`--comparar`) y zoom (`--zoom`):
`python D:\proyectos\herramientas\enviar_telegram.py --antes ... --despues ... --marca x,y,ancho,alto --comparar --zoom`

## Lecciones aprendidas - Errores de prendas y cómo evitarlos

### Síntomas típicos de fichas dañadas
- Fotos de 1 byte (0x01) o 300-400 bytes (placeholders 30×30-40×40 px)
- Título genérico: "Prenda para mujer/hombre", "Polo", "Vestido"
- `origen` duplicado (importación doble del mismo Drive file_id)
- `numero_prenda` duplicado al leer inventario

### Diagnóstico rápido
```python
import almacen, os, re
ps = almacen.todas()
# Fotos < 400px
mal = [p for p in ps if os.path.getsize(f"prendas/{p['id']}/{p['fotos'][0]}") < 400]
# Duplicados de numero_prenda
from collections import Counter
dups = [n for n,c in Counter(p.get('numero_prenda') for p in ps).items() if c>1]
```

### Protocolo de rescate
1. **Backup:** `robocopy prendas prendas\bak_XYZ /MIR`
2. **Identificar basura:** fotos < 400px, títulos genéricos, origen duplicado
3. **Marcar descartado:** `almacen.actualizar(pid, estado='descartado', oculta=True)`
4. **Borrar definitivo:** `almacen.borrar(pid)` → prendas/_borradas/
5. **Renumerar:** `almacen.actualizar(pid, numero_prenda=N, codigo_preca=f'Prenda {N:03d}')`
   - Reservar códigos de prendas PUBLICADAS que aparecen en títulos Marketplace

### Regla de numeración
- `drive:prenda_1`..`30` deben ser códigos 001..030
- Las sin-number van 031 en adelante
- Reservar huecos para títulos publicados: si el título dice "069", el códigopuede ser 069 o se mantiene aparte

### Antes de cualquier importación limpia
```python
import importar_drive, almacen
grupos, sueltos = importar_drive.agrupar(Path(almacen.config()['carpeta_drive']))
print('grupos nuevos:', len(grupos) - len(importar_drive.por_clave()))
if sueltos: print('archivos no reconocidos:', sueltos[:5])
```
