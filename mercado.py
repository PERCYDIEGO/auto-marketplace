"""Precio de mercado: lo que cobran en Facebook Marketplace (Lima) por prendas parecidas.

El bot busca «<tipo> <marca>» (ej. «vestido zara») en Marketplace Lima, lee los precios de los
resultados que de verdad son ese tipo de prenda, quita los extremos y toma la mediana.
Se propone esa mediana MENOS el descuento de config.json («descuento_mercado», 10 % por defecto)
para vender más rápido que la competencia. Solo PROPONE: el precio lo apruebas tú en el Inventario.

    >>> leer_precio("S/ 1,200\\nCasaca North Face")
    1200
    >>> calcular([{"titulo": "Vestido Zara", "precio": p, "url": ""} for p in (60, 80, 100, 90, 900)],
    ...          "Vestido", "zara", 10)["precio"]
    75
"""

from __future__ import annotations

import re
import statistics
from urllib.parse import quote

from ficha import _sin_tildes

BUSCAR = "https://www.facebook.com/marketplace/lima/search/?query={q}&exact=false"
MIN_MUESTRAS = 3        # con menos, la mediana no dice nada
MIN_NUEVAS = 5
VIGENCIA_DIAS = 7       # una búsqueda vale una semana: los precios no cambian tan rápido
_PRECIO = re.compile(r"(?:S/\.?|\bPEN(?![a-z]))\s*(\d{1,3}(?:[ .,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)", re.I)
# Anuncio de prenda nueva / de segunda mano, según lo que dice su título.
_NUEVA = re.compile(r"\b(nuev[oa]s?|con etiqueta|etiquetad[oa]|sin uso|sin estrenar|para estrenar|a estrenar)\b")
_USADA = re.compile(r"\b(usad[oa]s?|poco uso|un uso|segunda mano|semi ?nuev[oa]|seminuev[oa])\b")
# Anuncios que no sirven para comparar el precio de UNA prenda de adulto.
_RUIDO = re.compile(r"\b(lote|pack|paquete|por mayor|docena|busco|alquil\w*|alquiler|nin[ao]s?|bebe|\d+ anos)\b")
# Otras prendas: si el título dice «blazer vestido», no es un vestido.
_OTRAS = ["blazer", "falda", "casaca", "chompa", "polo", "blusa", "pantalon", "short", "jean", "abrigo",
          "chaleco", "polera", "camisa", "enterizo", "mono", "cardigan", "body", "vestido", "conjunto", "top",
          "legging", "jogger"]
_CONECTORES = {"a", "al", "con", "de", "del", "el", "en", "la", "las", "los", "o", "para", "por", "sin", "un", "una", "y"}


def leer_precio(texto: str) -> int:
    """Primer precio en soles de la tarjeta de un resultado (0 si no hay o es gratis).
    Si la tarjeta muestra precio rebajado y anterior («S/ 80 S/ 100»), vale el primero.

    >>> [leer_precio(t) for t in ("S/ 1,200.50", "S/ 1.200,50", "PEN 1 200", "S/. 45.90", "Casaca Open 2")]
    [1200, 1200, 1200, 46, 0]
    """
    m = _PRECIO.search(texto or "")
    if not m:
        return 0
    num = m.group(1)
    dec = ""
    d = re.search(r"[.,](\d{1,2})$", num)
    if d and not re.fullmatch(r"\d{1,3}([ .,]\d{3})+", num):  # «45.90» / «1,200.50»: el último separador es decimal
        num, dec = num[:d.start()], d.group(1)
    entero = re.sub(r"[ .,]", "", num)
    try:
        return int(round(float(f"{entero}.{dec or 0}")))
    except ValueError:
        return 0


def _plano(texto: str) -> str:
    """Para comparar marcas sin que importen espacios ni signos: «Pull & Bear» = «pull&bear», «Levi's» = «levis»."""
    return re.sub(r"[^a-z0-9]", "", _sin_tildes((texto or "").lower()))


def es_nueva(d: dict) -> bool:
    f = d.get("ficha") or {}
    return (f.get("estado") or "Nuevo") == "Nuevo"


def _dice_nueva(muestra: dict) -> bool:
    titulo = _sin_tildes(str(muestra.get("titulo") or "").lower())
    return bool(_NUEVA.search(titulo) and not _USADA.search(titulo))


def cuantas_nuevas(d: dict) -> int:
    return sum(_dice_nueva(m) for m in (d.get("mercado") or {}).get("muestras") or [])


