# Auto Marketplace

Proyecto propio e independiente para publicar prendas en **Facebook Marketplace** de forma automática.
Escribes la descripción como la dirías por WhatsApp y subes las fotos. El programa arma la ficha completa
(título, precio, categoría, estado, descripción y etiquetas) y la publica con pausas para cuidar la cuenta.

## Primer uso
1. `INSTALAR.bat` (una sola vez): crea `.venv` con Flask, Playwright y Pillow. Si ya están instalados en el Python de Windows, puedes saltar este paso.
2. `INICIAR.bat` → abre http://127.0.0.1:8090
3. **Ajustes**: escribe tu WhatsApp, tu zona y la ubicación de Marketplace. Pulsa **Iniciar sesión**, entra a Facebook en la ventana que se abre y ciérrala. La sesión queda guardada en `perfil_facebook/`.

## Describir con IA (opcional)
Pega tu clave de Anthropic en **Ajustes → Clave de IA** (se saca en console.anthropic.com → API Keys; se guarda en
`clave_ia.txt`, solo en esta PC). Al subir fotos aparece **Describir con IA**: mira hasta 4 fotos y escribe la descripción
(prenda, para quién, tela, colores, detalles). Tú solo agregas el precio. Cuesta unos US$ 0.03–0.05 por prenda (`ia.py`).

## Uso diario
1. Arrastra las fotos (la primera es la portada) y escribe la descripción (o pulsa **Describir con IA**). Ejemplo:
   `Polo oversize de algodón 20/1, negro y blanco, tallas S al XL, a 25 soles; por mayor 18 desde 12 unidades`
2. Revisa la ficha (todo se puede cambiar) y pulsa **Agregar a la cola**.
3. **Publicar la cola** → se abre una ventana que publica una prenda cada 4–9 minutos (máximo 8 por día, de 8:00 a 21:00).

**Probar** llena el formulario de Facebook sin publicar, para revisarlo. Úsalo la primera vez.

### Sin abrir la página
Crea `entrada\<nombre>\descripcion.txt` con sus fotos y abre `PUBLICAR_COLA.bat` (ver `entrada\LEEME.txt`).

## Archivos
| Archivo | Qué hace |
|---|---|
| `ia.py` | Describe la prenda mirando las fotos (Claude, con tu clave de API) |
| `ficha.py` | Lee la descripción libre y arma la ficha (reglas en español, sin IA ni internet) |
| `app.py` + `ui/` | Página local (puerto 8090, solo acepta peticiones desde la misma PC) |
| `publicar_marketplace.py` | Publica la cola: horario, tope diario, pausas, se detiene si Facebook pide verificar la cuenta |
| `marketplace_bot.py` | Llena el formulario de Marketplace con Playwright y guarda capturas si algo falla |
| `fotos.py` / `limpiar_metadata.py` | Enderezan la foto y quitan EXIF, GPS y marcas de IA antes de subirla |
| `almacen.py` | Guarda cada prenda en `prendas/<id>/` (prenda.json + fotos) |
| `config.json` | Datos del vendedor, ritmo y categoría para unisex |

Estados de una prenda: borrador → en cola → publicando → publicado / con error. Si hay un error,
abre `prendas/<id>/error.png` para ver dónde se quedó Facebook. La consola también lista los campos que vio.

Pruebas: `py -3 -m unittest test_auto_marketplace -v` (no abren Facebook).

## Modo automático
`automatico.py` hace todo en una corrida: importa lo nuevo de Drive (zips o carpetas en `drive\` y zips con fotos
`prenda_<n>_<precio>` en Descargas) **directo a la cola**, importa `entrada\` y publica respetando horario, tope y pausas.
Solo sube lo que aún no se subió: no reimporta (recuerda el origen), salta las prendas ya publicadas y, antes de
publicar, lee «Tus publicaciones» en Marketplace y salta los títulos que ya están ahí.
Sin descripción (sin clave de IA) la prenda queda en borrador para no publicar «Prenda» a secas.
`INSTALAR_AUTOMATICO.bat` (una vez) crea la tarea de Windows que lo corre cada hora.

## Importar fotos de Google Drive
Nombra las fotos `prenda_<número>_<precio>` (ej. `prenda_1_100.jpg`, `prenda_1_100 (1).jpg`): mismo número = misma
prenda, el último número es el precio en soles; la foto sin `(n)` es la portada. Descarga la carpeta de Drive
(clic derecho → Descargar, sale un .zip) y ejecuta:

    py -3 importar_drive.py "%USERPROFILE%\Downloads\<carpeta>.zip" --ver   (solo muestra cómo agrupa)
    py -3 importar_drive.py "%USERPROFILE%\Downloads\<carpeta>.zip"         (crea los borradores)

Cada prenda queda en **borrador** (no se publica sola) y no se duplica si la importas de nuevo.

## Precio de Marketplace (mercado.py)
El bot busca «prenda + marca» (ej. «vestido zara») en Marketplace Lima, se queda con los anuncios de esa prenda y
de esa misma marca (fuera lotes, niños y otras prendas), quita los extremos y toma la mediana **menos el descuento**
(`config.json` → `descuento_mercado`, 10 por defecto). Si tu prenda es nueva y hay al menos 3 anuncios de nuevas, compara
solo con esas; si no, avisa que casi todo era de segunda mano. Con menos de 3 parecidos queda el estimado de siempre.
**Solo propone**: en Inventario → Por aprobar aparece «Marketplace S/ X» con «Usar»/«Bajar a», y en «¿Por qué ese precio?»
los anuncios comparados. Se busca solo antes de publicar (tarea automática) o con «Buscar precios»; vale 7 días.
Manual: `.venv\Scripts\python.exe publicar_marketplace.py --precios [--ids ID1,ID2]`.
