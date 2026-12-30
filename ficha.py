"""Arma la ficha de Marketplace a partir de la descripción libre de una prenda.

Sin IA ni internet: reglas en español peruano. Lee del texto la prenda, el
público, las tallas, los colores, la tela, los detalles, el precio (unidad y por
mayor), el stock y el estado, y devuelve título, precio, categoría, estado,
descripción y etiquetas listos para el formulario de Facebook Marketplace.

    >>> f = generar("polo oversize algodón 20/1 negro y blanco tallas S M L XL a 25 soles")
    >>> f["titulo"]
    'Polo oversize de algodón 20/1 unisex · tallas S a XL'
"""

from __future__ import annotations

import random
import re
import unicodedata

TITULO_MAX = 99          # Marketplace corta el título en 100 caracteres
DESCRIPCION_MAX = 4800   # deja margen bajo el límite de 5000
ETIQUETAS_MAX = 12

# Categorías tal como las muestra Facebook en español (se elige por texto).
CAT_MUJER = "Ropa y calzado de mujer"
CAT_HOMBRE = "Ropa y calzado de hombre"
CAT_NINOS = "Bebés y niños"
CATEGORIAS = [CAT_MUJER, CAT_HOMBRE, CAT_NINOS, "Bolsos y equipaje", "Joyas y accesorios"]
ESTADOS = ["Nuevo", "Usado - Como nuevo", "Usado - Buen estado", "Usado - Aceptable"]


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


# (patrón sobre el texto en minúsculas y sin tildes, nombre, género por defecto, femenino?)
PRENDAS = [
    (r"conjuntos? deportivos?|buzos? completos?", "Conjunto deportivo", None, False),
    (r"conjuntos?", "Conjunto", None, False),
    (r"pijamas?", "Pijama", None, False),
    (r"enterizos?|jumpsuits?|bodys?\b", "Enterizo", "mujer", False),
    (r"vestidos?", "Vestido", "mujer", False),
    (r"blusas?", "Blusa", "mujer", True),
    (r"faldas?|minifaldas?", "Falda", "mujer", True),
    (r"leggings?|legins?|calzas?|licras? deportivas?", "Legging", "mujer", False),
    (r"crop ?tops?|tops?\b", "Top", "mujer", False),
    (r"bividis?|musculosas?|tank ?tops?", "Bividi", None, False),
    (r"cafarenas?", "Cafarena", None, True),
    (r"poleras?|hoodies?|sudaderas?|canguros?", "Polera", None, True),
    (r"casacas?|chaquetas?|cortavientos?|bombers?", "Casaca", None, True),
    (r"abrigos?|sacos?|blazers?|parkas?|tapados?|gabardinas?|trenchs?", "Abrigo", None, False),
    (r"chalecos?", "Chaleco", None, False),
    (r"chompas?|sueteres?|sweaters?|cardigans?", "Chompa", None, True),
    (r"camisas?", "Camisa", None, True),
    (r"polos? box|polos?|t-?shirts?|camisetas?", "Polo", None, False),
    (r"joggers?", "Jogger", None, False),
    (r"buzos?", "Buzo", None, False),
    (r"jeans?|pantalones? jean", "Jean", None, False),
    (r"pantalones?|pantalon\b|palazzos?|cargos?\b", "Pantalón", None, False),
    (r"bermudas?", "Bermuda", None, True),
    (r"shorts?|short\b", "Short", None, False),
    (r"mandiles?|mandil\b|uniformes?|chaquetas? de chef", "Uniforme", None, False),
    (r"medias?|calcetines?", "Medias", None, True),
    (r"gorras?|gorros?", "Gorra", None, True),
]

