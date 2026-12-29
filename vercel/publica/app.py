"""Auto Marketplace: página local para cargar prendas y publicarlas en Facebook Marketplace.

    python app.py      →  http://127.0.0.1:8090

Escribes la descripción y subes las fotos; la ficha (título, precio, categoría,
estado, descripción y etiquetas) se arma sola, la revisas y la mandas a la cola.
El publicador (publicar_marketplace.py) sale en otra ventana con sus pausas.
"""

from __future__ import annotations

import os
import ipaddress
import re
import subprocess
import sys
import time
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlparse

from flask import (Flask, abort, jsonify, redirect, render_template, request,
                   send_file, send_from_directory, session, url_for)

import almacen
import catalogo
import catalogo_pdf
import ia
import fichas_ui
import fotos as fotos_mod
import monitor_sesion
import nube
from ficha import CATEGORIAS, ESTADOS, TITULO_MAX, generar, validar


def _pc() -> dict:
    """Lo que avisa la PC (trabajador.py) cada 30 s: si está prendida, si el publicador trabaja y si hay sesión de Facebook."""
    d = nube.doc_leer("pc/estado") or {}
    try:
        d["conectada"] = time.time() - float(d.get("latido") or 0) < 120
    except (TypeError, ValueError):
        d["conectada"] = False
    if not d["conectada"]:
        d["corriendo"] = None
    return d


if nube.remoto():  # en Vercel no hay Chrome: el estado del publicador lo cuenta la PC
    def corriendo():
        return _pc().get("corriendo")

    def pendientes_entrada():
        return []
else:
    from publicar_marketplace import corriendo, pendientes_entrada

RAIZ = Path(__file__).resolve().parent
MAX_FOTOS = 10
MAX_BYTES = 15 * 1024 * 1024

app = Flask(__name__, static_folder=None, template_folder="ui")
app.config["MAX_CONTENT_LENGTH"] = MAX_FOTOS * MAX_BYTES + 2 * 1024 * 1024
app.json.ensure_ascii = False
if nube.remoto():
    app.secret_key = os.environ["AM_SECRETO"]  # firma la cookie de sesión
    app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30),
                      # Renovar la cookie en cada respuesta (Vary: Cookie) anulaba la caché de las fotos.
                      SESSION_REFRESH_EACH_REQUEST=False)
CORREOS = {c.strip().lower() for c in os.environ.get("AM_CORREOS", "").split(",") if c.strip()}
VENDEDORAS = {c.strip().lower() for c in os.environ.get("AM_VENDEDORAS", "").split(",") if c.strip()}
# Lo que carga la propia pantalla de acceso y la app instalada: no llevan datos.
LIBRES = ("/entrar", "/salir", "/ui/estilo.css", "/ui/tema.js", "/ui/icon.svg",
          "/ui/iconos.css", "/ui/fuentes/Phosphor.woff2", "/ui/fuentes/Phosphor-Fill.woff2",
          "/ui/logo.svg", "/ui/icon-180.png", "/ui/icon-192.png", "/ui/icon-512.png",
          "/ui/instalar.js", "/ui/licares.svg", "/manifest.json", "/service-worker.js")
# La tienda que ven los clientes: se abre sin cuenta.
LIBRES += ("/ui/tienda.css", "/ui/tienda.js", "/ui/whatsapp.svg", "/ui/fuentes/Archivo.woff2")
PUBLICAS = {"/", "/tienda", "/prenda/<pid>", "/tienda/foto/<pid>/<nombre>"}
RUTAS_VENDEDORA = {
    "GET": {"/vender", "/api/catalogo", "/api/catalogo.pdf", "/ui/<path:archivo>", "/foto/<pid>/<nombre>",
            "/manifest.json", "/service-worker.js", "/salir"},
    "POST": {"/api/catalogo/<pid>", "/salir"},
}


def _inicio_sesion(correo: str | None) -> str:
    if correo in CORREOS:
        return "/inventario"
    if correo in VENDEDORAS:
        return "/vender"
    return "/entrar"


@app.before_request
def _solo_local():
    """En la PC: solo desde esta misma página. En Vercel: solo con sesión iniciada.
    Siempre: un POST tiene que venir de esta misma web (evita que otra página mande publicar)."""
    if nube.remoto():
        ruta = request.url_rule.rule if request.url_rule else request.path
        if request.method in ("GET", "HEAD") and request.url_rule is not None and ruta in PUBLICAS:
            return None  # sin leer la sesión: agrega «Vary: Cookie» y Vercel no guarda la página
        inicio = _inicio_sesion(session.get("correo"))
        # Una renovación al día: quien la usa a diario no vuelve a ingresar, y las fotos conservan su caché.
        hoy = almacen.ya().date().isoformat()
        if inicio != "/entrar" and request.path.startswith("/api/") and session.get("dia") != hoy:
            session["dia"] = hoy
        if inicio == "/vender":
            if ruta not in RUTAS_VENDEDORA.get(request.method, ()):
                if request.path.startswith("/api/") or request.method != "GET":
                    return _error("Tu cuenta solo puede usar Vender.", 403)
                return redirect("/vender")
        elif request.path not in LIBRES and inicio == "/entrar":
            if request.path.startswith("/api/") or request.method != "GET":
                if request.path != "/entrar":
                    return jsonify({"ok": False, "error": "Tu sesión venció: recarga la página y vuelve a entrar."}), 401
            else:
                return redirect("/entrar")
    else:
        host = (request.host or "").split(":")[0]
        lan_activa = os.environ.get("AM_HOST", "127.0.0.1").strip() in ("0.0.0.0", "::")
        hosts_permitidos = {h.strip().lower() for h in os.environ.get("AM_ALLOWED_HOSTS", "").split(",") if h.strip()}
        es_tunel_temporal = host.lower().endswith(".trycloudflare.com")
        es_lan_privada = False
        if lan_activa:
            try:
                es_lan_privada = ipaddress.ip_address(host).is_private
            except ValueError:
                pass
        # Cloudflare tunnel: se acepta aunque no esté en hosts_permitidos
        if host not in ("127.0.0.1", "localhost") and host.lower() not in hosts_permitidos and not es_lan_privada:
            if not es_tunel_temporal:
                abort(421)
    if request.method != "GET":
        sitio = request.headers.get("Sec-Fetch-Site")
        origen = request.headers.get("Origin")
        if (sitio and sitio not in ("same-origin", "none")) or (origen and urlparse(origen).netloc != request.host):
            abort(403)
    return None


@app.route("/entrar", methods=["GET", "POST"])
def entrar():
    if not nube.remoto():
        return redirect("/cargar")
    inicio_sesion = _inicio_sesion(session.get("correo"))
    if request.method in ("GET", "HEAD") and inicio_sesion != "/entrar":
        return redirect(inicio_sesion)
    error = info = correo = ""
    codigo = 200
    if request.method == "POST":
        inicio = time.time()
        correo = str(request.form.get("correo") or "").strip().lower()[:120]
        clave = str(request.form.get("clave") or "")[:200]
        try:
            # Siempre se consulta a Supabase: así el tiempo de respuesta no delata qué correos están permitidos.
            ok = bool(clave) and nube.entrar(correo, clave) == correo and _inicio_sesion(correo) != "/entrar"
        except nube.ErrorNube as exc:
            ok, codigo = False, 503
            if getattr(exc, "estado", None) in (402, 429):
                error = "El servicio de datos está limitado por cuota. Intenta más tarde o avisa a Percy."
            else:
                error = "No se pudo conectar. Intenta de nuevo en un momento."
        if ok:
            session.clear()
            session.permanent = True
            session["correo"] = correo
            return redirect(_inicio_sesion(correo))
        time.sleep(max(0.0, 1.5 - (time.time() - inicio)))  # mismo tiempo siempre y frena a quien prueba contraseñas
        if not error:
            error, codigo = "Correo o contraseña incorrectos.", 401
    elif request.args.get("vencio"):
        info = "Tu sesión terminó. Vuelve a entrar."
    from markupsafe import escape
    if error:
        mensaje = (f'<p class="msg msg-error" id="mensaje" role="alert"><i class="ph ph-warning-circle" aria-hidden="true"></i>'
                   f'{escape(error)}</p>')
    elif info:
        mensaje = f'<p class="msg msg-info" id="mensaje" role="status">{escape(info)}</p>'
    else:
        mensaje = ""
    html = (RAIZ / "ui" / "entrar.html").read_text(encoding="utf-8")
    html = html.replace("{{mensaje}}", mensaje).replace("{{correo}}", str(escape(correo)))
    html = html.replace("{{invalido}}", 'aria-invalid="true" aria-describedby="mensaje"' if error else "")
    html = html.replace("{{foco_correo}}", "" if error else "autofocus").replace("{{foco_clave}}", "autofocus" if error else "")
    return html, codigo


@app.route("/salir", methods=["GET", "POST"])
def salir():
    """Cierra la sesión solo por POST (botón Salir). Un GET no la cierra: otra página podría dispararlo."""
    if request.method == "POST":
        session.clear()
        return redirect("/entrar")
    correo = session.get("correo")
    return redirect(_inicio_sesion(correo) if nube.remoto() or correo in CORREOS else "/entrar")


