"""Prendas guardadas: una carpeta por prenda en prendas/<id>/ con prenda.json y sus fotos.

Estados: borrador → en_cola → publicando → publicado | error.
Lo escriben la página web y el publicador (otro proceso), así que toda escritura
pasa por un candado de archivo y se guarda de forma atómica.
"""

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import nube

RAIZ = Path(__file__).resolve().parent
# En la nube las fotos viven en Supabase; aquí queda solo una copia de trabajo (en Vercel, en /tmp).
PRENDAS = Path(os.environ.get("AM_PRENDAS") or (Path(tempfile.gettempdir()) / "am_prendas" if nube.remoto()
                                                 else RAIZ / "prendas"))
CONFIG = RAIZ / "config.json"
MENSAJES = RAIZ / "mensajes"

def _secuencia_path() -> Path:
    """Ruta de secuencia asociada al almacén actual.

    Se calcula al usarla para que los almacenes temporales de pruebas y los
    cambios de AM_PRENDAS nunca compartan la secuencia permanente de la PC.
    """
    return PRENDAS.parent / "secuencia_prendas.json"
ID_OK = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
ESTADOS = ("borrador", "en_cola", "publicando", "publicado", "error")
EXT_FOTO = {".jpg", ".jpeg", ".png"}
APROBACIONES_REQUERIDAS = 1


def ya() -> datetime:
    """Hora de Lima (sin zona, como todo lo guardado). Vercel corre en UTC y la PC en Lima: tienen que dar la misma."""
    return datetime.now(timezone(timedelta(hours=-5))).replace(tzinfo=None)  # Perú no tiene horario de verano


def ahora() -> str:
    return ya().isoformat(timespec="seconds")