COLORES = [
    "azul marino", "palo rosa", "verde militar", "verde petroleo", "rojo vino", "blanco hueso", "gris melange",
    "verde agua", "azul acero",
    "negro", "blanco", "gris", "melange", "plomo", "jaspeado", "azul", "celeste", "rojo", "vino", "guinda",
    "verde", "olivo", "militar", "beige", "crema", "arena", "hueso", "camel", "marron", "chocolate", "rosado",
    "rosa", "fucsia", "lila", "morado", "amarillo", "mostaza", "naranja", "coral", "turquesa", "menta",
    "perla", "acero", "denim",
]
COLORES_BONITOS = {"verde petroleo": "verde petróleo", "marron": "marrón"}

TELAS = [
    ("french terry", "french terry"), ("baby terry", "baby terry"), ("dry ?fit", "dry fit"),
    ("algodon pima", "algodón pima"), ("algodon", "algodón"), ("pima", "algodón pima"), ("jersey", "jersey"),
    ("pique", "piqué"), ("\\brib\\b|acanalad[oa]", "rib acanalado"), ("drill", "drill"), ("denim", "denim"),
    ("gabardina", "gabardina"), ("lino", "lino"), ("chalis", "chalís"), ("satin|saten", "satén"), ("seda", "seda"),
    ("licra|lycra|spandex", "licra"), ("poliester", "poliéster"), ("franela", "franela"), ("polar", "polar"),
    ("felpa|frisa", "felpa"), ("waffle|wafle", "waffle"), ("oxford", "oxford"), ("popelina", "popelina"),
    ("tela nova|\\bnova\\b", "tela nova"), ("jacquard", "jacquard"), ("corduroy|corderoy|pana", "corduroy"),
    ("hilo", "tejido de hilo"), ("lana", "lana"),
]

DETALLES = [
    ("oversize|over size", "oversize"), ("slim ?fit", "slim fit"), ("regular ?fit", "regular fit"),
    ("boxy|corte box|\\bbox\\b", "corte box"), ("cuello redondo", "cuello redondo"), ("cuello v\\b|cuello en v", "cuello V"),
    ("cuello camisero", "cuello camisero"), ("cuello alto|cuello tortuga", "cuello alto"), ("manga larga", "manga larga"),
    ("manga corta", "manga corta"), ("sin mangas?", "sin mangas"), ("manga cero", "manga cero"),
    ("con capucha|capucha", "con capucha"), ("con cierre|cierre", "con cierre"), ("bolsillos?", "con bolsillos"),
    ("estampad[oa]s?|estampe", "estampado"), ("bordad[oa]s?", "bordado"), ("sublimad[oa]s?", "sublimado"),
    ("\\bdtf\\b", "estampado DTF"), ("vinil", "vinil textil"), ("basic[oa]s?|basicos", "básico"), ("unicolor|liso", "liso"),
    ("tiro alto", "tiro alto"), ("wide ?leg", "wide leg"), ("palazzo", "palazzo"), ("cargo", "cargo"),
    ("pitillo|skinny", "pitillo"), ("recto", "corte recto"), ("pretina", "pretina elástica"),
    ("reversible", "reversible"), ("termic[oa]", "térmico"), ("deportiv[oa]", "deportivo"),
]

GENEROS = [
    (r"\bunisex\b", "unisex"),
    (r"\bninas?\b|\bninos?\b|infantil|\bbebes?\b|\bkids?\b|\bjunior\b|escolar", "niños"),
    (r"\bmujer(es)?\b|\bdamas?\b|femenin[oa]s?|\bchicas?\b", "mujer"),
    (r"\bhombres?\b|\bcaballeros?\b|\bvarones?\b|\bvaron\b|masculin[oa]s?|\bchicos?\b", "hombre"),
]
GENERO_TITULO = {"mujer": "para mujer", "hombre": "para hombre", "niños": "para niños", "unisex": "unisex"}

ORDEN_TALLAS = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "2XL", "XXXL", "3XL", "4XL", "5XL"]
RE_TALLA_LETRA = re.compile(r"(?<![A-Za-z0-9])(XXS|XS|S|M|L|XL|XXL|XXXL|[2-5]XL)(?![A-Za-z0-9])")

