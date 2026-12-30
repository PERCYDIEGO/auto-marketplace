"""Consulta y resuelve la cuenta de Facebook administrada por monitor-scraping.

No copia cookies ni crea perfiles: devuelve la ruta del perfil que el monitor ya administra
para que el publicador use la misma sesión local con sus candados.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parent
MONITOR = Path(os.environ.get("MONITOR_SCRAPING", str(RAIZ.parent / "monitor-scraping")))
REGISTRO = MONITOR / "datos" / "registro_cuentas.json"
AVISOS = MONITOR.parent / "hipertex" / "hipertex-avisos"
PERFILES = MONITOR / "perfiles"
BASE = os.environ.get("MONITOR_REPARTO_URL", "http://127.0.0.1:8095").rstrip("/")


def cuenta_id(config: dict) -> str:
    m = (config or {}).get("monitor") or {}
    if not m.get("activo"):
        return ""
    return str(m.get("cuenta") or "").strip()


def _registro(cid: str) -> dict:
    try:
        datos = json.loads(REGISTRO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return next((c for c in datos.get("cuentas", [])
                 if c.get("id") == cid or cid in (c.get("alias") or [])), {}) or {}


def _perfil_registrado(cid: str, reg: dict) -> Path | None:
    if not cid or not reg:
        return None
    p = reg.get("perfil") or {}
    origen = p.get("origen")
    ruta = str(p.get("ruta") or "").replace("\\", "/")
    if ruta and Path(ruta).is_absolute():
        return Path(ruta)
    if origen == "monitor" and ruta:
        return (MONITOR / ruta) if ruta.startswith("perfiles/") else (PERFILES / ruta)
    if origen == "hipertex-avisos" and ruta:
        return AVISOS / ruta
    if origen == "conectar_fit":
        local = MONITOR.parent / "conectar_fit" / "locales" / str(p.get("local") or cid.removeprefix("fit-"))
        return local / (ruta or "perfiles/facebook")
    if origen == "chambatex":
        return Path(os.environ.get("LOCALAPPDATA", "")) / "ChambaTexFacebook"
    return None


MONITOR_CALLADO = "El monitor no respondió a tiempo."


def cuentas(timeout: float = 20.0) -> list[dict]:  # con la PC cargada el monitor tarda 8-18 s
    """Lista cuentas Facebook que expone el monitor y su estado de sesión."""
    try:
        req = Request(f"{BASE}/api/mapa", headers={"User-Agent": "auto-marketplace"})
        with urlopen(req, timeout=timeout) as r:
            mapa = json.loads(r.read().decode("utf-8"))
    except OSError as e:
        print(f"[monitor_sesion] OSError en cuentas(): {e}")
        return []
    except ValueError as e:
        print(f"[monitor_sesion] ValueError en cuentas(): {e}")
        return []
    except TimeoutError as e:
        print(f"[monitor_sesion] TimeoutError en cuentas(): {e}")
        return []
    return [
        {"id": c.get("id"), "nombre": c.get("nombre") or c.get("id"),
         "red": "facebook",
         "estado": c.get("estado", ""), "sesion": c.get("sesion") or {},
         "perfil_ok": c.get("perfil_ok"),
         "permisos": c.get("permisos") or {}}
        for c in mapa.get("cuentas", [])
        if c.get("red") == "facebook"
    ]


def estado(config: dict, cuentas_monitor: list[dict] | None = None) -> dict:
    monitor = (config or {}).get("monitor") or {}
    if not monitor.get("activo"):
        return {"activo": False, "cuenta": "", "disponible": False, "automatica": False,
                "texto": "Selecciona una cuenta de Marketplace del Monitor en Ajustes"}
    cid = cuenta_id(config)
    filas = cuentas() if cuentas_monitor is None else cuentas_monitor
    if cid:
        reg = _registro(cid)
        canonical = str(reg.get("id") or cid)
        por_id = {str(c.get("id")): c for c in filas}
        c = por_id.get(cid) or por_id.get(canonical)
        if not c:
            return {"activo": True, "cuenta": cid, "disponible": False, "automatica": False,
                    "texto": "El monitor no conoce esta cuenta." if filas else MONITOR_CALLADO}
        return dict(_estado_cuenta(cid, c, reg), automatica=False)

    disponibles = []
    for c in filas:
        if c.get("id"):
            cid = str(c["id"])
            e = _estado_cuenta(cid, c, _registro(cid))
            if e["disponible"]:
                disponibles.append((c, e))
    for c, e in disponibles:
        if (c.get("permisos") or {}).get("publicar") is True:
            return dict(e, automatica=True, texto=f"Automática: usa {e['nombre']}")
    if disponibles:
        nombres = ", ".join(e["nombre"] for _, e in disponibles)
        texto = (f"Funcionan ahora: {nombres}. Ninguna tiene permiso de publicar en el Monitor: "
                 "actívalo allí o elige una en Ajustes.")
    elif filas:
        texto = "Ninguna cuenta de Facebook funciona ahora en el Monitor."
    else:
        texto = "El Monitor no responde o no tiene cuentas de Facebook."
    return {"activo": True, "cuenta": "", "disponible": False, "automatica": True, "texto": texto}


def _estado_cuenta(cid: str, c: dict, reg: dict) -> dict:
    dato_sesion = c.get("sesion")
    sesion = dato_sesion if isinstance(dato_sesion, dict) else {}
    texto_estado = " ".join(str(v or "") for v in (c.get("estado"), sesion.get("estado"))).casefold()
    texto_estado = "".join(t for t in unicodedata.normalize("NFD", texto_estado) if not unicodedata.combining(t))
    bloqueada = sesion.get("ocupada") is True or re.search(
        r"\b(ocupad[ao]|descanso|captcha|bloquead[ao]|verificacion|leyendo|publicando|pausad[ao]|caid[ao]|error|falla|apagada|desconectad[ao])\b", texto_estado)
    conectada = any(sesion.get(k) is True for k in ("conectada", "entra", "guardada")) or dato_sesion == "cargada"
    ruta = _perfil_registrado(cid, reg)
    try:
        perfil_ok = ruta is not None and ruta.is_dir() and ruta.resolve() != (RAIZ / "perfil_facebook").resolve()
    except OSError:
        perfil_ok = False
    if bloqueada:
        texto = "Cuenta no disponible por su estado en el Monitor"
    elif not conectada:
        texto = "Cuenta sin sesión guardada"
    elif c.get("perfil_ok") is False or not perfil_ok:
        texto = "No se encontró el perfil administrado para esta cuenta"
    else:
        texto = "Sesión disponible"
    return {"activo": True, "cuenta": cid, "nombre": c.get("nombre") or cid, "disponible": texto == "Sesión disponible", "texto": texto,
            "estado_cuenta": c.get("estado", "")}


def verificar(config: dict) -> tuple[bool, str]:
    e = estado(config)
    if not e["disponible"]:
        return False, e["texto"]
    return True, ""


def _reparto():
    if str(MONITOR) not in sys.path:
        sys.path.append(str(MONITOR))
    import cliente_reparto
    return cliente_reparto


def sesion_precios(config: dict) -> dict:
    """Sesión que el Monitor tiene elegida para leer Marketplace. Con «motivo» no se puede usar (y no se prueba otra)."""
    servicio = str(((config or {}).get("monitor") or {}).get("servicio_precios") or "").strip()
    if not servicio:
        return {"motivo": "Falta «servicio_precios» en config.json: no se sabe qué sesión del Monitor busca precios."}
    try:
        return _reparto().sesion_de_servicio(servicio, 20)
    except (ImportError, AttributeError, OSError, ValueError) as exc:
        return {"motivo": f"No se pudo consultar el Monitor: {exc}"}


def sesion_publicar(config: dict) -> dict:
    e = estado(config)
    if not e["disponible"]:
        return {"motivo": e["texto"]}
    cid = e["cuenta"]
    try:
        datos = _reparto().lector(cid, 20)
        if datos is None:
            return {"motivo": f"El Monitor no devolvió la cuenta de Facebook {cid}."}
        perfil = str(datos.get("perfil") or "")
        if not perfil or not Path(perfil).is_dir():
            return {"motivo": f"No se encontró la carpeta del perfil de Facebook para {e['nombre']}."}
        return {"cuenta": datos.get("cuenta") or cid, "nombre": datos.get("nombre") or e["nombre"],
                "perfil": perfil, "perfil_directorio": str(datos.get("perfil_directorio") or ""), "motivo": ""}
    except (ImportError, AttributeError, OSError, ValueError) as exc:
        return {"motivo": f"No se pudo consultar el Monitor: {exc}"}


@contextmanager
def turno_perfil(sesion: dict, espera: float = 900):
    """Pide el perfil al lector del Monitor, espera su turno y lo devuelve siempre al salir."""
    reparto = _reparto()
    datos = (sesion["perfil"], sesion.get("perfil_directorio") or "")
    tomado = False
    reparto.pedir_perfil(*datos)
    try:
        limite = time.monotonic() + espera
        while not (tomado := reparto.tomar_perfil(*datos)):
            queda = limite - time.monotonic()
            if queda <= 0:
                raise TimeoutError(f"La cuenta {sesion.get('nombre') or sesion.get('cuenta')} siguió ocupada "
                                   f"{espera / 60:.0f} min en el Monitor. Prueba más tarde.")
            time.sleep(min(5, queda))
        yield
    finally:
        if tomado:
            reparto.soltar_perfil(*datos)
        reparto.retirar_pedido(*datos)
