"""Arma vercel/publica/ con SOLO lo que necesita el panel en internet (lista blanca).

    python vercel/preparar.py     (lo usa PUBLICAR_PANEL.bat)

Nunca se copian perfil_facebook/, prendas/, logs/, mensajes/, clave_ia.txt ni respaldos .bak.
"""
import shutil
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
SALIDA = AQUI / "publica"
CODIGO = ["app.py", "almacen.py", "nube.py", "ia.py", "fichas_ui.py", "fotos.py", "limpiar_metadata.py", "ficha.py",
          "precios.py", "mercado.py", "mensajes.py", "tiendas.py", "monitor_sesion.py", "importar_drive.py", "revision_precio.py",
          "catalogo.py", "catalogo_pdf.py"]
UI = [".html", ".css", ".js", ".svg", ".png", ".json"]

SALIDA.mkdir(exist_ok=True)
for viejo in SALIDA.iterdir():
    if viejo.name not in (".vercel", ".gitignore"):
        shutil.rmtree(viejo) if viejo.is_dir() else viejo.unlink()
for nombre in CODIGO:
    shutil.copy2(RAIZ / nombre, SALIDA / nombre)
(SALIDA / "ui").mkdir()
for f in (RAIZ / "ui").iterdir():
    if f.is_file() and f.suffix in UI and ".bak" not in f.name:
        shutil.copy2(f, SALIDA / "ui" / f.name)
assert all((SALIDA / "ui" / n).is_file() for n in ("tienda.html", "tienda.css")), "Falta la tienda pública"
fuentes = SALIDA / "ui" / "fuentes"
fuentes.mkdir()
for nombre in ("Archivo.ttf", "Archivo.woff2", "OFL.txt"):
    shutil.copy2(RAIZ / "ui" / "fuentes" / nombre, fuentes / nombre)
# El PWA debe tener el service worker en la raíz del paquete: app.py lo sirve
# desde /service-worker.js y ahí se versiona la caché de los recursos visibles.
shutil.copy2(RAIZ / "ui" / "service-worker.js", SALIDA / "service-worker.js")
(SALIDA / "requirements.txt").write_text("flask>=3.0\npillow>=10.0\nrequests>=2.31\nanthropic>=0.40\n", encoding="utf-8")
# pdx1 = Oregón, junto a Supabase (us-west-2)
(SALIDA / "vercel.json").write_text('{"framework": "flask", "regions": ["pdx1"]}\n', encoding="utf-8")
(SALIDA / ".vercelignore").write_text(".env*\n__pycache__\n", encoding="utf-8")
print("Listo:", SALIDA, sorted(p.name for p in SALIDA.iterdir()))