@app.get("/api/pc")
def api_pc():
    """Para el aviso «tu PC está apagada» del panel en internet."""
    if not nube.remoto():
        return jsonify({"ok": True, "remoto": False})
    d = _pc()
    return jsonify({"ok": True, "remoto": True, "conectada": d["conectada"], "correo": session.get("correo"),
                    "publicando": bool(d.get("corriendo"))})


def _error(msg: str, codigo: int = 400):
    return jsonify({"ok": False, "error": msg}), codigo


def _dispositivo_id(cuerpo: dict) -> str:
    """ID opaco persistido por cada navegador/celular en localStorage."""
    valor = str((cuerpo or {}).get("dispositivo_id") or "").strip()
    return re.sub(r"[^A-Za-z0-9._:-]", "", valor)[:128]


def _falta_aprobaciones(d: dict) -> str:
    return "Falta la aprobación de un admin antes de publicar."


# ------------------------------------------------------------------ páginas
@app.get("/")
def pagina():
    if request.args.get("editar"):  # enlace anterior a /cargar
        return redirect(url_for("cargar", editar=request.args["editar"]))
    # En la web, la portada es siempre la tienda, también con sesión iniciada. En la PC, el panel.
    return tienda() if nube.remoto() else redirect(url_for("cargar"))


@app.get("/cargar")
def cargar():
    return send_from_directory(RAIZ / "ui", "index.html")


def _usuario_tiktok(valor) -> str:
    valor = str(valor or "").strip()
    valor = re.sub(r"^(?:https?://)?(?:www\.|m\.)?tiktok\.com/", "", valor, flags=re.I)
    if "://" in valor or "tiktok.com" in valor.lower():  # enlace corto de «Compartir»: no trae el usuario
        return ""
    usuario = re.split(r"[/?#]", valor, maxsplit=1)[0].lstrip("@")
    return re.sub(r"[^A-Za-z0-9._]", "", usuario)[:24]


def _enlace_whatsapp(numero: str, mensaje: str) -> str:
    return f"https://wa.me/{numero}?text={quote(mensaje, safe='')}"  # %20 y no "+": algunos celulares muestran el "+"


TIKTOK_TIENDA = "modatex_store"


def _contactos_tienda() -> tuple[str, str]:
    vendedor = almacen.config().get("vendedor") or {}
    numero = re.sub(r"\D", "", str(vendedor.get("whatsapp") or ""))
    if re.fullmatch(r"9[0-9]{8}", numero):
        numero = "51" + numero
    if not re.fullmatch(r"51[0-9]{9}", numero):
        numero = ""
    return numero, _usuario_tiktok(vendedor.get("tiktok")) or TIKTOK_TIENDA  # el TikTok de la tienda sale siempre


def _contacto_prenda(prenda: dict, numero: str, tiktok: str) -> dict | None:
    if numero:
        enlace = url_for("prenda_publica", pid=prenda["id"], _external=True)
        mensaje = f"Hola, me interesa: {prenda['nombre']}, S/ {prenda['precio']}. ¿Sigue disponible?{'' if prenda['talla'] else ' ¿Qué talla es?'} {enlace}"
        return {"url": _enlace_whatsapp(numero, mensaje), "texto": "Preguntar",
                "texto_ficha": "Preguntar por WhatsApp", "whatsapp": True}
    if prenda["url"]:
        return {"url": prenda["url"], "texto": "Ver en Marketplace",
                "texto_ficha": "Preguntar en Marketplace", "whatsapp": False}
    if tiktok:
        return {"url": tiktok, "texto": "Ver TikTok", "texto_ficha": "Ver TikTok de la tienda",
                "ayuda": "Envíanos el enlace de esta prenda por mensaje.", "whatsapp": False}
    return None


def _descripcion_prenda(p: dict) -> str:
    medida = [f"talla {p['talla']}" if p["talla"] else "", f"color {p['color']}" if p["color"] else ""]
    medida = ", ".join(filter(None, medida))
    partes = [f"S/ {p['precio']}", medida[:1].upper() + medida[1:], p["estado_prenda"]]
    return ". ".join(filter(None, partes)) + "."


def _render_tienda(tarjetas=(), prenda=None, vendedor=("", ""), error="", estado=200, reintentar=""):
    numero, usuario = vendedor
    whatsapp = _enlace_whatsapp(numero, "Hola, vi su tienda ModaTexStore.") if numero else ""
    tiktok = f"https://www.tiktok.com/@{usuario}" if usuario else ""
    destacada = prenda or (tarjetas[0] if tarjetas else None)
    imagen = (url_for("foto_publica", pid=destacada["id"], nombre=destacada["fotos"][0], _external=True)
              if destacada else url_for("ui", archivo="icon-180.png", _external=True))
    encabezado = error or (prenda["nombre"] if prenda else catalogo.titular(tarjetas))
    introduccion = ("Elige una prenda y pregunta por ella por WhatsApp. Te la enviamos por delivery." if whatsapp
                    else "Elige una prenda y pregunta por ella antes de comprar. Te la enviamos por delivery.")
    descripcion = error or (_descripcion_prenda(prenda) if prenda else introduccion)
    canonica = (url_for("prenda_publica", pid=prenda["id"], _external=True) if prenda
                else url_for("tienda", _external=True))
    contactos = {t["id"]: _contacto_prenda(t, numero, tiktok) for t in ([prenda] if prenda else tarjetas)}
    html = render_template("tienda.html", tarjetas=tarjetas, prenda=prenda, encabezado=encabezado,
                           introduccion=introduccion, descripcion=descripcion, imagen=imagen, canonica=canonica,
                           whatsapp=whatsapp, tiktok=tiktok, contactos=contactos, error=error, reintentar=reintentar)
    # El CDN de Vercel guarda 1 min lo que se ve bien: las visitas no leen Supabase cada vez.
    cache = "public, max-age=0, s-maxage=60" if estado == 200 else "private, no-cache"
    return html, estado, {"Cache-Control": cache}


def _tienda_no_disponible():
    return _render_tienda(vendedor=("", TIKTOK_TIENDA), error="No pudimos cargar las prendas. Vuelve a intentarlo en un momento.", estado=503,
                          reintentar=request.path)


@app.get("/tienda", strict_slashes=False)
def tienda():
    try:
        # En Vercel, todas() guarda la lista 10 s; en la PC además migraría números, y una visita no debe escribir.
        tarjetas = catalogo.publicas(almacen.todas() if nube.remoto() else almacen._todas())
        return _render_tienda(tarjetas=tarjetas, vendedor=_contactos_tienda())
    except nube.ErrorNube:
        return _tienda_no_disponible()


def _leer_prenda_publica(pid: str) -> dict:
    if not almacen.ID_OK.fullmatch(pid):
        return {}
    datos = almacen.leer(pid) or {}
    return datos if catalogo.publica(datos) else {}


@app.get("/prenda/<pid>", strict_slashes=False)
def prenda_publica(pid: str):
    try:
        datos = _leer_prenda_publica(pid)
        vendedor = _contactos_tienda()
        if not datos:
            return _render_tienda(vendedor=vendedor, error="Esta prenda ya no está disponible", estado=404)
        return _render_tienda(prenda=catalogo.tarjeta_publica(datos), vendedor=vendedor)
    except nube.ErrorNube:
        return _tienda_no_disponible()


@app.get("/manifest.json")
def manifest():
    resp = send_from_directory(RAIZ / "ui", "manifest.json")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/service-worker.js")
def service_worker():
    resp = send_from_directory(RAIZ / "ui", "service-worker.js")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.get("/inventario")
def pagina_inventario():
    resp = send_from_directory(RAIZ / "ui", "inventario.html")
    # Sin caché: si se actualiza el JS/HTML, el navegador lo trae fresco (evita ver "Cargando…" atascado).
    resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp


@app.get("/publicar")
def pagina_publicar():
    """Panel separado para validar precio, confirmar y publicar."""
    resp = send_from_directory(RAIZ / "ui", "inventario.html")
    resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp


@app.get("/vender")
def pagina_vender():
    resp = send_from_directory(RAIZ / "ui", "vender.html")
    resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp


