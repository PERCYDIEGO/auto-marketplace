"""Modo automático: una corrida hace todo, sin abrir la página.

1. Busca zips o carpetas nuevas de Google Drive en:
     - auto_marketplace\\drive\\          (deja ahí el zip o la carpeta)
     - tu carpeta Descargas                (solo zips con fotos «prenda_<n>_<precio>»)
   y crea las prendas «por aprobar»: nada se publica hasta que lo apruebes en el Inventario.
2. Importa las carpetas de entrada\\ (descripcion.txt + fotos).
3. Busca en Marketplace Lima el precio de las prendas por aprobar (mercado.py).
4. Publica la cola respetando horario, tope diario y pausas de config.json.

Lo corre la tarea programada de Windows «Auto Marketplace» cada 15 minutos (ver INSTALAR_AUTOMATICO.bat).
Uso manual:  .venv\\Scripts\\python.exe automatico.py   [--sin-publicar]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import almacen
import importar_drive

RAIZ = Path(__file__).resolve().parent
BANDEJA = RAIZ / "drive"
HECHOS = BANDEJA / "importados"
VISTOS = RAIZ / "logs" / "zips_vistos.json"
DESCARGAS = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Downloads"


def log(msg: str) -> None:
    from datetime import datetime
    linea = f"{datetime.now():%Y-%m-%d [%H:%M:%S]} [auto] {msg}"
    print(linea)
    (RAIZ / "logs").mkdir(exist_ok=True)
    with open(RAIZ / "logs" / "publicador.log", "a", encoding="utf-8") as f:
        f.write(linea + "\n")


def _vistos() -> dict:
    try:
        return json.loads(VISTOS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _zip_tiene_prendas(ruta: Path) -> bool:
    """True si el zip parece una carga de prendas: formato clásico, o subcarpetas con precio.txt/precios.csv."""
    try:
        with zipfile.ZipFile(ruta) as z:
            nomes = z.namelist()
            if any(importar_drive.leer_nombre(Path(n).stem) and Path(n).suffix.lower() in almacen.EXT_FOTO
                   for n in nomes):
                return True
            # Subcarpetas con marca de precio (precio.txt o precios.csv) = prendas agrupadas por carpeta.
            marcas = {"precio.txt", "precios.csv"}
            if any(Path(n).name.lower() in marcas for n in nomes):
                return True
            # Subcarpeta que contiene solo fotos y su propio precio.txt/precios.csv cuenta; fotos sueltas en la
            # raíz del zip NO (evita traer carpetas random). Si no hay marcadores en subcarpetas, se salta.
            carpetas_con_foto = {str(Path(n).parent) for n in nomes
                                if "/" in n and Path(n).suffix.lower() in almacen.EXT_FOTO}
            return any(carpeta_con_foto and
                       any(n.startswith(carpeta_con_foto + "/") and Path(n).name.lower() in marcas for n in nomes)
                       for carpeta_con_foto in carpetas_con_foto)
    except (OSError, zipfile.BadZipFile):
        return False


def _importar_zip(ruta: Path) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(ruta) as z:
            for m in z.infolist():
                if Path(m.filename).suffix.lower() in almacen.EXT_FOTO and ".." not in m.filename:
                    z.extract(m, tmp)
        return importar_drive.importar(Path(tmp), a_cola=True)


def importar_drive_nuevos() -> int:
    BANDEJA.mkdir(exist_ok=True)
    vistos = _vistos()
    total = 0
    # Bandeja propia: zips y carpetas; lo procesado se mueve a drive\importados\.
    for item in sorted(BANDEJA.iterdir()):
        if item == HECHOS or item.name.startswith("."):
            continue
        if item.is_file() and item.suffix.lower() != ".zip":
            continue
        log(f"Drive: importando {item.name}")
        try:
            n = _importar_zip(item) if item.is_file() else importar_drive.importar(item, a_cola=True)
        except Exception as e:  # noqa: BLE001 - un zip malo no frena el resto
            log(f"✗ {item.name}: {e}")
            continue
        total += n
        HECHOS.mkdir(exist_ok=True)
        destino = HECHOS / item.name
        if destino.exists():
            destino = HECHOS / f"{item.stem}-{os.getpid()}{item.suffix}"
        item.rename(destino)
    # Carpeta de Google Drive sincronizada (Google Drive para escritorio): se lee en su lugar en CADA corrida,
    # sin mover nada. Prenda nueva → cola; mismo número con otro precio → se actualiza el precio.
    sinc = str(almacen.config().get("carpeta_drive") or "").strip()
    if sinc:
        try:
            existe = Path(sinc).is_dir()
        except OSError as e:
            existe = False
            log(f"✗ No puedo revisar la carpeta de Drive «{sinc}»: {e}")
        if existe:
            try:
                total += importar_drive.importar(Path(sinc), a_cola=True)
            except Exception as e:  # noqa: BLE001
                log(f"✗ carpeta de Drive: {e}")
        else:
            log(f"✗ No encuentro la carpeta de Drive «{sinc}» (¿Google Drive para escritorio está abierto?).")
    # Descargas: solo zips con fotos prenda_*; no se mueven, se recuerdan por nombre + fecha.
    if DESCARGAS.is_dir():
        for z in sorted(DESCARGAS.glob("*.zip")):
            clave = f"{z.name}|{int(z.stat().st_mtime)}"
            if clave in vistos:
                continue
            vistos[clave] = True
            if not _zip_tiene_prendas(z):
                continue
            log(f"Descargas: importando {z.name}")
            try:
                total += _importar_zip(z)
            except Exception as e:  # noqa: BLE001
                log(f"✗ {z.name}: {e}")
        VISTOS.parent.mkdir(exist_ok=True)
        VISTOS.write_text(json.dumps(vistos, ensure_ascii=False, indent=1), encoding="utf-8")
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-publicar", action="store_true", help="solo importa, no abre Facebook")
    a = ap.parse_args()
    n = importar_drive_nuevos()
    if n:
        log(f"{n} prenda(s) nuevas de Drive.")
    if a.sin_publicar:
        return 0
    py = RAIZ / ".venv" / "Scripts" / "python.exe"
    entorno = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    # Precio de mercado de lo que espera aprobación (lo que cobran en Marketplace Lima, menos el descuento):
    # así, cuando abras el Inventario, la propuesta ya está.
    import mercado
    if mercado.pendientes(almacen.todas()):
        subprocess.call([str(py if py.exists() else sys.executable), "-u", str(RAIZ / "publicar_marketplace.py"),
                         "--precios"], cwd=str(RAIZ), env=entorno)
    # publicar_marketplace importa entrada\, revisa horario/tope y no arranca si ya hay otro publicando.
    codigo = subprocess.call([str(py if py.exists() else sys.executable), "-u", str(RAIZ / "publicar_marketplace.py")],
                             cwd=str(RAIZ), env=entorno)
    # Mensajes de compradores: lee la bandeja y envía lo que respondiste en la página (Chrome oculto).
    import mensajes
    if mensajes.pendientes() or mensajes.toca_revisar(almacen.config()):
        subprocess.call([str(py if py.exists() else sys.executable), "-u", str(RAIZ / "publicar_marketplace.py"),
                         "--mensajes"], cwd=str(RAIZ), env=entorno)
    return codigo


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
