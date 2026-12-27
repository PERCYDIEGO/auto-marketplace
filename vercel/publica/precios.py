"""Precio sugerido para una prenda (soles, Marketplace Lima).

Primero manda el precio de MERCADO: lo que cobran en Marketplace Lima por prendas parecidas,
menos el descuento de config.json (lo busca el bot, ver mercado.py). Si aún no se buscó o no hubo
con qué comparar: una base por tipo de prenda × la marca × el estado, mezclada con los precios que
TÚ ya pusiste a prendas del mismo tipo. Siempre es una propuesta: el precio lo apruebas tú.

    >>> sugerir({"ficha": {"titulo": "Casaca acolchada Zara rosada", "estado": "Nuevo", "descripcion": ""}})["precio"]
    105
"""

from __future__ import annotations

import math
import re
import statistics

from ficha import _encontrar_prenda, _sin_tildes

# Precio base de una prenda nueva sin marca conocida, en soles (Marketplace Lima, venta por unidad).
BASE = {
    "Polo": 25, "Bividi": 18, "Top": 22, "Blusa": 35, "Camisa": 45, "Cafarena": 30,
    "Polera": 55, "Chompa": 50, "Casaca": 75, "Abrigo": 130, "Chaleco": 45,
    "Jean": 60, "Pantalón": 55, "Jogger": 45, "Buzo": 45, "Short": 35, "Bermuda": 40,
    "Falda": 40, "Vestido": 65, "Enterizo": 60, "Legging": 30, "Pijama": 40,
    "Conjunto": 70, "Conjunto deportivo": 75,
}
BASE_DEFECTO = 45

# Marcas que la gente busca y paga más (multiplicador sobre la base).
MARCAS = [
    (r"\b(north face|patagonia|columbia)\b", "outdoor", 1.8),
    (r"\b(nike|adidas|puma|under armour|new balance|reebok)\b", "deportiva", 1.6),
    (r"\b(levi'?s|tommy|calvin klein|guess|lacoste|polo ralph|ralph lauren)\b", "de marca", 1.6),
    (r"\b(zara|mango|massimo dutti|bershka|pull ?& ?bear|stradivarius|h ?& ?m|forever 21)\b", "de tienda", 1.4),
    (r"\b(topitop|sybilla|basement|index|fiorella)\b", "nacional", 1.1),
]

ESTADO = {
    "Nuevo": (1.0, "nueva"),
    "Usado - Como nuevo": (0.75, "como nueva"),
    "Usado - Buen estado": (0.6, "usada en buen estado"),
    "Usado - Aceptable": (0.45, "usada"),
}


def _redondear(n: float) -> int:
    """A múltiplos de 5 (así se ven los precios en Marketplace): 103 → 105, 182 → 180."""
    return max(5, int(round(n / 5.0)) * 5)


def tipo_de(d: dict) -> str:
    f = d.get("ficha") or {}
    t = _sin_tildes(f"{f.get('titulo', '')} {d.get('descripcion_original', '')}".lower())
    nombre, _, _ = _encontrar_prenda(t)
    return nombre if nombre in BASE else ""


def sugerir(d: dict, inventario: list[dict] | None = None) -> dict:
    """Precio propuesto, confianza y segunda opinión vigente."""
    s = _precio_sugerido(d, inventario)
    debate = d.get("debate_precio") or {}
    monto_debatido = int(debate.get("recomendado") or 0)
    if monto_debatido > 0 and s["precio"]:
        from revision_precio import fuentes
        firma = fuentes(d)["firma"]
        if firma and debate.get("firma") == firma:
            s["ia_recomendado"] = monto_debatido
            if debate.get("base_insuficiente"):
                s["razon"] += (f" Estimado por las 3 IA con búsqueda web: S/ {monto_debatido}, "
                               "sin base suficiente de Marketplace (menos de 3 comparables vigentes).")
            else:
                s["razon"] += f" Precio sugerido por las 3 IA con búsqueda web: S/ {monto_debatido}."
            if abs(monto_debatido - s["precio"]) > s["precio"] * 0.25:
                s["razon"] += " Difiere mucho del mercado: revísalo."
                s["revisar_ia"] = True
    if s.get("precio"):
        s["confianza"], s["confianza_razon"] = confianza(s, d)
    return s


