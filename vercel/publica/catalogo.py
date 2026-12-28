"""Datos de las prendas que se muestran en Vender."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import almacen
import precios
from ficha import RE_TALLA_LETRA, _encontrar_prenda, _sin_tildes, _tallas


_TALLA = rf"(?:única|unica|estándar|estandar|standard|{RE_TALLA_LETRA.pattern}|\d{{1,2}})\b"
_MENCION_TALLA = re.compile(
    rf"\b(?:tallas?|etiqueta)\s*:?\s*({_TALLA}(?:(?:\s*(?:[,/–-]|\ba(?:l)?\b|\bhasta\b|\by\b)\s*|\s+){_TALLA})*)",
    re.I,
)
_MONTO = r"\d+(?:[ .,]\d+)*"
PRECIO_EN_TEXTO = re.compile(rf"\bS\s*/(?:\s*\.?\s*{_MONTO})?|{_MONTO}\s*soles\b|\bsoles\s*:?\s*{_MONTO}", re.I)


def vendible(d: dict) -> bool:
    f = d.get("ficha") or {}
    precio = f.get("precio")
    if type(precio) is not int or precio <= 0:
        return False
    estado = d.get("estado")
    if estado == "publicado":
        return True
    if estado not in ("en_cola", "publicando", "error") or not d.get("aprobado"):
        return False
    huella = almacen.huella_ficha(f)
    dispositivos = set()
    for item in d.get("aprobaciones") or []:
        if not isinstance(item, dict) or item.get("huella") != huella:
            return False
        dispositivo = str(item.get("dispositivo_id") or "").strip()
        if not dispositivo or dispositivo in dispositivos:
            return False
        dispositivos.add(dispositivo)
    return len(dispositivos) >= almacen.APROBACIONES_REQUERIDAS


def vendida_reciente(d: dict) -> bool:
    if d.get("estado") not in ("por_quitar", "vendido"):
        return False
    try:
        vendido = datetime.fromisoformat(d.get("vendido"))
    except (TypeError, ValueError):
        return False
    ahora = datetime.now(vendido.tzinfo)
    return ahora - timedelta(hours=24) <= vendido <= ahora


def talla(d: dict) -> str:
    f = d.get("ficha") or {}
    for texto in (f.get("titulo"), f.get("descripcion")):
        m = _MENCION_TALLA.search(texto or "")
        if m:
            texto_talla = "talla " + m.group(1)
            tallas = _tallas(texto_talla, _sin_tildes(texto_talla.lower()))
            if tallas:
                return ", ".join(tallas)
    return ""


def _sin_numero(titulo: str) -> str:
    """«Vestido Zara · 071» → «Vestido Zara»: el número es del inventario, no del título."""
    return re.sub(r"\s*·\s*\d{3}(?=\s*(?:·|$))", "", titulo or "")


def partes_speech(d: dict) -> dict:
    if d.get("speech"):
        return d["speech"]
    f = d.get("ficha") or {}
    titulo = re.sub(r"\s*·?\s*" + _MENCION_TALLA.pattern, " ", _sin_numero(f.get("titulo")), flags=re.I).strip(" ·,.-")
    titulo = " ".join(PRECIO_EN_TEXTO.sub("", titulo).split()).strip(" ·,.-") or "prenda"
    _, _, femenina = _encontrar_prenda(_sin_tildes(titulo.lower()))
    articulo = "esta" if femenina else "este"
    gancho = f"Mira {articulo} {titulo[0].lower() + titulo[1:]}"
    medida = talla(d)
    if medida:
        gancho += f", talla {medida}"
    beneficio = {
        "Nuevo": "Está sin usar.",
        "Usado - Como nuevo": "Está como nueva." if femenina else "Está como nuevo.",
        "Usado - Buen estado": "Es de segunda y está en buen estado.",
        "Usado - Aceptable": "Es de segunda y está en estado aceptable.",
    }.get(f.get("estado"), "")
    return {"gancho": gancho + ".", "beneficio": beneficio, "pregunta": "¿Te la separo?" if femenina else "¿Te lo separo?"}


def speech(d: dict) -> str:
    partes = partes_speech(d)
    precio = (d.get("ficha") or {}).get("precio")
    return " ".join(filter(None, (partes["gancho"], partes["beneficio"],
                                  f"Te queda en S/ {precio}." if type(precio) is int and precio > 0 else "",
                                  partes["pregunta"])))


def limpiar_speech(valor) -> dict:
    if not isinstance(valor, dict) or set(valor) != {"gancho", "beneficio", "pregunta"}:
        raise ValueError("Escribe el gancho, el beneficio y la pregunta del speech.")
    partes = {}
    for campo, limite in (("gancho", 220), ("beneficio", 220), ("pregunta", 120)):
        if not isinstance(valor[campo], str):
            raise ValueError("Las partes del speech deben ser texto.")
        texto = " ".join(valor[campo].split())
        if PRECIO_EN_TEXTO.search(texto):
            raise ValueError("No escribas el precio en el speech: se agrega solo.")
        if len(texto) > limite:
            raise ValueError(f"El campo {campo} admite hasta {limite} caracteres.")
        if not texto and campo != "beneficio":
            raise ValueError("Escribe el gancho y la pregunta del speech.")
        partes[campo] = texto
    return partes


def tarjeta(d: dict) -> dict:
    pid = d["id"]
    f = d.get("ficha") or {}
    numero = d.get("numero_prenda")
    estado = d.get("estado")
    return {
        "id": pid,
        "codigo": d.get("codigo_prenda") or (f"Prenda {int(numero):03d}" if str(numero).isdigit() else ""),
        "titulo": _sin_numero(f.get("titulo")),
        "precio": f.get("precio"),
        "talla": talla(d),
        "tipo": precios.tipo_de(d),
        "condicion": f.get("estado", ""),
        "fotos": [f"/foto/{pid}/{nombre}" for nombre in d.get("fotos") or []],
        "speech": speech(d),
        "estado": "vendida" if estado in ("por_quitar", "vendido") else "disponible",
        "publicada": estado in ("publicado", "por_quitar"),
    }
