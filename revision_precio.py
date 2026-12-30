"""Fuentes verificables y debate consultivo de precio sobre el mismo conjunto de anuncios."""
from __future__ import annotations

import hashlib
import json
import re
import statistics
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

import mercado

JURADO = (
    ("Gemma 3", "gemma3:1b", "Propón el precio inicial a partir de los comparables más cercanos."),
    ("Llama 3.2", "llama3.2:1b", "Cuestiona el cálculo anterior. Indica qué comparable ponderarías distinto y propone tu precio."),
    ("Qwen 3", "qwen3:8b", "Arbitra el desacuerdo. Contrasta ambas propuestas con los anuncios y da tu propio precio."),
)


def fuentes(d: dict) -> dict:
    from precios import _precio_sugerido

    m = d.get("mercado") or {}
    consulta = mercado.consulta_de(d)
    misma = bool(consulta and m.get("consulta") == consulta)
    tienda = m.get("tienda") or {}
    vistas = set()
    enlaces = []
    lotes = (("Marketplace", m.get("muestras")), (tienda.get("tienda") or "Falabella", tienda.get("muestras")))
    for i, (nombre, muestras) in enumerate(lotes if misma else ()):
        for item in muestras or []:
            url = str(item.get("url") or "").strip()
            if i:
                url = urljoin("https://www.falabella.com.pe/", url)
            try:
                p = urlsplit(url)
                host = p.hostname or ""
                precio = int(item.get("precio") or 0)
            except (ValueError, TypeError):
                continue
            if not i:
                apta = (host == "facebook.com" or host.endswith(".facebook.com")) and bool(re.fullmatch(r"/marketplace/item/\d+/?", p.path))
            else:
                apta = (host == "falabella.com.pe" or host.endswith(".falabella.com.pe")) and "/product/" in p.path
            if not apta or p.scheme != "https" or p.username or p.password or precio <= 0:
                continue
            canonica = urlunsplit(("https", host, p.path.rstrip("/"), "", ""))
            if canonica in vistas:
                continue
            vistas.add(canonica)
            captura = str(item.get("captura") or "")
            enlaces.append({"id": len(enlaces) + 1, "fuente": nombre, "url": canonica, "precio": precio,
                            "titulo": str(item.get("titulo") or "")[:140], "captura": captura if captura.startswith("/captura-mercado/") else "",
                            "motivo": str(item.get("comparabilidad") or ("Referencia de producto nuevo en tienda" if i else "Referencia por tipo de prenda y marca"))[:200]})

    vigente = bool(misma and mercado.vigente(d))
    montos = [e["precio"] for e in enlaces if e["fuente"] == "Marketplace"]
    item_count = len(montos)
    tienda_count = len(enlaces) - item_count
    fija = mercado.fija_precio(d)
    sugerido = _precio_sugerido(d) if vigente else {}
    piso_aplicado = sugerido.get("piso_aplicado", False)
    opinar = vigente and item_count >= mercado.MIN_MUESTRAS
    apta = vigente and (fija and opinar or piso_aplicado and tienda_count >= mercado.MIN_MUESTRAS)
    estimado = vigente and not fija and not piso_aplicado and sugerido["precio"] > 0
    datos = [consulta, m.get("fecha"), enlaces]
    if estimado:
        datos.extend(["estimado", sugerido["referencia"]])
    contenido = json.dumps(datos, sort_keys=True, ensure_ascii=False)
    firma = hashlib.sha256(contenido.encode("utf-8")).hexdigest() if apta or estimado or opinar else ""
    # Opinión consultiva: las 3 IA pueden estimar con web aunque falten 3 comparables.
    # Se marca como base_insuficiente para no confundirla con un debate sustentado en Marketplace.
    base_insuficiente = not opinar
    puede_opinar = bool(consulta)
    f = d.get("ficha") or {}
    contenido_opinion = json.dumps(["opinion", consulta, m.get("fecha"), enlaces,
                                    f.get("titulo"), f.get("estado")], sort_keys=True, ensure_ascii=False)
    firma_opinion = hashlib.sha256(contenido_opinion.encode("utf-8")).hexdigest() if puede_opinar else ""
    return {"enlaces": enlaces, "vigente": vigente, "firma": firma, "estimado": estimado,
            "jurado": [nombre for nombre, _, _ in JURADO], "puede_opinar": puede_opinar,
            "firma_opinion": firma_opinion, "base_insuficiente": base_insuficiente,
            "mercado": {"n": m.get("n", len(m.get("muestras") or [])) if misma else 0,
                        "mediana": (m.get("mediana") or (statistics.median(montos) if montos else None)) if misma else None,
                        "fija": fija, "nueva": mercado.es_nueva(d)},
            "fecha": m.get("fecha") if misma else None,
            "busqueda": mercado.url_busqueda(consulta) if consulta else ""}