@app.after_request
def cabeceras(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


@app.get("/ui/<path:archivo>")
def ui(archivo: str):
    if Path(archivo).suffix.lower() not in {".css", ".js", ".svg", ".png", ".woff2"}:
        abort(404)
    resp = send_from_directory(RAIZ / "ui", archivo)
    resp.headers["Cache-Control"] = "public, max-age=31536000" if archivo.endswith(".woff2") else "no-cache"
    return resp


@app.get("/foto/<pid>/<nombre>")
def foto(pid: str, nombre: str):
    ruta = _ruta_foto(pid, nombre)
    if nube.remoto() and _inicio_sesion(session.get("correo")) == "/vender":
        datos = almacen.leer(pid) or {}
        if nombre not in (datos.get("fotos") or []) or not (catalogo.vendible(datos) or catalogo.vendida_reciente(datos)):
            abort(404)
    return _servir_foto(pid, nombre, ruta)


def _ruta_foto(pid: str, nombre: str) -> Path:
    try:
        c = almacen.carpeta(pid)
    except ValueError:
        abort(404)
    if not re.fullmatch(r"[\w.-]+\.(jpg|jpeg|png)", nombre, re.I):
        abort(404)
    return c / nombre


def _servir_foto(pid: str, nombre: str, ruta: Path, datos=None):
    # Si la foto ya está local, se sirve sin consultar Supabase (rápido).
    if ruta.is_file():
        return send_file(ruta, max_age=3600)
    if nube.remoto():  # en Vercel la foto se ve directo desde Supabase (enlace de 1 h)
        url = nube.foto_url(pid, nombre)
        if not url:
            abort(404)
        r = redirect(url)
        r.headers["Cache-Control"] = "private, max-age=3000"
        return r
    # Si no está local y no es remoto, validar contra la ficha y bajarla.
    if datos is None:
        datos = almacen.leer(pid) or {}
    if nombre not in (datos.get("fotos") or []) + ["error.png"]:
        abort(404)
    almacen.bajar_fotos(pid, [nombre])
    if not ruta.is_file():
        abort(404)
    return send_file(ruta, max_age=3600)


def _miniatura(pid: str, nombre: str, ruta: Path) -> bytes | None:
    """None si no hay foto, está dañada o no se pudo bajar: se sirve entonces la original."""
    try:
        if ruta.is_file():
            contenido = ruta.read_bytes()
        else:
            contenido = nube.foto_bajar(pid, nombre, timeout=8, intentos=1) if nube.activa() else None
        return fotos_mod.miniatura(contenido) if contenido else None
    except Exception:  # Pillow lanza de todo con archivos dañados
        return None


@app.get("/tienda/foto/<pid>/<nombre>")
def foto_publica(pid: str, nombre: str):
    ruta = _ruta_foto(pid, nombre)
    try:
        datos = _leer_prenda_publica(pid)
        if nombre not in (datos.get("fotos") or []):
            abort(404)
        if request.query_string == b"mini=1" and fotos_mod.Image and (mini := _miniatura(pid, nombre, ruta)):
            # Un día en la red de Vercel para no gastar tráfico de Supabase; una prenda retirada puede seguir ahí ese día.
            # Solo la consulta exacta: con parámetros al azar se saltaría esa caché.
            return app.response_class(mini, mimetype="image/webp",
                                      headers={"Cache-Control": "public, max-age=3600, s-maxage=86400"})
        resp = _servir_foto(pid, nombre, ruta, datos)
    except nube.ErrorNube:
        return _tienda_no_disponible()
    # La suma queda bajo 1 h, que es lo que dura el enlace firmado de Supabase.
    resp.headers["Cache-Control"] = "public, max-age=600, s-maxage=2400"
    return resp


@app.get("/captura-mercado/<nombre>")
def captura_mercado(nombre: str):
    """Sirve solo capturas de anuncios comparables guardadas por el buscador."""
    if not re.fullmatch(r"facebook_marketplace_\d+\.png", nombre, re.I):
        abort(404)
    ruta = RAIZ / "capturas_mercado" / nombre
    if not ruta.is_file():
        abort(404)
    return send_file(ruta, max_age=86400)


# ------------------------------------------------------------------ API
@app.get("/api/opciones")
def api_opciones():
    cfg = almacen.config()
    motor = ia.motor_de(cfg)
    hermes_ok = bool(ia.hermes_exe())
    claude_ok = bool(ia.disponible(motor)) if motor == "claude" else False
    inicio = request.args.get("inicio") == "1"
    cuentas = [] if inicio else monitor_sesion.cuentas()
    estado_monitor = (None if inicio else monitor_sesion.estado(cfg, cuentas))
    disponibles = [c for c in cuentas if monitor_sesion.estado(
        {"monitor": {"activo": True, "cuenta": c.get("id")}}, cuentas)["disponible"] is True]
    cfg_publica = dict(cfg)
    cfg_publica["mercado_libre"] = {"activo": bool((cfg.get("mercado_libre") or {}).get("activo"))}
    return jsonify({"ok": True, "categorias": CATEGORIAS, "estados": ESTADOS, "config": cfg_publica,
                    "publicadas_hoy": almacen.publicadas_hoy(), "ia": ia.disponible(motor),
                    "ia_motor": motor, "hermes": hermes_ok, "claude": claude_ok,
                    "hermes_exe": ia.hermes_exe(), "monitor_cuentas": disponibles,
                    "monitor_estado": estado_monitor})


@app.post("/api/describir")
def api_describir():
    """Fotos -> una línea de descripción hecha por la IA (no guarda nada)."""
    fotos = []
    for a in request.files.getlist("fotos")[:ia.MAX_FOTOS]:
        contenido = a.read(MAX_BYTES + 1)
        if len(contenido) > MAX_BYTES or not fotos_mod.es_imagen(contenido):
            return _error(f"{a.filename}: usa fotos JPG o PNG de hasta 15 MB.")
        fotos.append(contenido)
    motor = ia.motor_de(almacen.config())
    try:
        return jsonify({"ok": True, "texto": ia.describir(fotos, motor), "motor": motor})
    except ia.ErrorIA as e:
        return _error(str(e), 502 if ia.disponible(motor) else 400)


@app.post("/api/generar")
def api_generar():
    cuerpo = request.get_json(silent=True) or {}
    texto = str(cuerpo.get("descripcion") or "").strip()
    if len(texto) < 4:
        return _error("Escribe la descripción de la prenda.")
    f = generar(texto[:3000], almacen.config(), semilla=cuerpo.get("semilla"))
    return jsonify({"ok": True, "ficha": f})


def _ficha_limpia(f: dict) -> dict:
    etiquetas = f.get("etiquetas") or []
    if isinstance(etiquetas, str):
        etiquetas = etiquetas.split(",")
    try:
        precio = int(float(str(f.get("precio") or "0").replace(",", ".")))
    except ValueError:
        precio = 0
    return {
        "titulo": re.sub(r"\s+", " ", str(f.get("titulo") or "")).strip()[:100],
        "precio": precio,
        "categoria": str(f.get("categoria") or ""),
        "estado": str(f.get("estado") or ""),
        "descripcion": str(f.get("descripcion") or "").strip()[:5000],
        "etiquetas": [re.sub(r"\s+", " ", str(t)).strip()[:40] for t in etiquetas if str(t).strip()][:20],
        "disponibilidad": "En stock" if f.get("disponibilidad") == "En stock" else "Artículo único",
    }


@app.get("/api/prendas")
def api_prendas():
    import precios
    precios.sincronizar()  # mismo precio que en el Inventario
    salida = []
    for d in almacen.todas():
        salida.append(fichas_ui.resumen(d))
    return jsonify({"ok": True, "prendas": salida, "publicador": corriendo(), "publicadas_hoy": almacen.publicadas_hoy(),
                    "facebook": _sesion_guardada()})


def _sesion_guardada() -> bool:
    """Muestra la disponibilidad de la cuenta operativa administrada por el Monitor."""
    if nube.remoto():
        return bool(_pc().get("facebook"))
    return bool(monitor_sesion.estado(almacen.config()).get("disponible"))


def _sesion_mercado_libre() -> bool:
    """True si ya se configuró la cuenta de MercadoLibre (cookies o tokens guardados)."""
    if nube.remoto():
        return bool(_pc().get("mercado_libre"))
    config = almacen.config()
    ml = config.get("mercado_libre") or {}
    return bool(ml.get("cookies") or ml.get("token"))


@app.post("/api/prendas")
def api_crear():
    import json

    try:
        f = _ficha_limpia(json.loads(request.form.get("ficha") or "{}"))
    except ValueError:
        return _error("La ficha no es válida.")
    errores = validar(f)
    # El borrador puede esperar el precio: Inventario lo propone con la búsqueda de mercado.
    if request.form.get("cola") != "1" and not int(f.get("precio") or 0):
        errores = [e for e in errores if "precio" not in e.lower()]
    if errores:
        return _error(" ".join(errores))
    archivos = request.files.getlist("fotos")
    if not archivos:
        return _error("Sube al menos una foto.")
    if len(archivos) > MAX_FOTOS:
        return _error(f"Marketplace acepta hasta {MAX_FOTOS} fotos.")
    listas = []
    for i, a in enumerate(archivos, 1):
        contenido = a.read(MAX_BYTES + 1)
        if len(contenido) > MAX_BYTES:
            return _error(f"{a.filename}: pasa de 15 MB.")
        if not fotos_mod.es_imagen(contenido):
            return _error(f"{a.filename}: usa fotos JPG o PNG.")
        try:
            contenido = fotos_mod.normalizar(contenido)
        except Exception:  # noqa: BLE001 - foto dañada
            return _error(f"{a.filename}: no se pudo leer la foto.")
        listas.append((f"{i:02d}.jpg" if fotos_mod.Image else f"{i:02d}{Path(a.filename or '.jpg').suffix.lower()}", contenido))

    import json as _json
    raw_rol = request.form.getlist("fotos_rol")
    fotos_rol = None
    if raw_rol:
        if len(raw_rol) == 1 and raw_rol[0].strip():
            try:
                fotos_rol = _json.loads(raw_rol[0])
            except ValueError:
                fotos_rol = raw_rol
        else:
            fotos_rol = raw_rol
    validos = {"etiqueta", "acabado", "panoramica"}
    crudos = fotos_rol if isinstance(fotos_rol, list) else []
    fotos_rol = ["portada" if i == 0 else (crudos[i] if i < len(crudos) and crudos[i] in validos else "")
                 for i in range(len(listas))]
    descripcion = str(request.form.get("descripcion") or "")
    import ficha as ficha_mod
    ficha_mod.con_fecha_carga(f)  # añade «📅 Fecha de carga» a la descripción que se publica
    d = almacen.crear(descripcion[:3000], f, listas, fotos_rol)
    # El precio lo escribiste tú en «Cargar prenda»: la propuesta automática no lo cambia.
    if int(f.get("precio") or 0) > 0:
        d = almacen.actualizar(d["id"], lambda x: x.update(precio_manual=True))
    if request.form.get("cola") == "1":
        d = almacen.actualizar(d["id"], lambda x: x.update(
            detalle="Pendiente: requiere una aprobación de admin."))
    return jsonify({"ok": True, "prenda": fichas_ui.resumen(d)})


@app.post("/api/prendas/<pid>")
def api_editar(pid: str):
    cuerpo = request.get_json(silent=True) or {}
    try:
        actual = almacen.leer(pid)
    except ValueError:
        return _error("Prenda no encontrada.", 404)
    if not actual:
        return _error("Prenda no encontrada.", 404)
    if actual.get("estado") == "publicando":
        return _error("Se está publicando ahora: espera a que termine.", 409)
    accion = cuerpo.get("accion")
    if accion == "ficha":
        f = _ficha_limpia(cuerpo.get("ficha") or {})
        errores = validar(f)
        if actual.get("estado") in ("borrador", "error") and not int(f.get("precio") or 0):
            errores = [e for e in errores if "precio" not in e.lower()]
        if errores:
            return _error(" ".join(errores))
        antes = int((actual.get("ficha") or {}).get("precio") or 0)

        def cambio(x):
            x["ficha"] = f
            if isinstance(cuerpo.get("fotos_rol"), list):
                roles = cuerpo["fotos_rol"][:len(x.get("fotos") or [])]
                x["fotos_rol"] = [
                    "portada" if i == 0 else (r if r in {"", "etiqueta", "acabado", "panoramica"} else "")
                    for i, r in enumerate(roles)
                ]
            if antes != int(f.get("precio") or 0):
                x["precio_manual"] = True  # lo cambiaste tú en la ficha: ya no se propone otro
            if x.get("estado") == "publicado" and antes != int(f.get("precio") or 0):
                x["precio_pendiente"] = True  # el publicador lo cambia en Marketplace
                x.setdefault("precios", []).append({"fecha": almacen.ahora(), "de": antes, "a": f["precio"], "fuente": "ficha"})
        d = almacen.actualizar(pid, cambio)
    elif accion == "cola":
        if actual.get("posible_duplicado"):
            return _error("Confirma primero si el anuncio con el mismo título es de esta prenda.", 409)
        errores = validar(actual.get("ficha") or {})
        if errores:
            return _error(" ".join(errores))
        if not almacen.puede_publicar(actual):
            return _error(_falta_aprobaciones(actual), 409)
        d = almacen.poner_estado(pid, "en_cola", "")
    elif accion == "borrador":
        d = almacen.poner_estado(pid, "borrador", "")
    elif accion == "republicar":
        d = almacen.actualizar(pid, lambda x: x.update(
            estado="borrador", detalle="Pendiente: requiere una aprobación de admin.",
            aprobaciones=[], aprobado=None, aprobado_por=None))
    else:
        return _error("Acción no válida.")
    return jsonify({"ok": True, "prenda": fichas_ui.resumen(d)})


@app.delete("/api/prendas/<pid>")
def api_borrar(pid: str):
    try:
        d = almacen.leer(pid)
    except ValueError:
        return _error("Prenda no encontrada.", 404)
    if not d:
        return _error("Prenda no encontrada.", 404)
    if d.get("estado") == "publicando":
        return _error("Se está publicando ahora: espera a que termine.", 409)
    almacen.borrar(pid)  # va a _borradas: se puede recuperar a mano
    return jsonify({"ok": True})


# ------------------------------------------------------------------ inventario
def _pendientes_ajuste() -> bool:
    return any(p.get("estado") == "por_quitar" or (p.get("precio_pendiente") and p.get("estado") == "publicado")
               for p in almacen.todas())


def _freno_publicar() -> str:
    """Por qué la cola no puede salir ahora ("" si algo puede salir). Editar un anuncio que ya existe no tiene tope."""
    cola = [p for p in almacen.todas() if p.get("estado") == "en_cola"]
    if not cola or _pendientes_ajuste() or any(re.search(r"item/\d+|listing_id=\d+", p.get("url") or "") for p in cola):
        return ""
    ritmo = almacen.config().get("ritmo") or {}
    desde, hasta, tope = (int(ritmo.get(k, v)) for k, v in (("hora_desde", 8), ("hora_hasta", 21), ("tope_diario", 8)))
    if almacen.publicadas_hoy() >= tope:
        return f"Hoy ya se subieron {tope}, el máximo por día para cuidar la cuenta. Mañana desde las {desde}:00 pulsa el botón."
    if not desde <= almacen.ya().hour < hasta:
        return f"Se publica de {desde}:00 a {hasta}:00. Pulsa el botón en ese horario."
    return ""


@app.get("/api/inventario")
def api_inventario():
    import precios
    import importar_drive
    from revision_precio import fuentes

    todas = almacen.todas()
    precios.sincronizar(todas)  # el precio propuesto queda en la ficha: todas las páginas ven el mismo
    salida = []
    for d in todas:
        r = fichas_ui.resumen(d)
        r["sugerido"] = precios.sugerir(d, todas)
        if d.get("estado") in ("borrador", "error"):
            revision = fuentes(d)
            debate = d.get("debate_precio") or {}
            firma_opinion = revision["firma"] or revision.get("firma_opinion", "")
            if firma_opinion and debate.get("firma") == firma_opinion and len(debate.get("opiniones") or []) == 3:
                revision["debate"] = debate
            elif debate:
                revision["debate_viejo"] = debate
            r["revision_precio"] = revision
        salida.append(r)
    import mercado
    # Aviso: fotos nuevas en la carpeta de Drive que aún no se han importado (el bot automático las trae).
    pendientes = []
    carpeta_drive = str(almacen.config().get("carpeta_drive") or "").strip()
    try:
        drive_disponible = bool(carpeta_drive and Path(carpeta_drive).is_dir())
    except (OSError, PermissionError):
        drive_disponible = False
    if drive_disponible:
        try:
            pendientes = importar_drive.pendientes_drive(Path(carpeta_drive))
        except Exception:  # noqa: BLE001 - un fallo al avisar no debe romper el inventario
            pendientes = []
    salida.sort(key=lambda r: r.get("numero_prenda") or 0, reverse=True)  # más reciente (número mayor) primero
    return jsonify({"ok": True, "prendas": salida, "publicador": corriendo(), "facebook": _sesion_guardada(),
                    "freno_publicar": _freno_publicar(),
                    "mercado_libre": _sesion_mercado_libre(),
                    "sin_mercado": len(mercado.pendientes(todas)),
                    "descuento": mercado.descuento(),
                    "drive_pendientes": pendientes})


@app.post("/api/precios-mercado")
def api_precios_mercado():
    """Busca ya en Marketplace Lima el precio de las prendas por aprobar (o de las ids dadas)."""
    import mercado
    if corriendo():
        return _error("El publicador está trabajando. Busca los precios cuando termine.", 409)
    cuerpo = request.get_json(silent=True) or {}
    ids = [i for i in (cuerpo.get("ids") or []) if almacen.ID_OK.match(str(i))]
    if not ids and not mercado.pendientes(almacen.todas()):
        return _error("Todas las prendas por aprobar ya tienen su precio de mercado de esta semana.")
    args = ["--precios"]
    if ids:
        args += ["--ids", ",".join(ids)]
    if not nube.remoto():
        motivo = monitor_sesion.sesion_precios(almacen.config()).get("motivo")
        if motivo:
            return _error(f"No se puede buscar precios: {motivo}", 409)
    if not _lanzar(args):
        return _error("No se pudo iniciar la búsqueda de anuncios.", 503)
    return jsonify({"ok": True, "en_pc": nube.remoto()})


@app.post("/api/inventario/<pid>/debate-precio")
def api_debate_precio(pid: str):
    from revision_precio import fuentes

    if not almacen.ID_OK.fullmatch(pid):
        return _error("Prenda no encontrada.", 404)
    d = almacen.leer(pid)
    if not d or d.get("estado") not in ("borrador", "error"):
        return _error("La prenda debe estar pendiente de aprobación.", 409)
    rev = fuentes(d)
    if not rev["puede_opinar"]:
        return _error("No se conoce el tipo de prenda para pedir una opinión.", 409)
    if nube.remoto():
        return _error("El debate con las 3 IA corre en la PC de ModaTexStore; ábrelo desde el panel local.", 400)
    if corriendo():
        return _error("Hay una revisión en curso. Espera a que termine.", 409)
    if not _lanzar(["--debate-precio", "--ids", pid]):
        return _error("No se pudo iniciar el debate.", 503)
    return jsonify({"ok": True})


@app.post("/api/precios/debates")
def api_debate_lote():
    if nube.remoto():
        return _error("El debate con las 3 IA corre en la PC de ModaTexStore; ábrelo desde el panel local.", 400)
    if corriendo():
        return _error("Hay una revisión en curso. Espera a que termine.", 409)
    if not _lanzar(["--debate-precio"]):
        return _error("No se pudo iniciar el debate.", 503)
    return jsonify({"ok": True})


class RechazoAprobacion(ValueError):
    def __init__(self, mensaje: str, codigo: int = 400):
        super().__init__(mensaje)
        self.codigo = codigo


@app.get("/api/catalogo")
def api_catalogo():
    remoto = nube.remoto()
    rol = "vendedora" if remoto and _inicio_sesion(session.get("correo")) == "/vender" else "admin"
    prendas = almacen.todas()
    resp = jsonify({"ok": True, "prendas": [catalogo.tarjeta(d) for d in prendas if catalogo.vendible(d)],
                    "vendidas": [catalogo.tarjeta(d) for d in prendas if catalogo.vendida_reciente(d)],
                    "rol": rol, "remoto": remoto,
                    "whatsapp": (almacen.config().get("vendedor") or {}).get("whatsapp") or ""})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/api/catalogo.pdf")
def api_catalogo_pdf():
    seleccion = request.args.get("ids")
    ids = {pid.strip() for pid in seleccion.split(",")} if seleccion is not None else None
    try:
        pdf, omitidas, nombre = catalogo_pdf.actual(ids)
    except ValueError as e:
        resp, codigo = _error(str(e), 422)
        resp.headers["Cache-Control"] = "no-store"
        return resp, codigo
    resp = send_file(BytesIO(pdf), mimetype="application/pdf", as_attachment=True, download_name=nombre)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Omitidas"] = str(omitidas)
    return resp


def _cambiar_venta(d: dict, accion: str, desde_catalogo: bool = False) -> None:
    estado = d.get("estado")
    if estado == "publicando":
        raise RechazoAprobacion("Se está publicando ahora: espera a que termine.", 409)
    if accion == "vendida":
        if desde_catalogo and not catalogo.vendible(d):
            raise RechazoAprobacion("Esta prenda ya no está disponible para vender.", 409)
        if estado in ("vendido", "por_quitar"):
            raise RechazoAprobacion("Ya está marcada como vendida.")
        nuevo, detalle = ("por_quitar", "vendida: se quita de Marketplace") if estado == "publicado" else (
            "vendido", "vendida (no estaba en Marketplace)")
        almacen.cambiar_estado(d, nuevo, detalle, vendido=almacen.ahora(), estado_previo=estado)
        return
    if desde_catalogo and not catalogo.vendida_reciente(d):
        raise RechazoAprobacion("Solo puedes deshacer una venta de las últimas 24 horas.", 409)
    if estado == "por_quitar":
        almacen.cambiar_estado(d, "publicado", "sigue en Marketplace", vendido=None)
    elif estado in ("vendido", "descartado") and d.get("estado_previo") in ("borrador", "en_cola", "error"):
        almacen.cambiar_estado(d, d["estado_previo"], vendido=None)
    elif desde_catalogo:
        raise RechazoAprobacion("Ya se quitó de Marketplace. Avisa a quien administra para volver a publicarla.", 409)
    else:
        raise RechazoAprobacion("Ya se quitó de Marketplace. Para volver a venderla usa «Publicar de nuevo».")


@app.post("/api/catalogo/<pid>")
def api_catalogo_accion(pid: str):
    cuerpo = request.get_json(silent=True) or {}
    accion = cuerpo.get("accion") if isinstance(cuerpo, dict) else None
    if accion not in ("vendida", "deshacer"):
        return _error("Acción no válida.")
    if not almacen.ID_OK.fullmatch(pid):
        return _error("Prenda no encontrada.", 404)
    try:
        d = almacen.actualizar(pid, lambda actual: _cambiar_venta(actual, accion, desde_catalogo=True))
    except FileNotFoundError:
        return _error("Prenda no encontrada.", 404)
    except RechazoAprobacion as exc:
        return _error(str(exc), exc.codigo)
    return jsonify({"ok": True, "prenda": catalogo.tarjeta(d)})


@app.post("/api/inventario/<pid>/speech-ia")
def api_speech_ia(pid: str):
    d = almacen.leer(pid) if almacen.ID_OK.fullmatch(pid) else None
    if not d:
        return _error("Prenda no encontrada.", 404)
    f = d.get("ficha") or {}
    datos = {"titulo": f.get("titulo", ""), "talla": catalogo.talla(d),
             "condicion": f.get("estado", ""), "descripcion": f.get("descripcion", "")}
    motor = ia.motor_de(almacen.config())
    try:
        return jsonify({"ok": True, "speech": ia.redactar_speech(datos, motor)})
    except ia.ErrorIA as e:
        return _error(str(e), 502 if ia.disponible(motor) else 400)


def _titulo_unico(d: dict, titulo: str, otras: list[dict]) -> str:
    """Marketplace solo distingue las publicaciones por su título: si otra prenda lo repite, se le añade el código."""
    m = re.search(r"\d+", str(d.get("codigo_prenda") or ""))
    if not m or titulo.endswith(f" · {m.group()}"):
        return titulo
    con_codigo = f"{titulo[:TITULO_MAX - len(m.group()) - 3].rstrip(' ·')} · {m.group()}"
    if (d.get("ficha") or {}).get("titulo") == con_codigo:  # el otro celular aún mostraba el título anterior
        return con_codigo
    t = titulo.lower()
    repetido = any(t in str((p.get("ficha") or {}).get("titulo") or "").lower() for p in otras)
    return con_codigo if repetido else titulo


def _registrar_aprobacion(d: dict, cuerpo: dict, otras: list[dict], correo: str | None = None) -> None:
    """Valida y registra la aprobación de un admin dentro del candado de la ficha.

    Con una sola aprobación, quien aprueba tiene que ser admin (correo en CORREOS).
    """
    if d.get("estado") not in ("borrador", "error"):
        raise RechazoAprobacion("Esta prenda ya fue aprobada.", 409)
    if d.get("posible_duplicado"):
        raise RechazoAprobacion("Confirma primero si el anuncio con el mismo título es de esta prenda.", 409)
    if nube.remoto() and (not correo or correo.lower() not in CORREOS):
        raise RechazoAprobacion("Solo un admin puede aprobar. Ingresa con tu cuenta de administrador.", 403)
    v = cuerpo.get("precio")
    if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit())):
        raise RechazoAprobacion("Escribe el precio en soles, solo números enteros.")
    f = dict(d.get("ficha") or {})
    f["titulo"] = re.sub(r"\s+", " ", str(cuerpo.get("titulo") or f.get("titulo") or "")).strip()
    if cuerpo.get("descripcion") is not None:
        f["descripcion"] = str(cuerpo.get("descripcion")).strip()
    viejo = int(f.get("precio") or 0)
    nuevo = int(v)
    if not 1 <= nuevo <= 99999:
        raise RechazoAprobacion("El precio debe estar entre S/ 1 y S/ 99 999.")
    if not isinstance(cuerpo.get("titulo", ""), str) or not isinstance(cuerpo.get("descripcion", ""), (str, type(None))):
        raise RechazoAprobacion("Datos no válidos.")
    f["precio"] = nuevo
    if viejo and viejo != nuevo:
        f["descripcion"] = re.sub(rf"S/\s*{viejo}(?!\d)", f"S/ {nuevo}", f.get("descripcion", ""))
    f = _ficha_limpia(f)
    if f["titulo"].lower().startswith("prenda"):
        raise RechazoAprobacion("Pon qué prenda es en el título (ej. «Vestido Zara verde neón · talla S»).")
    errores = validar(f)
    if errores:
        raise RechazoAprobacion(" ".join(errores))
    f["titulo"] = _titulo_unico(d, f["titulo"], otras)
    dispositivo = _dispositivo_id(cuerpo)
    if len(dispositivo) < 8:
        raise RechazoAprobacion("Esta aprobación necesita el identificador del celular. Recarga la página.", 400)
    from revision_precio import fuentes
    rev = fuentes(d)
    firma = rev["firma"]
    if not firma:
        raise RechazoAprobacion("Busca anuncios vigentes antes de aprobar el precio.", 409)
    if firma != cuerpo.get("fuentes") or fuentes({**d, "ficha": f})["firma"] != firma:
        raise RechazoAprobacion("Los anuncios o la prenda cambiaron. Vuelve a revisar antes de aprobar.", 409)
    # Volvió a «Por aprobar» con su aprobación vieja: la nueva del mismo equipo la reemplaza (no suma ni se rechaza).
    actuales = [x for x in almacen.aprobaciones(d, f) if str(x.get("dispositivo_id")) != dispositivo]
    aprobacion = {"dispositivo_id": dispositivo, "fecha": almacen.ahora(), "huella": almacen.huella_ficha(f),
                  "fuentes": firma, "admin": True, "correo": correo}
    if rev["estimado"]:
        aprobacion["estimado"] = True
    if "speech" in cuerpo:
        try:
            d["speech"] = catalogo.limpiar_speech(cuerpo["speech"])
        except ValueError as exc:
            raise RechazoAprobacion(str(exc)) from exc
    nuevas = actuales + [aprobacion]
    completa = len(nuevas) >= almacen.APROBACIONES_REQUERIDAS
    d.update(ficha=f, aprobaciones=nuevas, precio_manual=True,
             aprobado=almacen.ahora() if completa else None,
             aprobado_por=[a["dispositivo_id"] for a in nuevas] if completa else None)
    if completa:
        d.update(estado="en_cola", detalle="Aprobada por un admin")
    else:
        d["detalle"] = "Falta que un admin apruebe."


