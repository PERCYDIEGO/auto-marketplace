"""Auto Marketplace: página local para cargar prendas y publicarlas en Facebook Marketplace.

    python app.py      →  http://127.0.0.1:8090

Escribes la descripción y subes las fotos; la ficha (título, precio, categoría,
estado, descripción y etiquetas) se arma sola, la revisas y la mandas a la cola.
El publicador (publicar_marketplace.py) sale en otra ventana con sus pausas.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, abort, jsonify, redirect, request, send_file, send_from_directory, session

import almacen
import ia
import fichas_ui
import fotos as fotos_mod
import nube
from ficha import CATEGORIAS, ESTADOS, generar, validar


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

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = MAX_FOTOS * MAX_BYTES + 2 * 1024 * 1024
app.json.ensure_ascii = False
if nube.remoto():
    app.secret_key = os.environ["AM_SECRETO"]  # firma la cookie de sesión
    app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30))
CORREOS = {c.strip().lower() for c in os.environ.get("AM_CORREOS", "").split(",") if c.strip()}
LIBRES = ("/entrar", "/salir", "/ui/estilo.css")


@app.before_request
def _solo_local():
    """En la PC: solo desde esta misma página. En Vercel: solo con sesión iniciada (Percy y su esposa).
    Siempre: un POST tiene que venir de esta misma web (evita que otra página mande publicar)."""
    if nube.remoto():
        if request.path not in LIBRES and session.get("correo") not in CORREOS:
            if request.path.startswith("/api/") or request.method != "GET":
                if request.path != "/entrar":
                    return jsonify({"ok": False, "error": "Tu sesión venció: recarga la página y vuelve a entrar."}), 401
            else:
                return redirect("/entrar")
    else:
        host = (request.host or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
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
        return redirect("/")
    error = info = correo = ""
    codigo = 200
    if request.method == "POST":
        inicio = time.time()
        correo = str(request.form.get("correo") or "").strip().lower()[:120]
        clave = str(request.form.get("clave") or "")[:200]
        try:
            # Siempre se consulta a Supabase: así el tiempo de respuesta no delata qué correos están permitidos.
            ok = bool(clave) and nube.entrar(correo, clave) == correo and correo in CORREOS
        except nube.ErrorNube:
            ok, error, codigo = False, "No se pudo conectar. Intenta de nuevo en un momento.", 503
        if ok:
            session.clear()
            session.permanent = True
            session["correo"] = correo
            return redirect("/inventario")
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
    return redirect("/inventario" if session.get("correo") in CORREOS else "/entrar")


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


# ------------------------------------------------------------------ páginas
@app.get("/")
def pagina():
    return send_from_directory(RAIZ / "ui", "index.html")


@app.get("/inventario")
def pagina_inventario():
    return send_from_directory(RAIZ / "ui", "inventario.html")


@app.get("/ui/<path:archivo>")
def ui(archivo: str):
    if Path(archivo).suffix.lower() not in {".css", ".js", ".svg", ".png"}:
        abort(404)
    return send_from_directory(RAIZ / "ui", archivo)


@app.get("/foto/<pid>/<nombre>")
def foto(pid: str, nombre: str):
    try:
        c = almacen.carpeta(pid)
    except ValueError:
        abort(404)
    if not re.fullmatch(r"[\w.-]+\.(jpg|jpeg|png)", nombre, re.I) or nombre not in ((almacen.leer(pid) or {}).get("fotos") or []) + ["error.png"]:
        abort(404)
    ruta = c / nombre
    if not ruta.is_file() and nube.remoto():  # en Vercel la foto se ve directo desde Supabase (enlace de 1 h)
        url = nube.foto_url(pid, nombre)
        if not url:
            abort(404)
        r = redirect(url)
        r.headers["Cache-Control"] = "private, max-age=3000"
        return r
    if not ruta.is_file():
        almacen.bajar_fotos(pid, [nombre])
    if not ruta.is_file():
        abort(404)
    return send_file(ruta, max_age=3600)


# ------------------------------------------------------------------ API
@app.get("/api/opciones")
def api_opciones():
    cfg = almacen.config()
    return jsonify({"ok": True, "categorias": CATEGORIAS, "estados": ESTADOS, "config": cfg,
                    "publicadas_hoy": almacen.publicadas_hoy(), "ia": ia.disponible(ia.motor_de(cfg)),
                    "ia_motor": ia.motor_de(cfg), "hermes": bool(ia.hermes_exe())})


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
    """True si ya se abrió Facebook alguna vez con el perfil propio (hay cookies guardadas).
    No garantiza que la sesión siga activa: eso lo confirma el bot al abrir Marketplace."""
    if nube.remoto():
        return bool(_pc().get("facebook"))
    import shutil
    import sqlite3
    import tempfile

    perfil = Path(__file__).resolve().parent / "perfil_facebook" / "Default"
    for db in (perfil / "Network" / "Cookies", perfil / "Cookies"):
        if not db.is_file():
            continue
        # Solo cuenta si está la cookie c_user (usuario conectado); datr/fr/sb existen aunque no se haya entrado.
        copia = Path(tempfile.gettempdir()) / "auto_marketplace_cookies.db"
        try:
            shutil.copy(db, copia)  # Chrome tiene la base abierta: se lee una copia
            con = sqlite3.connect(copia)
            try:
                fila = con.execute("SELECT 1 FROM cookies WHERE name='c_user' AND host_key LIKE '%facebook.com' LIMIT 1").fetchone()
            finally:
                con.close()
            if fila:
                return True
        except (OSError, sqlite3.Error):
            continue
    return False


@app.post("/api/prendas")
def api_crear():
    import json

    try:
        f = _ficha_limpia(json.loads(request.form.get("ficha") or "{}"))
    except ValueError:
        return _error("La ficha no es válida.")
    errores = validar(f)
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
    d = almacen.crear(descripcion[:3000], f, listas, fotos_rol)
    # El precio lo escribiste tú en «Cargar prenda»: la propuesta automática no lo cambia.
    d = almacen.actualizar(d["id"], lambda x: x.update(precio_manual=True))
    if request.form.get("cola") == "1":
        d = almacen.poner_estado(d["id"], "en_cola", "")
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
        if errores:
            return _error(" ".join(errores))
        antes = int((actual.get("ficha") or {}).get("precio") or 0)

        def cambio(x):
            x["ficha"] = f
            if antes != int(f.get("precio") or 0):
                x["precio_manual"] = True  # lo cambiaste tú en la ficha: ya no se propone otro
            if x.get("estado") == "publicado" and antes != int(f.get("precio") or 0):
                x["precio_pendiente"] = True  # el publicador lo cambia en Marketplace
                x.setdefault("precios", []).append({"fecha": almacen.ahora(), "de": antes, "a": f["precio"], "fuente": "ficha"})
        d = almacen.actualizar(pid, cambio)
    elif accion == "cola":
        d = almacen.poner_estado(pid, "en_cola", "")
    elif accion == "borrador":
        d = almacen.poner_estado(pid, "borrador", "")
    elif accion == "republicar":
        d = almacen.poner_estado(pid, "en_cola", "para publicar de nuevo")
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


@app.get("/api/inventario")
def api_inventario():
    import precios

    precios.sincronizar()  # el precio propuesto queda en la ficha: todas las páginas ven el mismo
    todas = almacen.todas()
    salida = []
    for d in todas:
        r = fichas_ui.resumen(d)
        r["sugerido"] = precios.sugerir(d, todas)
        salida.append(r)
    import mercado
    return jsonify({"ok": True, "prendas": salida, "publicador": corriendo(), "facebook": _sesion_guardada(),
                    "sin_mercado": len(mercado.pendientes(todas)),
                    "descuento": mercado.descuento()})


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
    _lanzar(args)
    return jsonify({"ok": True, "en_pc": nube.remoto()})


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
        # Aprobar desde el Inventario: lo que ustedes dejaron en título, precio y descripción es lo que se publica.
        if estado not in ("borrador", "error"):
            return _error("Esta prenda ya fue aprobada.")
        v = cuerpo.get("precio")
        if isinstance(v, bool) or not (isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit())):
            return _error("Escribe el precio en soles, solo números enteros.")
        f = dict(d.get("ficha") or {})
        f["titulo"] = re.sub(r"\s+", " ", str(cuerpo.get("titulo") or f.get("titulo") or "")).strip()
        if cuerpo.get("descripcion") is not None:
            f["descripcion"] = str(cuerpo.get("descripcion")).strip()
        viejo = int(f.get("precio") or 0)
        nuevo = int(v)
        if not 1 <= nuevo <= 99999:
            return _error("El precio debe estar entre S/ 1 y S/ 99 999.")
        if not isinstance(cuerpo.get("titulo", ""), str) or not isinstance(cuerpo.get("descripcion", ""), (str, type(None))):
            return _error("Datos no válidos.")
        f["precio"] = nuevo
        if viejo and viejo != nuevo:
            f["descripcion"] = re.sub(rf"S/\s*{viejo}(?!\d)", f"S/ {nuevo}", f.get("descripcion", ""))
        f = _ficha_limpia(f)
        if f["titulo"].lower().startswith("prenda"):
            return _error("Pon qué prenda es en el título (ej. «Vestido Zara verde neón · talla S»).")
        errores = validar(f)
        if errores:
            return _error(" ".join(errores))
        almacen.actualizar(pid, lambda x: x.update(ficha=f, aprobado=almacen.ahora(), precio_manual=True))
        d = almacen.poner_estado(pid, "en_cola", "aprobada")
    elif accion == "desaprobar":
        if estado != "en_cola":
            return _error("Ya no se puede: la prenda ya se publicó o no estaba en turno.")
        d = almacen.poner_estado(pid, "borrador", "por aprobar")
    elif accion == "descartar":
        if estado not in ("borrador", "error", "en_cola"):
            return _error("Solo se descartan prendas que aún no se publican.")
        # Se guarda como descartada (no se borra) para que Drive no la vuelva a traer.
        d = almacen.poner_estado(pid, "descartado", "descartada", estado_previo=estado)
    elif accion == "publicar":
        if estado not in ("borrador", "error"):
            return _error("Esta prenda ya está en la cola o publicada.")
        errores = validar(d.get("ficha") or {})
        if errores:
            return _error("Antes de publicar: " + " ".join(errores))
        d = almacen.poner_estado(pid, "en_cola", "desde el inventario")
    elif accion == "vendida":
        if estado in ("vendido", "por_quitar"):
            return _error("Ya está marcada como vendida.")
        if estado == "publicado":
            d = almacen.poner_estado(pid, "por_quitar", "vendida: se quita de Marketplace", vendido=almacen.ahora(),
                                     estado_previo=estado)
        else:  # nunca llegó a Marketplace: solo sale del inventario
            d = almacen.poner_estado(pid, "vendido", "vendida (no estaba en Marketplace)", vendido=almacen.ahora(),
                                     estado_previo=estado)
    elif accion == "deshacer":
        if estado == "por_quitar":
            d = almacen.poner_estado(pid, "publicado", "sigue en Marketplace", vendido=None)
        elif estado in ("vendido", "descartado") and d.get("estado_previo") in ("borrador", "en_cola", "error"):
            d = almacen.poner_estado(pid, d["estado_previo"], "", vendido=None)
        else:
            return _error("Ya se quitó de Marketplace. Para volver a venderla usa «Publicar de nuevo».")
    elif accion == "republicar":
        if estado != "vendido":
            return _error("Solo las vendidas se pueden publicar de nuevo.")
        d = almacen.poner_estado(pid, "en_cola", "para publicar de nuevo", vendido=None, url="")
    else:
        return _error("Acción no válida.")
    return jsonify({"ok": True, "prenda": fichas_ui.resumen(d)})


@app.post("/api/aplicar")
def api_aplicar():
    """Aplica ya en Marketplace lo pendiente (vendidas, precios y la cola) sin esperar la tarea de 15 min."""
    if corriendo():
        return _error("El publicador ya está trabajando. Lo pendiente entra en esta misma vuelta o en la siguiente.", 409)
    if not _pendientes_ajuste() and not any(p.get("estado") == "en_cola" for p in almacen.todas()):
        return _error("No hay nada pendiente: Marketplace ya está al día.")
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
    modo = cuerpo.get("modo") or "cola"
    args = []
    if modo == "login":
        args.append("--login")
    else:
        ids = [i for i in (cuerpo.get("ids") or []) if almacen.ID_OK.match(str(i))]
        if modo == "revisar":
            if len(ids) != 1:
                return _error("Elige una prenda para revisar.")
            args += ["--revisar", "--ids", ids[0]]
        elif ids:
            for i in ids:
                d = almacen.leer(i)
                if d and d.get("estado") in ("borrador", "error"):
                    almacen.poner_estado(i, "en_cola", "")
            args += ["--ids", ",".join(ids)]
        elif not any(p.get("estado") == "en_cola" for p in almacen.todas()) and not pendientes_entrada():
            return _error("No hay prendas en la cola.")
    _lanzar(args, consola=True)
    return jsonify({"ok": True, "en_pc": nube.remoto()})


@app.post("/api/config")
def api_config():
    cuerpo = request.get_json(silent=True) or {}

    def cambio(c: dict) -> None:
        v = cuerpo.get("vendedor") or {}
        c["vendedor"] = {
            "nombre": str(v.get("nombre") or "").strip()[:60],
            "whatsapp": re.sub(r"[^\d+ ]", "", str(v.get("whatsapp") or ""))[:16].strip(),
            "zona": str(v.get("zona") or "").strip()[:80],
            "horario": str(v.get("horario") or "").strip()[:80],
        }
        c["ubicacion_marketplace"] = str(cuerpo.get("ubicacion_marketplace") or "").strip()[:80]
        if cuerpo.get("categoria_unisex") in CATEGORIAS:
            c["categoria_unisex"] = cuerpo["categoria_unisex"]
        c["incluir_whatsapp"] = bool(cuerpo.get("incluir_whatsapp"))
        c["delivery"] = bool(cuerpo.get("delivery"))
        c["pie"] = str(cuerpo.get("pie") or "").strip()[:500]
        if cuerpo.get("ia_motor") in ia.MOTORES:
            c["ia_motor"] = cuerpo["ia_motor"]
        r = c.setdefault("ritmo", {})
        try:
            r["tope_diario"] = max(1, min(20, int(cuerpo.get("tope_diario") or r.get("tope_diario", 8))))
        except (TypeError, ValueError):
            pass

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
    if msj.pendientes() or msj.toca_revisar(almacen.config()):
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
    print(f"Auto Marketplace en http://127.0.0.1:{puerto}")
    app.run(host="127.0.0.1", port=puerto, debug=False, threaded=True)
