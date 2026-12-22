import sys
sys.stdout.reconfigure(encoding="utf-8")
import shutil
from pathlib import Path
import hashlib

import importar_drive as imp
import almacen
from PIL import Image
import tempfile, json
from unittest import mock

def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12]

# Carpeta de DEMOSTRACIÓN aislada (fotos con nombres NORMALES, sin prenda_#_$$)
demo = Path(tempfile.mkdtemp(prefix="demo_carga_"))
print("Carpeta de demo:", demo)

prenda1 = demo / "Vestido rojo"; prenda1.mkdir()
Image.new("RGB", (300, 400), "firebrick").save(prenda1 / "IMG_0001.JPG")
Image.new("RGB", (120, 80), "salmon").save(prenda1 / "IMG_0002.png")
(prenda1 / "precio.txt").write_text("150", encoding="utf-8")

prenda2 = demo / "Zapato negro"; prenda2.mkdir()
Image.new("RGB", (200, 200), "black").save(prenda2 / "photo_1.jpg")
(prenda2 / "precio.txt").write_text("220", encoding="utf-8")

prenda3 = demo / "Camisa blanca"; prenda3.mkdir()   # SIN precio
Image.new("RGB", (150, 150), "white").save(prenda3 / "img.png")

Image.new("RGB", (50, 50), "gray").save(demo / "suelta.jpg")  # suelta en raíz -> se salta

originales = {}
for p in demo.rglob("*"):
    if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png"):
        originales[str(p.relative_to(demo))] = sha(p)
print("\n=== ORIGINALES ANTES (hash) ===")
for k in sorted(originales):
    print(f"  {k}: {originales[k]}")

# Aislado: almacen apunta a temp y vaciamos caché
prendas = demo / "_prendas"; config = demo / "_config.json"
config.write_text(json.dumps({"vendedor": {}}, ensure_ascii=False), encoding="utf-8")
parches = [
    mock.patch.object(almacen, "PRENDAS", prendas),
    mock.patch.object(almacen, "CONFIG", config),
    mock.patch.object(imp, "_texto_ia", lambda fb, cfg: "Prenda de demostrativo"),
    mock.patch.object(imp, "_texto_ocr", lambda fotos: ""),
]
for p in parches:
    p.start()
try:
    print("\n=== IMPORTANDO ===")
    n = imp.importar(demo)
    print("Creadas:", n)
    almacen._invalidar_inventario()
    print("\n=== LAS 3 PRENDAS NUEVAS (copias en el sistema) ===")
    nuevas = [d for d in almacen.todas() if d.get("origen") and str(d["origen"]).startswith("drive:prenda_") ]
    # filtrar solo las de esta demo por origen hash (las de demo son prenda_<hash>)
    nuevas = [d for d in almacen.todas() if any(h in str(d.get("origen","")) for h in ("12f93a","9194d2","e98838"))]
    for d in nuevas:
        desc = d["ficha"]["descripcion"]
        print(f"  título: {d['ficha']['titulo'][:50]}")
        print(f"     precio={d['ficha']['precio']}  estado={d['estado']}")
        print(f"     fotos COPIADAS en sistema: {[f.name for f in almacen.fotos(d['id'])]}")
        print(f"     ¿fecha de carga?:", "📅 Fecha de carga:" in desc)
        print()
finally:
    for p in parches:
        p.stop()

print("=== ORIGINALES DESPUÉS (hash) — ¿siguen igual? ===")
cambios = 0
for k in sorted(originales):
    igual = sha(demo / k) == originales[k]
    if not igual:
        cambios += 1
    print(f"  {k}: {'INTACTA' if igual else 'CAMBIADA'}")
print("Originales modificados:", cambios)

print("\n=== ORIGINALES SIGUEN EN SU CARPETA (nombre real) ===")
for carpeta in sorted(p for p in demo.iterdir() if p.is_dir() and not p.name.startswith("_")):
    print(f"  {carpeta.name}/ -> {sorted(p.name for p in carpeta.iterdir())}")