@app.post("/api/inventario/<pid>")
def api_inventario_accion(pid: str):
    cuerpo = request.get_json(silent=True) or {}
    try:
        d = almacen.leer(pid)
    except ValueError:
        d = None
    if not d:
        return _error("Prenda no encontrada.", 404)
    if d.get("estado") == "publicando":
        return _error("Se está publicando ahora: espera a que termine.", 409)
    accion = cuerpo.get("accion")
    estado = d.get("estado")
    if accion == "descuento":
        # Descuento de ESTA prenda: precio final = precio confiable − descuento (se recalcula y se guarda en la ficha).
        import precios
        v = cuerpo.get("descuento")
        if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit())):
            return _error("Escribe el descuento en %, solo números enteros (0 a 90).")
        n = int(v)
        if not 0 <= n <= precios.MAX_DESCUENTO:
            return _error(f"El descuento debe estar entre 0 y {precios.MAX_DESCUENTO} %.")
        if estado not in ("borrador", "error"):
            return _error("El descuento se cambia antes de aprobar. Para una publicada, cambia el precio.")
        almacen.actualizar(pid, lambda x: x.update(descuento=n, precio_manual=False))
        precios.sincronizar()
        d = almacen.leer(pid)
    elif accion == "costo":
        v = cuerpo.get("costo")
        if "costo" not in cuerpo or (v not in (None, "") and (type(v) is not int or not 0 <= v <= 99999)):
            return _error("Escribe el costo en soles, solo números enteros (0 a 99 999), o déjalo vacío.")
        if v in (None, ""):
            d = almacen.actualizar(pid, lambda x: x.pop("costo", None))
        else:
            d = almacen.actualizar(pid, lambda x: x.update(costo=v))
    elif accion == "marca":
        import mercado
        import precios
        confirmada = cuerpo.get("confirmada")
        if type(confirmada) is not bool:
            return _error("Indica si confirmas la marca.")

        def guardar_marca(actual):
            if actual.get("estado") not in ("borrador", "error"):
                raise RechazoAprobacion("La marca se confirma antes de aprobar.", 409)
            marca = mercado.marca_de(actual)
            if confirmada and marca:
                actual["marca_confirmada"] = marca
            else:
                actual.pop("marca_confirmada", None)

        try:
            almacen.actualizar(pid, guardar_marca)
        except RechazoAprobacion as exc:
            return _error(str(exc), exc.codigo)
        precios.sincronizar()
        d = almacen.leer(pid)
    elif accion in ("ya_publicada", "es_otra"):
        def resolver_duplicado(actual):
            duplicado = actual.pop("posible_duplicado", None)
            if not duplicado:
                raise RechazoAprobacion("Esta prenda no tiene un posible duplicado pendiente.", 409)
            if accion == "ya_publicada":
                if "cuenta_fb" in duplicado:
                    actual["cuenta_fb"] = duplicado["cuenta_fb"]
                almacen.cambiar_estado(actual, "publicado", "Confirmada en Marketplace", publicado=almacen.ahora())
            else:
                actual["duplicado_descartado"] = duplicado["titulo"]
                if almacen.puede_publicar(actual):
                    almacen.cambiar_estado(actual, "en_cola", "Aprobada por un admin")
                else:
                    almacen.cambiar_estado(actual, "borrador", "por aprobar")

        try:
            d = almacen.actualizar(pid, resolver_duplicado)
        except RechazoAprobacion as exc:
            return _error(str(exc), exc.codigo)
    elif accion == "precio":
        v = cuerpo.get("precio")
        if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit())):
            return _error("Escribe el precio en soles, solo números enteros.")
        nuevo = int(v)
        if not 1 <= nuevo <= 99999:
            return _error("El precio debe estar entre S/ 1 y S/ 99 999.")
        if estado in ("vendido", "por_quitar"):
            return _error("Esta prenda ya está vendida.")
        d = almacen.fijar_precio(pid, nuevo, precio_manual=True)
    elif accion == "aprobar":
        try:
            otras = [p for p in almacen.todas() if p["id"] != pid and p.get("estado") != "descartado"]
            d = almacen.actualizar(pid, lambda actual: _registrar_aprobacion(
                actual, cuerpo, otras, session.get("correo")))
        except RechazoAprobacion as exc:
            return _error(str(exc), exc.codigo)
    elif accion == "speech":
        if "speech" not in cuerpo:
            return _error("Envía el speech que quieres guardar.")

        def guardar_speech(actual):
            if actual.get("estado") == "publicando":
                raise RechazoAprobacion("Se está publicando ahora: espera a que termine.", 409)
            if actual.get("estado") in ("vendido", "por_quitar", "descartado"):
                raise RechazoAprobacion("No puedes cambiar el speech de esta prenda.", 409)
            if cuerpo["speech"] is None:
                actual.pop("speech", None)
            else:
                actual["speech"] = catalogo.limpiar_speech(cuerpo["speech"])

        try:
            d = almacen.actualizar(pid, guardar_speech)
        except RechazoAprobacion as exc:
            return _error(str(exc), exc.codigo)
        except ValueError as exc:
            return _error(str(exc))
    elif accion == "desaprobar":
        if estado == "en_cola":
            d = almacen.actualizar(pid, lambda x: x.update(
                estado="borrador", detalle="por aprobar", aprobaciones=[], aprobado=None, aprobado_por=None))
        elif estado in ("borrador", "error") and d.get("aprobaciones"):
            d = almacen.actualizar(pid, lambda x: x.update(
                detalle="por aprobar", aprobaciones=[], aprobado=None, aprobado_por=None))
        else:
            return _error("Ya no se puede: la prenda ya se publicó o no estaba en turno.")
    elif accion == "descartar":
        if estado not in ("borrador", "error", "en_cola"):
            return _error("Solo se descartan prendas que aún no se publican.")
        # Se guarda como descartada (no se borra) para que Drive no la vuelva a traer.
        d = almacen.poner_estado(pid, "descartado", "descartada", estado_previo=estado)
    elif accion == "publicar":
        if d.get("posible_duplicado"):
            return _error("Confirma primero si el anuncio con el mismo título es de esta prenda.", 409)
        if estado not in ("borrador", "error"):
            return _error("Esta prenda ya está en la cola o publicada.")
        if not almacen.puede_publicar(d):
            return _error(_falta_aprobaciones(d), 409)
        errores = validar(d.get("ficha") or {})
        if errores:
            return _error("Antes de publicar: " + " ".join(errores))
        d = almacen.poner_estado(pid, "en_cola", "desde el inventario")
    elif accion in ("vendida", "deshacer"):
        try:
            d = almacen.actualizar(pid, lambda actual: _cambiar_venta(actual, accion))
        except FileNotFoundError:
            return _error("Prenda no encontrada.", 404)
        except RechazoAprobacion as exc:
            return _error(str(exc), exc.codigo)
    elif accion == "republicar":
        if d.get("posible_duplicado"):
            return _error("Confirma primero si el anuncio con el mismo título es de esta prenda.", 409)
        if estado != "vendido":
            return _error("Solo las vendidas se pueden publicar de nuevo.")
        d = almacen.poner_estado(pid, "en_cola", "para publicar de nuevo", vendido=None, url="")
    else:
        return _error("Acción no válida.")
    return jsonify({"ok": True, "prenda": fichas_ui.resumen(d)})