NUM = r"(\d{1,5}(?:[.,]\d{1,2})?)"
RE_MAYOR = re.compile(
    r"(?:(?:al\s+)?por\s+mayor|x\s*mayor|mayorista|precio\s+de\s+mayor|mayor)\s*:?\s*(?:a\s+|de\s+)?(?:s/\.?|s\.)?\s*" + NUM
    + r"(?:\s*(?:soles|sol|pen))?(?:\s*(?:c/u|cada\s+un[ao]|la\s+unidad|por\s+unidad))?"
    + r"(?:[^0-9\n]{0,25}?(?:desde|a\s+partir\s+de|minimo|min\.?|x)\s*(\d{1,4})\s*(?:unidades|unid|und|u\b|prendas|piezas|docenas?|pzas?))?"
)
RE_DOCENA = re.compile(r"(?:la\s+)?docena\s*(?:a|en|:)?\s*(?:s/\.?)?\s*" + NUM + r"|(?:s/\.?)?\s*" + NUM + r"\s*(?:soles\s*)?(?:la|por|x)\s+docena")
RE_PRECIO = [
    re.compile(r"(?:s/\.?|s\.|pen)\s*" + NUM),
    re.compile(NUM + r"\s*(?:soles|sol|lucas)\b"),
    re.compile(r"precio\s*(?:unitario|por\s+unidad|x\s+unidad|unidad|:)?\s*(?:es\s+|de\s+)?(?:s/\.?)?\s*" + NUM),
    re.compile(r"\ba\s+" + NUM + r"\b(?!\s*(?:unidades|und|%|cm|años|anos|meses|\d))"),
]
RE_MINIMO = re.compile(r"(?:pedido\s+)?(?:minimo|desde|a\s+partir\s+de)\s*(\d{1,4})\s*(?:unidades|unid|und|u\b|prendas|piezas|docenas?)")
RE_STOCK = re.compile(r"(?:stock\s*(?:de|:)?\s*(\d{1,5}))|(?:(?:tengo|hay|quedan|disponibles?)\s*(\d{1,5})\s*(?:unidades|und|prendas|piezas)?)")
RE_HILO = re.compile(r"\b(\d{2})\s*/\s*1\b")
RE_GRAMAJE = re.compile(r"\b(\d{3})\s*(?:gr|g|grs|gramos)\b(?:\s*/?\s*m2)?")


def _numero(texto: str | None) -> float | None:
    if not texto:
        return None
    try:
        return float(texto.replace(",", "."))
    except ValueError:
        return None


def _soles(valor: float | None) -> str:
    if valor is None:
        return ""
    return f"S/ {valor:.2f}".replace(".00", "")


def _lista_humana(items: list[str], y: str = "y") -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {y} " + items[-1]


def _encontrar_prenda(t: str) -> tuple[str, str | None, bool]:
    mejor = None
    for patron, nombre, genero, femenino in PRENDAS:
        m = re.search(r"\b(?:" + patron + r")", t)
        if m and (mejor is None or m.start() < mejor[0]):
            mejor = (m.start(), nombre, genero, femenino)
    if not mejor:
        return "Prenda", None, True
    return mejor[1], mejor[2], mejor[3]


