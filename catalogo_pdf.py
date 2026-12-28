"""Genera el catálogo imprimible de las prendas disponibles."""
from __future__ import annotations

import re
from datetime import date
from io import BytesIO
from itertools import groupby
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

import almacen
import catalogo


PAGINA = (1240, 1754)
FOTO = (336, 448)
FOTO_PORTADA = (210, 280)
POR_PAGINA = 6
# Tope de cada grupo; las prendas sin precio van al final.
GRUPOS = (("Hasta S/ 60", 60), ("De S/ 61 a S/ 85", 85), ("De S/ 86 a más", float("inf")))
TINTA = "#1f1a1c"
GRIS = "#6b6266"
GRANATE = "#b4233d"
LINEA = "#ddd5c8"
UI = Path(__file__).resolve().parent / "ui"
ARCHIVO = UI / "fuentes" / "Archivo.ttf"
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
    if abs((foto.width / foto.height) / (3 / 4) - 1) > .12:
        fondo = foto.resize((1, 1), box=(0, 0, 12, 12)).getpixel((0, 0))  # el color de la esquina disimula el relleno
        return ImageOps.pad(foto, medida, Image.Resampling.LANCZOS, color=fondo)
    return ImageOps.fit(foto, medida, Image.Resampling.LANCZOS)


def _grupo(precio) -> str:
    if precio is None:
        return "Consulta el precio"
    return next(nombre for nombre, tope in GRUPOS if precio <= tope)


def _cuantas(cantidad: int) -> str:
    return f"{cantidad} {'prenda' if cantidad == 1 else 'prendas'}"


