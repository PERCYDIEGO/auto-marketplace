"""Publica en Facebook Marketplace las prendas en cola, una por una, con pausas.

    python publicar_marketplace.py                 # publica la cola (estado en_cola)
    python publicar_marketplace.py --ids ID1,ID2   # solo esas prendas
    python publicar_marketplace.py --revisar --ids ID  # llena el formulario y NO publica
    python publicar_marketplace.py --login         # solo iniciar sesión en Facebook
    python publicar_marketplace.py --importar      # pasa las carpetas de entrada/ a la cola
    python publicar_marketplace.py --precios       # precio de mercado de lo que espera aprobación
    python publicar_marketplace.py --mensajes      # lee la bandeja de Marketplace y envía tus respuestas

Cuida la cuenta: pausa al azar entre artículos, tope por día y horario (config.json > ritmo).
Si Facebook pide verificar la cuenta, se detiene y deja el resto en cola.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import almacen
import ficha as fichas
from marketplace_bot import (CAPTURAS_MERCADO, BotMarketplace, ErrorMarketplace,
                             ErrorSesion, ErrorSinConfirmar)

try:
    from mercadolibre_bot import BotMercadoLibre, ErrorMercadoLibre, ErrorSesionML
    MERCADOLIBRE_DISPONIBLE = True
except ImportError:
    MERCADOLIBRE_DISPONIBLE = False

RAIZ = Path(__file__).resolve().parent
LOGS = RAIZ / "logs"
ESTADO = LOGS / "publicador.json"
ENTRADA = RAIZ / "entrada"


def log(texto: str) -> None:
    linea = f"[{datetime.now():%H:%M:%S}] {texto}"
    print(linea, flush=True)
    LOGS.mkdir(exist_ok=True)
    with open(LOGS / "publicador.log", "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d} {linea}\n")


TURNO = LOGS / "navegador.lock"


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


def tomar_turno() -> bool:
    """Candado del navegador (un solo proceso con el perfil de Facebook). Atómico: O_CREAT|O_EXCL.
    Si el dueño del candado ya murió, se libera y se reintenta."""
    import atexit
    LOGS.mkdir(exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(TURNO, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                dueño = int(TURNO.read_text().strip() or 0)
            except (OSError, ValueError):
                dueño = 0
            if _vivo(dueño):
                return False
            try:
                TURNO.unlink()
            except OSError:
                return False
            continue
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        atexit.register(soltar_turno)
        return True
    return False


def soltar_turno() -> None:
    try:
        if int(TURNO.read_text().strip() or 0) == os.getpid():
            TURNO.unlink()
    except (OSError, ValueError):
        pass


def estado(**datos) -> None:
    almacen.escribir_json(ESTADO, {"pid": os.getpid(), "actualizado": almacen.ahora(), **datos})


def corriendo() -> dict | None:
    """Estado del publicador si su proceso sigue vivo."""
    datos = almacen.leer_json(ESTADO) or {}
    pid = int(datos.get("pid") or 0)
    if not pid or datos.get("terminado"):
        return None
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return None
        codigo = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(codigo))
        ctypes.windll.kernel32.CloseHandle(h)
        return datos if codigo.value == 259 else None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    return datos


def pendientes_entrada() -> list[Path]:
    if not ENTRADA.exists():
        return []
    return sorted(p for p in ENTRADA.iterdir() if p.is_dir() and not p.name.startswith("_"))


def importar_entrada() -> int:
    """entrada/<cualquier nombre>/ con descripcion.txt y fotos JPG/PNG → prenda en cola."""
    cfg = almacen.config()
    hechas = 0
    for c in pendientes_entrada():
        txt = c / "descripcion.txt"
        imgs = sorted(p for p in c.iterdir() if p.suffix.lower() in almacen.EXT_FOTO)
        if not txt.is_file() or not imgs:
            log(f"[entrada] {c.name}: falta descripcion.txt o fotos, se salta.")
            continue
        texto = txt.read_text(encoding="utf-8-sig").strip()
        f = fichas.generar(texto, cfg)
        fichas.con_fecha_carga(f)  # añade «📅 Fecha de carga» a la descripción que se publica
        errores = fichas.validar(f)
        if errores:
            log(f"[entrada] {c.name}: {' '.join(errores)} Corrige descripcion.txt.")
            continue
        import fotos as fotos_mod
        lista = [(f"{i:02d}.jpg", fotos_mod.normalizar(p.read_bytes())) for i, p in enumerate(imgs[:10], 1)]
        d = almacen.crear(texto, f, lista)
        almacen.actualizar(d["id"], lambda x: x.update(
            detalle="Pendiente: requiere una aprobación de admin."))
        hecha = c.with_name("_importadas")
        hecha.mkdir(exist_ok=True)
        c.rename(hecha / f"{c.name}-{d['id']}")
        log(f"[entrada] {c.name} → en cola: {f['titulo']}")
        hechas += 1
    return hechas


def ya_esta(titulo: str, texto_publicadas: str) -> bool:
    """True si el título ya aparece en «Tus publicaciones», completo o cortado por Facebook con «…»."""
    t = " ".join(titulo.lower().split())
    if len(t) < 8:
        return False
    if t in texto_publicadas:
        return True
    for trozo in texto_publicadas.split("…")[:-1]:
        i = trozo.rfind(t[:40])
        if i >= 0 and t.startswith(trozo[i:].strip()):
            return True
    return False


def titulo_repetido(p: dict) -> bool:
    """True si otra prenda publicada tiene el mismo título: en Facebook no se sabría cuál es cuál."""
    t = p["ficha"]["titulo"].lower()
    return any(x["id"] != p["id"] and x.get("estado") in ("publicado", "por_quitar")
               and str((x.get("ficha") or {}).get("titulo") or "").lower() == t for x in almacen.todas())


def ajustar(bot: BotMarketplace, quitar: list[dict], precios: list[dict]) -> None:
    """Quita de Marketplace las vendidas y edita los precios cambiados. Un fallo no frena el resto."""
    sesion = getattr(bot, "sesion", None)
    cuenta_en_uso = sesion.get("cuenta") if isinstance(sesion, dict) else None

    def otra_cuenta(p):
        cid = p.get("cuenta_fb")
        if not cid or not cuenta_en_uso or cid == cuenta_en_uso:
            return False
        fallo(p, f"Se publicó con otra cuenta de Facebook ({cid}); conéctala para quitarla o cambiar su precio.")
        return True

    def fallo(p, detalle):
        # Relanzada: queda en «Con error» para decidir ahí, no en cola reabriendo Chrome cada 15 min.
        if p.get("estado") in ("en_cola", "borrador", "error"):
            almacen.poner_estado(p["id"], "error", detalle)
        else:
            almacen.actualizar(p["id"], lambda d: d.update(detalle=detalle))

    for p in quitar:
        if otra_cuenta(p):
            continue
        f = p["ficha"]
        if titulo_repetido(p):
            almacen.poner_estado(p["id"], "vendido", "Vendida, pero no se pudo quitar sola: otra prenda publicada tiene el mismo "
                                 "título. Revisa «Tus publicaciones» y, si sigue ahí, quítala tú.",
                                 vendido=p.get("vendido") or almacen.ahora())
            log(f"✕ {f['titulo']}: vendida; hay otra con el mismo título, no se toca Marketplace.")
            continue
        log(f"✕ {f['titulo']}: vendida, se quita de Marketplace")
        try:
            bot.quitar_publicacion(p.get("url", ""), f["titulo"])
            almacen.poner_estado(p["id"], "vendido", "quitada de Marketplace", vendido=p.get("vendido") or almacen.ahora())
            log("   ✓ Quitada.")
        except ErrorSesion:
            raise
        except (ErrorMarketplace, OSError, RuntimeError) as exc:
            bot.captura(almacen.carpeta(p["id"]) / "error.png")
            almacen.actualizar(p["id"], lambda d: d.update(detalle=f"no se pudo quitar: {exc}"))
            log(f"   ✗ {exc} Se reintenta en la próxima corrida.")
        time.sleep(random.uniform(10, 25))
    for p in precios:
        if otra_cuenta(p):
            continue
        f = p["ficha"]
        log(f"$ {f['titulo']}: actualizando precio a S/ {f['precio']}")
        try:
            relanzada = p.get("estado") != "publicado"
            if relanzada and (errores := fichas.validar(f)):
                raise ErrorMarketplace(" ".join(errores))
            if titulo_repetido(p) and not p.get("url"):
                raise ErrorMarketplace("Otra prenda publicada tiene el mismo título y esta no tiene enlace guardado.")
            bot.cambiar_precio(p.get("url", ""), f["titulo"], f["precio"], f.get("descripcion", ""))

            def guardar(d):
                if d["ficha"].get("precio") == f["precio"]:  # si cambió mientras se editaba, sigue pendiente
                    d.pop("precio_pendiente", None)
                else:
                    d["precio_pendiente"] = True
                d["detalle"] = f"precio actualizado a S/ {f['precio']} en Marketplace"
                if relanzada:  # sin sumar a «intentos»: editar no es publicar y no gasta el tope
                    d.update(estado="publicado", publicado=d.get("publicado") or almacen.ahora(),
                             detalle="El anuncio ya existía: se editaron precio y descripción en Marketplace")
                    if cuenta_en_uso:
                        d["cuenta_fb"] = cuenta_en_uso

            almacen.actualizar(p["id"], guardar)
            log("   ✓ Anuncio existente editado." if relanzada else "   ✓ Precio actualizado.")
        except ErrorSesion:
            raise
        except (ErrorMarketplace, OSError, RuntimeError) as exc:
            bot.captura(almacen.carpeta(p["id"]) / "error.png")
            if relanzada and bot.anuncio_caido(p.get("url", "")):
                almacen.poner_estado(p["id"], "en_cola", "Su anuncio anterior ya no está en Facebook: se subirá como nuevo.",
                                     url="", url_anterior=p["url"])
                log("   Su anuncio ya no existe en Facebook: queda en cola para subirse como nuevo.")
                continue
            fallo(p, f"no se pudo cambiar el precio: {exc}" if not relanzada
                  else f"Ya tiene un anuncio y no se pudo editar: {exc}")
            log(f"   ✗ {exc} Se reintenta en la próxima corrida.")
        time.sleep(random.uniform(10, 25))


def reparar_trabadas() -> None:
    """Una prenda quedó «publicando» porque el proceso murió (PC apagada, Chrome cerrado): vuelve a la cola.
    No se duplica: antes de publicar se mira «Tus publicaciones» (ya_esta)."""
    for p in almacen.todas():
        if p.get("estado") == "publicando":
            almacen.poner_estado(p["id"], "en_cola", "Se interrumpió la publicación. Antes de reintentar se revisa si ya salió.")
            log(f"Reparada: «{p['ficha'].get('titulo', '')}» estaba trabada en «publicando»; vuelve a la cola.")


def _catalogo_hoy() -> Path | None:
    """El catálogo PDF recién hecho, listo para adjuntar. None si no se pudo hacer (el mensaje sale igual)."""
    import catalogo_pdf
    try:
        datos, _, nombre = catalogo_pdf.actual()
        ruta = RAIZ / "logs" / nombre
        ruta.write_bytes(datos)
        return ruta
    except Exception as exc:  # noqa: BLE001 - sin catálogo la respuesta con el WhatsApp sigue sirviendo
        log(f"   ✗ No se pudo hacer el catálogo PDF: {exc}")
        return None


def _mandar_catalogo(bot, fila: dict, item_id: str, pdf: Path | None) -> None:
    """Adjunta el catálogo tras el mensaje automático. Se intenta una vez; si falla, se avisa en la página."""
    import mensajes as msj
    try:
        if pdf is None:
            raise ErrorMarketplace("No se pudo preparar el PDF.")
        bot.adjuntar_en_chat(fila, pdf)
        log(f"   ✓ Catálogo PDF enviado a {fila['comprador']}.")
    except ErrorMarketplace as exc:
        # veces_antes=None: que la relectura del chat no borre el aviso (el texto sí salió).
        msj.marcar(item_id, "sin_confirmar", "El mensaje sí salió, pero el catálogo PDF no se confirmó. "
                   "Mira la conversación en Marketplace.", veces_antes=None)
        log(f"   ✗ Catálogo a {fila['comprador']}: {exc}")


def _consejo_sesion(texto: str) -> str:
    """Un monitor lento no es una sesión caída: no mandar a reconectar una cuenta sana."""
    import monitor_sesion
    if monitor_sesion.MONITOR_CALLADO in texto:
        return "Se vuelve a intentar solo en unos minutos."
    return "Abre «Cargar prenda» y conecta Facebook de nuevo."


def revisar_mensajes(max_abrir: int = 8) -> int:
    """Lee la bandeja de VENTA de Marketplace (solo conversaciones de tus prendas) con Chrome oculto,
    guarda los mensajes nuevos y envía las respuestas que escribiste en la página /mensajes.
    Cada respuesta se reserva con mensajes.tomar() justo antes de escribirla (si la cancelaste, no sale)
    y se intenta UNA vez: si Facebook no confirma, queda «sin confirmar» y nunca se reintenta sola."""
    import mensajes as msj
    estado(modo="mensajes", total=0, hechas=0)
    enviados = 0
    try:
        with BotMarketplace(headless=True) as bot:
            filas = bot.bandeja()
            if not filas and msj.conversaciones():  # antes había chats: la página no terminó de cargar
                raise ErrorMarketplace("La bandeja de Facebook no cargó. Se vuelve a intentar en la próxima revisión.")
            for f in filas:
                f["titulo"] = f["titulo"] or msj.titulo_conocido(f)
            claves, abiertas = set(), 0
            sin_abrir, repetidas = set(), set()  # compradores con un chat aún sin prenda · claves con dos chats iguales
            # Primero las ya identificadas: así un chat nuevo nunca se mezcla con uno guardado.
            for orden, f in sorted(enumerate(filas), key=lambda x: not x[1]["titulo"]):
                conocida = bool(f["titulo"])
                if conocida:
                    k, cambio = msj.actualizar_fila(f, orden)
                    claves.add(k)
                    if not cambio:
                        continue
                if abiertas >= max_abrir:
                    if not conocida:
                        sin_abrir.add(f["comprador"])
                    continue
                abiertas += 1
                try:
                    etiquetas = bot.abrir_chat(f)
                except ErrorMarketplace as exc:
                    log(f"   ✗ {f['comprador']}: {exc}")
                    if not conocida:
                        sin_abrir.add(f["comprador"])
                    continue
                if not conocida:
                    k = msj.clave(f["comprador"], f["titulo"])
                    if k in claves:
                        # shortcut: dos compradores con el mismo nombre y prenda no se distinguen; separar por perfil si pasa seguido
                        repetidas.add(k)
                        log(f"   ✗ {f['comprador']}: hay dos conversaciones iguales de «{f['titulo']}». Míralas en Facebook.")
                        continue
                    msj.actualizar_fila(f, orden)
                    claves.add(k)
                msj.guardar_lectura(f, k, etiquetas)
                msj.confirmar_por_lectura(k)
                bot.cerrar_chats()
                time.sleep(random.uniform(1.5, 3))
            autos = msj.encolar_autos(claves - repetidas, almacen.config())
            if autos:
                log(f"Respuesta automática para {autos} conversación(es) nueva(s).")
            pdf = _catalogo_hoy() if any(x.get("catalogo") for x in msj.pendientes()) else None
            for f in filas:
                k = msj.clave(f["comprador"], f["titulo"])
                if not f["titulo"] or not msj.pendientes(k):
                    continue
                if k in repetidas:
                    for x in msj.pendientes(k):
                        msj.marcar(x["id"], "error", "Hay dos conversaciones iguales: respóndela desde Facebook. No se envió.")
                    continue
                if f["comprador"] in sin_abrir:
                    log(f"   · {f['comprador']}: falta identificar otro chat con ese nombre. Se envía en la próxima revisión.")
                    continue
                try:
                    msj.guardar_lectura(f, k, bot.abrir_chat(f))
                    msj.confirmar_por_lectura(k)
                except ErrorMarketplace as exc:
                    log(f"   ✗ {f['comprador']}: {exc}")
                    msj.anotar(k, f"No se pudo abrir el chat. Se reintenta solo. {exc}")
                    continue
                # Se vuelve a leer la cola AHORA (pudiste cancelar mientras se abría el chat).
                for x in msj.pendientes(k):
                    if msj.respondida_aparte(x):
                        msj.marcar(x["id"], "error", "Ya contestaste este chat desde Facebook. No se envió.")
                        continue
                    if not msj.tomar(x["id"]):
                        continue  # cancelada o tomada por otro: no se envía
                    try:
                        bot.enviar_en_chat(f, x["texto"])
                        msj.marcar(x["id"], "enviado")
                        enviados += 1
                        log(f"   ✓ Respuesta enviada a {f['comprador']}.")
                        if x.get("catalogo"):
                            _mandar_catalogo(bot, f, x["id"], pdf)
                    except ErrorSinConfirmar:
                        msj.marcar(x["id"], "sin_confirmar", msj.SIN_CONFIRMAR)
                        log(f"   ? {f['comprador']}: Facebook no confirmó el envío.")
                    except ErrorMarketplace as exc:  # no se llegó a pulsar Enter: no salió
                        msj.marcar(x["id"], "error", str(exc))
                        log(f"   ✗ No se envió a {f['comprador']}: {exc}")
                    time.sleep(random.uniform(2, 4))
                # El chat sigue abierto: se relee ahí, porque la fila ya cambió con tu respuesta.
                msj.guardar_mensajes(k, msj.leer_etiquetas(bot.etiquetas_abiertas(f)))
                msj.confirmar_por_lectura(k)
                bot.cerrar_chats()
                time.sleep(random.uniform(1.5, 3))
            # Conversaciones que esta vez no se vieron en la bandeja: siguen pendientes hasta que venzan.
            for x in msj.pendientes():
                comprador = (msj.conversaciones().get(x["clave"]) or {}).get("comprador")
                if x["clave"] not in claves and comprador not in sin_abrir:
                    msj.anotar(x["clave"], "No encontré este chat en la bandeja de Facebook. Se reintenta solo.")
        msj.guardar_estado(revisado=almacen.ahora(), error="")
        log(f"Mensajes: {len(filas)} conversación(es) revisadas, {enviados} respuesta(s) enviadas.")
    except ErrorSesion as exc:
        msj.guardar_estado(revisado=almacen.ahora(), error=f"{exc} {_consejo_sesion(str(exc))}")
        log(f"✗ Mensajes: {exc}")
    except ErrorMarketplace as exc:
        msj.guardar_estado(revisado=almacen.ahora(), error=str(exc))
        log(f"✗ Mensajes: {exc}")
    except Exception as exc:  # noqa: BLE001 - nube o navegador caídos: que se vea en la página, no solo en el registro
        log(f"✗ Mensajes: {type(exc).__name__}: {exc}")
        msj.guardar_estado(revisado=almacen.ahora(), error="La revisión se cortó. Se vuelve a intentar sola.")
    finally:
        estado(modo="mensajes", terminado=True, total=0, hechas=enviados)
    return 0


def buscar_precios(ids: list[str], maximo: int = 12) -> int:
    """Busca en Marketplace Lima prendas parecidas a las que esperan aprobación y guarda el precio de mercado
    (mediana − descuento) en cada una. Solo lee: no publica ni cambia nada en Facebook."""
    import mercado
    import monitor_sesion
    cfg = almacen.config()
    sesion = monitor_sesion.sesion_precios(cfg)
    if sesion.get("motivo"):
        log(f"✗ No se buscan precios: {sesion['motivo']}")
        estado(modo="precios", terminado=True, total=0, hechas=0)
        return 1
    if ids:
        prendas = [p for p in (almacen.leer(i) for i in ids) if p and mercado.consulta_de(p)]
    else:
        prendas = mercado.pendientes(almacen.todas())
    prendas = prendas[:maximo]  # pocas búsquedas por vuelta: Facebook desconfía de quien busca sin parar
    if not prendas:
        log("Precios de mercado: no hay prendas por consultar.")
        estado(modo="precios", terminado=True, total=0, hechas=0)
        return 0
    descuento = mercado.descuento()
    total, hechas = len(prendas), 0
    estado(modo="precios", total=total, hechas=0)
    import tiendas
    cache: dict[str, list[dict]] = {}  # «vestido zara» se busca una sola vez aunque haya 5 vestidos Zara
    cache_tienda: dict[str, list[dict]] = {}
    try:
        log(f"Busco precios con la cuenta {sesion['nombre']} ({sesion['cuenta']}) elegida en el Monitor. Espero su turno…")
        with monitor_sesion.turno_perfil(sesion), BotMarketplace(headless=True, sesion=sesion) as bot:
            bot.abrir(espera_login=20)
            for n, p in enumerate(prendas, 1):
                consulta = mercado.consulta_de(p)
                estado(modo="precios", total=total, hechas=hechas, actual=p["id"], titulo=p["ficha"].get("titulo", ""))
                log(f"({n}/{total}) Precio de mercado: «{consulta}» — {p['ficha'].get('titulo', '')}")
                try:
                    if consulta not in cache:
                        vistos = bot.buscar_marketplace(mercado.url_busqueda(consulta), capturas_dir=CAPTURAS_MERCADO)
                        time.sleep(random.uniform(8, 15))
                        if mercado.es_nueva(p):
                            # Búsquedas solo de ropa NUEVA (la primera trae casi todo usado): con 3 o más
                            # anuncios de nuevas se compara solo con esas y la confianza sube con razón.
                            for extra in (" nuevo", " con etiqueta"):
                                urls = {m["url"] for m in vistos}
                                vistos += [m for m in bot.buscar_marketplace(mercado.url_busqueda(consulta + extra),
                                                                             capturas_dir=CAPTURAS_MERCADO)
                                           if m["url"] not in urls]
                                time.sleep(random.uniform(8, 15))
                        cache[consulta] = vistos
                except ErrorSesion as exc:
                    log(f"   ✗ {exc} Se detiene la búsqueda.")
                    break
                except (ErrorMarketplace, OSError, RuntimeError) as exc:
                    log(f"   ✗ {exc}")
                    continue
                r = mercado.calcular(cache[consulta], mercado.palabra_de(p), mercado.marca_de(p), descuento,
                                     nueva=mercado.es_nueva(p), detalles=mercado.detalles_de(p))
                r.update(consulta=consulta, fecha=almacen.ahora(), busqueda=mercado.url_busqueda(consulta),
                         descuento=descuento)
                # Precio NUEVO en tienda (Falabella): solo con marca; si no responde, se sigue sin él.
                marca = mercado.marca_de(p)
                if marca:
                    try:
                        if consulta not in cache_tienda:
                            cache_tienda[consulta] = tiendas.buscar_falabella(consulta)
                        r["tienda"] = tiendas.calcular(cache_tienda[consulta], mercado.palabra_de(p), marca)
                        r["tienda"]["busqueda"] = tiendas.FALABELLA.format(q=consulta.replace(" ", "+"))
                    except tiendas.ErrorTienda as exc:
                        log(f"   (tienda) {exc}")
                almacen.actualizar(p["id"], lambda d, r=r: d.update(mercado=r))
                hechas += 1
                t = r.get("tienda") or {}
                log(f"   → {'S/ ' + str(r['precio']) if r['precio'] else 'sin suficientes parecidos'} "
                    f"({r['n']} parecidos de {len(cache[consulta])} resultados)"
                    + (f" · en tienda nuevo: mediana S/ {t['mediana']:g} ({t['n']})" if t.get("n", 0) >= tiendas.MIN_TIENDA else ""))
    except (ErrorMarketplace, OSError) as exc:
        log(f"✗ {exc}")
        if not hechas:
            return 1
    finally:
        estado(modo="precios", terminado=True, total=total, hechas=hechas)
    import precios as reglas
    n = reglas.sincronizar()
    log(f"Precios de mercado: {hechas} de {total} consultadas; {n} ficha(s) con el precio propuesto.")
    return 0


def debate_precio(pid: str) -> int:
    from revision_precio import debatir, fuentes
    import precios

    prendas = [almacen.leer(pid)] if pid else almacen.todas()
    candidatas = []
    for d in prendas:
        if not d or d.get("estado") not in ("borrador", "error"):
            continue
        rev = fuentes(d)
        anterior = d.get("debate_precio") or {}
        firma_actual = rev["firma"] or rev.get("firma_opinion", "")
        completo = anterior.get("firma") == firma_actual and len(anterior.get("opiniones") or []) == 3
        if rev["puede_opinar"] and (pid or not completo):
            candidatas.append((d, rev))

    hechas = 0
    try:
        for d, rev in candidatas:
            estado(modo="debate", actual=d["id"], hechas=hechas, total=len(candidatas))
            informe = debatir(d, rev)

            def guardar(actual, rev=rev, informe=informe):
                nueva = fuentes(actual)
                if (actual.get("estado") in ("borrador", "error")
                        and (nueva["firma"] or nueva.get("firma_opinion", "")) == (rev["firma"] or rev.get("firma_opinion", ""))):
                    actual["debate_precio"] = informe

            almacen.actualizar(d["id"], guardar)
            hechas += 1
        if hechas:
            precios.sincronizar()
    finally:
        estado(modo="debate", terminado=True, hechas=hechas, total=len(candidatas))
    return 0


DETALLE_DUPLICADO = "Vimos un anuncio con este mismo título en tu Marketplace. Revisa si es esta prenda."


def publicacion_habilitada(d: dict) -> bool:
    return not d.get("posible_duplicado") and almacen.puede_publicar(d)


def tomar_ficha_para_publicar(pid: str) -> dict | None:
    """Cierra la revisión y toma la ficha antes de enviar nada a una plataforma."""
    class FichaNoDisponible(ValueError):
        pass

    def marcar(d):
        if d.get("estado") not in ("borrador", "error", "en_cola") or not publicacion_habilitada(d):
            raise FichaNoDisponible(pid)
        d.update(estado="publicando", detalle="")

    try:
        return almacen.actualizar(pid, marcar)
    except (FichaNoDisponible, FileNotFoundError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="")
    ap.add_argument("--revisar", action="store_true")
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--importar", action="store_true")
    ap.add_argument("--precios", action="store_true", help="busca el precio de mercado de las prendas por aprobar")
    ap.add_argument("--debate-precio", action="store_true", help="contrasta el precio con dos IA usando fuentes guardadas")
    ap.add_argument("--mensajes", action="store_true", help="lee la bandeja de Marketplace y envía tus respuestas")
    ap.add_argument("--mercadolibre", action="store_true", help="usa MercadoLibre en lugar de Facebook Marketplace")
    a = ap.parse_args()

    otro = corriendo()
    if (otro and int(otro.get("pid", 0)) != os.getpid()) or not tomar_turno():
        log("Ya hay un publicador abierto. Ciérralo antes de abrir otro.")
        return 2

    if a.debate_precio:
        return debate_precio(a.ids) if not a.ids or almacen.ID_OK.fullmatch(a.ids) else 1
    reparar_trabadas()
    if a.mensajes:
        import mensajes as msj
        msj.guardar_estado(empezo=almacen.ahora())  # lo que se escriba desde aquí pide otra vuelta (mensajes.toca_enviar)
    if not a.login:
        import cuenta_facebook
        motivo = cuenta_facebook.hipertex_ocupado()
        if motivo:
            # Misma cuenta de Facebook: no se hace actividad a la vez que Hipertex (Facebook lo castiga).
            log(f"Hipertex está usando la cuenta de Facebook ({motivo}). Lo hago en la próxima vuelta.")
            estado(terminado=True, total=0, hechas=0, mensaje=f"esperando: {motivo}")
            if a.mensajes:
                msj.guardar_estado(error="La cuenta de Facebook está ocupada con otra tarea. Lo intento de nuevo en unos minutos.")
            return 0

    if a.mensajes:
        return revisar_mensajes()
    if a.precios:
        return buscar_precios([x.strip() for x in a.ids.split(",") if x.strip()])

    if a.mercadolibre:
        if not MERCADOLIBRE_DISPONIBLE:
            log("MercadoLibre no está disponible. Instala mercadolibre_bot.py")
            return 1
        return publicar_mercadolibre(a)

    cfg = almacen.config()
    ritmo = cfg.get("ritmo") or {}
    if a.importar or not a.ids:
        n = importar_entrada()
        if n:
            log(f"{n} prenda(s) importadas de entrada/.")
        if a.importar:
            return 0

    if a.login:
        estado(modo="login", total=0, hechas=0)
        with BotMarketplace() as bot:
            bot.abrir()
            log("Sesión lista. Puedes cerrar esta ventana.")
        estado(modo="login", terminado=True)
        return 0

    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if ids:
        prendas = [almacen.leer(i) for i in ids]
        prendas = [p for p in prendas if p and (a.revisar or p.get("estado") != "publicado")]
    else:
        prendas = [p for p in reversed(almacen.todas()) if p.get("estado") == "en_cola"]
    if prendas:
        bloqueadas = [p for p in prendas if not publicacion_habilitada(p)]
        for p in bloqueadas:
            if p.get("estado") == "en_cola" and not p.get("posible_duplicado"):
                almacen.poner_estado(p["id"], "borrador", "Bloqueada: requiere fuentes vigentes y la aprobación de un admin.")
            log(f"Bloqueada: {p['ficha'].get('titulo', '')} requiere fuentes vigentes y la aprobación de un admin.")
        prendas = [p for p in prendas if publicacion_habilitada(p)]
    # Ajustes de lo ya publicado (desde Inventario o Drive): vendidas que se quitan y precios cambiados.
    # Se hacen a cualquier hora y no cuentan para el tope: no son publicaciones nuevas.
    quitar = [] if (ids or a.revisar) else [p for p in almacen.todas() if p.get("estado") == "por_quitar"]
    precios = [] if (ids or a.revisar) else [p for p in almacen.todas()
                                             if p.get("precio_pendiente") and p.get("estado") == "publicado"]
    # La que ya tiene anuncio se edita, no se duplica: a cualquier hora y sin gastar el tope.
    if not a.revisar:
        existentes = [p for p in prendas if re.search(r"item/\d+|listing_id=\d+", p.get("url") or "")]
        prendas = [p for p in prendas if p not in existentes]
        precios += existentes
    if not prendas and not precios and not quitar:
        log("No hay prendas para publicar.")
        estado(terminado=True, total=0, hechas=0)
        return 0

    if a.revisar:
        prendas = prendas[:1]
    elif prendas:
        hora = datetime.now().hour
        desde, hasta = int(ritmo.get("hora_desde", 8)), int(ritmo.get("hora_hasta", 21))
        cupo = int(ritmo.get("tope_diario", 8)) - almacen.publicadas_hoy()
        if not desde <= hora < hasta:
            log(f"Fuera del horario ({desde}:00 a {hasta}:00). Las prendas nuevas quedan en cola.")
            for p in prendas:
                if p["estado"] != "en_cola":
                    almacen.poner_estado(p["id"], "en_cola", f"esperando horario {desde}:00–{hasta}:00")
            prendas = []
        elif cupo <= 0:
            log("Ya se llegó al tope de hoy. Las prendas nuevas quedan en cola para mañana.")
            prendas = []
        else:
            if len(prendas) > cupo:
                log(f"Hoy quedan {cupo} publicaciones: el resto sigue en cola.")
            prendas = prendas[:cupo]
            for p in prendas:
                if p["estado"] != "en_cola":
                    almacen.poner_estado(p["id"], "en_cola", "")
        if not prendas and not precios and not quitar:
            estado(terminado=True, total=0, hechas=0, mensaje="fuera de horario o tope del día")
            return 0

    total, hechas = len(prendas), 0
    estado(modo="revisar" if a.revisar else "publicar", total=total, hechas=0)
    ubicacion = cfg.get("ubicacion_marketplace") or ""
    try:
        with BotMarketplace(headless=not a.revisar) as bot:  # solo «Revisar» necesita la ventana
            sesion = getattr(bot, "sesion", None)
            datos_cuenta = {"cuenta_fb": sesion["cuenta"]} if isinstance(sesion, dict) and "cuenta" in sesion else {}
            bot.abrir()
            ajustar(bot, quitar, precios)
            vistas = None if (a.revisar or not prendas) else bot.ya_publicadas()
            if prendas and not a.revisar and not vistas:
                log("No se pudo leer «Tus publicaciones»: las prendas nuevas siguen en cola para no repetir anuncios.")
                prendas = []
            for n, p in enumerate(prendas, 1):
                actual = almacen.leer(p["id"])
                if not actual or actual.get("estado") not in ("en_cola", "borrador", "error") or not publicacion_habilitada(actual):
                    continue
                p = actual
                pid, f = p["id"], p["ficha"]
                titulo = f.get("titulo", "")
                if vistas and p.get("duplicado_descartado") != titulo and ya_esta(titulo, vistas):
                    almacen.poner_estado(pid, "error", DETALLE_DUPLICADO,
                                         posible_duplicado={"titulo": titulo, "fecha": almacen.ahora(), **datos_cuenta})
                    log(f"({n}/{total}) {titulo}: {DETALLE_DUPLICADO}")
                    continue
                errores = fichas.validar(f)
                if errores:
                    almacen.poner_estado(pid, "error", " ".join(errores))
                    log(f"({n}/{total}) {f.get('titulo')}: {' '.join(errores)}")
                    continue
                log(f"({n}/{total}) {f['titulo']}")
                estado(modo="revisar" if a.revisar else "publicar", total=total, hechas=hechas, actual=pid, titulo=f["titulo"])
                if not a.revisar:
                    tomada = tomar_ficha_para_publicar(pid)
                    if not tomada:
                        log("   La ficha cambió o perdió una aprobación.")
                        continue
                    f = tomada["ficha"]
                try:
                    bot.llenar(f, almacen.fotos(pid), pid, ubicacion)
                    if a.revisar:
                        log("   Formulario lleno. Revísalo en el navegador: si está bien, pulsa Siguiente y Publicar tú.")
                        log("   Cierra el navegador cuando termines.")
                        almacen.actualizar(pid, lambda d: d.update(detalle="revisado en el navegador " + almacen.ahora()))
                        estado(modo="revisar", total=1, hechas=0, actual=pid, titulo=f["titulo"], esperando=True)
                        bot.esperar_cierre()
                        break
                    ultima = almacen.leer(pid)
                    if (not ultima or ultima.get("estado") != "publicando" or not publicacion_habilitada(ultima)
                            or almacen.huella_ficha(ultima["ficha"]) != almacen.huella_ficha(f)):
                        if ultima and ultima.get("estado") == "publicando":
                            almacen.poner_estado(pid, "borrador", "La ficha cambió o perdió vigencia antes del envío.")
                        log("   Se bloqueó el envío: vuelve a revisar la ficha y sus fuentes.")
                        continue
                    url = bot.publicar()
                    url = bot.enlace_de(f["titulo"]) or url
                    hechas += 1
                    almacen.poner_estado(pid, "publicado", "publicado en Marketplace",
                                         publicado=almacen.ahora(), url=url, **datos_cuenta)
                    log(f"   ✓ Publicado. ({hechas}/{total})")
                except ErrorSesion as exc:
                    almacen.poner_estado(pid, "en_cola", str(exc))
                    bot.captura(almacen.carpeta(pid) / "error.png")
                    log(f"   ✗ {exc} Se detiene la tanda; el resto queda en cola.")
                    break
                except (ErrorMarketplace, OSError, RuntimeError) as exc:
                    bot.captura(almacen.carpeta(pid) / "error.png")
                    almacen.poner_estado(pid, "error", str(exc))
                    log(f"   ✗ {exc}")
                    campos = bot.sin_campos()
                    if campos:
                        log("   Campos que veo: " + ", ".join(campos))
                if n < total and not a.revisar:
                    espera = random.uniform(float(ritmo.get("pausa_min_minutos", 4)), float(ritmo.get("pausa_max_minutos", 9))) * 60
                    sig = datetime.fromtimestamp(time.time() + espera)
                    log(f"   Pausa de {espera / 60:.1f} min para cuidar la cuenta (sigue a las {sig:%H:%M}).")
                    estado(modo="publicar", total=total, hechas=hechas, siguiente=sig.isoformat(timespec="seconds"))
                    time.sleep(espera)
    except Exception as exc:  # noqa: BLE001 - también si se cerró Chrome a mitad (error de Playwright)
        texto = str(exc) if isinstance(exc, ErrorMarketplace) else "Se interrumpió por un error inesperado (detalle en logs/errores.log)."
        log(f"✗ {texto}")
        import traceback
        with open(LOGS / "errores.log", "a", encoding="utf-8") as f:  # la causa real, para poder corregirla
            f.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} publicar ===\n{traceback.format_exc()}")
        for p in prendas:
            d = almacen.leer(p["id"])
            if d and d.get("estado") == "publicando":
                # Pudo haber salido: la próxima vuelta revisa «Tus publicaciones» antes de subirla otra vez.
                almacen.poner_estado(p["id"], "en_cola", texto + " Antes de reintentar se revisa si ya salió.")
    finally:
        estado(terminado=True, total=total, hechas=hechas)
    log(f"Listo: {hechas} de {total} publicada(s).")
    return 0


def publicar_mercadolibre(a) -> int:
    if a.revisar:
        log("Mercado Libre no tiene una vista previa sin publicar.")
        return 1
    """Publica en MercadoLibre las prendas en cola."""
    from mercadolibre_bot import BotMercadoLibre, ErrorMercadoLibre, ErrorSesionML
    
    cfg = almacen.config()
    ml_cfg = cfg.get("mercado_libre") or {}
    
    if not ml_cfg.get("activo"):
        log("MercadoLibre no está activado en la configuración.")
        return 1
    
    reparar_trabadas()
    
    if a.login:
        estado(modo="login_ml", total=0, hechas=0)
        try:
            # Si no hay token/cookies válidos, abrir navegador para login interactivo
            if not ml_cfg.get("token") and not ml_cfg.get("cookies"):
                token, cookies = BotMercadoLibre.login_interactivo()
                almacen.guardar_config(lambda c: c.setdefault("mercado_libre", {}).update(
                    activo=True, token=token, cookies=cookies))
                log("Sesión de MercadoLibre guardada.")
            else:
                with BotMercadoLibre(cookies=ml_cfg.get("cookies"), token=ml_cfg.get("token")) as bot:
                    bot.iniciar_sesion()
                    log("Sesión de MercadoLibre lista.")
        except ErrorSesionML as exc:
            log(f"✗ Sesión: {exc}")
        except ErrorMercadoLibre as exc:
            log(f"✗ MercadoLibre: {exc}")
        finally:
            estado(modo="login_ml", terminado=True)
        return 0
    
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    if ids:
        prendas = [almacen.leer(i) for i in ids]
        prendas = [p for p in prendas if p and (a.revisar or p.get("estado") != "publicado")]
    else:
        prendas = [p for p in reversed(almacen.todas()) if p.get("estado") == "en_cola"]
    
    if not a.revisar:
        prendas = [p for p in prendas if p.get("estado") in ("en_cola", "borrador", "error") and publicacion_habilitada(p)]
        if not prendas:
            log("No hay prendas con precio validado y la aprobación de un admin para Mercado Libre.")
            return 0

    if a.revisar:
        prendas = prendas[:1]
    elif prendas:
        from datetime import datetime
        ritmo = cfg.get("ritmo") or {}
        hora = datetime.now().hour
        desde, hasta = int(ritmo.get("hora_desde", 8)), int(ritmo.get("hora_hasta", 21))
        cupo = int(ritmo.get("tope_diario", 8)) - almacen.publicadas_hoy()
        if not desde <= hora < hasta:
            log(f"Fuera del horario ({desde}:00 a {hasta}:00). Las prendas nuevas quedan en cola.")
            for p in prendas:
                if p["estado"] != "en_cola":
                    almacen.poner_estado(p["id"], "en_cola", f"esperando horario {desde}:00–{hasta}:00")
            prendas = []
        elif cupo <= 0:
            log("Ya se llegó al tope de hoy. Las prendas nuevas quedan en cola para mañana.")
            prendas = []
        else:
            if len(prendas) > cupo:
                log(f"Hoy quedan {cupo} publicaciones: el resto sigue en cola.")
            prendas = prendas[:cupo]
            for p in prendas:
                if p["estado"] != "en_cola":
                    almacen.poner_estado(p["id"], "en_cola", "")
        if not prendas:
            estado(terminado=True, total=0, hechas=0, mensaje="fuera de horario o tope del día")
            return 0
    
    total, hechas = len(prendas), 0
    estado(modo="revisar_ml" if a.revisar else "publicar_ml", total=total, hechas=0)
    
    try:
        with BotMercadoLibre(cookies=ml_cfg.get("cookies"), token=ml_cfg.get("token")) as bot:
            bot.iniciar_sesion()
            for n, p in enumerate(prendas, 1):
                actual = almacen.leer(p["id"])
                if not actual or actual.get("estado") not in ("en_cola", "borrador", "error") or not publicacion_habilitada(actual):
                    continue
                p = actual
                pid, f = p["id"], p["ficha"]
                errores = fichas.validar(f)
                if errores:
                    almacen.poner_estado(pid, "error", " ".join(errores))
                    log(f"({n}/{total}) {f.get('titulo')}: {' '.join(errores)}")
                    continue
                log(f"({n}/{total}) {f['titulo']}")
                estado(modo="revisar_ml" if a.revisar else "publicar_ml", total=total, hechas=hechas, actual=pid, titulo=f["titulo"])
                if not a.revisar:
                    tomada = tomar_ficha_para_publicar(pid)
                    if not tomada:
                        continue
                    f = tomada["ficha"]
                try:
                    url = bot.publicar(f, almacen.fotos(pid))
                    hechas += 1
                    almacen.poner_estado(pid, "publicado", "publicado en MercadoLibre", publicado=almacen.ahora(), url=url)
                    log(f"   ✓ Publicado en MercadoLibre. ({hechas}/{total})")
                except ErrorSesionML as exc:
                    almacen.poner_estado(pid, "en_cola", str(exc))
                    log(f"   ✗ {exc} Se detiene la tanda; el resto queda en cola.")
                    break
                except (ErrorMercadoLibre, OSError, RuntimeError) as exc:
                    log(f"   ✗ {exc}")
                    almacen.poner_estado(pid, "error", str(exc))
                if n < total and not a.revisar:
                    import random
                    pausa = random.uniform(float(ritmo.get("pausa_min_minutos", 4)), float(ritmo.get("pausa_max_minutos", 9))) * 60
                    from datetime import datetime
                    sig = datetime.fromtimestamp(time.time() + pausa)
                    log(f"   Pausa de {pausa / 60:.1f} min para cuidar la cuenta (sigue a las {sig:%H:%M}).")
                    estado(modo="publicar_ml", total=total, hechas=hechas, siguiente=sig.isoformat(timespec="seconds"))
                    time.sleep(pausa)
    except Exception as exc:
        log(f"✗ {exc}")
        import traceback
        with open(LOGS / "errores.log", "a", encoding="utf-8") as f:
            f.write(f"\n=== {datetime.now():%Y-%m-%d %H:%M:%S} mercadolibre ===\n{traceback.format_exc()}")
        for p in prendas:
            d = almacen.leer(p["id"])
            if d and d.get("estado") == "publicando":
                almacen.poner_estado(p["id"], "en_cola", str(exc) + " Antes de reintentar se revisa si ya salió.")
    finally:
        estado(terminado=True, total=total, hechas=hechas)
    log(f"Listo: {hechas} de {total} publicada(s) en MercadoLibre.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