def fija_precio(d: dict) -> bool:
    m = d.get("mercado") or {}
    return bool(int(m.get("precio") or 0) > 0 and m.get("consulta") == consulta_de(d)
                and (not es_nueva(d) or (m.get("solo_nuevas") and int(m.get("n") or 0) >= MIN_NUEVAS)))


def descuento() -> float:
    """El % que se resta al precio de mercado (config «descuento_mercado»), entre 0 y 50; 10 si está mal escrito."""
    import almacen
    try:
        n = float(str(almacen.config().get("descuento_mercado", 10)).replace("%", "").strip())
    except ValueError:
        return 10.0
    return min(50.0, max(0.0, n))


def marca_de(d: dict) -> str:
    import precios
    f = d.get("ficha") or {}
    ficha = f"{f.get('titulo', '')} {f.get('descripcion', '')} {d.get('descripcion_original', '')}"
    for texto in (_consulta_indicada(d), ficha):
        texto = _sin_tildes(texto.lower())
        for patron, _, _ in precios.MARCAS:
            m = re.search(patron, texto)
            if m:
                return m.group(1)
    return ""


# Cuando la gente en Marketplace llama a la prenda distinto que nuestro tipo (el «body» es un Enterizo).
COMO_LO_LLAMAN = {"body": r"\bbody\b", "blazer": r"\bblazer\b", "parka": r"\bparka\b"}


def _consulta_indicada(d: dict) -> str:
    return " ".join(str(d.get("consulta_mercado") or "").lower().split())


def palabra_de(d: dict) -> str:
    """La palabra de la prenda con la que se busca y se filtra («vestido», «body»). '' si no se sabe."""
    import precios
    consulta = _consulta_indicada(d)
    if consulta:
        return _sin_tildes(consulta.split()[0])
    tipo = precios.tipo_de(d)
    if not tipo:
        return ""
    titulo = _sin_tildes(str((d.get("ficha") or {}).get("titulo", "")).lower())
    for palabra, patron in COMO_LO_LLAMAN.items():
        if re.search(patron, titulo):
            return palabra
    return _sin_tildes(tipo.lower())


def consulta_de(d: dict) -> str:
    """Lo que se busca en Marketplace: prenda + marca («vestido zara»). '' si no se sabe qué prenda es."""
    consulta = _consulta_indicada(d)
    if consulta:
        return consulta
    palabra = palabra_de(d)
    return " ".join(x for x in (palabra, marca_de(d)) if x) if palabra else ""


def detalles_de(d: dict) -> tuple[str, ...]:
    consulta = _sin_tildes(_consulta_indicada(d))
    palabras = re.findall(r"\b\w+\b", consulta)
    marca = set(re.findall(r"\b\w+\b", marca_de(d))) if palabras else set()
    return tuple(p for p in palabras[1:] if p not in marca and p not in _CONECTORES)


def _raiz_detalle(palabra: str) -> str:
    return "satin" if palabra.startswith(("satin", "saten")) else palabra[:5]


def url_busqueda(consulta: str) -> str:
    return BUSCAR.format(q=quote(consulta))


def _redondear(n: float) -> int:
    return max(5, int(round(n / 5.0)) * 5)


def _comparabilidad(muestra: dict, tipo: str, marca: str, nueva: bool) -> str:
    """Explica por qué un anuncio quedó dentro de los comparables."""
    criterios = [f"tipo «{tipo.lower()}»"]
    if marca:
        criterios.append(f"marca «{marca.title()}»")
    if nueva:
        titulo = _sin_tildes(str(muestra.get("titulo") or "").lower())
        if _NUEVA.search(titulo) and not _USADA.search(titulo):
            criterios.append("estado nuevo")
        elif _USADA.search(titulo):
            criterios.append("estado usado como referencia secundaria")
        else:
            criterios.append("estado no indicado como referencia secundaria")
    return "Coincide por " + ", ".join(criterios) + "."


def _es_esa_prenda(titulo: str, t: str) -> bool:
    """¿El anuncio es de esa prenda (y no un lote, de niños o «blazer vestido»)?"""
    raiz = t[:-1] if len(t) > 4 else t  # «vestido» también encuentra «vestidos»
    equivalentes = {"mono", "enterizo"} if t in {"mono", "enterizo"} else {t}
    coincide = (re.search(r"\b(mono|enterizo)s?\b", titulo) if len(equivalentes) > 1 else raiz in titulo)
    if not coincide or _RUIDO.search(titulo):
        return False
    if t == "conjunto":  # un conjunto nombra sus piezas («blusa + pantalón»)
        return True
    return not any(re.search(rf"\b{o}(s|es)?\b", titulo) for o in _OTRAS
                   if o not in equivalentes and not o.startswith(raiz[:5]))


