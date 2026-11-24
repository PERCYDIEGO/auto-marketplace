"""Resumen de una prenda para la página (sin rutas del disco)."""

from __future__ import annotations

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
    return {
        "id": pid,
        "estado": d.get("estado", "borrador"),
        "estado_texto": ETIQUETA_ESTADO.get(d.get("estado", ""), d.get("estado", "")),
        "detalle": d.get("detalle", ""),
        "ficha": d.get("ficha") or {},
        "descripcion_original": d.get("descripcion_original", ""),
        "fotos": [f"/foto/{pid}/{n}" for n in fotos],
        "creado": d.get("creado"),
        "publicado": d.get("publicado"),
        "url": d.get("url", ""),
        "intentos": len(d.get("intentos") or []),
        "origen": "drive" if str(d.get("origen") or "").startswith("drive:") else "app",
        "clave_drive": str(d.get("origen") or "")[len("drive:"):].rsplit("_", 1)[0] if str(d.get("origen") or "").startswith("drive:") else "",
        "precio_pendiente": bool(d.get("precio_pendiente")),
        "precio_drive": _precio_drive(d),
        "vendido": d.get("vendido"),
        "precios": (d.get("precios") or [])[-5:],
        "texto_foto": d.get("texto_foto", ""),
    }
