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

### Desde el celular

Entra al panel desde el enlace de Vercel y agrégalo a la pantalla de inicio del teléfono. En **Cargar prenda**,
pulsa **Tomar fotos desde el celular** y fotografía una prenda completa. Cada foto se sube inmediatamente a la
nube y queda agrupada en la misma sesión. Después completa la descripción y el precio, revisa la ficha y pulsa
**Agregar a la cola**. La PC trabajadora publicará según el horario y las pausas configuradas.

Si el personal genera primero una imagen final con Gemini, puede cargar solo esa imagen. Cuando el lector de IA
esté configurado, Auto Marketplace la analiza automáticamente y completa la descripción de la prenda; el precio
se revisa aparte con la búsqueda de mercado y siempre queda pendiente de aprobación.

La aplicación funciona como una PWA: desde el menú del navegador elige **Instalar aplicación** o **Agregar a
pantalla de inicio**. Si se pierde la señal, la foto permanece en la pantalla hasta que vuelva a intentarse la
carga; no se publica nada sin completar y aprobar la ficha.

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

## Flujo operativo oficial: personal → Gemini → Auto Marketplace → Facebook

Este es el flujo acordado y debe mantenerse como referencia del proyecto.

### Qué hace la trabajadora

1. Toma varias fotos de una misma prenda con su celular.
2. Las pasa manualmente por Gemini usando el prompt fijo de la empresa.
3. Revisa el resultado y obtiene una sola imagen final tipo catálogo.
4. Abre Auto Marketplace desde el celular y carga únicamente esa imagen final.

La trabajadora no tiene que renombrar archivos como "prenda_12_100.jpg", crear carpetas ni subir archivos
manualmente a Drive. Tampoco debe escribir la descripción completa: la aplicación la genera a partir de la
imagen cargada.

### Qué hace Auto Marketplace

Al cargar la imagen final:

1. La guarda inmediatamente en la nube o en la PC, según el modo activo.
2. Crea una prenda en estado borrador.
3. Ejecuta automáticamente el lector de IA configurado en Ajustes (Hermes gratis en la PC o Claude con clave).
4. Completa título, tipo de prenda, género, colores, tela, detalles, tallas visibles, categoría y descripción.
5. Muestra la ficha para revisión.

El borrador puede guardarse todavía sin precio. Al abrir Inventario, el sistema puede buscar y proponer el
precio de mercado. Solo después de aceptar o modificar esa propuesta se permite pasar la prenda a la cola.

Gemini se usa manualmente para generar la imagen final. Auto Marketplace no depende de la API de imágenes de
Gemini. El lector interno analiza la imagen generada; si la IA no está disponible, la imagen queda guardada y la
ficha se puede completar manualmente.

### Precio: nunca se acepta automáticamente

La IA no decide el precio final. El precio se valida con el flujo de mercado:

- búsqueda de anuncios parecidos en Facebook Marketplace Lima;
- segunda búsqueda de comprobación;
- precio nuevo de tienda cuando existe una marca identificable, por ejemplo Falabella;
- cálculo de precio confiable, descuento configurado y precio final recomendado;
- nivel de confianza visible de 1 a 5.

El sistema solo propone. Percy puede aceptar, modificar o descartar el precio. Una prenda no se publica sin
ficha revisada y precio aprobado. La búsqueda puede ejecutarse desde Buscar precios o automáticamente antes
de publicar mediante el trabajador.

### Estados de una prenda

fotos cargadas
      ↓
borrador → por aprobar → en cola → publicando → publicado
                 ↓
             descartado

Si faltan datos, la prenda permanece en borrador. Si Facebook falla, queda en error y se conserva la captura
para revisar qué ocurrió.

### Resultado final

Después de aprobar:

1. La ficha queda guardada con sus fotos y precio.
2. El trabajador de la PC toma la prenda de la cola.
3. Facebook Marketplace se abre con la cuenta conectada.
4. El publicador sube la prenda respetando horario, pausas y tope diario.
5. Se guarda el enlace de la publicación y el estado queda visible en Inventario.

### Acceso desde el celular en la misma Wi-Fi

En la PC:

    cd D:\proyectos\auto_marketplace
    $env:AM_HOST="0.0.0.0"
    .\.venv\Scripts\python.exe -u app.py

En el celular, conectado a la misma Wi-Fi, abrir:

    http://IP-DE-LA-PC:8090

El valor por defecto sigue siendo 127.0.0.1; solo se permite la red privada cuando se usa
AM_HOST=0.0.0.0.

### Qué hacer si algo falla

- No se lee la imagen: revisar Ajustes → IA; la imagen queda guardada para completar la ficha a mano.
- No hay precio de mercado: revisar la conexión o pulsar Buscar precios más tarde; no publicar con precio
  sin validar.
- No hay Internet en el celular: la carga se reintenta cuando vuelva la conexión; no se pierde la sesión
  visible en pantalla.
- Facebook pide verificación: no insistir ni abrir otro publicador; dejar la prenda en error y revisar la
  cuenta desde la PC.