def calcular(muestras: list[dict], tipo: str, marca: str, descuento: float = 10, nueva: bool = False, detalles=()) -> dict:
    """De los resultados de la búsqueda saca {"precio", "mediana", "n", "min", "max", "muestras", "razon"}.
    precio = 0 si no hay suficientes parecidos para confiar."""
    t = _sin_tildes(tipo.lower())
    parecidas = [m for m in muestras if m.get("precio", 0) > 0 and _es_esa_prenda(_sin_tildes(m.get("titulo", "").lower()), t)]
    # Con marca, solo se compara con esa marca: un Guess no vale lo que un vestido cualquiera.
    usadas = [m for m in parecidas if _plano(marca) in _plano(m["titulo"])] if marca else parecidas
    quien = f"{tipo.lower()}s {marca.title()}" if marca else f"{tipo.lower()}s"
    # Tu prenda nueva no se tasa con ropa de segunda mano si hay suficientes anuncios de nuevas.
    nuevas = [m for m in usadas if _dice_nueva(m)]
    solo_nuevas = nueva and len(nuevas) >= MIN_NUEVAS
    if solo_nuevas:
        usadas = nuevas
    nota_detalles = ""
    if detalles:
        raices = {_raiz_detalle(_sin_tildes(p.lower())) for p in detalles}
        detalladas = [m for m in usadas if raices.intersection(
            _raiz_detalle(p) for p in re.findall(r"\b\w+\b", _sin_tildes(m["titulo"].lower())))]
        if len(detalladas) >= (MIN_NUEVAS if solo_nuevas else MIN_MUESTRAS):
            usadas = detalladas
            nota_detalles = f" Se compararon solo anuncios con detalles de la consulta ({', '.join(detalles)})."
    for muestra in usadas:
        muestra.setdefault("comparabilidad", _comparabilidad(muestra, tipo, marca, nueva))
    if len(usadas) >= MIN_MUESTRAS:
        # Fuera los extremos (el «S/ 1» de gancho y el lote de 10 prendas).
        med = statistics.median(m["precio"] for m in usadas)
        usadas = [m for m in usadas if med * 0.4 <= m["precio"] <= med * 2.5]
    cantidad_nuevas = sum(_dice_nueva(m) for m in usadas)
    if len(usadas) < MIN_MUESTRAS:
        precios = [m["precio"] for m in usadas]
        return {"precio": 0, "mediana": statistics.median(precios) if precios else 0, "n": len(usadas),
                "min": min(precios, default=0), "max": max(precios, default=0), "muestras": usadas,
                "solo_nuevas": solo_nuevas, "nuevas": cantidad_nuevas,
                "razon": (f"En Marketplace Lima no hubo {quien} para comparar." if not usadas else
                          f"En Marketplace Lima solo hubo {len(usadas)} {quien} para comparar (hacen falta {MIN_MUESTRAS}).")
                         + nota_detalles}
    usadas.sort(key=lambda m: m["precio"])
    med = statistics.median(m["precio"] for m in usadas)
    precio = _redondear(med * (1 - descuento / 100))
    cuales = f"{quien} nuevos" if solo_nuevas else quien
    razon = (f"En Marketplace Lima hay {len(usadas)} {cuales} parecidos, de S/ {usadas[0]['precio']} a "
             f"S/ {usadas[-1]['precio']}; la mitad cuesta menos de S/ {round(med)}.") + nota_detalles
    if nueva and not solo_nuevas:
        razon += f" Solo {cantidad_nuevas} dicen que la prenda es nueva."
    return {"precio": precio, "mediana": med, "n": len(usadas), "min": usadas[0]["precio"],
            "max": usadas[-1]["precio"], "solo_nuevas": solo_nuevas, "nuevas": cantidad_nuevas,
            "muestras": usadas, "razon": razon}


def vigente(d: dict) -> bool:
    """¿Ya tiene una búsqueda de mercado reciente (y para la misma prenda)?"""
    from datetime import datetime, timedelta

    import almacen
    m = d.get("mercado") or {}
    if not m.get("fecha") or m.get("consulta") != consulta_de(d):
        return False
    try:
        return datetime.fromisoformat(m["fecha"]) > almacen.ya() - timedelta(days=VIGENCIA_DIAS)
    except ValueError:
        return False


def pendientes(prendas: list[dict]) -> list[dict]:
    """Prendas sin aprobar/publicar que necesitan buscar su precio de mercado."""
    return [p for p in prendas if p.get("estado") in ("borrador", "error") and consulta_de(p) and not vigente(p)]