@app.post("/api/aplicar")
def api_aplicar():
    """Aplica ya en Marketplace lo pendiente (vendidas, precios y la cola). Si la cola no puede salir hoy, dice por qué."""
    if corriendo():
        return _error("El publicador ya está trabajando. Lo pendiente entra en esta misma vuelta o en la siguiente.", 409)
    if not _pendientes_ajuste() and not any(p.get("estado") == "en_cola" for p in almacen.todas()):
        return _error("No hay nada pendiente: Marketplace ya está al día.")
    if freno := _freno_publicar():
        return _error(freno, 409)
    _lanzar([])
    return jsonify({"ok": True, "en_pc": nube.remoto()})


def _python() -> str:
    venv = RAIZ / ".venv" / "Scripts" / "python.exe"
    return str(venv) if venv.exists() else sys.executable


def _lanzar(extra: list, consola: bool = False) -> bool:
    """Arranca publicar_marketplace.py. En Vercel no se puede: queda como tarea y la lanza trabajador.py en la PC."""
    if nube.remoto():
        return nube.tarea_crear(["publicar_marketplace.py", *extra], consola)
    entorno = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    bandera = "CREATE_NEW_CONSOLE" if consola else "CREATE_NO_WINDOW"
    subprocess.Popen([_python(), "-u", str(RAIZ / "publicar_marketplace.py"), *extra], cwd=str(RAIZ), env=entorno,
                     creationflags=getattr(subprocess, bandera, 0))
    return True