## Modo automático
`automatico.py` hace todo en una corrida: importa lo nuevo de Drive (zips o carpetas en `drive\` y zips con fotos
`prenda_<n>_<precio>` en Descargas) **directo a la cola**, importa `entrada\` y publica respetando horario, tope y pausas.
Solo sube lo que aún no se subió: no reimporta (recuerda el origen), salta las prendas ya publicadas y, antes de
publicar, lee «Tus publicaciones» en Marketplace y salta los títulos que ya están ahí.
Sin descripción (sin clave de IA) la prenda queda en borrador para no publicar «Prenda» a secas.
`INSTALAR_AUTOMATICO.bat` (una vez) crea la tarea de Windows que lo corre cada hora.

## Importar fotos de Google Drive
Hay dos formas; no necesitas el nombre especial para todas:

**1) Con el nombre clásico** `prenda_<número>_<precio>` (ej. `prenda_1_100.jpg`, `prenda_1_100 (1).jpg`): mismo
número = misma prenda, el último número es el precio en soles; la foto sin `(n)` es la portada.

**2) Sin renombrar (recomendado si las fotos ya vienen con nombres normales):** deja cada prenda en **su propia
carpeta** y, opcionalmente, un `precio.txt` con un solo número dentro (o un `precios.csv` con `carpeta,precio`).

    vestido_rojo/
      IMG_0001.jpg
      IMG_0002.jpg
      precio.txt        ← 80
    pantalon/
      IMG_0001.jpg      (sin precio.txt: se lee de precios.csv o queda en borrador con precio 0)
    precios.csv         ← carpeta,precio
                         pantalon,120

    py -3 importar_drive.py "%USERPROFILE%\Downloads\<carpeta>.zip" --ver   (solo muestra cómo agrupa)
    py -3 importar_drive.py "%USERPROFILE%\Downloads\<carpeta>.zip"         (crea los borradores)

- Una carpeta = una prenda; todas sus fotos son vistas de esa prenda (la primero es la portada).
- Si la carpeta no tiene precio, la prenda entra en **borrador** con precio 0 y «falta precio»: fíjala en el
  Inventario (nunca se publica a 0). Si tiene precio, se crea igual y espera tu aprobación.
- Las fotos sueltas en la raíz (sin carpeta) se saltan; ponlas dentro de una carpeta de la prenda.
- No se duplica si la importas de nuevo: se reconoce por la carpeta (o por el número del nombre clásico).
- El modo automático (`automatico.py`, carpeta `drive\`) usa esta misma lógica.

### Fecha de carga en la publicación
Toda prenda (web, Drive o `entrada\`) lleva en su descripción publicada una línea final:

    📅 Fecha de carga: 18 dic 2026

Se añade al crear la prenda y no se duplica si se regenera.

## Precio de Marketplace (mercado.py)
El bot busca «prenda + marca» (ej. «vestido zara») en Marketplace Lima, se queda con los anuncios de esa prenda y
de esa misma marca (fuera lotes, niños y otras prendas), quita los extremos y toma la mediana **menos el descuento**
(`config.json` → `descuento_mercado`, 10 por defecto). Si tu prenda es nueva y hay al menos 3 anuncios de nuevas, compara
solo con esas; si no, avisa que casi todo era de segunda mano. Con menos de 3 parecidos queda el estimado de siempre.
**Solo propone**: en Inventario → Por aprobar aparece «Marketplace S/ X» con «Usar»/«Bajar a», y en «¿Por qué ese precio?»
los anuncios comparados. Se busca solo antes de publicar (tarea automática) o con «Buscar precios»; vale 7 días.
Manual: `.venv\Scripts\python.exe publicar_marketplace.py --precios [--ids ID1,ID2]`.

## Sesión de Facebook administrada por monitor-scraping

En **Ajustes → Sesión de Facebook** se puede elegir una cuenta que el proyecto
`monitor-scraping` administra. Auto Marketplace consulta el estado de esa cuenta
antes de publicar y usa directamente el perfil Chrome registrado por el monitor;
no copia cookies ni crea una segunda sesión. Si el monitor no responde, la cuenta
no existe o Facebook pide iniciar sesión/captcha, la publicación se bloquea y la
prenda permanece en la cola para revisión.

La cuenta inicial sugerida es `fb-marketplace`. Debe estar registrada en el
monitor y tener una sesión activa. Para volver al comportamiento local, elige
**Perfil local de Auto Marketplace**. La opción local solo es un respaldo de
compatibilidad; los proyectos que scrappean o publican deben compartir las
cuentas y sesiones desde `D:\proyectos\monitor-scraping`.

## Vender (personal de ventas)

`/vender`: catálogo para el celular con las prendas aprobadas: foto, precio, speech, WhatsApp y «Se vendió».
En la web, `AM_VENDEDORAS` (correos separados por coma, igual que `AM_CORREOS`) da acceso solo a esa pantalla.
En la red de casa no hay login: cualquiera conectado puede abrir también Inventario.
