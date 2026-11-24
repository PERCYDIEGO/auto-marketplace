"""Importa una carpeta de fotos nombradas «prenda_<número>_<precio>» como borradores.

Todas las fotos con el mismo número son la MISMA prenda; el último número es el
precio en soles. Ejemplos válidos (mayúsculas, espacios y guiones dan igual):

    prenda_1_100.jpg   prenda_1_100 (1).jpg   prenda_1_100(2).jpeg   prenda1_100_3.png
    preda_2_45.jpg     Prenda 3 120.png

Uso:
    py -3 importar_drive.py <carpeta o .zip>              # crea los borradores
    py -3 importar_drive.py <carpeta o .zip> --ver        # solo muestra cómo agrupa
    py -3 importar_drive.py <carpeta o .zip> --descripcion "prenda_1=Short negro de lino"

La carpeta puede ser la descarga de Google Drive (clic derecho → Descargar, sale un .zip).
Cada prenda queda como BORRADOR (no se publica sola): revísala en la página y pásala a la cola.
Si hay clave de IA, la descripción se escribe mirando las fotos; si no, queda «Prenda» y se completa a mano.
Una prenda ya importada (mismo número y precio) no se duplica.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import almacen
import ficha as fichas
import fotos as fotos_mod

NOMBRE = re.compile(r"^\s*pre?n?d?a\s*[_\- ]?\s*(\d+)\s*[_\- ]\s*(\d+)(?:[.,](\d{1,2}))?(?!\d)(.*)$", re.I)
MAX_FOTOS = 10


def leer_nombre(stem: str) -> tuple[str, int] | None:
    """«prenda_1_100 (2)» → ("prenda_1", 100). None si no sigue el formato."""
    m = NOMBRE.match(stem)
    if not m:
        return None
    precio = int(m.group(2))
    if precio <= 0:
        return None
    return f"prenda_{int(m.group(1))}", precio


def _orden(p: Path) -> tuple:
    """La foto sin sufijo primero (portada), luego (1), (2)… en orden numérico."""
    resto = (NOMBRE.match(_base(p)).group(4) or "") if NOMBRE.match(_base(p)) else _base(p)
    nums = [int(n) for n in re.findall(r"\d+", resto)]
    return (bool(nums), nums, p.name.lower())


def es_foto(p: Path) -> bool:
    """JPG/PNG por extensión, o sin extensión pero con contenido de foto (Drive a veces guarda «Prenda_1_100» así)."""
    if not p.is_file() or p.name.lower() == "desktop.ini":
        return False
    if p.suffix.lower() in almacen.EXT_FOTO:
        return True
    if leer_nombre(p.name) is None:
        return False
    try:
        with open(p, "rb") as fh:
            return fotos_mod.es_imagen(fh.read(16))
    except OSError:
        return False


def _base(p: Path) -> str:
    return p.stem if p.suffix.lower() in almacen.EXT_FOTO else p.name


def agrupar(carpeta: Path) -> tuple[dict[str, dict], list[str]]:
    grupos: dict[str, dict] = {}
    sueltos: list[str] = []
    for p in sorted(carpeta.rglob("*")):
        if not es_foto(p):
            continue
        datos = leer_nombre(_base(p))
        if not datos:
            sueltos.append(p.name)
            continue
        clave, precio = datos
        g = grupos.setdefault(clave, {"precios": set(), "fotos": []})
        g["precios"].add(precio)
        g["fotos"].append(p)
    for g in grupos.values():
        g["fotos"].sort(key=_orden)
    orden = sorted(grupos, key=lambda k: int(k.split("_")[1]))
    return {k: grupos[k] for k in orden}, sueltos


def ya_importadas() -> set[str]:
    return {str(d.get("origen")) for d in almacen.todas() if d.get("origen")}


def por_clave() -> dict[str, dict]:
    """{"prenda_1": prenda} de lo ya importado de Drive. El número es la identidad; el precio puede cambiar."""
    salida = {}
    for d in almacen.todas():
        o = str(d.get("origen") or "")
        if o.startswith("drive:") and "_" in o:
            salida.setdefault(o[len("drive:"):].rsplit("_", 1)[0], d)
    return salida


def precio_drive(d: dict) -> int:
    """Último precio que se leyó del nombre de archivo en Drive (drive:prenda_1_100 → 100)."""
    try:
        return int(str(d.get("origen")).rsplit("_", 1)[1])
    except (IndexError, ValueError):
        return int(d["ficha"].get("precio") or 0)


def cambiar_precio(d: dict, nuevo: int, clave: str) -> None:
    """El nombre en Drive cambió de precio: se aplica (y si ya está en Marketplace, se edita allá)."""
    almacen.fijar_precio(d["id"], nuevo, "drive", origen=f"drive:{clave}_{nuevo}", precio_manual=True)


def _texto_ocr(fotos: list[Path]) -> str:
    """Texto escrito en las fotos (OCR de Windows): «VESTIDO CUT-OUT ZARA TALLA S…». '' si no hay o falla."""
    try:
        import ocr
        return " ".join(t for t in ocr.leer(fotos[:4]).values() if t).strip()[:600]
    except Exception:  # noqa: BLE001 - el OCR es una ayuda, nunca frena la importación
        return ""


def combinar(ia_txt: str, leido: str) -> str:
    """Une lo que dice la IA y lo que está escrito en la foto. Si la IA no supo qué prenda es,
    manda el texto de la foto; si lo supo, la foto solo aporta la marca y la talla que falten."""
    ia_txt = (ia_txt or "").strip()
    leido = re.sub(r"\s+", " ", leido or "").strip()
    if not leido:
        return ia_txt
    t_ia = fichas._sin_tildes(ia_txt.lower())
    if not ia_txt or fichas._encontrar_prenda(t_ia)[0] in ("", "Prenda"):
        return f"{leido}. {ia_txt}".strip(". ") if ia_txt else leido
    extra = []
    t_leido = fichas._sin_tildes(leido.lower())
    for marca in ("zara", "guess", "mango", "h&m", "nike", "adidas", "bershka", "stradivarius", "massimo dutti"):
        if marca in t_leido and marca not in t_ia:
            extra.append(f"marca {marca.title()}")
    m = re.search(r"talla[:\s]+([a-z0-9]{1,4})\b", t_leido)
    if m and "talla" not in t_ia:
        extra.append(f"talla {m.group(1).upper()}")
    return ia_txt + (", " + ", ".join(extra) if extra else "")


def _texto_ia(fotos_bytes: list[bytes], cfg: dict) -> str:
    try:
        import ia
        motor = ia.motor_de(cfg)
        if not ia.disponible(motor):
            return ""
        return ia.describir(fotos_bytes[:4], motor)
    except Exception as e:  # noqa: BLE001 - la IA es opcional
        print(f"   (IA no disponible: {e})")
        return ""


def importar(carpeta: Path, solo_ver: bool = False, descripciones: dict[str, str] | None = None,
             a_cola: bool = False) -> int:
    """a_cola=True (modo automático): la prenda pasa directo a la cola si su ficha está completa;
    si le falta la descripción (sin IA queda «Prenda») se deja en borrador para no publicar algo pobre."""
    cfg = almacen.config()
    grupos, sueltos = agrupar(carpeta)
    existentes = por_clave()
    descripciones = descripciones or {}
    if sueltos:
        print(f"Se saltan {len(sueltos)} foto(s) que no siguen el formato prenda_<n>_<precio>: {', '.join(sueltos[:8])}")
    if not grupos:
        print("No encontré fotos con nombre prenda_<número>_<precio>.")
        return 0
    creadas = 0
    for clave, g in grupos.items():
        if len(g["precios"]) > 1:
            print(f"✗ {clave}: tiene precios distintos {sorted(g['precios'])}; corrige los nombres. Se salta.")
            continue
        precio = g["precios"].pop()
        fotos = g["fotos"][:MAX_FOTOS]
        extra = len(g["fotos"]) - len(fotos)
        origen = f"drive:{clave}_{precio}"
        aviso = f" (se usan {MAX_FOTOS}, sobran {extra})" if extra > 0 else ""
        previa = existentes.get(clave)
        if previa:
            # Se compara con el último precio leído de Drive, no con la ficha: si cambiaste el precio en el
            # Inventario, ese manda hasta que vuelvas a renombrar la foto en Drive.
            antes = precio_drive(previa)
            if antes == precio:
                print(f"= {clave}: ya estaba importada, se salta.")
            elif solo_ver:
                print(f"$ {clave}: el precio cambiaría de S/ {antes} a S/ {precio}.")
            else:
                cambiar_precio(previa, precio, clave)
                print(f"$ {clave}: precio S/ {antes} → S/ {precio}"
                      + (" (se actualiza en Marketplace)" if previa.get("estado") == "publicado" else ""))
            continue
        print(f"• {clave}: S/ {precio}, {len(fotos)} foto(s){aviso} → {', '.join(p.name for p in fotos)}")
        if solo_ver:
            continue
        listas = [(f"{i:02d}.jpg", fotos_mod.normalizar(p.read_bytes())) for i, p in enumerate(fotos, 1)]
        leido = _texto_ocr(fotos)
        texto = combinar(descripciones.get(clave) or _texto_ia([c for _, c in listas], cfg), leido) or "Prenda"
        texto = f"{texto.rstrip('. ')}, a {precio} soles"
        f = fichas.generar(texto, cfg, semilla=clave)
        f.pop("datos", None)
        faltan = f.pop("faltan", [])
        f["precio"] = precio  # el nombre del archivo manda
        d = almacen.crear(texto, f, listas, ["portada"] + [""] * (len(listas) - 1))
        almacen.actualizar(d["id"], lambda x: x.update(
            origen=origen, texto_foto=leido,
            detalle=("Falta: " + ", ".join(faltan) + ".") if faltan else "por aprobar"))
        completa = not (set(faltan) - {"tallas"}) and texto.split(",")[0].strip().lower() != "prenda" and not fichas.validar(f)
        # Por defecto TODO lo de Drive espera aprobación en el Inventario (config «aprobar_antes»).
        if a_cola and completa and not cfg.get("aprobar_antes", True):
            almacen.poner_estado(d["id"], "en_cola", "importada de Drive")
            print(f"   → en cola {d['id']}: {f['titulo']}")
        else:
            print(f"   → por aprobar {d['id']}: {f['titulo']}" + (f"  (falta {', '.join(faltan)})" if faltan else ""))
        creadas += 1
    return creadas


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("origen", help="carpeta con las fotos o el .zip descargado de Drive")
    ap.add_argument("--ver", action="store_true", help="solo muestra cómo agrupa, no crea nada")
    ap.add_argument("--descripcion", action="append", default=[], metavar="prenda_N=texto",
                    help="descripción para una prenda (se puede repetir)")
    a = ap.parse_args()
    descripciones = {}
    for item in a.descripcion:
        k, _, v = item.partition("=")
        datos = leer_nombre(k.strip() + "_1")
        if datos and v.strip():
            descripciones[datos[0]] = v.strip()
    ruta = Path(a.origen)
    if not ruta.exists():
        print(f"No existe: {ruta}")
        return 1
    if ruta.suffix.lower() == ".zip":
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(ruta) as z:
                for m in z.infolist():
                    if Path(m.filename).suffix.lower() in almacen.EXT_FOTO and ".." not in m.filename:
                        z.extract(m, tmp)
            n = importar(Path(tmp), a.ver, descripciones)
    else:
        n = importar(ruta, a.ver, descripciones)
    if not a.ver:
        print(f"\n{n} borrador(es) creados. Revísalos en http://127.0.0.1:{almacen.config().get('puerto', 8090)}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
