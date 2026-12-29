"""Prepara las fotos antes de subirlas a Marketplace.

Con Pillow (recomendado): endereza la foto según el EXIF del celular, la achica a
2048 px por lado y la vuelve a guardar como JPEG sin NINGUNA metadata (ni GPS, ni
marcas de IA de ChatGPT/Gemini). Sin Pillow usa limpiar_metadata.py, que quita la
metadata pero no puede enderezar.
"""

from __future__ import annotations

import hashlib
import io
import tempfile
from pathlib import Path

from limpiar_metadata import limpiar, tiene_marcas_ia

LADO_MAX = 2048
CARPETA = Path(tempfile.gettempdir()) / "auto_marketplace_limpios"

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover - depende de la instalación
    Image = None


def es_imagen(contenido: bytes) -> bool:
    return contenido.startswith(b"\xff\xd8\xff") or contenido.startswith(b"\x89PNG\r\n\x1a\n")


def normalizar(contenido: bytes) -> bytes:
    """Bytes JPEG enderezados y sin metadata (o los mismos bytes si no hay Pillow)."""
    if Image is None:
        return contenido
    with Image.open(io.BytesIO(contenido)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            fondo = Image.new("RGB", im.size, (255, 255, 255))
            fondo.paste(im, mask=im.split()[-1])
            im = fondo
        else:
            im = im.convert("RGB")
        im.thumbnail((LADO_MAX, LADO_MAX))
        salida = io.BytesIO()
        im.save(salida, "JPEG", quality=88, optimize=True)  # sin exif= : no se copia metadata
        return salida.getvalue()


def miniatura(contenido: bytes) -> bytes:
    """WebP liviano (600x800 como máximo) para las tarjetas de la tienda."""
    with Image.open(io.BytesIO(contenido)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((600, 800))
        salida = io.BytesIO()
        im.save(salida, "WEBP", quality=84)
        return salida.getvalue()


def lista_para_subir(ruta: Path) -> Path:
    """Copia limpia en la carpeta temporal (el original no se toca)."""
    datos = ruta.read_bytes()
    if Image is None:
        return limpiar(ruta)
    CARPETA.mkdir(parents=True, exist_ok=True)
    destino = CARPETA / f"{ruta.stem}_{hashlib.sha1(datos).hexdigest()[:10]}.jpg"
    if not destino.exists():
        destino.write_bytes(normalizar(datos))
    if tiene_marcas_ia(destino):
        destino.unlink(missing_ok=True)
        raise RuntimeError(f"{ruta.name} sigue con marcas de IA; no se sube")
    return destino
