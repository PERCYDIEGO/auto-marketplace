"""Trabajador de la PC para el panel en internet (Vercel).

    python trabajador.py        (lo abre TRABAJADOR.bat; déjalo prendido)

Cada 5 s mira la tabla `tareas` de Supabase (lo que pediste desde el celular: publicar, buscar precios,
revisar mensajes, conectar Facebook) y lanza publicar_marketplace.py igual que la página local.
Cada 30 s avisa en `pc/estado` que la PC está prendida, si el publicador trabaja y si Facebook tiene sesión.

Solo hace algo si el modo nube está activo (AM_NUBE=1 en ~/.secretos/auto-marketplace.env).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import nube

RAIZ = Path(__file__).resolve().parent
LOG = RAIZ / "logs" / "trabajador.log"
BANDERAS_OK = {"--login", "--revisar", "--precios", "--mensajes", "--debate-precio"}


def log(texto: str) -> None:
    linea = f"{datetime.now():%Y-%m-%d %H:%M:%S} {texto}"
    print(linea, flush=True)
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(linea + "\n")


def valida(args) -> list[str] | None:
    """Solo publicar_marketplace.py con sus opciones conocidas (nada de comandos libres desde internet)."""
    import almacen
    if not isinstance(args, list) or not args or args[0] != "publicar_marketplace.py":
        return None
    salida, i = [], 1
    while i < len(args):
        a = str(args[i])
        if a in BANDERAS_OK:
            salida.append(a)
        elif a == "--ids" and i + 1 < len(args):
            ids = [x for x in str(args[i + 1]).split(",") if almacen.ID_OK.match(x)]
            if not ids:
                return None
            salida += ["--ids", ",".join(ids)]
            i += 1
        else:
            return None
        i += 1
    return salida


def python() -> str:
    venv = RAIZ / ".venv" / "Scripts" / "python.exe"
    return str(venv) if venv.exists() else sys.executable


def lanzar(extra: list[str], consola: bool) -> None:
    entorno = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    bandera = "CREATE_NEW_CONSOLE" if consola else "CREATE_NO_WINDOW"
    subprocess.Popen([python(), "-u", str(RAIZ / "publicar_marketplace.py"), *extra], cwd=str(RAIZ), env=entorno,
                     creationflags=getattr(subprocess, bandera, 0))


def latido() -> None:
    from app import _sesion_guardada
    from publicar_marketplace import corriendo
    nube.doc_guardar("pc/estado", {"latido": time.time(), "hora": datetime.now().isoformat(timespec="seconds"),
                                   "equipo": socket.gethostname(), "corriendo": corriendo(),
                                   "facebook": _sesion_guardada()})


def una_vuelta() -> None:
    from publicar_marketplace import corriendo
    for t in nube.tareas_pendientes():
        extra = valida(t.get("args"))
        if extra is None:
            nube.tarea_marcar(t["id"], "rechazada", "tarea no permitida")
            log(f"tarea {t['id']} rechazada: {t.get('args')}")
            continue
        if corriendo():
            return  # el navegador está ocupado: la tarea espera a la siguiente vuelta
        if nube.tarea_marcar(t["id"], "lanzada"):
            log(f"tarea {t['id']}: publicar_marketplace.py {' '.join(extra)}")
            lanzar(extra, bool(t.get("consola")))
            time.sleep(20)  # lo que tarda el publicador en anotarse como "corriendo"
            return


def respuesta_automatica() -> None:
    """Con la respuesta automática prendida, revisa la bandeja aunque nadie tenga la página abierta."""
    import almacen
    import mensajes
    from publicar_marketplace import corriendo
    cfg = almacen.config()
    if mensajes.auto_de(cfg)["activa"] and mensajes.toca_revisar(cfg) and not corriendo():
        lanzar(["--mensajes"], False)
        time.sleep(20)


def main() -> None:
    if not nube.activa():
        print("El modo nube está apagado (falta AM_NUBE=1 en ~/.secretos/auto-marketplace.env). No hay nada que hacer.")
        return
    log(f"trabajador prendido en {socket.gethostname()}")
    ultimo_latido = ultima_auto = 0.0
    while True:
        try:
            if time.time() - ultimo_latido > 30:
                latido()
                ultimo_latido = time.time()
            una_vuelta()
            if time.time() - ultima_auto > 60:
                ultima_auto = time.time()
                respuesta_automatica()
        except Exception as exc:  # noqa: BLE001 - internet caído un rato: se reintenta
            log(f"aviso: {exc}")
            time.sleep(25)
        time.sleep(5)


if __name__ == "__main__":
    main()
