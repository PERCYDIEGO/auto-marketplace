"""Mensajes de compradores de Marketplace: se leen y se responden desde la página /mensajes.

Facebook no tiene API para el Messenger de una cuenta personal, así que el bot (con Chrome oculto)
abre la bandeja de VENTA de Marketplace (solo conversaciones de tus prendas, nunca tus chats
personales), lee cada conversación y envía las respuestas que TÚ escribiste en la página.
Solo sale lo que TÚ escribiste: con «Enviar», o el mensaje de la respuesta automática si la activaste
(una vez por conversación y solo a mensajes que llegan después de activarla).

Archivos (carpeta mensajes/, fuera de git):
  conversaciones.json  {clave: {comprador, titulo, vista, hora, mensajes: [...], leido_en, ...}}
  salida.json          [{id, clave, texto, estado: pendiente|enviando|enviado|error, creado, detalle}]
  estado.json          {revisado, error}   (última revisión de la bandeja)

    >>> leer_etiquetas(["Presionar Enter, Mensaje enviado jueves 21:59 por Claudia: ¿Sigue disponible?",
    ...                 "Presionar Enter, Mensaje enviado: jueves 21:59 por: Claudia",
    ...                 "Presionar Enter, Mensaje enviado 7:22 am por Tú: Sí. ¿Te interesa?"])
    [{'yo': False, 'de': 'Claudia', 'cuando': 'jueves 21:59', 'texto': '¿Sigue disponible?'}, {'yo': True, 'de': 'Tú', 'cuando': '7:22 am', 'texto': 'Sí. ¿Te interesa?'}]
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import almacen
from ficha import _sin_tildes

RAIZ = Path(__file__).resolve().parent
CARPETA = RAIZ / "mensajes"
CONVERSACIONES = CARPETA / "conversaciones.json"
SALIDA = CARPETA / "salida.json"
ESTADO = CARPETA / "estado.json"
CADA_MINUTOS = 10          # revisión automática mientras la página Mensajes está abierta
VENCE_HORAS = 12           # una respuesta que no se pudo enviar en 12 h ya no se envía (quedó vieja)
MAX_TEXTO = 1000
# {nombre} y {prenda} se cambian al enviar. Emojis de un solo código: se escriben tecla por tecla en Facebook.
TEXTO_AUTO = ("¡Hola, {nombre}! 👋 Qué gusto que nos escribas 😊\n"
              "¡Qué buen ojo! 😍 Preguntaste por: {prenda}\n\n"
              "📲 Escríbenos al WhatsApp 924426606 y ahí mismo te confirmamos disponibilidad, talla y envío. "
              "Atendemos solo por ese medio.\n\n"
              "👗 Te dejamos nuestro catálogo actualizado en PDF para que elijas tus favoritas.\n\n"
              "🎥 ¡Y acompáñanos en nuestro live de TikTok! Todos los días desde las 6 pm:\n"
              "https://www.tiktok.com/@modatex_store\n\n"
              "¡Te esperamos! 💖 ModaTexStore")
if not almacen.nube.activa():  # en la nube los .json van a Supabase (en Vercel el disco es de solo lectura)
    CARPETA.mkdir(exist_ok=True)

_ETIQUETA = re.compile(r"^Presionar Enter, Mensaje enviado (?!:)(.+?) por (.+?): (.+)$", re.S)
# Avisos de Facebook dentro del chat: no son mensajes de nadie.
_SISTEMA = re.compile(r"(inició este chat|está esperando tu respuesta|started this chat|is waiting for your response)\.?$", re.I)


def _ahora() -> str:
    return almacen.ahora()


def clave(comprador: str, titulo: str) -> str:
    return hashlib.sha1(f"{comprador.strip()}|{titulo.strip()}".encode("utf-8")).hexdigest()[:12]


def leer_etiquetas(etiquetas: list[str]) -> list[dict]:
    """Mensajes a partir de las etiquetas de accesibilidad del chat de Facebook."""
    salida = []
    for e in etiquetas:
        m = _ETIQUETA.match((e or "").strip())
        if not m:
            continue
        cuando, de, texto = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        if _SISTEMA.search(texto):
            continue
        salida.append({"yo": de in ("Tú", "You"), "de": de, "cuando": cuando, "texto": texto})
    return salida


_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
_HORA_FILA = re.compile(r"\d{1,2}:\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2} de [a-z]{3}|ayer$|(?:" + "|".join(_DIAS) + r")[a-záé]*\.?$", re.I)


def fecha_de(cuando: str, leido: datetime | None = None) -> str:
    """«29 de noviembre de 2026, 3:12 pm», «jueves 22:09» u «8:04 pm» → fecha ISO. Sin día escrito hace falta
    saber cuándo se leyó; si no, ''."""
    t = " ".join((cuando or "").lower().replace(".", "").split())
    h = re.search(r"(\d{1,2}):(\d{2})(?: ?([ap]) ?m)?$", t)
    if not h:
        return ""
    hora = int(h[1]) % 12 + (12 if h[3] == "p" else 0) if h[3] else int(h[1])
    dia = re.match(r"(\d{1,2}) de ([a-z]{3})[a-z]* de (\d{4})", t)
    antes = t[:h.start()].strip(" ,")
    try:
        if dia:
            return datetime(int(dia[3]), _MESES.index(dia[2]) + 1, int(dia[1]), hora, int(h[2])).isoformat()
        if leido is None or (antes and antes[:3] not in _DIAS):
            return ""
        f = leido.replace(hour=hora, minute=int(h[2]), second=0, microsecond=0, tzinfo=None)
        if antes:
            f -= timedelta(days=(f.weekday() - _DIAS.index(antes[:3])) % 7 or 7)
        elif f > leido.replace(tzinfo=None):
            f -= timedelta(days=1)
        return f.isoformat()
    except ValueError:
        return ""


def fecha_de_fila(hora: str, visto: str) -> str:
    """Hora de la bandeja («1:44 pm», «22 de nov», «21/12/2023») → ISO, solo con el día si Facebook no da más."""
    leido = datetime.fromisoformat(visto) if visto else None
    if f := fecha_de(hora, leido):
        return f
    n = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})$", hora or "")
    d = re.match(r"(\d{1,2}) de ([a-z]{3})", (hora or "").lower())
    try:
        if n:
            return date(int(n[3]), int(n[2]), int(n[1])).isoformat()
        if d and leido:
            f = date(leido.year, _MESES.index(d[2]) + 1, int(d[1]))
            return (f if f <= leido.date() else f.replace(year=f.year - 1)).isoformat()
    except ValueError:
        pass
    return ""


def leer_fila(texto: str) -> dict | None:
    """Fila de la bandeja «Karla /   / · Casaca Zara · talla M / Hola… / 7:22 am» → {comprador, titulo, vista, hora}."""
    lineas = [x.strip() for x in (texto or "").replace("\xa0", " ").split("\n")]
    lineas = [x for x in lineas if x]
    if lineas and lineas[0] in ("No leído", "Unread"):
        lineas = lineas[1:]
    if len(lineas) < 2:
        return None
    comprador = lineas[0]
    i = next((n for n, x in enumerate(lineas[1:], 1) if x.startswith("·")), None)
    if i is None:  # desde dic-2026 Facebook lista sin la prenda: el título se sabe recién al abrir el chat
        return {"comprador": comprador, "titulo": "", "vista": lineas[1], "hora": lineas[2]} if len(lineas) == 3 else None
    titulo = lineas[i].lstrip("· ").strip()
    resto = lineas[i + 1:]
    vista = resto[0] if resto else ""
    # Entre la vista y la hora Facebook puede poner otra línea («Enviaste una foto.»).
    hora = next((x for x in reversed(resto[1:]) if _HORA_FILA.match(x)), "")
    return {"comprador": comprador, "titulo": titulo, "vista": vista, "hora": hora}


# ------------------------------------------------------------------ almacenamiento
def conversaciones() -> dict:
    return almacen.leer_json(CONVERSACIONES, {}) or {}


def salida() -> list[dict]:
    return almacen.leer_json(SALIDA, []) or []


def estado() -> dict:
    return almacen.leer_json(ESTADO, {}) or {}


def _guardar(ruta: Path, datos) -> None:
    if not almacen.nube.activa():
        CARPETA.mkdir(exist_ok=True)
    almacen.escribir_json(ruta, datos)


def guardar_estado(**datos) -> None:
    with almacen.candado(ESTADO):
        e = estado()
        e.update(datos)
        _guardar(ESTADO, e)


def _firma(fila: dict) -> str:
    return f"{fila.get('vista', '')}|{fila.get('hora', '')}"


def titulo_conocido(fila: dict) -> str:
    """Prenda de una fila que Facebook lista sin título: la de la única conversación guardada de ese comprador
    con el mismo último mensaje y hora. '' si no se sabe (hay que abrir el chat)."""
    iguales = [c["titulo"] for c in conversaciones().values()
               if c["comprador"] == fila["comprador"] and c.get("firma") == _firma(fila)]
    return iguales[0] if len(iguales) == 1 else ""


def actualizar_fila(fila: dict, orden: int = 0) -> tuple[str, bool]:
    """Guarda lo que se ve en la bandeja. Devuelve (clave, cambió) — si cambió hay que abrir el chat."""
    k = clave(fila["comprador"], fila["titulo"])
    with almacen.candado(CONVERSACIONES):
        todas = conversaciones()
        c = todas.get(k) or {"comprador": fila["comprador"], "titulo": fila["titulo"], "mensajes": [], "creado": _ahora()}
        firma = _firma(fila)
        cambio = c.get("firma") != firma or not c.get("leido_en")
        # La firma nueva se guarda al LEER el chat (guardar_mensajes): si no se llega a abrir, se reintenta en la próxima.
        c.update(vista=fila.get("vista", ""), hora=fila.get("hora", ""), visto_en=_ahora(), orden=orden)
        todas[k] = c
        _guardar(CONVERSACIONES, todas)
    return k, cambio


def guardar_lectura(fila: dict, k: str, etiquetas: list[str]) -> None:
    """Lo leído al abrir el chat de esa fila. Sin etiquetas (Facebook no cargó) no cuenta como leído."""
    if etiquetas:
        guardar_mensajes(k, leer_etiquetas(etiquetas), _firma(fila))


def guardar_mensajes(k: str, mensajes: list[dict], firma: str = "") -> None:
    if not mensajes and not firma:
        return
    leido = almacen.ya()
    mensajes = [{**m, "fecha": fecha_de(m.get("cuando", ""), leido)} for m in mensajes]
    with almacen.candado(CONVERSACIONES):
        todas = conversaciones()
        c = todas.get(k)
        if c is None:
            return
        antes = c.get("mensajes") or []
        # Facebook solo muestra lo último del chat: se suman los nuevos sin perder los que ya teníamos.
        if antes:
            # El mayor final de lo guardado que coincide con el inicio de lo que se ve ahora = lo que ya teníamos.
            par = lambda xs: [(m["de"], m["texto"]) for m in xs]  # noqa: E731
            solape = next((n for n in range(min(len(antes), len(mensajes)), 0, -1)
                           if par(antes[-n:]) == par(mensajes[:n])), 0)
            mensajes = antes[:len(antes) - solape] + mensajes  # lo repetido se queda con la fecha recién leída
        if not mensajes:
            mensajes = antes
        nuevos = len(mensajes) - len(antes)
        c["mensajes"] = mensajes[-200:]
        if firma:
            c["firma"] = firma
        c["leido_en"] = _ahora()
        if nuevos > 0 and not mensajes[-1]["yo"]:
            c["nuevo_en"] = _ahora()
        todas[k] = c
        _guardar(CONVERSACIONES, todas)


def marcar_vista(k: str) -> None:
    """La persona abrió la conversación en la página: ya no cuenta como nueva."""
    with almacen.candado(CONVERSACIONES):
        todas = conversaciones()
        if k in todas:
            todas[k]["abierta_en"] = _ahora()
            _guardar(CONVERSACIONES, todas)


def por_responder(c: dict) -> bool:
    m = c.get("mensajes") or []
    return bool(m) and not m[-1]["yo"]


def sin_leer(c: dict) -> bool:
    return por_responder(c) and (c.get("nuevo_en") or "") > (c.get("abierta_en") or "")


# ------------------------------------------------------------------ cola de envío
def encolar(k: str, texto: str, **extra) -> dict:
    texto = re.sub(r"[ \t]+", " ", (texto or "").strip())[:MAX_TEXTO]
    if not texto:
        raise ValueError("Escribe la respuesta.")
    c = conversaciones().get(k)
    if c is None:
        raise ValueError("No encuentro esa conversación.")
    item = {"id": uuid.uuid4().hex[:10], "clave": k, "texto": texto, "estado": "pendiente", "creado": _ahora(), "detalle": "",
            "mios": sum(1 for m in c["mensajes"] if m["yo"]) if c.get("mensajes") else None, **extra}
    with almacen.candado(SALIDA):
        cola = salida()
        # La misma respuesta dos veces seguidas (doble toque, Ctrl+Enter repetido) se encola una sola vez.
        igual = next((x for x in cola if x["clave"] == k and x["texto"] == texto
                      and x["estado"] in ("pendiente", "enviando")), None)
        if igual:
            return igual
        cola.append(item)
        _guardar(SALIDA, cola[-300:])
    return item


def cancelar(item_id: str) -> bool:
    """Solo se cancela lo que el bot aún no tomó (ver tomar)."""
    with almacen.candado(SALIDA):
        cola = salida()
        antes = len(cola)
        cola = [x for x in cola if not (x["id"] == item_id and x["estado"] == "pendiente")]
        _guardar(SALIDA, cola)
    return len(cola) < antes


def descartar(item_id: str) -> bool:
    """Quita de la vista un envío que falló o quedó sin confirmar (ya lo revisaste)."""
    with almacen.candado(SALIDA):
        cola = salida()
        antes = len(cola)
        cola = [x for x in cola if not (x["id"] == item_id and x["estado"] in ("error", "sin_confirmar"))]
        _guardar(SALIDA, cola)
    return len(cola) < antes


def _igual(a: str, b: str) -> bool:
    """Mismas letras y números: Facebook cambia los saltos de línea y los emojis al mostrar el mensaje."""
    return re.sub(r"\W", "", a) == re.sub(r"\W", "", b)


def _veces(k: str, texto: str) -> int:
    """Cuántas veces está ese texto como tuyo en lo ya leído del chat."""
    c = conversaciones().get(k) or {}
    return sum(1 for m in c.get("mensajes") or [] if m["yo"] and _igual(m["texto"], texto))


def respondida_aparte(x: dict) -> bool:
    """Después de escribir esta respuesta en la página, ¿contestaste ese chat desde Facebook? (entonces no se manda)."""
    m = (conversaciones().get(x["clave"]) or {}).get("mensajes") or []
    if x.get("mios") is None or not m or not m[-1]["yo"] or sum(1 for y in m if y["yo"]) <= x["mios"]:
        return False
    return not any(y["clave"] == x["clave"] and y["id"] != x["id"] and _igual(y["texto"], m[-1]["texto"]) for y in salida())


def tomar(item_id: str) -> dict | None:
    """El bot reserva la respuesta justo antes de escribirla: pendiente → enviando, de forma atómica.
    None si mientras tanto la cancelaste (o ya la tomó otro): entonces NO se envía."""
    with almacen.candado(SALIDA):
        cola = salida()
        for x in cola:
            if x["id"] == item_id and x["estado"] == "pendiente":
                x.update(estado="enviando", detalle="", actualizado=_ahora(), veces_antes=_veces(x["clave"], x["texto"]))
                _guardar(SALIDA, cola)
                return x
    return None


def marcar(item_id: str, estado_: str, detalle: str = "", **extra) -> None:
    with almacen.candado(SALIDA):
        cola = salida()
        for x in cola:
            if x["id"] == item_id:
                x.update(estado=estado_, detalle=detalle, actualizado=_ahora(), **extra)
        _guardar(SALIDA, cola)


def anotar(k: str, detalle: str) -> None:
    """Explica por qué una respuesta sigue esperando, sin sacarla de la cola."""
    for x in pendientes(k):
        marcar(x["id"], "pendiente", detalle)


SIN_CONFIRMAR = ("Puede que sí haya salido: Facebook no lo confirmó. Mira la conversación en Marketplace "
                 "antes de escribirla de nuevo.")


def confirmar_por_lectura(k: str) -> None:
    """Tras leer el chat: un envío sin confirmar cuyo texto ya aparece como tuyo (más veces que antes) se da por enviado."""
    for x in salida():
        if x["clave"] != k or x["estado"] != "sin_confirmar" or x.get("veces_antes") is None:
            continue
        if _veces(k, x["texto"]) > x["veces_antes"]:
            marcar(x["id"], "enviado")


def reparar_atascados(navegador_ocupado: bool) -> None:
    """Un «enviando» de un proceso que murió (PC suspendida, Chrome cerrado) pasa a «sin confirmar»."""
    if navegador_ocupado:
        return
    limite = (almacen.ya() - timedelta(minutes=5)).isoformat(timespec="seconds")
    for x in salida():
        if x["estado"] == "enviando" and (x.get("actualizado") or x["creado"]) < limite:
            marcar(x["id"], "sin_confirmar", SIN_CONFIRMAR)


def pendientes(k: str | None = None) -> list[dict]:
    """Respuestas por enviar (las vencidas se marcan como error: no se envía algo que escribiste hace un día)."""
    limite = (almacen.ya() - timedelta(hours=VENCE_HORAS)).isoformat(timespec="seconds")
    salida_ = []
    for x in salida():
        if x["estado"] != "pendiente" or (k and x["clave"] != k):
            continue
        if x["creado"] < limite:
            marcar(x["id"], "error", f"No se pudo enviar en {VENCE_HORAS} h: ya no se envía. Escríbela de nuevo si aún sirve.")
            continue
        salida_.append(x)
    return salida_


def toca_enviar() -> bool:
    """¿Hay respuestas que la última revisión no vio, o ya toca reintentar? Sin esto, una que no puede salir
    abriría Facebook sin parar mientras la página esté abierta."""
    e, cola = estado(), pendientes()
    if not cola:
        return False
    empezo = e.get("empezo") or ""
    limite = (almacen.ya() - timedelta(minutes=CADA_MINUTOS)).isoformat(timespec="seconds")
    return empezo < limite or any(x["creado"] >= empezo for x in cola)


# ------------------------------------------------------------------ respuesta automática
def auto_de(cfg: dict) -> dict:
    a = cfg.get("respuesta_auto") or {}
    return {"activa": bool(a.get("activa")), "texto": a.get("texto") or TEXTO_AUTO,
            "catalogo": bool(a.get("catalogo", True)), "desde": a.get("desde") or ""}


def guardar_auto(activa: bool, texto: str, catalogo: bool) -> dict:
    texto = (texto or "").replace("\r\n", "\n").strip()
    if not texto:
        raise ValueError("Escribe el mensaje automático.")
    if len(texto) > MAX_TEXTO:
        raise ValueError(f"El mensaje automático puede tener hasta {MAX_TEXTO} letras.")

    def cambio(c: dict) -> None:
        antes = auto_de(c)
        c["respuesta_auto"] = {"activa": activa, "texto": texto, "catalogo": catalogo,
                               "desde": antes["desde"] if antes["activa"] and activa else _ahora()}
    cfg = almacen.guardar_config(cambio)
    if not activa:
        for x in salida():
            if x.get("auto"):
                cancelar(x["id"])
    return auto_de(cfg)


def nombre_prenda(titulo: str, prenda: dict | None = None) -> str:
    """«Vestido para mujer marca Zara»: sin talla ni código. La marca sale del título o, si no la dice, de lo leído
    en la foto y, si ahí no se leyó, de la anotada en la prenda. Si no hay ninguna, no se menciona."""
    import mercado
    import precios
    nombre, p = titulo.split(" · ")[0].strip(), prenda or {}
    if re.search(r"\bmarca\b", nombre, re.I):
        return nombre
    for patron, _, _ in precios.MARCAS:
        if re.search(patron, nombre, re.I):
            return re.sub(patron, r"marca \1", nombre, count=1, flags=re.I)
    ficha = p.get("ficha") or {}
    if (ficha.get("titulo") or "").strip().lower() != titulo.strip().lower():
        return nombre  # solo se parece: su marca puede no ser la de esta prenda
    leida = next((m.group(1) for patron, _, _ in precios.MARCAS
                  if (m := re.search(patron, str(p.get("texto_foto") or ""), re.I))), "")
    marca = leida or mercado.marca_de(p)
    return f"{nombre} marca " + marca.title().replace("'S", "'s") if marca else nombre


def personalizar(texto: str, comprador: str, prenda: str) -> str:
    """Pone el primer nombre del comprador y la prenda (ver nombre_prenda). Sin nombre queda «¡Hola!»."""
    nombre = (comprador or "").split(" ")[0]
    if not nombre or _sin_tildes(comprador.lower()).startswith(("usuario", "comprador", "facebook")):
        nombre, texto = "", texto.replace(", {nombre}", "").replace(" {nombre}", "")
    return texto.replace("{nombre}", nombre).replace("{prenda}", prenda)[:MAX_TEXTO]


def encolar_autos(claves: set[str], cfg: dict) -> int:
    """Encola el mensaje automático en los chats de esas claves que lo necesitan: de una prenda nuestra, con un mensaje
    del comprador posterior a la activación, sin respuesta, y UNA sola vez por conversación."""
    a = auto_de(cfg)
    if not a["activa"]:
        return 0
    ocupadas = {x["clave"] for x in salida() if x["estado"] in ("pendiente", "enviando", "sin_confirmar")}
    prendas, n = None, 0
    for k, c in conversaciones().items():
        if k not in claves or k in ocupadas or c.get("auto_en") or not por_responder(c):
            continue
        # Sin fecha no se sabe si es nuevo: no se arriesga a escribirle a un chat viejo.
        if not a["desde"] or (c["mensajes"][-1].get("fecha") or "")[:16] < a["desde"][:16]:
            continue
        if any(m["yo"] for m in c["mensajes"]):
            continue  # ya lo estás atendiendo tú
        prendas = almacen.todas() if prendas is None else prendas
        prenda = prenda_de(c["titulo"], prendas)
        if prenda is None:
            continue
        with almacen.candado(CONVERSACIONES):  # se marca antes de encolar: si algo se corta, nunca sale dos veces
            todas = conversaciones()
            todas[k]["auto_en"] = _ahora()
            _guardar(CONVERSACIONES, todas)
        encolar(k, personalizar(a["texto"], c.get("comprador") or "", nombre_prenda(c["titulo"], prenda)), auto=True, catalogo=a["catalogo"])
        n += 1
    return n


# ------------------------------------------------------------------ prenda y respuestas sugeridas
def prenda_de(titulo: str, prendas: list[dict] | None = None) -> dict | None:
    t = _sin_tildes((titulo or "").lower()).strip()
    parecida = None
    for p in prendas if prendas is not None else almacen.todas():
        pt = _sin_tildes(str((p.get("ficha") or {}).get("titulo", "")).lower()).strip()
        if pt and pt == t:
            return p
        if pt and not parecida and (pt.startswith(t[:40]) or t.startswith(pt[:40])):
            parecida = p
    return parecida


def _datos(prenda: dict | None, cfg: dict) -> dict:
    f = (prenda or {}).get("ficha") or {}
    v = cfg.get("vendedor") or {}
    zona = (v.get("zona") or cfg.get("ubicacion_marketplace") or "").strip()
    return {"precio": int(f.get("precio") or 0), "zona": zona, "whatsapp": (v.get("whatsapp") or "").strip(),
            "horario": (v.get("horario") or "").strip(), "vendida": (prenda or {}).get("estado") in ("vendido", "por_quitar"),
            "delivery": (cfg.get("texto_delivery") or "").strip() if cfg.get("delivery") else "",
            "tallas": (f.get("datos") or {}).get("tallas") or []}


def rapidas(prenda: dict | None, cfg: dict) -> list[dict]:
    """Botones de respuesta rápida con los datos de la prenda y de Ajustes (solo los que se pueden llenar)."""
    d = _datos(prenda, cfg)
    r = []
    if d["vendida"]:
        r.append({"t": "Ya se vendió", "texto": "Hola, gracias por escribir. Lo siento, esa prenda ya se vendió."})
    else:
        r.append({"t": "Sí, disponible", "texto": "Hola, sí, todavía está disponible. ¿Te interesa?"})
    if d["precio"]:
        r.append({"t": f"Precio S/ {d['precio']}", "texto": f"El precio es S/ {d['precio']}."})
    if d["zona"]:
        r.append({"t": "Dónde entrego", "texto": f"Entrego en {d['zona']}" + (f", {d['horario']}" if d["horario"] else "") + "."})
    if d["delivery"]:
        r.append({"t": "Delivery", "texto": d["delivery"] + "."})
    if d["whatsapp"]:
        r.append({"t": "Mi WhatsApp", "texto": f"Escríbeme al WhatsApp {d['whatsapp']} y coordinamos."})
    r.append({"t": "Gracias", "texto": "¡Gracias! Cualquier consulta me escribes."})
    return r


def sugerir(c: dict, prenda: dict | None, cfg: dict) -> str:
    """Borrador de respuesta según lo que preguntó el comprador (tú lo revisas antes de enviar). '' si no hace falta."""
    if not por_responder(c):
        return ""
    d = _datos(prenda, cfg)
    if d["vendida"]:
        return "Hola, gracias por escribir. Lo siento, esa prenda ya se vendió."
    # Solo lo que escribió el comprador desde tu última respuesta.
    suyos = []
    for m in reversed(c.get("mensajes") or []):
        if m["yo"]:
            break
        suyos.append(m["texto"])
    pregunta = _sin_tildes(" ".join(suyos).lower())
    partes = []
    if re.search(r"precio|cuanto|cuesta|ultimo|rebaja|descuento|menos", pregunta) and d["precio"]:
        partes.append(f"El precio es S/ {d['precio']}.")
    if re.search(r"talla|medida|mide", pregunta) and d["tallas"]:
        partes.append(f"Es talla {', '.join(d['tallas'])}.")
    if re.search(r"donde|entrega|recojo|envio|delivery|ubicacion|zona|distrito", pregunta):
        if d["zona"]:
            partes.append(f"Entrego en {d['zona']}" + (f", {d['horario']}" if d["horario"] else "") + ".")
        if d["delivery"]:
            partes.append(d["delivery"] + ".")
    if re.search(r"disponible|sigue|todavia|aun (la|lo) tienes|available", pregunta) or not partes:
        partes.insert(0, "Hola, sí, todavía está disponible.")
        if len(partes) == 1:
            partes.append("¿Te interesa?")
    else:
        partes.insert(0, "Hola.")
    return " ".join(partes)


def para_pagina(cfg: dict) -> dict:
    """Todo lo que muestra /mensajes: conversaciones (con su prenda, sugerencia y envíos) y estado."""
    prendas = almacen.todas()
    cola = salida()
    convs = []
    for k, c in conversaciones().items():
        p = prenda_de(c.get("titulo", ""), prendas)
        foto = ""
        if p:
            fotos = p.get("fotos") or []  # ya vienen en la prenda: almacen.fotos() consulta la nube una vez por chat
            foto = f"/foto/{p['id']}/{fotos[0]}" if fotos else ""
        envios = [x for x in cola if x["clave"] == k and x["estado"] != "enviado"]
        mensajes = [{**m, "fecha": m.get("fecha") or fecha_de(m.get("cuando", ""))} for m in c.get("mensajes") or []]
        if mensajes and not mensajes[-1]["fecha"] and c.get("leido_en"):  # el último siempre es de la última lectura
            mensajes[-1]["fecha"] = fecha_de(mensajes[-1].get("cuando", ""), datetime.fromisoformat(c["leido_en"]))
        fecha = max([mensajes[-1]["fecha"] if mensajes else "", fecha_de_fila(c.get("hora", ""), c.get("visto_en") or ""),
                     *(x["creado"][:19] for x in envios if x["estado"] in ("pendiente", "enviando"))])
        convs.append({"clave": k, "comprador": c.get("comprador", ""), "titulo": c.get("titulo", ""), "nombre_prenda": nombre_prenda(c.get("titulo", ""), p),
                      "vista": c.get("vista", ""), "hora": c.get("hora", ""), "fecha": fecha, "mensajes": mensajes,
                      "por_responder": por_responder(c), "sin_leer": sin_leer(c), "nuevo_en": c.get("nuevo_en") or "",
                      "visto_en": c.get("visto_en") or "", "foto": foto, "orden": int(c.get("orden") or 0),
                      "prenda": {"id": p["id"], "precio": (p.get("ficha") or {}).get("precio"), "estado": p.get("estado"),
                                 "url": p.get("url") or ""} if p else None,
                      "envios": envios, "rapidas": rapidas(p, cfg), "sugerida": sugerir(c, p, cfg)})
    # Como cualquier chat: el último mensaje más reciente arriba. Sin fecha conocida vale cuándo se vio, para no esconderlo.
    convs.sort(key=lambda x: x["orden"])
    convs.sort(key=lambda x: x["fecha"] or x["visto_en"], reverse=True)
    return {"conversaciones": convs, "estado": estado(), "auto": auto_de(cfg),
            "sin_leer": sum(1 for x in convs if x["sin_leer"]), "por_responder": sum(1 for x in convs if x["por_responder"])}


def toca_revisar(cfg: dict, ahora: datetime | None = None) -> bool:
    """¿Ya pasaron CADA_MINUTOS desde la última revisión y estamos en horario?"""
    ahora = ahora or almacen.ya()
    ritmo = cfg.get("ritmo") or {}
    if not int(ritmo.get("hora_desde", 8)) <= ahora.hour < int(ritmo.get("hora_hasta", 21)):
        return False
    ultima = estado().get("revisado") or ""
    try:
        return datetime.fromisoformat(ultima) < ahora - timedelta(minutes=CADA_MINUTOS)
    except ValueError:
        return True