@app.post("/api/publicar")
def api_publicar():
    cuerpo = request.get_json(silent=True) or {}
    if corriendo():
        return _error("El publicador ya está abierto. Espera a que termine o cierra su ventana.", 409)
    marketplace = cuerpo.get("marketplace") or "facebook"
    modo = cuerpo.get("modo") or "cola"
    if marketplace not in ("facebook", "mercadolibre") or modo not in ("login", "revisar", "cola"):
        return _error("Canal o modo de publicación desconocido.")
    if marketplace == "mercadolibre" and modo == "revisar":
        return _error("Mercado Libre todavía no tiene vista previa sin publicar.", 409)
    if marketplace == "facebook":
        config_actual = almacen.config()
        if nube.remoto():
            pc = _pc()
            ok = bool(pc.get("conectada") and pc.get("facebook"))
            motivo = "La PC o la cuenta administrada por el Monitor no están disponibles."
        else:
            ok, motivo = monitor_sesion.verificar(config_actual)
        if not ok:
            if monitor_sesion.cuenta_id(config_actual):
                motivo += " Abre Monitor de scraping → Facebook para conectar la sesión seleccionada."
            return _error("No se puede usar Facebook: " + motivo, 409)
    args = []
    if marketplace == "mercadolibre":
        args.append("--mercadolibre")
        if modo == "login":
            args.append("--login")
        else:
            ids = [i for i in (cuerpo.get("ids") or []) if almacen.ID_OK.match(str(i))]
            if modo == "revisar":
                if len(ids) != 1:
                    return _error("Elige una prenda para revisar.")
                args += ["--revisar", "--ids", ids[0]]
            elif ids:
                args += ["--ids", ",".join(ids)]
            elif not any(p.get("estado") == "en_cola" for p in almacen.todas()) and not pendientes_entrada():
                return _error("No hay prendas en la cola.")
    else:
        if modo == "login":
            args.append("--login")
        else:
            ids = [i for i in (cuerpo.get("ids") or []) if almacen.ID_OK.match(str(i))]
            if modo == "revisar":
                if len(ids) != 1:
                    return _error("Elige una prenda para revisar.")
                args += ["--revisar", "--ids", ids[0]]
            elif ids:
                args += ["--ids", ",".join(ids)]
            elif not any(p.get("estado") == "en_cola" for p in almacen.todas()) and not pendientes_entrada():
                return _error("No hay prendas en la cola.")
    if modo not in ("login", "revisar"):
        objetivos = ([almacen.leer(i) for i in ids] if ids
                     else [p for p in almacen.todas() if p.get("estado") == "en_cola"])
        if any(p and p.get("posible_duplicado") for p in objetivos):
            return _error("Confirma primero si el anuncio con el mismo título es de esta prenda.", 409)
        bloqueadas = [p for p in objetivos if p and not almacen.puede_publicar(p)]
        if bloqueadas:
            for p in bloqueadas:
                if p.get("estado") == "en_cola":
                    almacen.poner_estado(p["id"], "borrador", _falta_aprobaciones(p))
            return _error("No se puede publicar: " + _falta_aprobaciones(bloqueadas[0]), 409)
    if modo == "revisar":
        prenda = almacen.leer(ids[0])
        if prenda and prenda.get("posible_duplicado"):
            return _error("Confirma primero si el anuncio con el mismo título es de esta prenda.", 409)
        if not prenda or not almacen.puede_publicar(prenda):
            return _error("La revisión en Facebook requiere un precio con fuentes y la aprobación del admin.", 409)
    # Publicar en Facebook va sin ventanas; iniciar sesión, revisar y Mercado Libre sí muestran la suya.
    if not _lanzar(args, consola=marketplace != "facebook" or modo in ("login", "revisar")):
        return _error("No se pudo solicitar la operación a la PC.", 503)
    return jsonify({"ok": True, "en_pc": nube.remoto()})


