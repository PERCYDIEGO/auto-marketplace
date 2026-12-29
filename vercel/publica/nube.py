"""Modo nube: guarda prendas, fotos, ajustes y mensajes en Supabase en vez de archivos.

Se activa solo si:
  - AM_NUBE=1 (en el entorno o en ~/.secretos/auto-marketplace.env), y
  - hay SUPABASE_URL y SUPABASE_SECRET_KEY.
Sin eso, todo sigue con archivos locales como siempre.

En Vercel (variable VERCEL) la app es "remota": no puede abrir Chrome, así que lo que necesita
el navegador (publicar, precios, mensajes) se deja como tarea en la tabla `tareas` y lo lanza
trabajador.py en la PC. La PC avisa que está prendida en el documento `pc/estado`.
"""

from __future__ import annotations

import copy
import os
import socket
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

ARCHIVO_ENV = Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".secretos" / "auto-marketplace.env"


def _cargar_env() -> None:
    """Lee ~/.secretos/auto-marketplace.env (solo en la PC; en Vercel van como variables)."""
    try:
        lineas = ARCHIVO_ENV.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for linea in lineas:
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        k, v = linea.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_cargar_env()
URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
CLAVE = os.environ.get("SUPABASE_SECRET_KEY", "")
BUCKET = "fotos"
DUENO = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


def activa() -> bool:
    return bool(URL and CLAVE) and os.environ.get("AM_NUBE") == "1"


def remoto() -> bool:
    """True en Vercel: sin Chrome ni disco propio."""
    return activa() and (bool(os.environ.get("VERCEL")) or os.environ.get("AM_REMOTO") == "1")


class ErrorNube(RuntimeError):
    pass


_sesion = None


def _http():
    global _sesion
    if _sesion is None:
        import requests
        _sesion = requests.Session()
        _sesion.headers.update({"apikey": CLAVE, "Authorization": f"Bearer {CLAVE}"})
    return _sesion


def _pedir(metodo: str, ruta: str, *, intentos: int = 3, **kw):
    import requests
    kw.setdefault("timeout", 20)
    ultimo = None
    for i in range(intentos):
        try:
            r = _http().request(metodo, URL + ruta, **kw)
        except requests.RequestException as exc:  # red caída un momento
            ultimo = exc
            time.sleep(0.6 * (i + 1))
            continue
        if r.status_code >= 500:
            ultimo = ErrorNube(f"Supabase {r.status_code}: {r.text[:200]}")
            time.sleep(0.6 * (i + 1))
            continue
        return r
    raise ErrorNube(f"No se pudo conectar con Supabase: {ultimo}")


def _ok(r, *permitidos: int):
    if r.status_code >= 400 and r.status_code not in permitidos:
        raise ErrorNube(f"Supabase {r.status_code}: {r.text[:300]}")
    return r


# ------------------------------------------------------------------ documentos (los antiguos .json)
def doc_leer(clave: str):
    r = _ok(_pedir("GET", "/rest/v1/documentos", params={"clave": f"eq.{clave}", "select": "datos"}))
    filas = r.json()
    return filas[0]["datos"] if filas else None


_VISTOS: dict[str, tuple[str, object]] = {}  # clave -> (actualizado, datos) ya bajados por este proceso


def _filas(params: dict) -> list[dict]:
    salida, desde, paso = [], 0, 1000
    while True:
        filas = _ok(_pedir("GET", "/rest/v1/documentos", params={**params, "order": "clave.desc"},
                           headers={"Range": f"{desde}-{desde + paso - 1}"})).json()
        salida += filas
        if len(filas) < paso:
            return salida
        desde += paso


def doc_listar(prefijo: str) -> list[tuple[str, object]]:
    """Baja solo lo que cambió: el listado completo cada pocos segundos agotó la cuota de Supabase (28-12-2026)."""
    filtro = {"clave": f"like.{prefijo}*"}
    fechas = {f["clave"]: f["actualizado"] for f in _filas({**filtro, "select": "clave,actualizado"})}
    faltan = [c for c, f in fechas.items() if _VISTOS.get(c, ("",))[0] != f]
    if faltan:
        # hasta 40 claves caben en la URL; si faltan más (primera vez) se baja el prefijo entero
        cuales = {"clave": "in.(" + ",".join(f'"{c}"' for c in faltan) + ")"} if len(faltan) <= 40 else filtro
        for f in _filas({**cuales, "select": "clave,datos,actualizado"}):
            _VISTOS[f["clave"]] = (f["actualizado"], f["datos"])
    # copia: quien llama modifica los datos; una clave borrada entre las dos consultas no se devuelve
    return [(c, copy.deepcopy(_VISTOS[c][1])) for c in fechas if c in _VISTOS]