def huella_ficha(ficha: dict) -> str:
    """Huella estable de lo que se va a publicar.

    Si cambia el título, precio o descripción después de la primera aprobación,
    las aprobaciones anteriores dejan de valer y deben repetirse.
    """
    campos = {
        k: ficha.get(k, "")
        for k in ("titulo", "precio", "descripcion", "categoria", "estado", "disponibilidad")
    }
    datos = json.dumps(campos, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(datos.encode("utf-8")).hexdigest()


def aprobaciones(d: dict, ficha: dict | None = None) -> list[dict]:
    """Devuelve aprobaciones válidas para la versión actual de la ficha."""
    items = d.get("aprobaciones") or []
    if not items:
        return []
    f = ficha or d.get("ficha") or {}
    huella = huella_ficha(f)
    firma = ""
    if d.get("estado") in ("borrador", "error", "en_cola", "publicando"):
        from revision_precio import fuentes
        firma = fuentes({**d, "ficha": f})["firma"]
        if not firma:
            return []
    salida = []
    vistos = set()
    for item in items:
        if not isinstance(item, dict) or item.get("huella") != huella:
            continue
        if firma and item.get("fuentes") != firma:
            continue
        if item.get("admin") is not True:
            continue
        dispositivo = str(item.get("dispositivo_id") or "").strip()
        if not dispositivo or dispositivo in vistos:
            continue
        vistos.add(dispositivo)
        salida.append(item)
    return salida


def puede_publicar(d: dict) -> bool:
    """Una sola aprobación de un admin habilita la publicación."""
    return len(aprobaciones(d)) >= APROBACIONES_REQUERIDAS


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


def _ruta_local(ruta) -> Path | None:
    """Si la ruta está en una carpeta que también existe en disco (modo PC), devuelve su ruta local."""
    ruta = Path(ruta)
    for base in (PRENDAS, MENSAJES, CONFIG.parent):
        try:
            if ruta.resolve().is_relative_to(base.resolve()):
                return ruta
        except (ValueError, OSError):
            continue
    return None


def leer_json(ruta: Path, defecto=None):
    ruta = Path(ruta)
    local = _ruta_local(ruta)
    # Con la nube activa manda la nube también en la PC: lo que se responde o aprueba en Vercel solo está ahí.
    clave = _clave_nube(ruta)
    if clave:  # sin try: si Supabase falla, mejor un error que pisar datos con un {} vacío
        datos = nube.doc_leer(clave)
        return defecto if datos is None else datos
    if local is not None:
        try:
            return json.loads(local.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return defecto
    # En modo PC algunos subsistemas usan rutas temporales o de pruebas que no
    # cuelgan de PRENDAS, MENSAJES ni CONFIG. Si la ruta es local, léela igual;
    # escribir_json() ya admite estas rutas y no debe existir una lectura asimétrica.
    if not nube.remoto() and ruta.is_file():
        try:
            return json.loads(ruta.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return defecto
    return defecto


def escribir_json(ruta: Path, datos) -> None:
    ruta = Path(ruta)
    clave = _clave_nube(ruta)
    if clave:
        nube.doc_guardar(clave, datos)
    # Modo PC: además de la nube, se deja copia local como respaldo (con la nube activa no se lee).
    local = _ruta_local(ruta)
    if local is not None:
        try:
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_name(f"{local.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(local)
        except OSError:
            pass
    if clave is None:
        if local is not None:
            return
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(ruta)


_CONFIG_CACHE = {"v": None, "ts": 0.0, "path": None}
_CONFIG_TTL = 20.0  # segundos: config.json casi no cambia, no pagar Supabase en cada consulta


def config() -> dict:
    now = time.time()
    config_path = str(Path(CONFIG).resolve())
    if (_CONFIG_CACHE["v"] is not None
            and _CONFIG_CACHE["path"] == config_path
            and now - _CONFIG_CACHE["ts"] < _CONFIG_TTL):
        return _CONFIG_CACHE["v"]
    datos = leer_json(CONFIG, {}) or {}
    _CONFIG_CACHE["v"] = datos
    _CONFIG_CACHE["ts"] = now
    _CONFIG_CACHE["path"] = config_path
    return datos


def _invalidar_config() -> None:
    _CONFIG_CACHE["v"] = None
    _CONFIG_CACHE["ts"] = 0.0
    _CONFIG_CACHE["path"] = None


def guardar_config(cambio) -> dict:
    with candado(CONFIG):
        _invalidar_config()  # sin la copia de 20 s: si no, se borra lo que acaba de guardar el otro equipo
        datos = config()
        cambio(datos)
        escribir_json(CONFIG, datos)
        _invalidar_config()
    return datos


def nuevo_id() -> str:
    return f"{ya():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"


def _migrar_numeros() -> None:
    """Asigna números a fichas antiguas una sola vez, en orden de creación."""
    if nube.remoto():
        return
    existentes = _todas()
    legacy = [d for d in existentes if not str(d.get("numero_prenda", "")).isdigit()]
    if not legacy:
        return
    secuencia = _secuencia_path()
    with candado(secuencia):
        sec = leer_json(secuencia, {}) or {}
        ultimo = int(sec.get("ultimo", 0) or 0)
        for d in existentes:
            try:
                ultimo = max(ultimo, int(d.get("numero_prenda") or 0))
            except (TypeError, ValueError):
                pass
        for d in sorted(legacy, key=lambda x: (str(x.get("creado") or ""), str(x.get("id") or ""))):
            ultimo += 1
            pid = str(d.get("id") or "")
            if pid:
                actualizar(pid, lambda x, n=ultimo: x.update(numero_prenda=n, codigo_prenda=f"Prenda {n:03d}"))
        escribir_json(secuencia, {"ultimo": ultimo})


def _numero_prenda() -> int:
    """Reserva el siguiente número permanente, respetando fichas existentes."""
    _migrar_numeros()
    if nube.remoto():
        usados = [int(d["numero_prenda"]) for d in _todas() if str(d.get("numero_prenda", "")).isdigit()]
        ultimo = max([int(config().get("ultimo_numero_prenda", 0) or 0), *usados]) + 1
        guardar_config(lambda x: x.update(ultimo_numero_prenda=ultimo))
        return ultimo
    secuencia = _secuencia_path()
    with candado(secuencia):
        sec = leer_json(secuencia, {}) or {}
        ultimo = int(sec.get("ultimo", 0) or 0)
        for d in _todas():
            try:
                ultimo = max(ultimo, int(d.get("numero_prenda") or 0))
            except (TypeError, ValueError):
                pass
        ultimo += 1
        escribir_json(secuencia, {"ultimo": ultimo})
        return ultimo


def carpeta(pid: str) -> Path:
    if not ID_OK.match(pid or ""):
        raise ValueError("id de prenda inválido")
    return PRENDAS / pid


_LEER_CACHE: dict[str, tuple[float, dict]] = {}
_LEER_TTL = 5.0  # segundos: evita consultar Supabase en cada petición de foto/abierta


def leer(pid: str) -> dict | None:
    ahora_ = time.time()
    hit = _LEER_CACHE.get(pid)
    if hit and ahora_ - hit[0] < _LEER_TTL:
        return hit[1]
    datos = leer_json(carpeta(pid) / "prenda.json")
    if datos is None:
        _LEER_CACHE.pop(pid, None)
        return None
    datos["id"] = pid
    _LEER_CACHE[pid] = (ahora_, datos)
    return datos


def _invalidar_leer(pid: str | None = None) -> None:
    if pid is None:
        _LEER_CACHE.clear()
    else:
        _LEER_CACHE.pop(pid, None)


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
    numero_prenda = _numero_prenda()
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
        "numero_prenda": numero_prenda,
        "codigo_prenda": f"Prenda {numero_prenda:03d}",
    }
    escribir_json(c / "prenda.json", datos)
    datos["id"] = pid
    _invalidar_inventario()
    _invalidar_leer(pid)
    return datos


def agregar_fotos(pid: str, fotos_bytes: list[tuple[str, bytes]], fotos_rol: list[str] | None = None) -> dict:
    """Anexa fotos a una prenda existente sin reemplazar las que ya tiene.

    Drive puede sincronizar archivos después de que el borrador ya fue creado.
    Este método mantiene el orden existente, genera nombres únicos y también
    sube la copia a la nube cuando el almacén está en modo remoto.
    """
    if not fotos_bytes:
        return leer(pid) or {"id": pid}
    ruta = carpeta(pid) / "prenda.json"
    with candado(ruta):
        datos = leer_json(ruta)
        if datos is None:
            raise FileNotFoundError(pid)
        c = ruta.parent
        c.mkdir(parents=True, exist_ok=True)  # pudo crearse en el otro equipo (Vercel o PC)
        nombres = list(datos.get("fotos") or [])
        roles = list(datos.get("fotos_rol") or [])
        roles += [""] * (len(nombres) - len(roles))
        for _, contenido in fotos_bytes:
            indice = len(nombres) + 1
            nombre = f"{indice:02d}.jpg"
            while nombre in nombres:
                indice += 1
                nombre = f"{indice:02d}.jpg"
            (c / nombre).write_bytes(contenido)
            if nube.activa():
                nube.foto_subir(pid, nombre, contenido)
            nombres.append(nombre)
            roles.append("")
        datos["fotos"] = nombres
        datos["fotos_rol"] = roles[:len(nombres)]
        datos["actualizado"] = ahora()
        escribir_json(ruta, datos)
        _invalidar_inventario()
        _invalidar_leer(pid)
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
        _invalidar_inventario()
        _invalidar_leer(pid)
    datos["id"] = pid
    return datos


def cambiar_estado(d: dict, estado: str, detalle: str = "", **extra) -> None:
    d.update(estado=estado, detalle=detalle, **extra)
    if estado in ("publicado", "error"):
        d.setdefault("intentos", []).append({"fecha": ahora(), "estado": estado, "detalle": detalle})


def poner_estado(pid: str, estado: str, detalle: str = "", **extra) -> dict:
    return actualizar(pid, lambda d: cambiar_estado(d, estado, detalle, **extra))


_INVENT_CACHE = {"v": None, "ts": 0.0, "path": None}
_INVENT_TTL = 10.0  # segundos: el JS consulta cada 8 s; un fresco de 10 s apenas se nota y evita pagar Supabase cada vez


def _invalidar_inventario() -> None:
    _INVENT_CACHE["v"] = None
    _INVENT_CACHE["ts"] = 0.0
    _INVENT_CACHE["path"] = None


def todas() -> list[dict]:
    now = time.time()
    prendas_path = str(Path(PRENDAS).resolve())
    if (_INVENT_CACHE["v"] is not None
            and _INVENT_CACHE["path"] == prendas_path
            and now - _INVENT_CACHE["ts"] < _INVENT_TTL):
        return _INVENT_CACHE["v"]
    _migrar_numeros()
    salida = _todas()
    _INVENT_CACHE["v"] = salida
    _INVENT_CACHE["ts"] = now
    _INVENT_CACHE["path"] = prendas_path
    return salida


def _todas() -> list[dict]:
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
        if datos is None and not c.exists():
            raise FileNotFoundError(pid)
        if datos is not None:
            nube.doc_guardar(f"prendas/_borradas/{pid}/prenda.json", datos)  # las fotos se quedan en Supabase
            nube.doc_borrar(f"prendas/{pid}/prenda.json")
        if not c.exists():
            _invalidar_inventario()
            _invalidar_leer(pid)
            return
    # En la PC el inventario se lee del disco: también hay que mover la carpeta o la prenda reaparece.
    papelera = PRENDAS / "_borradas"
    papelera.mkdir(exist_ok=True)
    shutil.move(str(c), str(papelera / pid))
    _invalidar_inventario()
    _invalidar_leer(pid)


def publicadas_hoy() -> int:
    """Anuncios subidos hoy por el publicador; las marcadas a mano como publicadas no gastan el tope."""
    hoy = ya().strftime("%Y-%m-%d")
    total = 0
    for d in todas():
        total += sum(1 for i in d.get("intentos") or [] if i.get("estado") == "publicado"
                     and i.get("detalle") != "Publicada por el usuario" and str(i.get("fecha", "")).startswith(hoy))
    return total


def fijar_precio(pid: str, nuevo: int, fuente: str = "inventario", **extra) -> dict:
    """Cambia el precio en la ficha y en el texto («S/ 100» → «S/ 120»). Si ya está en Marketplace,
    la marca con precio_pendiente para que el publicador la edite allá."""
    import re

    def cambio(x):
        # La lista con la que se calculó la propuesta pudo quedar vieja: no pisa un precio a mano ni una prenda ya aprobada.
        if fuente.startswith("propuesta-") and (x.get("precio_manual") or x.get("estado") not in ("borrador", "error")):
            return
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