def _tallas(original: str, t: str) -> list[str]:
    if re.search(r"talla\s+(?:unica|estandar|standard)", t):
        return ["Única"]
    tallas: list[str] = []
    # tramo después de "talla(s)": letras y números
    m = re.search(r"tallas?\s*:?\s*([A-Za-z0-9 ,/\-yal.]{1,60})", original, re.I)
    tramo = m.group(1) if m else ""
    rango_letras = re.search(r"(?<![A-Za-z0-9])(XXS|XS|S|M|L|XL|XXL|[2-5]XL)\s*(?:al|a|-|hasta)\s*(XS|S|M|L|XL|XXL|XXXL|[2-5]XL)(?![A-Za-z0-9])",
                             tramo.upper().replace(" AL ", " al ").replace(" A ", " a ").replace(" HASTA ", " hasta ")) if m else None
    if rango_letras:
        a, b = ORDEN_TALLAS.index(rango_letras.group(1)), ORDEN_TALLAS.index(rango_letras.group(2))
        if a < b:
            return [x for x in ORDEN_TALLAS[a:b + 1] if x not in ("2XL", "XXXL")]
    for x in RE_TALLA_LETRA.findall(tramo.upper() if m else original):
        if x not in tallas:
            tallas.append(x)
    if m and not tallas:
        rango = re.search(r"(\d{1,2})\s*(?:al|a|-|hasta)\s*(\d{1,2})", tramo)
        if rango:
            a, b = int(rango.group(1)), int(rango.group(2))
            paso = 2 if a % 2 == 0 and b % 2 == 0 else 1
            if a < b <= 60 and (b - a) / paso <= 12:
                tallas = [str(n) for n in range(a, b + 1, paso)]
        if not tallas:
            tallas = [n for n in re.findall(r"\b(\d{1,2})\b", tramo) if 1 < int(n) <= 60][:12]
    tallas = list(dict.fromkeys(tallas))
    letras = [x for x in tallas if x in ORDEN_TALLAS]
    if letras and len(letras) == len(tallas):
        tallas = sorted(letras, key=ORDEN_TALLAS.index)
    return tallas


def _colores(t: str) -> list[str]:
    encontrados: list[tuple[int, str]] = []
    ocupado = [False] * len(t)
    for c in COLORES:  # compuestos primero
        for m in re.finditer(r"\b" + c + r"(?:s|es)?\b", t):
            if any(ocupado[m.start():m.end()]):
                continue
            for i in range(m.start(), m.end()):
                ocupado[i] = True
            encontrados.append((m.start(), COLORES_BONITOS.get(c, c)))
    salida = []
    for _, c in sorted(encontrados):
        if c not in salida:
            salida.append(c)
    return salida


def _buscar_lista(t: str, tabla) -> list[str]:
    salida = []
    for patron, nombre in tabla:
        if re.search(patron, t) and nombre not in salida:
            salida.append(nombre)
    return salida


def _tela(t: str) -> str:
    telas = _buscar_lista(t, TELAS)
    if "algodón pima" in telas and "algodón" in telas:
        telas.remove("algodón")
    if not telas:
        return ""
    texto = telas[0]
    hilo = RE_HILO.search(t)
    if hilo and texto.startswith("algodón"):
        texto += f" {hilo.group(1)}/1"
    if len(telas) > 1:
        texto += " con " + _lista_humana(telas[1:3])
    gram = RE_GRAMAJE.search(t)
    if gram:
        texto += f" de {gram.group(1)} g"
    return texto


def _precios(t: str) -> dict:
    datos: dict = {"precio": None, "precio_mayor": None, "minimo_mayor": None, "precio_docena": None}
    usados: list[tuple[int, int]] = []
    m = RE_MAYOR.search(t)
    if m:
        datos["precio_mayor"] = _numero(m.group(1))
        datos["minimo_mayor"] = int(m.group(2)) if m.group(2) else None
        usados.append(m.span())
    d = RE_DOCENA.search(t)
    if d:
        datos["precio_docena"] = _numero(d.group(1) or d.group(2))
        usados.append(d.span())
    for patron in RE_PRECIO:
        for p in patron.finditer(t):
            if any(a <= p.start() < b for a, b in usados):
                continue
            valor = _numero(p.group(1))
            # "20/1" no es precio, ni "a 1" suelto
            if valor and valor >= 3 and not re.match(r"\s*/\s*1", t[p.end():p.end() + 4]):
                datos["precio"] = valor
                break
        if datos["precio"]:
            break
    if datos["minimo_mayor"] is None:
        mm = RE_MINIMO.search(t)
        if mm and datos["precio_mayor"]:
            datos["minimo_mayor"] = int(mm.group(1))
    if datos["precio"] is None and datos["precio_mayor"]:
        datos["precio"] = datos["precio_mayor"]
    return datos