@app.post("/api/ml/verificar")
def api_ml_verificar():
    """Verifica la sesión de MercadoLibre (token/cookies) sin publicar nada."""
    import threading
    from mercadolibre_bot import BotMercadoLibre, ErrorMercadoLibre, ErrorSesionML
    ml_cfg = almacen.config().get("mercado_libre") or {}
    if not ml_cfg.get("activo"):
        return _error("MercadoLibre no está activado.", 400)
    def _verificar():
        try:
            with BotMercadoLibre(cookies=ml_cfg.get("cookies"), token=ml_cfg.get("token")) as bot:
                bot.iniciar_sesion()
        except (ErrorSesionML, ErrorMercadoLibre) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True}
    resultado = {}
    def _wrapper():
        resultado.update(_verificar())
    t = threading.Thread(target=_wrapper, daemon=True)
    t.start()
    t.join(timeout=30)
    if t.is_alive():
        return _error("MercadoLibre no respondió. Intenta de nuevo.", 504)
    if resultado.get("ok"):
        return jsonify({"ok": True})
    return _error(resultado.get("error", "No se pudo verificar la sesión."), 401)


@app.post("/api/config")
def api_config():
    enviado = request.get_json(silent=True) or {}
    cuerpo = enviado

    def cambio(c: dict) -> None:
        # La pantalla puede enviar solo lo que cambió: lo que falta conserva su valor.
        ml = c.get("mercado_libre") or {}
        cuerpo = {**c, **{f"mercado_libre_{k}": ml.get(k) for k in ("activo", "cookies", "token")}, **enviado}
        v = cuerpo.get("vendedor") or {}
        vendedor_anterior = c.get("vendedor") or {}
        c["vendedor"] = {
            "nombre": str(v.get("nombre") or "").strip()[:60],
            "whatsapp": re.sub(r"[^\d+ ]", "", str(v.get("whatsapp") or ""))[:16].strip(),
            "zona": str(v.get("zona") or "").strip()[:80],
            "horario": str(v.get("horario") or "").strip()[:80],
        }
        if "tiktok" in (enviado.get("vendedor") or {}):
            c["vendedor"]["tiktok"] = _usuario_tiktok(v["tiktok"])
        elif "tiktok" in vendedor_anterior:
            c["vendedor"]["tiktok"] = vendedor_anterior["tiktok"]
        c["ubicacion_marketplace"] = str(cuerpo.get("ubicacion_marketplace") or "").strip()[:80]
        if cuerpo.get("categoria_unisex") in CATEGORIAS:
            c["categoria_unisex"] = cuerpo["categoria_unisex"]
        c["incluir_whatsapp"] = bool(cuerpo.get("incluir_whatsapp"))
        c["delivery"] = bool(cuerpo.get("delivery"))
        c["pie"] = str(cuerpo.get("pie") or "").strip()[:500]
        if "monitor_cuenta" in cuerpo:
            c.setdefault("monitor", {}).update(
                activo=bool(cuerpo.get("monitor_activo")),
                cuenta=str(cuerpo.get("monitor_cuenta") or "").strip()[:100],
            )
        if cuerpo.get("ia_motor") in ia.MOTORES:
            c["ia_motor"] = cuerpo["ia_motor"]
        r = c.setdefault("ritmo", {})
        try:
            r["tope_diario"] = max(1, min(20, int(cuerpo.get("tope_diario") or r.get("tope_diario", 8))))
        except (TypeError, ValueError):
            pass
        c["mercado_libre"] = {
            "activo": bool(cuerpo.get("mercado_libre_activo")),
            "cookies": str(cuerpo.get("mercado_libre_cookies") or ""),
            "token": str(cuerpo.get("mercado_libre_token") or ""),
        }

    tiktok = (enviado.get("vendedor") or {}).get("tiktok")
    if tiktok and not _usuario_tiktok(tiktok):
        return _error("Escribe tu usuario de TikTok, por ejemplo @modatex_store.")
    if "clave_ia" in cuerpo and nube.remoto() and str(cuerpo.get("clave_ia") or "").strip():
        return _error("La clave de IA se cambia desde la PC (no desde internet).")
    if "clave_ia" in cuerpo and not nube.remoto():
        nueva = str(cuerpo.get("clave_ia") or "").strip()
        if nueva == "-":
            ia.guardar_clave("")
        elif nueva:
            if not nueva.startswith("sk-ant-") or len(nueva) > 300:
                return _error("La clave de IA debe empezar con sk-ant-")
            ia.guardar_clave(nueva)
    cfg = almacen.guardar_config(cambio)
    return jsonify({"ok": True, "config": cfg, "ia": ia.disponible(ia.motor_de(cfg)), "ia_motor": ia.motor_de(cfg)})