def doc_guardar(clave: str, datos) -> None:
    # con microsegundos: doc_listar distingue por esta fecha dos cambios hechos en el mismo segundo
    _ok(_pedir("POST", "/rest/v1/documentos",
               json={"clave": clave, "datos": datos, "actualizado": datetime.now(timezone.utc).isoformat()},
               headers={"Prefer": "resolution=merge-duplicates,return=minimal"}))


def doc_borrar(clave: str) -> None:
    _ok(_pedir("DELETE", "/rest/v1/documentos", params={"clave": f"eq.{clave}"}))


# ------------------------------------------------------------------ candados (mismo papel que los .lock)
def candado_tomar(clave: str, segundos: int = 60) -> bool:
    r = _ok(_pedir("POST", "/rest/v1/rpc/tomar_candado",
                   json={"p_clave": clave, "p_dueno": DUENO, "p_segundos": segundos}))
    return bool(r.json())


def candado_soltar(clave: str) -> None:
    try:
        _pedir("DELETE", "/rest/v1/candados", params={"clave": f"eq.{clave}", "dueno": f"eq.{DUENO}"})
    except ErrorNube:
        pass  # vence solo a los 60 s


# ------------------------------------------------------------------ fotos (Storage privado)
def _obj(pid: str, nombre: str) -> str:
    return f"{quote(pid)}/{quote(nombre)}"


def foto_subir(pid: str, nombre: str, contenido: bytes) -> None:
    tipo = "image/png" if nombre.lower().endswith(".png") else "image/jpeg"
    _ok(_pedir("POST", f"/storage/v1/object/{BUCKET}/{_obj(pid, nombre)}", data=contenido,
               headers={"Content-Type": tipo, "x-upsert": "true"}, timeout=60))


def foto_bajar(pid: str, nombre: str, *, timeout: int = 60, intentos: int = 3) -> bytes | None:
    r = _pedir("GET", f"/storage/v1/object/{BUCKET}/{_obj(pid, nombre)}", timeout=timeout, intentos=intentos)
    if r.status_code in (400, 404):
        return None
    return _ok(r).content


def foto_url(pid: str, nombre: str, segundos: int = 3600) -> str | None:
    r = _pedir("POST", f"/storage/v1/object/sign/{BUCKET}/{_obj(pid, nombre)}", json={"expiresIn": segundos})
    if r.status_code in (400, 404):
        return None
    firmado = _ok(r).json().get("signedURL") or ""
    return f"{URL}/storage/v1{firmado}" if firmado else None


# ------------------------------------------------------------------ tareas para la PC
def tarea_crear(args: list[str], consola: bool = False) -> bool:
    """Deja la tarea para trabajador.py. No duplica una igual que siga pendiente."""
    r = _ok(_pedir("GET", "/rest/v1/tareas", params={"estado": "eq.pendiente", "select": "args"}))
    if any(f["args"] == args for f in r.json()):
        return False
    _ok(_pedir("POST", "/rest/v1/tareas", json={"args": args, "consola": consola},
               headers={"Prefer": "return=minimal"}))
    return True


def tareas_pendientes() -> list[dict]:
    r = _ok(_pedir("GET", "/rest/v1/tareas", params={"estado": "eq.pendiente", "order": "id.asc", "select": "*"}))
    return r.json()


def tarea_marcar(tid: int, estado: str, detalle: str = "") -> bool:
    """Pasa una tarea pendiente a otro estado. False si otro ya la tomó."""
    r = _ok(_pedir("PATCH", "/rest/v1/tareas", params={"id": f"eq.{tid}", "estado": "eq.pendiente"},
                   json={"estado": estado, "detalle": detalle[:500], "tomado": time.strftime("%Y-%m-%dT%H:%M:%S%z")},
                   headers={"Prefer": "return=representation"}))
    return bool(r.json())


# ------------------------------------------------------------------ login del panel (Supabase Auth)
def entrar(correo: str, clave: str) -> str | None:
    """Correo verificado si la contraseña es correcta; None si no.

    Un 402/429/5xx de Supabase NO es una contraseña incorrecta: se lanza ErrorNube
    (con el código en .estado) para que la web no culpe a quien intenta entrar.
    """
    r = _pedir("POST", "/auth/v1/token", params={"grant_type": "password"}, json={"email": correo, "password": clave},
               intentos=1)
    if r.status_code in (400, 401, 403, 422):
        return None
    if r.status_code != 200:
        exc = ErrorNube(f"Supabase {r.status_code}: {r.text[:200]}")
        exc.estado = r.status_code
        raise exc
    return ((r.json().get("user") or {}).get("email") or "").lower() or None


def crear_usuario(correo: str, clave: str) -> dict:
    r = _ok(_pedir("POST", "/auth/v1/admin/users", json={"email": correo, "password": clave, "email_confirm": True},
                   intentos=1))
    return r.json()