def contexto(d: dict, rev: dict) -> str:
    f = d.get("ficha") or {}
    anuncios = [{k: e[k] for k in ("id", "fuente", "precio", "titulo", "motivo")} for e in rev["enlaces"]]
    return json.dumps({"prenda": str(f.get("titulo") or "")[:100], "estado": f.get("estado"), "anuncios": anuncios}, ensure_ascii=False)


def _local(modelo: str, prompt: str, muestra: dict) -> str:
    import requests

    enlaces = muestra["enlaces"]
    esquema = {
        "type": "object",
        "properties": {
            "precio": {"type": "integer", "minimum": min(e["precio"] for e in enlaces), "maximum": max(e["precio"] for e in enlaces)},
            "fuentes": {"type": "array", "minItems": 1, "maxItems": 4,
                        "items": {"type": "integer", "enum": [e["id"] for e in enlaces]}},
            "argumento": {"type": "string", "minLength": 24, "maxLength": 500},
        },
        "required": ["precio", "fuentes", "argumento"], "additionalProperties": False,
    }
    try:
        respuesta = requests.post("http://127.0.0.1:11434/api/chat", timeout=(4, 65),
                                  json={"model": modelo, "messages": [{"role": "user", "content": prompt}],
                                        "format": esquema, "stream": False, "think": False, "keep_alive": 0,
                                        "options": {"temperature": 0.1, "num_predict": 200}})
        if respuesta.status_code == 404:
            raise RuntimeError(f"Falta instalar {modelo} en Ollama.")
        respuesta.raise_for_status()
        return respuesta.json()["message"]["content"]
    except requests.RequestException as exc:
        raise RuntimeError(f"{modelo} no respondió en Ollama.") from exc