# ------------------------------------------------------------------ mensajes de compradores
import threading
import time as _time

_lanzado = {"t": 0.0}
_lanzar_lock = threading.Lock()


def _lanzar_mensajes() -> bool:
    """Arranca la revisión de la bandeja (Chrome oculto) si no hay otro proceso con el navegador."""
    with _lanzar_lock:
        if corriendo() or _time.time() - _lanzado["t"] < 30:  # 30 s: lo que tarda el hijo en anotarse
            return False
        _lanzado["t"] = _time.time()
    _lanzar(["--mensajes"])
    return True


def _quizas_revisar() -> None:
    """Mientras alguna página está abierta: revisa cada 10 min (en horario) y envía en cuanto hay respuestas."""
    import mensajes as msj
    if msj.toca_enviar() or msj.toca_revisar(almacen.config()):
        _lanzar_mensajes()


@app.get("/mensajes")
def pagina_mensajes():
    return send_from_directory(RAIZ / "ui", "mensajes.html")


@app.get("/api/mensajes")
def api_mensajes():
    import mensajes as msj
    _quizas_revisar()
    msj.reparar_atascados(bool(corriendo()))
    datos = msj.para_pagina(almacen.config())
    return jsonify({"ok": True, **datos, "publicador": corriendo(), "cada_minutos": msj.CADA_MINUTOS})


@app.post("/api/mensajes/auto")
def api_mensajes_auto():
    """Guarda (y prende o apaga) la respuesta automática a los compradores."""
    import mensajes as msj
    cuerpo = request.get_json(silent=True) or {}
    try:
        auto = msj.guardar_auto(cuerpo.get("activa") is True, str(cuerpo.get("texto") or ""), cuerpo.get("catalogo") is True)
    except ValueError as exc:
        return _error(str(exc))
    return jsonify({"ok": True, "auto": auto})


@app.get("/api/mensajes/resumen")
def api_mensajes_resumen():
    """Para el contador de la pestaña «Mensajes» en las otras páginas."""
    import mensajes as msj
    _quizas_revisar()
    convs = msj.conversaciones().values()
    return jsonify({"ok": True, "sin_leer": sum(1 for c in convs if msj.sin_leer(c))})


@app.post("/api/mensajes/enviar")
def api_mensajes_enviar():
    import mensajes as msj
    cuerpo = request.get_json(silent=True) or {}
    try:
        item = msj.encolar(str(cuerpo.get("clave") or ""), str(cuerpo.get("texto") or ""))
    except ValueError as exc:
        return _error(str(exc))
    msj.marcar_vista(item["clave"])
    _lanzar_mensajes()  # si el navegador está ocupado (publicando), sale en cuanto termine
    return jsonify({"ok": True, "envio": item, "ocupado": bool(corriendo())})


def _fotos_recibidas(archivos):
    """Normaliza y valida fotos que llegan desde la cámara o el selector móvil."""
    listas = []
    for a in archivos:
        contenido = a.read(MAX_BYTES + 1)
        if len(contenido) > MAX_BYTES:
            return None, f"{a.filename}: pasa de 15 MB."
        if not fotos_mod.es_imagen(contenido):
            return None, f"{a.filename}: usa fotos JPG o PNG."
        try:
            contenido = fotos_mod.normalizar(contenido)
        except Exception:  # noqa: BLE001 - foto dañada
            return None, f"{a.filename}: no se pudo leer la foto."
        listas.append(contenido)
    return listas, ""


@app.post("/api/capturas")
def api_captura_inicial():
    """Crea una prenda temporal para que las fotos del celular se guarden al instante."""
    archivos = request.files.getlist("fotos")
    if not archivos or len(archivos) > MAX_FOTOS:
        return _error(f"Agrega entre 1 y {MAX_FOTOS} fotos.")
    listas, error = _fotos_recibidas(archivos)
    if error:
        return _error(error)
    cfg = almacen.config()
    ficha_temporal = {"titulo": "", "precio": 0, "estado": "Nuevo",
                      "categoria": cfg.get("categoria_unisex", CATEGORIAS[0]),
                      "disponibilidad": "En stock", "descripcion": "", "etiquetas": []}
    pares = [(f"{i:02d}.jpg", contenido) for i, contenido in enumerate(listas, 1)]
    d = almacen.crear("", ficha_temporal, pares, ["portada"] + [""] * (len(pares) - 1))
    d = almacen.poner_estado(d["id"], "borrador", "Fotos recibidas desde el celular; falta completar la ficha")
    return jsonify({"ok": True, "id": d["id"], "fotos": len(pares)})


@app.post("/api/capturas/<pid>/fotos")
def api_captura_fotos(pid: str):
    """Añade fotos a una sesión ya iniciada, sin esperar a completar la ficha."""
    try:
        actual = almacen.leer(pid)
    except ValueError:
        return _error("Sesión de fotos no encontrada.", 404)
    if not actual or actual.get("estado") not in ("capturando", "borrador"):
        return _error("La sesión de fotos ya terminó.", 409)
    archivos = request.files.getlist("fotos")
    existentes = len(actual.get("fotos") or [])
    if not archivos or existentes + len(archivos) > MAX_FOTOS:
        return _error(f"Marketplace acepta hasta {MAX_FOTOS} fotos.")
    listas, error = _fotos_recibidas(archivos)
    if error:
        return _error(error)
    c = almacen.carpeta(pid)
    nuevos = []
    for i, contenido in enumerate(listas, existentes + 1):
        nombre = f"{i:02d}.jpg"
        c.mkdir(parents=True, exist_ok=True)
        (c / nombre).write_bytes(contenido)
        if nube.activa():
            nube.foto_subir(pid, nombre, contenido)
        nuevos.append(nombre)
    def agregar(x):
        x.setdefault("fotos", []).extend(nuevos)
        x.setdefault("fotos_rol", []).extend([""] * len(nuevos))
    almacen.actualizar(pid, agregar)
    return jsonify({"ok": True, "id": pid, "fotos": existentes + len(nuevos)})


@app.post("/api/capturas/<pid>/ficha")
def api_captura_ficha(pid: str):
    """Persiste la ficha generada al cargar la imagen final desde el celular."""
    try:
        actual = almacen.leer(pid)
    except ValueError:
        actual = None
    if not actual or actual.get("estado") not in ("borrador", "capturando"):
        return _error("Sesión de fotos no encontrada o ya aprobada.", 409)
    cuerpo = request.get_json(silent=True) or {}
    f = _ficha_limpia(cuerpo.get("ficha") or {})
    errores = [e for e in validar(f) if "precio" not in e.lower()]
    if errores:
        return _error(" ".join(errores))
    def guardar(x):
        x["ficha"] = f
        x["detalle"] = "Ficha generada automáticamente; por aprobar"
    d = almacen.actualizar(pid, guardar)
    return jsonify({"ok": True, "prenda": fichas_ui.resumen(d)})


@app.post("/api/mensajes/cancelar")
def api_mensajes_cancelar():
    import mensajes as msj
    cuerpo = request.get_json(silent=True) or {}
    if not msj.cancelar(str(cuerpo.get("id") or "")):
        return _error("Esa respuesta ya se está enviando o ya salió: no se puede cancelar.", 409)
    return jsonify({"ok": True})


@app.post("/api/mensajes/descartar")
def api_mensajes_descartar():
    import mensajes as msj
    if not msj.descartar(str((request.get_json(silent=True) or {}).get("id") or "")):
        return _error("Ese aviso ya no está.", 404)
    return jsonify({"ok": True})


@app.post("/api/mensajes/vista")
def api_mensajes_vista():
    import mensajes as msj
    msj.marcar_vista(str((request.get_json(silent=True) or {}).get("clave") or ""))
    return jsonify({"ok": True})


@app.post("/api/mensajes/revisar")
def api_mensajes_revisar():
    if corriendo():
        return _error("El navegador está ocupado (publicando o buscando precios). Reviso los mensajes en cuanto termine.", 409)
    if not _lanzar_mensajes():
        return _error("Ya estoy revisando. Espera unos segundos.", 409)
    return jsonify({"ok": True})


if __name__ == "__main__":
    puerto = int(almacen.config().get("puerto") or 8090)
    host = os.environ.get("AM_HOST", "127.0.0.1").strip() or "127.0.0.1"
    visible = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    print(f"Auto Marketplace en http://{visible}:{puerto}")
    app.run(host=host, port=puerto, debug=False, threaded=True)
