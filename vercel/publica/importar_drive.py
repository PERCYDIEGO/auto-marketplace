"""Importa fotos como borradores, agrupándolas de dos formas:

1) Nombre clásico «prenda_<número>_<precio>»: todas las fotos con el mismo número son la MISMA prenda
   y el último número es el precio en soles. Ejemplos válidos (mayúsculas, espacios y guiones dan igual):
       prenda_1_100.jpg   prenda_1_100 (1).jpg   prenda_1_100(2).jpeg   prenda1_100_3.png
       preda_2_45.jpg     Prenda 3 120.png

2) Sin renombrar: cada imagen es una prenda independiente. El precio se lee de «precio.txt» (un número)
   dentro o de «precios.csv» (carpeta,precio). Si no hay precio, la prenda entra en borrador con precio 0
   y «falta precio» (nunca se publica a 0). Para varias vistas de una misma prenda usa el formato clásico
   con el mismo número, por ejemplo «prenda_1_100.jpg» y «prenda_1_100 (1).jpg».

Uso:
    py -3 importar_drive.py <carpeta o .zip>              # crea los borradores
    py -3 importar_drive.py <carpeta o .zip> --ver        # solo muestra cómo agrupa
    py -3 importar_drive.py <carpeta o .zip> --descripcion "prenda_1=Short negro de lino"

La carpeta puede ser la descarga de Google Drive (clic derecho → Descargar, sale un .zip).
Cada prenda queda como BORRADOR (no se publica sola): revísala en la página y pásala a la cola.
Si hay clave de IA, la descripción se escribe mirando las fotos; si no, queda «Prenda» y se completa a mano.
La identidad es el número clásico o el contenido de la imagen final.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import tempfile
import zipfile
from functools import lru_cache
from pathlib import Path

import almacen
import ficha as fichas
import fotos as fotos_mod

NOMBRE = re.compile(r"^\s*pre?n?d?a\s*[_\- ]?\s*(\d+)\s*[_\- ]\s*(\d+)(?:[.,](\d{1,2}))?(?!\d)(.*)$", re.I)
# El límite de 10 se aplica a la carga directa para Marketplace. Drive puede
# contener más vistas de una prenda y el inventario debe conservarlas todas.

# Fallback: una foto sin el nombre «prenda_<n>_<precio>» es una prenda independiente.
# Una imagen final de Gemini representa una ficha; no se deben convertir todas las fotos
# de una carpeta de Drive en una sola prenda. Para varias vistas de la misma prenda usa
# el formato clásico «prenda_<n>_<precio>» (con sufijos «(1)», «(2)», etc.).
# El precio se lee de «precio.txt» (un número) o de «precios.csv» (carpeta,precio) si existen;
# si no hay, cada prenda entra en borrador con precio 0 para que la búsqueda de mercado lo proponga.
PRECIO_TXT = re.compile(r"^\s*(\d+)\s*$")
PRECIOS_CSV = "precios.csv"


def leer_nombre(stem: str) -> tuple[str, int] | None:
    """«prenda_1_100 (2)» → ("prenda_1", 100). None si no sigue el formato."""
    m = NOMBRE.match(stem)
    if not m:
        return None
    precio = int(m.group(2))
    if precio <= 0:
        return None
    return f"prenda_{int(m.group(1))}", precio


def _leer_precios_csv(carpeta: Path) -> dict[str, int]:
    """Lee precios.csv en la carpeta: una fila por línea, «carpeta,precio» (o solo «precio» para la raíz).

    El nombre de carpeta puede llevar o no la ruta relativa; se compara por el último segmento para tolerar
    que el .zip suba carpeta_/prefijo. Se busca el segmento que coincida.
    """
    salida: dict[str, int] = {}
    p = carpeta / PRECIOS_CSV
    if not p.is_file():
        return salida
    try:
        lineas = p.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return salida
    for linea in lineas:
        linea = linea.strip()
        if not linea or linea.lower().startswith("carpeta") or linea.startswith("#"):
            continue
        partes = [x.strip() for x in linea.split(",")]
        if len(partes) < 2:
            continue
        nombre, precio_txt = partes[0], partes[-1]
        m = PRECIO_TXT.match(precio_txt)
        if not m:
            continue
        precio = int(m.group(1))
        if precio <= 0:
            continue
        salida[nombre] = precio
    return salida


def _precio_carpeta(carpeta: Path, precios_csv: dict[str, int]) -> int | None:
    """Precio de una carpeta: «precio.txt» dentro, o la entrada de precios.csv por nombre de carpeta."""
    txt = carpeta / "precio.txt"
    if txt.is_file():
        try:
            m = PRECIO_TXT.match(txt.read_text(encoding="utf-8-sig").strip())
            if m and int(m.group(1)) > 0:
                return int(m.group(1))
        except OSError:
            pass
    # precios.csv: por nombre exacto de carpeta o por su último segmento
    nombre = carpeta.name
    if nombre in precios_csv:
        return precios_csv[nombre]
    for k, v in precios_csv.items():
        if k.endswith("/" + nombre) or k == nombre:
            return v
    return None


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
    """Agrupa fotos combinando DOS formas en la MISMA corrida:

    - Formato clásico «prenda_<n>_<precio>»: mismo número = misma prenda, último número = precio.
    - Fotos que NO siguen ese formato: cada archivo es una prenda independiente. El precio común de la
      carpeta se toma de precio.txt / precios.csv; si no hay precio, la prenda queda con precio 0 para
      que la búsqueda de mercado lo proponga.

    Las claves clásicas usan el número y las imágenes finales, su contenido.
    """
    grupos: dict[str, dict] = {}
    sueltos: list[str] = []
    precios_csv = _leer_precios_csv(carpeta)
    for p in sorted(carpeta.rglob("*")):
        if not es_foto(p):
            continue
        datos = leer_nombre(_base(p))
        if datos:
            clave, precio = datos
        else:
            try:
                _, normalizada = _huellas_foto(p)
            except (OSError, ValueError):
                sueltos.append(p.name)
                continue
            clave = f"prenda_f{normalizada[:24]}"
            precio = _precio_carpeta(p.parent, precios_csv)
        g = grupos.setdefault(clave, {"precios": set(), "fotos": []})
        if precio:
            g["precios"].add(precio)
        # Varias vistas solo se conservan cuando el número clásico las identifica explícitamente.
        if datos or not g["fotos"]:
            g["fotos"].append(p)
    for g in grupos.values():
        g["fotos"].sort(key=_orden)
    # Primero los números clásicos, luego las imágenes nuevas en orden de archivo.
    def _clave_num(k: str) -> tuple:
        m = re.match(r"prenda_(\d+)$", k)
        return (0, int(m.group(1))) if m else (1, _orden(grupos[k]["fotos"][0]))
    orden = sorted(grupos, key=_clave_num)
    return {k: grupos[k] for k in orden}, sueltos


def _huellas_foto(ruta: Path) -> tuple[str, str]:
    info = ruta.stat()
    return _huellas_cache(ruta, info.st_size, info.st_mtime_ns)


@lru_cache(maxsize=512)
def _huellas_cache(ruta: Path, _tamano: int, _modificada_ns: int) -> tuple[str, str]:
    contenido = ruta.read_bytes()
    return hashlib.sha256(contenido).hexdigest(), hashlib.sha256(fotos_mod.normalizar(contenido)).hexdigest()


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


def _versiones(ruta: Path) -> list[Path]:
    """La foto y sus respaldos: si se retocó (p. ej. sin marca de agua), Drive aún tiene la original."""
    return [r for r in (ruta, *ruta.parent.glob(f"{ruta.name}.bak.*")) if r.is_file()]


def _indice_fotos() -> dict[str, dict]:
    """Reconoce imágenes importadas antes de usar claves basadas en contenido."""
    salida = {}
    prendas = sorted(almacen.todas(), key=lambda d: (d.get("estado") == "descartado", d.get("creado") or ""))
    for d in prendas:
        fotos = d.get("fotos") or []
        if len(fotos) != 1 or not str(d.get("origen") or "").startswith("drive:"):
            continue
        try:
            versiones = _versiones(almacen.carpeta(d["id"]) / fotos[0])
        except (KeyError, OSError, ValueError):
            continue
        for version in versiones:
            try:
                huellas = _huellas_foto(version)
            except (OSError, ValueError):
                continue
            for huella in huellas:
                salida.setdefault(huella[:24], d)
    return salida


def _identidad_importada(clave: str, grupos_existentes: dict, por_foto: dict) -> dict | None:
    actual = grupos_existentes.get(clave)
    if actual is None and clave.startswith("prenda_f"):
        # Las nuevas claves contienen un prefijo de la huella. Para buscar en el índice de
        # fichas antiguas usamos la misma longitud, sin alterar su origen ni su precio.
        actual = por_foto.get(clave.removeprefix("prenda_f"))
    return actual


def pendientes_drive(carpeta: Path) -> list[str]:
    """Claves nuevas o con fotos adicionales pendientes de importar desde Drive.

    Sirve para avisar en el Inventario «hay fotos nuevas en Drive, se están importando…».
    """
    try:
        grupos, _ = agrupar(carpeta)
    except OSError:
        return []
    ya = por_clave()
    por_foto = _indice_fotos() if any(k.startswith("prenda_f") and k not in ya for k in grupos) else {}
    pendientes = []
    for clave, grupo in grupos.items():
        actual = _identidad_importada(clave, ya, por_foto)
        if actual is None or len(actual.get("fotos") or []) < len(grupo.get("fotos") or []):
            pendientes.append(clave)
    return pendientes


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


def _fotos_faltantes(d: dict, fotos_drive: list[Path]) -> list[bytes]:
    """Devuelve solo las fotos de Drive que todavía no están en la prenda.

    Se comparan las imágenes normalizadas, no sus nombres: Google Drive puede
    cambiar el nombre de un archivo o entregar nombres internos distintos.
    """
    locales = set()
    try:
        carpeta = almacen.carpeta(d["id"])
        for nombre in d.get("fotos") or []:
            ruta = carpeta / nombre
            for version in _versiones(ruta):
                locales.add(hashlib.sha256(version.read_bytes()).hexdigest())
    except (KeyError, OSError):
        pass
    salida = []
    vistos = set(locales)
    for ruta in fotos_drive:
        try:
            contenido = fotos_mod.normalizar(ruta.read_bytes())
        except (OSError, ValueError):
            continue
        huella = hashlib.sha256(contenido).hexdigest()
        if huella in vistos:
            continue
        vistos.add(huella)
        salida.append(contenido)
    return salida


def sincronizar_fotos(previa: dict, fotos_drive: list[Path]) -> tuple[dict, int]:
    """Añade a una prenda existente las fotos nuevas que llegaron desde Drive."""
    nuevos = _fotos_faltantes(previa, fotos_drive)
    if not nuevos:
        return previa, 0
    actualizada = almacen.agregar_fotos(previa["id"], [("", b) for b in nuevos])
    return actualizada, len(nuevos)


def importar(carpeta: Path, solo_ver: bool = False, descripciones: dict[str, str] | None = None,
             a_cola: bool = False) -> int:
    """Importa borradores pendientes de aprobación. Se conserva a_cola por compatibilidad."""
    cfg = almacen.config()
    grupos, sueltos = agrupar(carpeta)
    existentes = por_clave()
    por_foto = _indice_fotos() if any(k.startswith("prenda_f") and k not in existentes for k in grupos) else {}
    descripciones = descripciones or {}
    if sueltos:
        print(f"Se saltan {len(sueltos)} foto(s) que no se pudieron leer: {', '.join(sueltos[:8])}")
    if not grupos:
        print("No encontré imágenes para importar.")
        return 0
    creadas = 0
    for clave, g in grupos.items():
        if len(g["precios"]) > 1:
            print(f"✗ {clave}: tiene precios distintos {sorted(g['precios'])}; corrige los nombres o el precio.txt. Se salta.")
            continue
        # Precio: el del nombre/carpeta, o 0 si no viene (modo por carpeta sin precio.txt/precios.csv).
        precio = g["precios"].pop() if g["precios"] else 0
        sin_precio = precio <= 0
        # No recortar las fotos de Drive: el inventario conserva todas las
        # vistas. El publicador ya limita las que envía a cada marketplace.
        fotos = list(g["fotos"])
        origen = f"drive:{clave}_{precio}"
        previa = _identidad_importada(clave, existentes, por_foto)
        if previa:
            if clave.startswith("prenda_f") and clave not in existentes:
                print(f"= {clave}: la imagen ya pertenece a {previa.get('codigo_prenda') or previa['id']}.")
                continue
            if not solo_ver and not clave.startswith("prenda_f"):
                previa, agregadas = sincronizar_fotos(previa, fotos)
                if agregadas:
                    print(f"+ {clave}: se agregaron {agregadas} foto(s) nuevas de Drive; ahora tiene {len(previa.get('fotos') or [])}.")
            # Se compara con el último precio leído de Drive, no con la ficha: si cambiaste el precio en el
            # Inventario, ese manda hasta que vuelvas a renombrar la foto en Drive.
            antes = precio_drive(previa)
            if sin_precio:
                print(f"= {clave}: ya estaba importada (precio sin definir); se salta.")
            elif antes == precio:
                print(f"= {clave}: ya estaba importada, se salta.")
            elif solo_ver:
                print(f"$ {clave}: el precio cambiaría de S/ {antes} a S/ {precio}.")
            else:
                cambiar_precio(previa, precio, clave)
                print(f"$ {clave}: precio S/ {antes} → S/ {precio}"
                      + (" (se actualiza en Marketplace)" if previa.get("estado") == "publicado" else ""))
            continue
        print(f"• {clave}: S/ {precio if not sin_precio else '?'}, {len(fotos)} foto(s) → {', '.join(p.name for p in fotos[:12])}{' …' if len(fotos) > 12 else ''}")
        if solo_ver:
            continue
        listas = [(f"{i:02d}.jpg", fotos_mod.normalizar(p.read_bytes())) for i, p in enumerate(fotos, 1)]
        leido = _texto_ocr(fotos)
        texto = combinar(descripciones.get(clave) or _texto_ia([c for _, c in listas], cfg), leido) or "Prenda"
        if sin_precio:
            # Sin precio no se inventa una cifra: queda «Prenda» y se completa a mano en el Inventario.
            texto = f"{texto.rstrip('. ')}. Precio por definir."
        else:
            texto = f"{texto.rstrip('. ')}, a {precio} soles"
        f = fichas.generar(texto, cfg, semilla=clave)
        f.pop("datos", None)
        faltan = f.pop("faltan", [])
        f["precio"] = precio  # el nombre del archivo / precio.txt manda
        fichas.con_fecha_carga(f)  # añade «📅 Fecha de carga» a la descripción que se publica (o 0 si no vino)
        if sin_precio:
            faltan = list(dict.fromkeys([*faltan, "precio"]))
        d = almacen.crear(texto, f, listas, ["portada"] + [""] * (len(listas) - 1))
        # Si NO vino precio (carpeta sin precio.txt/precios.csv), NO marcamos manual: para que la búsqueda
        # de precio de mercado (internet) lo proponga. Si sí vino, es dato del usuario: manual y manda.
        almacen.actualizar(d["id"], lambda x: x.update(
            origen=origen, texto_foto=leido, precio_manual=not sin_precio,
            detalle=("Falta: " + ", ".join(faltan) + ".") if faltan else "por aprobar"))
        nota = "  (precio por definir)" if sin_precio else ""
        print(f"   → por aprobar {d['id']}: {f['titulo']}" + (f"  (falta {', '.join(faltan)})" if faltan else "") + nota)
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
