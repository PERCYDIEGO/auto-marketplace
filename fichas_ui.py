"""Resumen de una prenda para la página (sin rutas del disco)."""

from __future__ import annotations

import almacen
import catalogo

ETIQUETA_ESTADO = {
    "borrador": "Borrador",
    "en_cola": "En cola",
    "publicando": "Publicando",
    "publicado": "Publicado",
    "error": "Con error",
    "por_quitar": "Vendida · quitando de Marketplace",
    "vendido": "Vendida",
    "descartado": "Descartada",
}


def _precio_drive(d: dict) -> int | None:
    o = str(d.get("origen") or "")
    if not o.startswith("drive:"):
        return None
    try:
        return int(o.rsplit("_", 1)[1])
    except (IndexError, ValueError):
        return None


def resumen(d: dict) -> dict:
    pid = d["id"]
    fotos = d.get("fotos") or []
    aprobaciones = almacen.aprobaciones(d)
    return {
        "id": pid,
        "numero_prenda": d.get("numero_prenda"),
        "codigo_prenda": d.get("codigo_prenda") or (f"Prenda {int(d['numero_prenda']):03d}" if str(d.get("numero_prenda", "")).isdigit() else ""),
        "estado": d.get("estado", "borrador"),
        "estado_texto": ETIQUETA_ESTADO.get(d.get("estado", ""), d.get("estado", "")),
        "detalle": d.get("detalle", ""),
        "ficha": d.get("ficha") or {},
        "speech": catalogo.partes_speech(d),
        "speech_propio": bool(d.get("speech")),
        "descripcion_original": d.get("descripcion_original", ""),
        "fotos": [f"/foto/{pid}/{n}" for n in fotos],
        "creado": d.get("creado"),
        "publicado": d.get("publicado"),
        "url": d.get("url", ""),
        "intentos": len(d.get("intentos") or []),
        "origen": "drive" if str(d.get("origen") or "").startswith("drive:") else "app",
        "clave_drive": str(d.get("origen") or "")[len("drive:"):].rsplit("_", 1)[0] if str(d.get("origen") or "").startswith("drive:") else "",
        "precio_pendiente": bool(d.get("precio_pendiente")),
        "posible_duplicado": d.get("posible_duplicado"),
        **({"costo": d["costo"]} if "costo" in d else {}),
        "precio_drive": _precio_drive(d),
        "vendido": d.get("vendido"),
        "precios": (d.get("precios") or [])[-5:],
        "texto_foto": d.get("texto_foto", ""),
        "aprobaciones": len(aprobaciones),
        "aprobaciones_requeridas": almacen.APROBACIONES_REQUERIDAS,
        "puede_publicar": not d.get("posible_duplicado") and almacen.puede_publicar(d),
    }