def _precio_sugerido(d: dict, inventario: list[dict] | None = None) -> dict:
    import mercado
    s = _sugerir(d, inventario)
    ref, desc = s["precio"], descuento_de(d)
    exacto = ref * (100 - desc) / 100
    redondeado = _redondear(exacto) if ref else 0
    mer = d.get("mercado") or {}
    nuevas = mer.get("nuevas")
    if nuevas is None:
        nuevas = mercado.cuantas_nuevas(d)
    s.update(precio=redondeado, referencia=ref, descuento=desc, redondeado=exacto != redondeado,
             nuevas=nuevas if mer.get("consulta") == mercado.consulta_de(d) else 0, min_nuevas=mercado.MIN_NUEVAS)
    return _aplicar_piso_tienda(s, d)


CONFIANZA_TXT = {1: "Muy baja", 2: "Baja", 3: "Media", 4: "Alta", 5: "Muy alta"}
MAX_DESCUENTO = 90


def descuento_de(d: dict) -> int:
    """Descuento de ESTA prenda (lo pones en el Inventario); si no tiene, el de Ajustes (descuento_mercado)."""
    import mercado
    v = d.get("descuento")
    if v is None or v == "":
        return int(round(mercado.descuento()))
    try:
        return max(0, min(MAX_DESCUENTO, int(v)))
    except (TypeError, ValueError):
        return int(round(mercado.descuento()))


def tienda_de(d: dict) -> dict:
    """Precio nuevo en tienda guardado con la búsqueda (solo si es de esta misma prenda y alcanzó)."""
    import mercado
    import tiendas
    mer = d.get("mercado") or {}
    t = mer.get("tienda") or {}
    if mer.get("consulta") != mercado.consulta_de(d) or int(t.get("n") or 0) < tiendas.MIN_TIENDA:
        return {}
    return t


def piso_tienda() -> float:
    import almacen
    try:
        return min(90.0, max(0.0, float(str(almacen.config().get("piso_tienda", 50)).replace("%", ""))))
    except ValueError:
        return 50.0


def _aplicar_piso_tienda(s: dict, d: dict) -> dict:
    import mercado
    t = tienda_de(d)
    marca = mercado.marca_de(d)
    confirmada = bool(marca and d.get("marca_confirmada") == marca)
    posible = 0
    pct = piso_tienda() if t else 0
    referencia_tienda = ""
    if t:
        s["tienda"] = t
        mn, mx, med = (float(t.get(k) or 0) for k in ("min", "max", "mediana"))
        if med:
            referencia_tienda = (f"Nueva en {t.get('tienda', 'tienda')} cuesta de S/ {mn:g} a S/ {mx:g}"
                                 f" (mediana S/ {med:g}).")
            s["razon"] += f" {referencia_tienda}"
        if marca and mercado.es_nueva(d) and int(t["n"]) >= 5 and 0 < mn <= mx <= 3 * mn and med > 0:
            posible = math.ceil(med * pct / 500) * 5
    piso = posible if confirmada else 0
    aplicado = piso > s["precio"]
    s.update(piso=piso, piso_aplicado=aplicado, piso_posible=posible, piso_porcentaje=pct,
             marca=marca, marca_confirmada=confirmada)
    if aplicado:
        if not s["precio"]:
            s.update(fuente="tienda", min=piso, max=max(int(t["max"]), piso), razon=referencia_tienda)
        s["precio"] = piso
        s["razon"] += f" Mínimo de tienda: S/ {piso} ({pct:g} % del precio nuevo)."
    return s


