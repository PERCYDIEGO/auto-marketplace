"""Genera el catálogo imprimible de las prendas disponibles."""
from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

import almacen
import catalogo


PAGINA = (1240, 1754)
FOTO = (480, 640)
FOTO_PORTADA = (512, 683)
TINTA = "#1f1a1c"
GRIS = "#6b6266"
GRANATE = "#b4233d"
TINTE = "#f6f1f2"
ARCHIVO = Path(__file__).resolve().parent / "ui" / "fuentes" / "Archivo.ttf"
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")


def _fuente(tamano: int, peso: int) -> ImageFont.FreeTypeFont:
    fuente = ImageFont.truetype(ARCHIVO, tamano)
    fuente.set_variation_by_axes([
        peso if eje["name"] == b"Weight" else eje["default"]
        for eje in fuente.get_variation_axes()
    ])
    return fuente


def _foto(pid: str) -> Image.Image | None:
    for ruta in almacen.fotos(pid):
        try:
            with Image.open(ruta) as original:
                if min(original.size) < 300:
                    continue
                with ImageOps.exif_transpose(original) as orientada:
                    return orientada.convert("RGB")
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    return None


def _recortar(texto: str, fuente: ImageFont.FreeTypeFont, ancho: int) -> str:
    if fuente.getlength(texto) <= ancho:
        return texto
    while texto and fuente.getlength(texto.rstrip() + "…") > ancho:
        texto = texto[:-1]
    return texto.rstrip() + "…"


def _titulo(texto: str, fuente: ImageFont.FreeTypeFont, ancho: int) -> list[str]:
    if fuente.getlength(texto) <= ancho:
        return [texto]
    corte = 1
    while fuente.getlength(texto[:corte + 1]) <= ancho:
        corte += 1
    espacio = texto.rfind(" ", 0, corte + 1)
    corte = espacio if espacio > 0 else corte
    return [texto[:corte], _recortar(texto[corte:].lstrip(), fuente, ancho)]


def _encajar(foto: Image.Image, medida: tuple[int, int]) -> Image.Image:
    if abs((foto.width / foto.height) / (3 / 4) - 1) > .1:
        return ImageOps.pad(foto, medida, Image.Resampling.LANCZOS, color=TINTE)
    return ImageOps.fit(foto, medida, Image.Resampling.LANCZOS)


def _tarjeta(lienzo: Image.Image, foto: Image.Image, datos: dict, indice: int,
             fuentes: dict) -> None:
    x = 112 + (indice % 2) * 536
    y = 92 + (indice // 2) * 812
    with _encajar(foto, FOTO) as imagen:
        lienzo.paste(imagen, (x, y))

    dibujo = ImageDraw.Draw(lienzo)
    meta, titulo, precio = fuentes["meta"], fuentes["titulo"], fuentes["precio"]
    monto = f"S/ {datos['precio']:,}" if datos["precio"] is not None else ""
    dibujo.text((x, y + 656), _recortar(monto, precio, FOTO[0]), GRANATE, font=precio, anchor="lt")
    nombre = " ".join((datos["titulo"] or "").split())
    if datos["talla"]:
        nombre = re.sub(r" · talla [^·]+$", "", nombre, flags=re.I)
    lineas = _titulo(nombre or "Prenda", titulo, FOTO[0])
    for linea, texto in enumerate(lineas):
        dibujo.text((x, y + 704 + linea * 29), texto, TINTA, font=titulo, anchor="lt")
    talla = f"Talla {datos['talla']}" if datos["talla"] else ""
    detalle = " · ".join(filter(None, (datos["codigo"], talla, datos["condicion"])))
    dibujo.text((x, y + 708 + len(lineas) * 29), _recortar(detalle, meta, FOTO[0]), GRIS, font=meta, anchor="lt")


def _portada(pagina: Image.Image, marca: str, contacto: str, cantidad: int, nuevas: bool) -> None:
    dibujo = ImageDraw.Draw(pagina)
    ancho = PAGINA[0] - 176
    grande = _fuente(170, 700)
    titulo = marca or "Catálogo"
    if grande.getlength(titulo) > ancho:
        grande = _fuente(max(52, int(170 * ancho / grande.getlength(titulo))), 700)
    dibujo.text((88, 250), _recortar(titulo, grande, ancho), "white", font=grande, anchor="lt")
    subtitulo = ("Catálogo " if marca else "") + ("de prendas nuevas" if nuevas else "de prendas")
    dibujo.text((88, 470), subtitulo, "white", font=_fuente(43, 500), anchor="lt")
    hoy = date.today()
    prendas = "prenda" if cantidad == 1 else "prendas"
    rotulo = f"{MESES[hoy.month - 1]} de {hoy.year} · {cantidad} {prendas}"
    texto = _fuente(30, 400)
    dibujo.text((88, 552), rotulo, "white", font=texto, anchor="lt")
    if contacto:
        dibujo.text((88, 618), _recortar(contacto, texto, ancho), "white", font=texto, anchor="lt")


def _interior(pagina: Image.Image, marca: str, contacto: str, numero: int, total: int,
              fuentes: dict) -> None:
    dibujo = ImageDraw.Draw(pagina)
    meta, titulo = fuentes["meta"], fuentes["titulo"]
    dibujo.text((112, 44), _recortar(marca, titulo, 850), GRANATE, font=titulo, anchor="lt")
    dibujo.text((1128, 44), "Catálogo", GRIS, font=meta, anchor="rt")
    dibujo.line((112, 74, 1128, 74), fill=TINTE, width=3)
    dibujo.line((112, 1704, 1128, 1704), fill=TINTE, width=3)
    if contacto:
        dibujo.text((112, 1717), _recortar(contacto, meta, 850), GRIS, font=meta, anchor="lt")
    dibujo.text((1128, 1717), f"{numero} / {total}", GRIS, font=meta, anchor="rt")


def generar(prendas, marca, contacto="") -> tuple[bytes, int]:
    paginas = []
    cantidad = omitidas = 0
    nuevas = True
    fuentes = {"precio": _fuente(41, 700), "titulo": _fuente(24, 700), "meta": _fuente(20, 400)}
    try:
        for prenda in prendas:
            foto = _foto(prenda["id"])
            if foto is None:
                omitidas += 1
                continue
            with foto:
                datos = catalogo.tarjeta(prenda)
                nuevas = nuevas and datos["condicion"] == "Nuevo"
                if not paginas:
                    paginas.append(Image.new("RGB", PAGINA, GRANATE))
                if cantidad < 2:
                    with _encajar(foto, FOTO_PORTADA) as muestra:
                        paginas[0].paste(muestra, (88 + cantidad * 552, 940))
                indice = cantidad % 4
                if indice == 0:
                    paginas.append(Image.new("RGB", PAGINA, "white"))
                _tarjeta(paginas[-1], foto, datos, indice, fuentes)
                cantidad += 1

        if not cantidad:
            raise ValueError("No hay prendas con foto para el catálogo.")
        _portada(paginas[0], marca, contacto, cantidad, nuevas)
        for numero, pagina in enumerate(paginas[1:], 2):
            _interior(pagina, marca, contacto, numero, len(paginas), fuentes)
        with BytesIO() as pdf:
            paginas[0].save(pdf, "PDF", save_all=True, append_images=paginas[1:],
                            resolution=150, quality=85, title=f"Catálogo {marca}", author=marca)
            return pdf.getvalue(), omitidas
    finally:
        for pagina in paginas:
            pagina.close()