def _estado(t: str) -> str:
    if re.search(r"como nuev[oa]|poco uso|una sola puesta", t):
        return "Usado - Como nuevo"
    if re.search(r"\busad[oa]s?\b|segunda mano|de segunda", t):
        return "Usado - Buen estado"
    return "Nuevo"


def _rango_tallas(tallas: list[str]) -> str:
    if not tallas:
        return ""
    if tallas == ["Única"]:
        return "talla única"
    if len(tallas) == 1:
        return f"talla {tallas[0]}"
    if len(tallas) >= 3:
        return f"tallas {tallas[0]} a {tallas[-1]}"
    return f"tallas {tallas[0]} y {tallas[1]}"


def leer(descripcion: str) -> dict:
    """Saca los datos de la prenda del texto libre."""
    original = re.sub(r"[ \t]+", " ", descripcion or "").strip()
    t = _sin_tildes(original.lower())
    prenda, genero_prenda, femenino = _encontrar_prenda(t)
    genero = None
    for patron, g in GENEROS:
        if re.search(patron, t):
            genero = g
            break
    precios = _precios(t)
    stock = None
    s = RE_STOCK.search(t)
    if s:
        stock = int(s.group(1) or s.group(2))
    nombre_prenda = _sin_tildes(prenda.lower())
    detalles = [x for x in _buscar_lista(t, DETALLES) if _sin_tildes(x.lower()) not in nombre_prenda]
    if "liso" in detalles and any(d in detalles for d in ("estampado", "bordado", "sublimado", "estampado DTF")):
        detalles.remove("liso")
    return {
        "prenda": prenda,
        "femenino": femenino,
        "genero": genero or genero_prenda or "unisex",
        "genero_detectado": bool(genero),
        "tallas": _tallas(original, t),
        "colores": _colores(t),
        "tela": _tela(t),
        "detalles": detalles,
        "estado": _estado(t),
        "stock": stock,
        "delivery": bool(re.search(r"delivery|envios?|enviamos|shalom|olva|agencia", t)),
        **precios,
    }


def _titulo(d: dict) -> str:
    base = d["prenda"]
    piezas = []
    clave = [x for x in d["detalles"] if x in ("oversize", "corte box", "slim fit", "wide leg", "cargo", "palazzo", "pitillo",
                                                "con capucha", "manga larga", "cuello alto", "tiro alto", "deportivo")][:2]
    if clave:
        base += " " + " ".join(clave)
    if d["tela"]:
        base += " de " + d["tela"].split(" con ")[0].split(" de ")[0]
    gen = GENERO_TITULO.get(d["genero"], "")
    if gen:
        base += " " + gen
    for extra in (_rango_tallas(d["tallas"]), "por mayor y menor" if d["precio_mayor"] else ""):
        if extra:
            piezas.append(extra)
    titulo = base
    for p in piezas:
        candidato = f"{titulo} · {p}"
        if len(candidato) <= TITULO_MAX:
            titulo = candidato
    return titulo[:TITULO_MAX].rstrip(" ·")


def _categoria(d: dict, cfg: dict) -> str:
    if d["genero"] == "mujer":
        return CAT_MUJER
    if d["genero"] == "hombre":
        return CAT_HOMBRE
    if d["genero"] == "niños":
        return CAT_NINOS
    return cfg.get("categoria_unisex") or CAT_MUJER


CIERRES = [
    "{listo} para entrega inmediata.",
    "Ideal para el día a día.",
    "Marca reconocida, con estilo único.",
]