def _tarjeta(lienzo: Image.Image, foto: Image.Image, datos: dict, indice: int, fuentes: dict) -> None:
    x = 88 + (indice % 3) * 364
    y = 170 + (indice // 3) * 730
    lienzo.paste(foto, (x, y))
    dibujo = ImageDraw.Draw(lienzo)
    y += FOTO[1]
    if datos["precio"] is not None:
        monto, precio = f"S/ {datos['precio']:,}", fuentes["precio"]
        dibujo.rectangle((x, y, x + int(precio.getlength(monto)) + 36, y + 68), fill=GRANATE)
        dibujo.text((x + 18, y + 34), monto, "white", font=precio, anchor="lm")
    y += 84
    # La talla y el número ya van en la línea de abajo.
    nombre = re.sub(r" · (talla [^·]+|\d{3})(?= ·|$)", "", " ".join((datos["titulo"] or "").split()), flags=re.I)
    for linea in _titulo(nombre.strip() or "Prenda", fuentes["titulo"], FOTO[0]):
        dibujo.text((x, y), linea, TINTA, font=fuentes["titulo"], anchor="lt")
        y += 30
    talla = f"Talla {datos['talla']}" if datos["talla"] else "Consulta la talla"
    detalle = " · ".join(filter(None, (datos["codigo"], talla)))
    dibujo.text((x, y + 4), _recortar(detalle, fuentes["meta"], FOTO[0]), GRIS, font=fuentes["meta"], anchor="lt")


def _logo(pagina: Image.Image) -> None:
    with Image.open(UI / "icon-180.png") as icono:
        logo = icono.convert("RGB").crop((17, 17, 163, 163)).resize((140, 140), Image.Resampling.LANCZOS)
    mascara = Image.new("L", (560, 560))
    ImageDraw.Draw(mascara).ellipse((4, 4, 555, 555), fill=255)
    pagina.paste(logo, (88, 88), mascara.resize((140, 140), Image.Resampling.LANCZOS))


def _portada(pagina: Image.Image, marca: str, contacto: str, grupos: list, desde, nuevas: bool) -> None:
    dibujo = ImageDraw.Draw(pagina)
    ancho = PAGINA[0] - 176
    dibujo.rectangle((0, 0, PAGINA[0], 560), fill=GRANATE)
    _logo(pagina)
    titulo, grande = marca or "Catálogo", _fuente(130, 800)
    if grande.getlength(titulo) > ancho:
        grande = _fuente(max(52, int(130 * ancho / grande.getlength(titulo))), 800)
    dibujo.text((88, 280), _recortar(titulo, grande, ancho), "white", font=grande, anchor="lt")
    subtitulo = ("Prendas nuevas" if nuevas else "Prendas") + (f" desde S/ {desde:,}" if desde is not None else "")
    dibujo.text((88, 440), subtitulo, "white", font=_fuente(52, 500), anchor="lt")
    paso = min(330, 980 // len(grupos))
    numero = 2
    for i, (nombre, prendas) in enumerate(grupos):
        y = 640 + i * paso
        with _encajar(prendas[0][1], (FOTO_PORTADA[0] * (paso - 50) // 280, paso - 50)) as muestra:
            pagina.paste(muestra, (88, y))
        dibujo.text((340, y + 60), nombre, TINTA, font=_fuente(68, 700), anchor="lt")
        dibujo.text((340, y + 154), f"{_cuantas(len(prendas))} · página {numero}", GRIS, font=_fuente(34, 500), anchor="lt")
        numero += -(-len(prendas) // POR_PAGINA)
    hoy = date.today()
    pie = " · ".join(filter(None, (contacto, f"{MESES[hoy.month - 1].capitalize()} {hoy.year}")))
    dibujo.text((88, 1660), _recortar(pie, _fuente(32, 600), ancho), GRIS, font=_fuente(32, 600), anchor="lt")


def _interior(pagina: Image.Image, marca: str, contacto: str, grupo: str, numero: int, total: int) -> None:
    dibujo = ImageDraw.Draw(pagina)
    meta, firma = _fuente(24, 500), _fuente(28, 700)
    dibujo.text((88, 64), grupo, GRANATE, font=_fuente(58, 800), anchor="lt")
    dibujo.text((1152, 84), _recortar(marca, firma, 440), GRIS, font=firma, anchor="rt")
    dibujo.line((88, 1676, 1152, 1676), fill=LINEA, width=2)
    pie = "  ·  ".join(filter(None, (contacto, "Pide por el número de prenda")))
    dibujo.text((88, 1694), _recortar(pie, meta, 900), GRIS, font=meta, anchor="lt")
    dibujo.text((1152, 1694), f"{numero} / {total}", GRIS, font=meta, anchor="rt")


def generar(prendas, marca, contacto="") -> tuple[bytes, int]:
    """PDF ordenado por precio: portada con índice y una sección por grupo. Devuelve también cuántas no tenían foto."""
    listas = []
    omitidas = 0
    for prenda in prendas:
        foto = _foto(prenda["id"])
        if foto is None:
            omitidas += 1
            continue
        with foto:  # se guarda ya reducida: con muchas prendas, las originales llenarían la memoria
            listas.append((catalogo.tarjeta(prenda), _encajar(foto, FOTO)))
    if not listas:
        raise ValueError("No hay prendas con foto para el catálogo.")
    listas.sort(key=lambda x: float("inf") if x[0]["precio"] is None else x[0]["precio"])
    grupos = [(nombre, list(xs)) for nombre, xs in groupby(listas, key=lambda x: _grupo(x[0]["precio"]))]
    hojas = [(nombre, xs[i:i + POR_PAGINA]) for nombre, xs in grupos for i in range(0, len(xs), POR_PAGINA)]

    fuentes = {"precio": _fuente(46, 800), "titulo": _fuente(25, 600), "meta": _fuente(24, 500)}
    paginas = [Image.new("RGB", PAGINA, "white") for _ in range(len(hojas) + 1)]
    _portada(paginas[0], marca, contacto, grupos, listas[0][0]["precio"],
             all(datos["condicion"] == "Nuevo" for datos, _ in listas))
    for numero, (nombre, xs) in enumerate(hojas, 2):
        for indice, (datos, foto) in enumerate(xs):
            _tarjeta(paginas[numero - 1], foto, datos, indice, fuentes)
        _interior(paginas[numero - 1], marca, contacto, nombre, numero, len(paginas))
    with BytesIO() as pdf:
        paginas[0].save(pdf, "PDF", save_all=True, append_images=paginas[1:],
                        resolution=150, quality=88, title=f"Catálogo {marca}", author=marca)
        return pdf.getvalue(), omitidas


def actual(ids: set[str] | None = None) -> tuple[bytes, int, str]:
    """El catálogo de hoy con la marca y el WhatsApp de Ajustes: (pdf, prendas sin foto, nombre del archivo)."""
    prendas = [d for d in almacen.todas() if catalogo.vendible(d) and (ids is None or d["id"] in ids)]
    cfg = almacen.config()
    marca = str(cfg.get("marca") or "").strip()
    whatsapp = str((cfg.get("vendedor") or {}).get("whatsapp") or "").strip()
    pdf, omitidas = generar(prendas, marca, f"WhatsApp {whatsapp}" if whatsapp else "")
    marca_archivo = re.sub(r"[^a-z0-9]", "", marca.lower())
    return pdf, omitidas, f"catalogo-{marca_archivo}.pdf" if marca_archivo else "catalogo.pdf"