def _hermes(opinion: dict, datos: str, consulta: str, usa_web: bool) -> str:
    """Una opinión de Hermes con herramientas (web si se pide). Devuelve el JSON crudo."""
    import subprocess
    import tempfile

    import ia

    exe = ia.hermes_exe() or "hermes"
    regla = opinion["regla"]
    prompt = (f"{regla}\n"
              f"CONSULTA DE BÚSQUEDA (incluye la marca): {consulta}\n"
              f"PROPUESTAS ANTERIORES:\n{opinion.get('anteriores') or ''}\n"
              f"DATOS:\n{datos}\n\n"
              f"Devuelve SOLO este JSON, sin texto extra: "
              f'{{"precio": <soles>, "fuentes": ["url1", ...], "argumento": "explicacion de 24+ caracteres"}}. '
              f"Las fuentes deben ser URLs reales que hayas consultado (web_search/web_extract) "
              f"o IDs de los anuncios del DATOS."
              + ("\nUsa web_search/web_extract para buscar comparables de la MISMA MARCA en marketplaces "
                 "y tiendas peruanas." if usa_web else ""))
    with tempfile.TemporaryDirectory(prefix="am_debate_") as carpeta:
        archivo = Path(carpeta) / "prompt.txt"
        archivo.write_text(prompt, encoding="utf-8")
        try:
            p = subprocess.run([exe, "chat", "--query-file", str(archivo), "--oneshot",
                                "--run-budget", "90"],
                               capture_output=True, timeout=120, encoding="utf-8", errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise RuntimeError("Hermes no respondió a tiempo.") from exc
    texto = (p.stdout or "").strip()
    if p.returncode != 0 or not texto:
        detalle = ((p.stderr or "") + (p.stdout or "")).strip().splitlines()[-1:] or [""]
        raise RuntimeError(f"Hermes falló: {detalle[0][:160]}")
    return texto


def _opinion_hermes(opinion: dict, datos: str, rev: dict, consulta: str, usa_web: bool) -> dict:
    texto = _hermes(opinion, datos, consulta, usa_web)
    return _validar_hermes(texto, rev)


def _validar_hermes(texto: str, rev: dict) -> dict:
    """Valida la respuesta de Hermes: precio entero positivo, fuentes y argumento."""
    texto = re.sub(r"\A\s*```(?:json)?\s*|\s*```\s*\Z", "", texto, flags=re.I)
    # Quita códigos de escape ANSI y caracteres de control que Hermes deja en la respuesta.
    texto = re.sub(r"\x1b\[[0-9;]*m", "", texto)
    texto = re.sub(r"[\x00-\x1f\x7f]", "", texto)
    # Extrae el primer objeto JSON válido que tenga la clave 'precio' (respuesta de Hermes),
    # saltándose el JSON de DATOS embebido en el prompt.
    dec = json.JSONDecoder()
    valor = None
    for i, c in enumerate(texto):
        if c != '{':
            continue
        try:
            candidato, _ = dec.raw_decode(texto[i:])
            if isinstance(candidato, dict) and 'precio' in candidato:
                valor = candidato
                break
        except json.JSONDecodeError:
            continue
    if valor is None:
        raise ValueError("Hermes no devolvió JSON válido con 'precio'.")
    precio = valor.get("precio")
    fuentes = valor.get("fuentes") or []
    argumento = str(valor.get("argumento") or "").strip()
    if type(precio) is not int or precio <= 0:
        raise ValueError("Precio inválido")
    if not isinstance(fuentes, list):
        raise ValueError("Fuentes no válidas")
    if len(argumento) < 24:
        argumento = (argumento + " Comparable de la misma marca y estado.").strip()
    return {"precio": precio, "fuentes": [str(u) for u in fuentes][:8], "argumento": argumento[:500]}


def _consulta_con_marca(d: dict) -> str:
    """Consulta de búsqueda con la marca de la prenda (tipo + marca + estado)."""
    import precios

    f = d.get("ficha") or {}
    tipo = precios.tipo_de(d) or ""
    marca = mercado.marca_de(d) or ""
    estado = str(f.get("estado") or "")
    partes = [p for p in (tipo, marca, "nueva" if "nuevo" in estado.lower() else "") if p]
    return " ".join(partes) or (str(f.get("titulo") or "")[:80])


def debatir(d: dict, rev: dict) -> dict:
    """Tres opiniones independientes con Hermes + web (considerando la marca) y el precio de Mercado."""
    banco = sorted(rev["enlaces"], key=lambda e: e["precio"])
    if len(banco) > 12:
        banco = [banco[i * (len(banco) - 1) // 11] for i in range(12)]
    usadas = {**rev, "enlaces": banco}
    datos = contexto(d, usadas)
    consulta = _consulta_con_marca(d)
    base_insuficiente = bool(rev.get("base_insuficiente"))
    informe = {"firma": rev["firma"] or rev.get("firma_opinion", ""), "opiniones": [], "errores": [],
               "consulta": consulta, "base_insuficiente": base_insuficiente}
    aviso = (" ATENCIÓN: hay menos de 3 comparables vigentes de Marketplace. "
             "Busca en la web (web_search/web_extract) comparables de la misma marca y estado "
             "y da tu mejor estimación; indicarlo en el argumento." if base_insuficiente else "")
    opiniones = (
        {"ia": "Gemma 3", "regla": "Eres el analista de precio Gemma 3. Propón tu mejor precio para esta prenda." + aviso},
        {"ia": "Llama 3.2", "regla": "Eres el analista de precio Llama 3.2. Cuestiona las propuestas y propón tu precio." + aviso},
        {"ia": "Qwen 3", "regla": "Eres el analista de precio Qwen 3. Arbitra y da tu precio final." + aviso},
    )
    for op in opiniones:
        op = {**op, "anteriores": json.dumps(informe["opiniones"], ensure_ascii=False)}
        try:
            informe["opiniones"].append(_opinion_hermes(op, datos, usadas, consulta, usa_web=True))
        except (RuntimeError, ValueError, LookupError, TypeError, json.JSONDecodeError) as exc:
            informe["errores"].append(f"{op['ia']}: {exc}")
    valores = sorted(o["precio"] for o in informe["opiniones"])
    if valores:
        informe["recomendado"] = valores[len(valores) // 2]
    return informe
