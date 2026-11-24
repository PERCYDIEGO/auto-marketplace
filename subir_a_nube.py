"""Copia a Supabase lo que hoy está en archivos: prendas (con fotos), config.json y mensajes/*.json.

    python subir_a_nube.py            # copia (los archivos locales NO se tocan ni se borran)
    python subir_a_nube.py --revisar  # solo compara local vs nube

Se puede correr varias veces: vuelve a escribir lo mismo. Ojo: lo que haya en la nube se reemplaza por
lo local, así que úsalo ANTES de activar AM_NUBE=1, no después.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ["AM_NUBE"] = "1"  # solo dentro de este script
import nube  # noqa: E402

RAIZ = Path(__file__).resolve().parent
PRENDAS = RAIZ / "prendas"


def leer(ruta: Path):
    return json.loads(ruta.read_text(encoding="utf-8-sig"))


def locales() -> dict[str, Path]:
    """clave en la nube -> archivo local."""
    salida = {}
    for pj in sorted(PRENDAS.glob("*/prenda.json")) + sorted(PRENDAS.glob("_borradas/*/prenda.json")):
        salida[pj.relative_to(RAIZ).as_posix()] = pj
    if (RAIZ / "config.json").is_file():
        salida["config.json"] = RAIZ / "config.json"
    for m in sorted((RAIZ / "mensajes").glob("*.json")):
        salida[m.relative_to(RAIZ).as_posix()] = m
    return salida


def main() -> None:
    if not nube.activa():
        sys.exit("Faltan SUPABASE_URL y SUPABASE_SECRET_KEY en ~/.secretos/auto-marketplace.env")
    revisar = "--revisar" in sys.argv
    docs = locales()
    en_nube = {k: d for k, d in nube.doc_listar("")}
    fotos = 0
    for clave, ruta in docs.items():
        datos = leer(ruta)
        if revisar:
            print(("igual  " if en_nube.get(clave) == datos else "DISTINTO" if clave in en_nube else "FALTA  "), clave)
            continue
        if clave.startswith("prendas/"):
            pid = ruta.parent.name
            for nombre in datos.get("fotos") or []:
                f = ruta.parent / nombre
                if f.is_file():
                    nube.foto_subir(pid, nombre, f.read_bytes())
                    fotos += 1
        nube.doc_guardar(clave, datos)
        print("subido", clave)
    if not revisar:
        print(f"\nListo: {len(docs)} documentos y {fotos} fotos en Supabase.")


if __name__ == "__main__":
    main()