def _descripcion(d: dict, cfg: dict, rnd: random.Random) -> str:
    vendedor = cfg.get("vendedor") or {}
    fem = d["femenino"]
    nuevo = {
        "Nuevo": "nueva" if fem else "nuevo",
        "Usado - Como nuevo": "como nueva" if fem else "como nuevo",
        "Usado - Buen estado": "usada en buen estado" if fem else "usado en buen estado",
        "Usado - Aceptable": "usada en estado aceptable" if fem else "usado en estado aceptable",
    }.get(d["estado"], "")
    gen = {"mujer": " para mujer", "hombre": " para hombre", "niños": " para niños", "unisex": " unisex"}.get(d["genero"], "")
    frase = f"{d['prenda']}{gen} {nuevo}".strip()
    if d["detalles"]:
        frase += ", " + _lista_humana(d["detalles"][:3])
    cierres = CIERRES if d["estado"] == "Nuevo" else ["Bien cuidad{o}, lista para usar.".replace("lista", "list{o}"), "Precio conversable."]
    cierre = rnd.choice(cierres).format(listo="Lista" if fem else "Listo", o="a" if fem else "o")
    lineas = [f"{frase}. {cierre}"]
    lineas.append("")
    if d["tallas"]:
        lineas.append("📏 Tallas: " + ", ".join(d["tallas"]))
    if d["colores"]:
        lineas.append("🎨 Colores: " + ", ".join(d["colores"]))
    if d["tela"]:
        lineas.append("🧵 Tela: " + d["tela"])
    if d["precio"]:
        lineas.append(f"💲 Precio: {_soles(d['precio'])} por unidad")
    if d["precio_mayor"] and d["precio_mayor"] != d["precio"]:
        desde = f" desde {d['minimo_mayor']} unidades" if d["minimo_mayor"] else ""
        lineas.append(f"📦 Por mayor: {_soles(d['precio_mayor'])} c/u{desde}")
    if d["precio_docena"]:
        lineas.append(f"📦 Docena: {_soles(d['precio_docena'])}")
    if d["stock"]:
        lineas.append(f"✅ Stock: {d['stock']} unidades disponibles")
    lineas.append("")
    zona = vendedor.get("zona") or ""
    if zona:
        lineas.append(f"📍 Recojo en {zona}")
    if d["delivery"] or cfg.get("delivery"):
        lineas.append("🚚 " + (cfg.get("texto_delivery") or "Hacemos envíos a todo el Perú"))
    if vendedor.get("horario"):
        lineas.append("🕘 Atención: " + vendedor["horario"])
    wa = re.sub(r"\D", "", str(vendedor.get("whatsapp") or ""))
    if wa and cfg.get("incluir_whatsapp", True):
        lineas.append("📲 WhatsApp: " + (f"{wa[:3]} {wa[3:6]} {wa[6:]}" if len(wa) == 9 else wa))
    pie = (cfg.get("pie") or "").strip()
    if pie:
        lineas += ["", pie]
    lineas += ["", "Escríbenos por aquí o por WhatsApp y te respondemos al toque." if cfg.get("incluir_whatsapp", True)
               else "Escríbenos por aquí y te pasamos nuestro WhatsApp."]
    texto = "\n".join(lineas)
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
    return texto[:DESCRIPCION_MAX]


def _etiquetas(d: dict, cfg: dict) -> list[str]:
    p = _sin_tildes(d["prenda"].lower())
    tags = [p]
    if d["genero"] != "unisex":
        tags.append(f"{p} {d['genero']}")
    else:
        tags.append(f"{p} unisex")
    for det in d["detalles"][:2]:
        tags.append(f"{p} {_sin_tildes(det)}")
    if d["tela"]:
        tags.append(_sin_tildes(d["tela"].split(" con ")[0].split(" de ")[0]))
    tags += [_sin_tildes(c) for c in d["colores"][:2]]
    if d["precio_mayor"]:
        tags.append("ropa por mayor")
    tags += [str(x).strip().lower() for x in (cfg.get("etiquetas_fijas") or [])]
    salida = []
    for t in tags:
        t = re.sub(r"\s+", " ", t).strip()[:40]
        if t and t not in salida:
            salida.append(t)
    return salida[:ETIQUETAS_MAX]


