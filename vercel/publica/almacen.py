"""Prendas guardadas: una carpeta por prenda en prendas/<id>/ con prenda.json y sus fotos.

Estados: borrador → en_cola → publicando → publicado | error.
Lo escriben la página web y el publicador (otro proceso), así que toda escritura
pasa por un candado de archivo y se guarda de forma atómica.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import nube

RAIZ = Path(__file__).resolve().parent
# En la nube las fotos viven en Supabase; aquí queda solo una copia de trabajo (en Vercel, en /tmp).
PRENDAS = Path(os.environ.get("AM_PRENDAS") or (Path(tempfile.gettempdir()) / "am_prendas" if nube.remoto()
                                                 else RAIZ / "prendas"))
CONFIG = RAIZ / "config.json"
MENSAJES = RAIZ / "mensajes"
ID_OK = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
ESTADOS = ("borrador", "en_cola", "publicando", "publicado", "error")
EXT_FOTO = {".jpg", ".jpeg", ".png"}


def ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _clave_nube(ruta) -> str | None:
    """Clave en Supabase de un .json que se guarda en la nube (None = sigue siendo archivo local)."""
    if not nube.activa():
        return None
    ruta = Path(ruta)
    if ruta == CONFIG:
        return "config.json"
    for base, prefijo in ((PRENDAS, "prendas"), (MENSAJES, "mensajes")):
        try:
            rel = ruta.relative_to(base).as_posix()
        except ValueError:
            continue
        return f"{prefijo}/{rel}" if rel.endswith(".json") else None
    return None


@contextmanager
def candado(ruta: Path, espera: float = 15.0):
    clave = _clave_nube(ruta)
    if clave:
        fin = time.time() + espera
        while not nube.candado_tomar(clave):
            if time.time() > fin:
                raise TimeoutError(f"{Path(ruta).name} está ocupado")
            time.sleep(0.2)
        try:
            yield
        finally:
            nube.candado_soltar(clave)
        return
    lock = ruta.with_name(ruta.name + ".lock")
    fin = time.time() + espera
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 60:  # candado huérfano
                    lock.unlink()
                    continue
            except OSError:
                pass
            if time.time() > fin:
                raise TimeoutError(f"{ruta.name} está ocupado")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def leer_json(ruta: Path, defecto=None):
    clave = _clave_nube(ruta)
    if clave:  # sin try: si Supabase falla, mejor un error que pisar datos con un {} vacío
        datos = nube.doc_leer(clave)
        return defecto if datos is None else datos
    try:
        return json.loads(ruta.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return defecto


def escribir_json(ruta: Path, datos) -> None:
    clave = _clave_nube(ruta)
    if clave:
        nube.doc_guardar(clave, datos)
        return
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(ruta)


def config() -> dict:
    return leer_json(CONFIG, {}) or {}


def guardar_config(cambio) -> dict:
    with candado(CONFIG):
        datos = config()
        cambio(datos)
        escribir_json(CONFIG, datos)
    return datos


def nuevo_id() -> str:
    return f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"


def carpeta(pid: str) -> Path:
    if not ID_OK.match(pid or ""):
        raise ValueError("id de prenda inválido")
    return PRENDAS / pid


def leer(pid: str) -> dict | None:
    datos = leer_json(carpeta(pid) / "prenda.json")
    if datos is None:
        return None
    datos["id"] = pid
    return datos


def bajar_fotos(pid: str, nombres) -> None:
    """Modo nube: trae de Supabase las fotos que falten en la copia local (el bot las sube desde disco)."""
    if not nube.activa():
        return
    c = carpeta(pid)
    for n in nombres:
        if not (c / n).is_file():
            contenido = nube.foto_bajar(pid, n)
            if contenido:
                c.mkdir(parents=True, exist_ok=True)
                (c / n).write_bytes(contenido)


def fotos(pid: str) -> list[Path]:
    c = carpeta(pid)
    orden = (leer_json(c / "prenda.json", {}) or {}).get("fotos") or []
    bajar_fotos(pid, orden)
    return [c / n for n in orden if (c / n).is_file()]


def crear(descripcion: str, ficha: dict, fotos_bytes: list[tuple[str, bytes]], fotos_rol: list[str] | None = None) -> dict:
    pid = nuevo_id()
    c = carpeta(pid)
    c.mkdir(parents=True)
    nombres = []
    for nombre, contenido in fotos_bytes:
        (c / nombre).write_bytes(contenido)
        if nube.activa():
            nube.foto_subir(pid, nombre, contenido)
        nombres.append(nombre)
    if fotos_rol is None:
        fotos_rol = [""] * len(nombres)
    else:
        rol_actual = list(fotos_rol)
        rol_actual += [""] * (len(nombres) - len(rol_actual))
        fotos_rol = rol_actual[:len(nombres)]
    datos = {
        "descripcion_original": descripcion,
        "ficha": ficha,
        "fotos": nombres,
        "fotos_rol": fotos_rol,
        "estado": "borrador",
        "creado": ahora(),
        "actualizado": ahora(),
        "intentos": [],
    }
    escribir_json(c / "prenda.json", datos)
    datos["id"] = pid
    return datos


def actualizar(pid: str, cambio) -> dict:
    ruta = carpeta(pid) / "prenda.json"
    with candado(ruta):
        datos = leer_json(ruta)
        if datos is None:
            raise FileNotFoundError(pid)
        cambio(datos)
        datos["actualizado"] = ahora()
        escribir_json(ruta, datos)
    datos["id"] = pid
    return datos


def poner_estado(pid: str, estado: str, detalle: str = "", **extra) -> dict:
    def cambio(d):
        d["estado"] = estado
        d["detalle"] = detalle
        d.update(extra)
        if estado in ("publicado", "error"):
            d.setdefault("intentos", []).append({"fecha": ahora(), "estado": estado, "detalle": detalle})
    return actualizar(pid, cambio)


def todas() -> list[dict]:
    if nube.activa():
        salida = []
        for clave, d in nube.doc_listar("prendas/"):
            partes = clave.split("/")
            if len(partes) == 3 and partes[2] == "prenda.json" and ID_OK.match(partes[1]) and isinstance(d, dict):
                d["id"] = partes[1]
                salida.append(d)
        return sorted(salida, key=lambda d: d["id"], reverse=True)
    if not PRENDAS.exists():
        return []
    salida = []
    for c in sorted(PRENDAS.iterdir(), reverse=True):
        if c.is_dir() and ID_OK.match(c.name):
            d = leer(c.name)
            if d:
                salida.append(d)
    return salida


def fotos_rol(pid: str) -> list[str]:
    return (leer(pid) or {}).get("fotos_rol") or []


def fotos_con_rol(pid: str) -> list[dict]:
    datos = leer(pid) or {}
    fotos = datos.get("fotos") or []
    roles = fotos_rol(pid)
    return [{"nombre": n, "rol": roles[i] if i < len(roles) else ""} for i, n in enumerate(fotos)]


def ordenar_fotos_para_marketplace(carpeta: Path) -> list[Path]:
    """Devuelve las fotos de la prenda en el orden para Marketplace: la portada
    primero (Facebook usa la primera como miniatura), luego etiqueta, detalle,
    de lejos y las demás en el orden en que se subieron. Solo usa las fotos
    registradas en prenda.json (nunca error.png ni archivos sueltos)."""
    datos = leer_json(carpeta / "prenda.json", {}) or {}
    if ID_OK.match(carpeta.name):
        bajar_fotos(carpeta.name, datos.get("fotos") or [])
    roles = datos.get("fotos_rol") or []
    prioridad = {"portada": -1, "etiqueta": 0, "acabado": 1, "panoramica": 2}
    lista = []
    for idx, nombre in enumerate(datos.get("fotos") or []):
        ruta = carpeta / nombre
        if ruta.is_file() and ruta.suffix.lower() in EXT_FOTO:
            rol = roles[idx] if idx < len(roles) else ""
            lista.append((-1 if idx == 0 else prioridad.get(rol, 3), ruta))
    return [r for _, r in sorted(lista, key=lambda x: x[0])]
def borrar(pid: str) -> None:
    """Va a la papelera (_borradas), no se pierde: se puede recuperar a mano."""
    c = carpeta(pid)
    if nube.activa():
        datos = nube.doc_leer(f"prendas/{pid}/prenda.json")
        if datos is None:
            raise FileNotFoundError(pid)
        nube.doc_guardar(f"prendas/_borradas/{pid}/prenda.json", datos)  # las fotos se quedan en Supabase
        nube.doc_borrar(f"prendas/{pid}/prenda.json")
        return
    papelera = PRENDAS / "_borradas"
    papelera.mkdir(exist_ok=True)
    shutil.move(str(c), str(papelera / pid))


def publicadas_hoy() -> int:
    hoy = datetime.now().strftime("%Y-%m-%d")
    total = 0
    for d in todas():
        total += sum(1 for i in d.get("intentos") or [] if i.get("estado") == "publicado" and str(i.get("fecha", "")).startswith(hoy))
    return total


def fijar_precio(pid: str, nuevo: int, fuente: str = "inventario", **extra) -> dict:
    """Cambia el precio en la ficha y en el texto («S/ 100» → «S/ 120»). Si ya está en Marketplace,
    la marca con precio_pendiente para que el publicador la edite allá."""
    import re

    def cambio(x):
        f = x["ficha"]
        viejo = int(f.get("precio") or 0)
        if viejo == nuevo:
            x.update(extra)
            return
        f["precio"] = nuevo
        if viejo:
            f["descripcion"] = re.sub(rf"S/\s*{viejo}(?!\d)", f"S/ {nuevo}", f.get("descripcion", ""))
            if x.get("descripcion_original"):
                x["descripcion_original"] = re.sub(rf"\b{viejo}\s*soles", f"{nuevo} soles", x["descripcion_original"])
        x.setdefault("precios", []).append({"fecha": ahora(), "de": viejo, "a": nuevo, "fuente": fuente})
        x.update(extra)
        if x.get("estado") == "publicado":
            x["precio_pendiente"] = True
            x["detalle"] = f"precio cambió de S/ {viejo} a S/ {nuevo}: se actualiza en Marketplace"
    return actualizar(pid, cambio)