def confianza(s: dict, d: dict) -> tuple[int, str]:
    """1 a 5: cuánto respaldo real tiene el precio.
    Marketplace: más anuncios parecidos = más confianza; sube si se comparó con ropa NUEVA (como la tuya),
    baja si se comparó con usada o si los precios estaban muy dispersos."""
    t = tienda_de(d)
    if s.get("fuente") == "tienda":
        n = int(t.get("n") or 0)
        nivel = 3 if n >= 6 else 2
        partes = [f"precio nuevo de {n} productos de la misma marca en {t.get('tienda', 'tienda')}"]
        mer = d.get("mercado") or {}
        if int(mer.get("n") or 0) >= 3:
            nivel += 1
            partes.append(f"y {mer['n']} anuncios de Marketplace")
        return max(1, min(5, nivel)), "Basado en " + ", ".join(partes) + "."
    if s.get("fuente") == "mercado":
        mer = d.get("mercado") or {}
        n = int(mer.get("n") or 0)
        nivel = 4 if n >= 12 else 3 if n >= 7 else 2
        partes = [f"{n} anuncios parecidos"]
        if mer.get("solo_nuevas"):
            nivel += 1
            partes.append("de ropa nueva como la tuya")
        elif "segunda mano" in str(mer.get("razon") or ""):
            nivel -= 1
            partes.append("casi todos de ropa usada (la tuya es nueva)")
        mn, mx = int(mer.get("min") or 0), int(mer.get("max") or 0)
        if mn and mx / mn > 3:
            nivel -= 1
            partes.append(f"precios muy dispersos (S/ {mn} a {mx})")
        if s.get("piso_aplicado"):
            nivel += 1
            partes.append(f"confirmado con el precio nuevo en {t.get('tienda', 'tienda')}")
        nivel = max(1, min(5, nivel))
        return nivel, "Basado en " + ", ".join(partes) + "."
    if s.get("piso_aplicado"):
        return 3, "Estimado por prenda, marca y estado, con el mínimo de tienda aplicado."
    if s.get("muestras"):
        return 2, "Estimado por prenda, marca y estado. Los anuncios sirven de referencia."
    if (d.get("sugerido_manual") or {}).get("precio") or "Tus otr" in str(s.get("razon") or ""):
        return 2, "Estimado por prenda, marca y estado, con referencias propias."
    return 1, "Estimado por tipo de prenda, marca y estado."


def _sugerir(d: dict, inventario: list[dict] | None = None) -> dict:
    """{"precio", "min", "max", "razon", "fuente", "descuento"} para la prenda d (con su ficha).
    Manda lo que cobran en Marketplace Lima (mercado.py, menos el descuento); si no hay, las reglas."""
    import mercado
    mer = d.get("mercado") or {}
    if mercado.fija_precio(d):
        # Precio confiable = lo que pide la mitad de los anuncios parecidos (la mediana), SIN descuento.
        med = float(mer.get("mediana") or 0)
        if not med:
            desc_guardado = mer.get("descuento")
            desc_guardado = float(desc_guardado) if desc_guardado is not None else 10
            med = _redondear(int(mer["precio"]) / (1 - desc_guardado / 100))
        n = _redondear(med)
        razon = re.sub(r"\s*Con [\d.]+ % menos[^.]*: S/ \d+\.", "", str(mer.get("razon") or ""))
        # El rango es el REAL de los anuncios (no un ± inventado): así cuadra con «¿Por qué?».
        return {"precio": med, "min": int(mer.get("min") or _redondear(n * 0.85)),
                "max": int(mer.get("max") or _redondear(n * 1.15)), "fuente": "mercado",
                "razon": f"{razon} Es una guía: tú decides.",
                "muestras": mer.get("muestras") or [], "busqueda": mer.get("busqueda") or "",
                "fecha": mer.get("fecha") or ""}
    r = _sugerir_reglas(d, inventario)
    r["fuente"] = "estimado"
    if mer and mer.get("consulta") == mercado.consulta_de(d):
        muestras = mer.get("muestras") or []
        n = int(mer.get("n") or len(muestras))
        nuevas = mer.get("nuevas")
        if nuevas is None:
            nuevas = mercado.cuantas_nuevas(d)
        if mercado.es_nueva(d):
            razon = f"Estimado: solo {nuevas} de {n} anuncios dicen “nuevo”; hacen falta {mercado.MIN_NUEVAS} para fijar el precio."
        else:
            razon = "Estimado: los anuncios disponibles sirven de referencia." if n else "Estimado sin anuncios."
        mediana = float(mer.get("mediana") or 0)
        if mediana:
            mn, mx = float(mer.get("min") or 0), float(mer.get("max") or 0)
            razon += (f" En Marketplace, de S/ {mn:g} a S/ {mx:g}, con mediana S/ {mediana:g}." if mn and mx
                      else f" Mediana de Marketplace: S/ {mediana:g}.")
        r["razon"] = f"{razon} {r['razon']}"
        r.update(busqueda=mer.get("busqueda") or "", fecha=mer.get("fecha") or "", muestras=mer.get("muestras") or [])
    return r