def generar(descripcion: str, cfg: dict | None = None, semilla: str | None = None) -> dict:
    """Ficha completa para Marketplace. `semilla` fija la variación del texto."""
    cfg = cfg or {}
    d = leer(descripcion)
    rnd = random.Random(semilla if semilla is not None else descripcion)
    faltan = []
    if not d["precio"]:
        faltan.append("precio")
    if d["prenda"] == "Prenda":
        faltan.append("tipo de prenda")
    if not d["tallas"]:
        faltan.append("tallas")
    return {
        "titulo": _titulo(d),
        "precio": int(round(d["precio"])) if d["precio"] else None,
        "categoria": _categoria(d, cfg),
        "estado": d["estado"],
        "descripcion": _descripcion(d, cfg, rnd),
        "etiquetas": _etiquetas(d, cfg),
        "disponibilidad": "En stock" if (d["stock"] or 0) > 1 or d["precio_mayor"] else "Artículo único",
        "datos": d,
        "faltan": faltan,
    }


MESES = ("ene", "feb", "mar", "abr", "may", "jun",
         "jul", "ago", "sep", "oct", "nov", "dic")


def _fmt_fecha_carga(iso: str | None) -> str:
    """Formatea una fecha ISO ('2026-12-18T18:00:00') para la descripción: '18 dic 2026' (mes en español)."""
    if not iso:
        return ""
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(str(iso).replace("Z", ""))
        return f"{dt.day:02d} {MESES[dt.month - 1]} {dt.year}"
    except (ValueError, TypeError, IndexError):
        return str(iso)[:10]


def con_fecha_carga(ficha: dict, fecha_carga: str | None = None) -> dict:
    """Añade la línea «📅 Fecha de carga: …» a la descripción de la ficha (la que se publica).

    Usa `fecha_carga` o `ficha["creado"]` si existen; si no, la hora actual. Si la línea ya está
    en la descripción, no la duplica. Devuelve la misma ficha.
    """
    if not fecha_carga and ficha.get("creado"):
        fecha_carga = ficha["creado"]
    if not fecha_carga:
        try:
            from datetime import datetime
            fecha_carga = datetime.now().isoformat(timespec="seconds")
        except Exception:  # noqa: BLE001
            return ficha
    fecha = _fmt_fecha_carga(fecha_carga)
    if not fecha:
        return ficha
    linea = f"📅 Fecha de carga: {fecha}"
    desc = str(ficha.get("descripcion") or "")
    if linea in desc:
        return ficha
    ficha["descripcion"] = (desc.rstrip() + "\n\n" + linea).strip()[:DESCRIPCION_MAX]
    return ficha


def validar(ficha: dict) -> list[str]:
    """Errores que impedirían publicar (se muestran en la interfaz)."""
    errores = []
    if not str(ficha.get("titulo") or "").strip():
        errores.append("Falta el título.")
    elif len(ficha["titulo"]) > 100:
        errores.append("El título pasa de 100 caracteres.")
    try:
        precio = int(ficha.get("precio") or 0)
    except (TypeError, ValueError):
        precio = 0
    if precio <= 0:
        errores.append("Falta el precio (en soles, sin decimales).")
    if ficha.get("categoria") not in CATEGORIAS:
        errores.append("Elige una categoría.")
    if ficha.get("estado") not in ESTADOS:
        errores.append("Elige el estado.")
    if len(str(ficha.get("descripcion") or "")) > 5000:
        errores.append("La descripción pasa de 5000 caracteres.")
    return errores


if __name__ == "__main__":
    import json
    import sys

    texto = " ".join(sys.argv[1:]) or sys.stdin.read()
    print(json.dumps(generar(texto), ensure_ascii=False, indent=2))
