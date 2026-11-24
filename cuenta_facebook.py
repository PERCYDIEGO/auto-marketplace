"""Una sola cuenta de Facebook, varias apps: Auto Marketplace se turna con Hipertex.

Auto Marketplace usa la MISMA cuenta de Facebook que Hipertex (avisos, publicar en grupos), cada una con su
propio Chrome. Si las dos hacen cosas a la vez (publicar en grupos + publicar en Marketplace + leer mensajes),
Facebook ve actividad automática simultánea en la cuenta y puede pedir verificación o bloquearla.

Regla: si Hipertex tiene tomado su candado del perfil (hipertex-publicar/datos/perfil_facebook_uso.json:
publicar en grupos, unirse, Reels…), Auto Marketplace NO abre Facebook en esa vuelta y lo deja para la
siguiente. Solo se LEE ese archivo: nunca se borra ni se toca nada de Hipertex (regla de coordinación).
El candado propio de Auto Marketplace es logs/navegador.lock (pid), por si Hipertex quiere respetarlo.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

HIPERTEX_CANDADO = Path(os.environ.get(
    "HIPERTEX_FB_CANDADO", r"D:\proyectos\hipertex\hipertex-publicar\datos\perfil_facebook_uso.json"))
MAX_HORAS = 12  # igual que Hipertex: un candado más viejo se considera abandonado


def _vivo(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        codigo = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(codigo))
        ctypes.windll.kernel32.CloseHandle(h)
        return codigo.value == 259
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def hipertex_ocupado(ruta: Path | None = None) -> str:
    """Motivo si Hipertex está usando Facebook ahora (p. ej. «publicar en grupos de Facebook»); '' si está libre."""
    ruta = ruta or HIPERTEX_CANDADO
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    try:
        pid = int(datos.get("pid") or 0)
    except (TypeError, ValueError):
        return ""
    if not _vivo(pid):
        return ""
    try:
        if datetime.fromisoformat(str(datos.get("desde"))) + timedelta(hours=MAX_HORAS) < datetime.now():
            return ""
    except ValueError:
        pass
    return str(datos.get("motivo") or "una tarea de Hipertex")