def _sugerir_reglas(d: dict, inventario: list[dict] | None = None) -> dict:
    manual = d.get("sugerido_manual")  # estimado de alguien que miró la foto: manda sobre las reglas
    if isinstance(manual, dict) and type(manual.get("precio")) is int and manual["precio"] > 0:
        n = manual["precio"]
        return {"precio": n, "min": int(manual.get("min") or _redondear(n * 0.9)),
                "max": int(manual.get("max") or _redondear(n * 1.1)),
                "razon": str(manual.get("razon") or "") + " Es una guía: tú decides."}
    f = d.get("ficha") or {}
    texto = _sin_tildes(f"{f.get('titulo', '')} {f.get('descripcion', '')} {d.get('descripcion_original', '')}".lower())
    tipo = tipo_de(d)
    if not tipo:  # sin saber qué prenda es, un número sería adivinar
        return {"precio": 0, "min": 0, "max": 0,
                "razon": "No sé qué prenda es: completa el título (ej. «Vestido», «Casaca») para sugerirte un precio."}
    base = BASE[tipo]
    nombre = tipo.lower() if tipo else "una prenda"
    articulo = "Una" if tipo and tipo.endswith("a") else "Un"
    partes = [f"{articulo} {nombre} parecid{'a' if articulo == 'Una' else 'o'} se vende desde S/ {base}." if tipo
              else f"Una prenda parecida se vende desde S/ {base}."]

    mult_marca = 1.0
    for patron, nombre, mult in MARCAS:
        m = re.search(patron, texto)
        if m:
            mult_marca = mult
            partes.append(f"Por ser {m.group(1).title()}, sube {round((mult - 1) * 100)} %.")
            break

    mult_estado, txt_estado = ESTADO.get(f.get("estado") or "Nuevo", (1.0, "nueva"))
    if mult_estado == 1.0 and re.search(r"con etiqueta|etiquetad", texto):
        mult_estado, txt_estado = 1.1, "nueva con etiqueta"
    if mult_estado > 1.0:
        partes.append(f"Por tener etiqueta, sube {round((mult_estado - 1) * 100)} %.")
    elif mult_estado < 1.0:
        partes.append(f"Por estar {txt_estado}, baja {round((1 - mult_estado) * 100)} %.")

    reglas = base * mult_marca * mult_estado

    # Lo que tú cobras por prendas del mismo tipo pesa la mitad.
    # Solo precios que puso una persona (no los que propuso este mismo cálculo: se alimentaría a sí mismo).
    propios = [int((x.get("ficha") or {}).get("precio") or 0) for x in (inventario or [])
               if x.get("id") != d.get("id") and tipo and tipo_de(x) == tipo
               and (x.get("ficha") or {}).get("precio") and not es_propuesto(x)]
    if propios:
        tuyo = statistics.median(propios)
        estimado = (reglas + tuyo) / 2
        partes.append(f"Tus otr{'as' if articulo == 'Una' else 'os'} {tipo.lower()}s las tienes a S/ {tuyo:g}.")
    else:
        estimado = reglas

    precio = _redondear(estimado)
    return {"precio": precio, "min": _redondear(estimado * 0.85), "max": _redondear(estimado * 1.15),
            "razon": " ".join(partes) + " Es una guía: tú decides."}


# ------------------------------------------------------------------ precio propuesto = precio de la ficha
# Lo que se propone (Marketplace −descuento, o el estimado) se GUARDA en la ficha de las prendas por aprobar,
# para que «Cargar prenda», el Inventario y lo que se publica muestren el mismo precio. Si una persona cambia
# el precio (Inventario, editor de la ficha o renombrando la foto en Drive), queda «precio_manual» y manda.
ESTADOS_PROPUESTA = ("borrador", "error")


def es_propuesto(d: dict) -> bool:
    ult = (d.get("precios") or [{}])[-1]
    return not d.get("precio_manual") and str(ult.get("fuente", "")).startswith("propuesta")


def sincronizar(inventario: list[dict] | None = None) -> int:
    """Pone en la ficha el precio propuesto de cada prenda por aprobar (sin precio puesto a mano). Devuelve cuántas cambió."""
    import almacen
    todas = inventario if inventario is not None else almacen.todas()
    cambiadas = 0
    for d in todas:
        if d.get("estado") not in ESTADOS_PROPUESTA or d.get("precio_manual"):
            continue
        s = sugerir(d, todas)
        n = int(s.get("precio") or 0)
        if n > 0 and n != int((d.get("ficha") or {}).get("precio") or 0):
            almacen.fijar_precio(d["id"], n, "propuesta-" + str(s.get("fuente") or "estimado"))
            cambiadas += 1
    return cambiadas
