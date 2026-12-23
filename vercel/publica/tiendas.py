"""Precio NUEVO en tiendas de Perú (hoy: Falabella), para no vender por debajo de lo que vale.

Marketplace dice lo que se paga por ropa casi siempre USADA; la tienda dice cuánto cuesta NUEVA.
Con las dos, una prenda nueva no se propone por debajo de config «piso_tienda» (50 % por defecto)
del precio en tienda. Solo se manda la búsqueda «prenda marca» (sin datos del vendedor).
Zara, Mango, H&M… no se venden en Falabella: para esas marcas no hay precio de tienda.

    >>> _precio([{"price": ["129"]}, {"price": ["245"]}])
    129
    >>> _precio([{"price": ["1,299.90"]}])
    1300
"""

from __future__ import annotations

import json
import re
import statistics
import urllib.parse
import urllib.request

from ficha import _sin_tildes

FALABELLA = "https://www.falabella.com.pe/falabella-pe/search?Ntt={q}"
AGENTE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
MIN_TIENDA = 3
_NINOS_PACKS = re.compile(r"\b(nin[oa]s?|bebes?|infantil(?:es)?|junior|kids|packs?|lotes?|paquetes?|\d+ anos)\b")


class ErrorTienda(RuntimeError):
    pass


def _num(s: str) -> float:
    s = str(s).strip().replace(" ", "")
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", s):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    return float(s)


def _precio(prices: list[dict]) -> int:
    """El precio al que se vende hoy (el más bajo de la lista: oferta si hay)."""
    valores = []
    for p in prices or []:
        for v in p.get("price") or []:
            try:
                valores.append(_num(v))
            except ValueError:
                pass
    return int(round(min(valores))) if valores else 0


def buscar_falabella(consulta: str, timeout: int = 20) -> list[dict]:
    """[{titulo, marca, precio, url}] de la búsqueda de Falabella Perú."""
    url = FALABELLA.format(q=urllib.parse.quote_plus(consulta))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept-Language": "es-PE"})
        html = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")
        datos = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S).group(1))
        resultados = datos["props"]["pageProps"].get("results") or []
    except Exception as exc:  # noqa: BLE001 - red, bloqueo o cambio de página: sin precio de tienda
        raise ErrorTienda(f"Falabella no respondió ({type(exc).__name__}).") from exc
    salida = []
    for r in resultados:
        precio = _precio(r.get("prices") or [])
        if precio <= 0:
            continue
        salida.append({"titulo": str(r.get("displayName") or "")[:120], "marca": str(r.get("brand") or ""),
                       "precio": precio, "url": str(r.get("url") or "")})
    return salida


def calcular(resultados: list[dict], palabra: str, marca: str) -> dict:
    """Precio nuevo en tienda de esa prenda y marca: {"n", "mediana", "min", "max", "muestras", "tienda"}. n=0 si no hay."""
    plano = lambda s: re.sub(r"[^a-z0-9]", "", _sin_tildes((s or "").lower()))  # noqa: E731
    raiz = palabra[:-1] if len(palabra) > 4 else palabra
    usadas = []
    for r in resultados:
        titulo = _sin_tildes(r["titulo"].lower())
        if marca and plano(marca) in plano(r["marca"]) and raiz in titulo and not _NINOS_PACKS.search(titulo):
            usadas.append(r)
    if len(usadas) < MIN_TIENDA:
        return {"n": len(usadas), "mediana": 0, "min": 0, "max": 0, "muestras": usadas[:5], "tienda": "Falabella"}
    usadas.sort(key=lambda r: r["precio"])
    med = statistics.median(r["precio"] for r in usadas)
    paso = max(1, len(usadas) // 5)
    return {"n": len(usadas), "mediana": med, "min": usadas[0]["precio"], "max": usadas[-1]["precio"],
            "muestras": usadas[::paso][:5], "tienda": "Falabella"}
