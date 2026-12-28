"""Llena y publica un artículo en Facebook Marketplace con Playwright.

Usa el perfil administrado por el Monitor de scraping y respeta su turno de uso.
Facebook cambia su página seguido,
así que cada campo se busca por varios nombres (español e inglés) y, si algo no
se encuentra, se guarda una captura en la carpeta de la prenda para revisarla.
"""

from __future__ import annotations

import random
import re
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from fotos import lista_para_subir

import almacen
import monitor_sesion

RAIZ = Path(__file__).resolve().parent
FB = "https://www.facebook.com/"
CREAR = "https://www.facebook.com/marketplace/create/item"
VENDIENDO = "https://www.facebook.com/marketplace/you/selling"
MAX_FOTOS = 10
CAPTURAS_MERCADO = RAIZ / "capturas_mercado"

N_TITULO = ["Título", "Title"]
N_PRECIO = ["Precio", "Price"]
N_CATEGORIA = ["Categoría", "Category"]
N_ESTADO = ["Estado", "Condition"]
N_DESCRIPCION = ["Descripción", "Description"]
N_ETIQUETAS = ["Etiquetas de productos", "Etiquetas del producto", "Product tags"]
N_UBICACION = ["Ubicación", "Location"]
N_DISPONIBILIDAD = ["Disponibilidad", "Availability"]
DISPONIBILIDAD = {"En stock": ["Publicar como En stock", "En stock", "List as in stock"],
                  "Artículo único": ["Publicar como artículo único", "Artículo único", "List as single item"]}
ESTADO_EN = {"Nuevo": "New", "Usado - Como nuevo": "Used - Like new", "Usado - Buen estado": "Used - Good",
             "Usado - Aceptable": "Used - Fair"}
CATEGORIA_EN = {"Ropa y calzado de mujer": "Women's clothing & shoes", "Ropa y calzado de hombre": "Men's clothing & shoes",
                "Bebés y niños": "Baby & kids", "Bolsos y equipaje": "Bags & luggage", "Joyas y accesorios": "Jewelry & accessories"}


class ErrorMarketplace(RuntimeError):
    """No se pudo completar el formulario."""


class ErrorSesion(ErrorMarketplace):
    """Facebook pide iniciar sesión o verificar la cuenta: hace falta la persona."""


class ErrorSinConfirmar(ErrorMarketplace):
    """Se pulsó Enter pero el mensaje no apareció: puede haber salido. Nunca se reintenta solo."""

    def __init__(self, veces_antes: int = 0):
        super().__init__("Facebook no confirmó el envío.")
        self.veces_antes = veces_antes


def _pausa(a: float = 0.6, b: float = 1.4) -> None:
    time.sleep(random.uniform(a, b))


def _exigir_version(perfil: Path, ejecutable: Path) -> None:
    """No abrir un perfil con un Chromium más viejo que el último que lo usó: podría perder la sesión."""
    try:
        ultima = int((perfil / "Last Version").read_text(encoding="utf-8").split(".")[0])
    except (OSError, ValueError):
        return  # perfil que nunca se abrió
    versiones = [int(m.name.split(".")[0]) for m in ejecutable.parent.glob("*.manifest") if m.name[0].isdigit()]
    if not versiones or max(versiones) < ultima:
        raise ErrorMarketplace(f"El perfil del Monitor usa Chromium {ultima} y aquí hay {max(versiones, default='?')}. "
                               "Actualiza Playwright: pip install -r requirements.txt")


@dataclass
class BotMarketplace:
    headless: bool = False
    sesion: dict | None = None  # si se proporciona, el llamador ya tiene el turno
    _pw: object = field(default=None, repr=False)
    _ctx: object = field(default=None, repr=False)
    page: object = field(default=None, repr=False)
    _recursos: ExitStack = field(init=False, repr=False)

    def __enter__(self) -> "BotMarketplace":
        with ExitStack() as recursos:
            if self.sesion is None:
                sesion = monitor_sesion.sesion_publicar(almacen.config())
                if sesion.get("motivo"):
                    raise ErrorSesion(sesion["motivo"])
                print(f"Cuenta de Facebook: {sesion['nombre']}")
                print("Esperando turno para usar el perfil en el Monitor…")
                try:
                    recursos.enter_context(monitor_sesion.turno_perfil(sesion))
                except TimeoutError as exc:
                    raise ErrorMarketplace(str(exc)) from exc
                self.sesion = sesion
                recursos.callback(setattr, self, "sesion", None)
            recursos.callback(self._cerrar_navegador)
            self._abrir_lectura()
            self._recursos = recursos.pop_all()
            return self

    def _abrir_lectura(self) -> None:
        """Mismo navegador que el lector del Monitor (Chromium de Playwright): otro más viejo dañaría el perfil."""
        perfil = Path(self.sesion["perfil"])
        directorio = self.sesion.get("perfil_directorio") or ""
        try:
            self._pw = sync_playwright().start()
            _exigir_version(perfil, Path(self._pw.chromium.executable_path))
            self._ctx = self._pw.chromium.launch_persistent_context(
                user_data_dir=str(perfil), headless=self.headless, locale="es-PE", timezone_id="America/Lima",
                viewport={"width": 1440, "height": 900}, accept_downloads=False,
                args=["--disable-blink-features=AutomationControlled", "--disable-notifications", "--mute-audio"]
                + ([f"--profile-directory={directorio}"] if directorio else []))
            self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
            self.page.set_default_timeout(20000)
        except PlaywrightError as exc:
            raise ErrorMarketplace(f"No se pudo abrir la sesión del Monitor. ({exc})") from exc

    def __exit__(self, *exc):
        return self._recursos.__exit__(*exc)

    def _cerrar_navegador(self) -> None:
        try:
            if self._ctx is not None:
                self._ctx.close()
        except PlaywrightError:
            pass
        finally:
            if self._pw is not None:
                self._pw.stop()
            self._pw = self._ctx = self.page = None

    # ------------------------------------------------------------ sesión
    def bloqueo(self) -> str:
        url = (self.page.url or "").lower()
        if "checkpoint" in url or "two_step_verification" in url:
            return "verificacion"
        if "/login" in url or "login.php" in url:
            return "login"
        try:
            if self.page.locator('input[name="pass"]').first.is_visible(timeout=500):
                return "login"
        except PlaywrightError:
            pass
        return ""

    def sesion_activa(self) -> bool:
        if self.bloqueo():
            return False
        for sel in ('[aria-label="Tu perfil"]', '[aria-label="Your profile"]', 'div[role="navigation"]', 'div[role="feed"]'):
            try:
                if self.page.locator(sel).first.is_visible(timeout=800):
                    return True
            except PlaywrightError:
                pass
        return False

    def abrir(self, espera_login: int = 600) -> None:
        self.page.goto(FB, wait_until="domcontentloaded")
        _pausa(2, 3)
        if self.sesion_activa():
            print(" Facebook: sesión iniciada.")
            return
        if self.headless:  # nadie ve la ventana: solo se espera a que cargue, no a que inicien sesión
            fin = time.time() + 60
            while not self.bloqueo() and time.time() < fin:
                time.sleep(3)
                if self.sesion_activa():
                    print(" Facebook: sesión iniciada.")
                    return
            raise ErrorSesion("Facebook pide iniciar sesión o verificar la cuenta, o no terminó de cargar. "
                              "Las prendas siguen en cola: revisa la cuenta en el Monitor.")
        print("\n" + "=" * 66)
        print("  INICIA SESIÓN EN FACEBOOK en la ventana que se abrió.")
        print("  Queda guardada en esta PC: no se vuelve a pedir.")
        print("=" * 66 + "\n")
        fin = time.time() + espera_login
        while time.time() < fin:
            time.sleep(3)
            try:
                if self.sesion_activa():
                    print(" Sesión iniciada. Continuando...")
                    return
            except PlaywrightError:
                pass
        raise ErrorSesion("No se inició sesión en Facebook a tiempo.")

    def ya_publicadas(self) -> str | None:
        """Texto de «Tus publicaciones» en Marketplace (en minúsculas), para no subir dos veces la misma prenda.
        None si no se pudo leer entera: en ese caso no se sube nada nuevo."""
        for _ in range(3):  # justo tras guardar una edición, Facebook aún redirige y corta la primera carga
            try:
                return self._leer_publicaciones()
            except PlaywrightError as e:
                print(f"No se pudo leer «Tus publicaciones»: {str(e).splitlines()[0][:160]}", flush=True)
                _pausa(4, 6)
        return None

    def _leer_publicaciones(self) -> str | None:
        self.page.goto(VENDIENDO, wait_until="domcontentloaded")
        _pausa(4, 6)
        if "login" in self.page.url or "checkpoint" in self.page.url:
            return None
        texto, quietas = "", 0
        for _ in range(60):  # la lista carga al bajar: se sigue hasta que deja de crecer
            fichas_ = self.page.get_by_text(re.compile(r"^Marcar como (vendido|disponible)$"))
            n = fichas_.count()
            if n:
                fichas_.nth(n - 1).scroll_into_view_if_needed()
            self.page.keyboard.press("End")
            _pausa(1.5, 2.5)
            nuevo = " ".join(self.page.inner_text("body").lower().split())
            quietas = quietas + 1 if len(nuevo) <= len(texto) else 0
            texto = nuevo
            if quietas >= 4:
                return texto
        return None

    # ------------------------------------------------------------ utilidades
    def _visible(self, loc, ms: int = 1500):
        try:
            el = loc.first
            if el.is_visible(timeout=ms):
                return el
        except PlaywrightError:
            pass
        return None

    def _campo(self, nombres: list[str], ms: int = 2500):
        """Input o textarea de un campo, buscado por su etiqueta visible."""
        p = self.page
        for n in nombres:
            for loc in (
                p.get_by_label(n, exact=True),
                p.locator(f'label:has(span:text-is("{n}")) input, label:has(span:text-is("{n}")) textarea'),
                p.locator(f'[aria-label="{n}"] input, [aria-label="{n}"] textarea, input[aria-label="{n}"], textarea[aria-label="{n}"]'),
            ):
                el = self._visible(loc, ms)
                if el:
                    return el
        return None

    def _escribir(self, nombres: list[str], texto: str, obligatorio: bool = True) -> bool:
        el = self._campo(nombres)
        if el is None:
            if obligatorio:
                raise ErrorMarketplace(f"No encontré el campo «{nombres[0]}».")
            return False
        el.click()
        _pausa(0.2, 0.5)
        el.fill("")
        el.fill(texto)
        _pausa()
        return True

    def _desplegable(self, nombres: list[str], opciones: list[str], obligatorio: bool = True) -> bool:
        p = self.page
        caja = None
        for n in nombres:
            for loc in (p.get_by_role("combobox", name=n, exact=True), p.locator(f'label[aria-label="{n}"]'),
                        p.locator(f'label:has(span:text-is("{n}"))')):
                caja = self._visible(loc, 2000)
                if caja:
                    break
            if caja:
                break
        if caja is None:
            if obligatorio:
                raise ErrorMarketplace(f"No encontré la lista «{nombres[0]}».")
            return False
        caja.click()
        _pausa(1.0, 1.6)
        for o in opciones:
            for loc in (p.get_by_role("option", name=o, exact=True), p.get_by_role("button", name=o, exact=True),
                        p.get_by_role("menuitemradio", name=o, exact=True),
                        p.locator(f'[role="listbox"] span:text-is("{o}"), [role="dialog"] span:text-is("{o}")'),
                        p.get_by_text(o, exact=True)):
                el = None
                try:
                    cuenta = loc.count()
                    for i in range(cuenta - 1, -1, -1):  # la lista abierta suele ser la última
                        if loc.nth(i).is_visible():
                            el = loc.nth(i)
                            break
                except PlaywrightError:
                    el = None
                if el is not None:
                    el.click()
                    _pausa()
                    return True
        p.keyboard.press("Escape")
        if obligatorio:
            raise ErrorMarketplace(f"No encontré la opción «{opciones[0]}» en «{nombres[0]}».")
        return False

    def _boton(self, nombres: list[str]):
        p = self.page
        for n in nombres:
            for loc in (p.locator(f'div[role="button"][aria-label="{n}"]'), p.get_by_role("button", name=n, exact=True)):
                el = self._visible(loc, 800)
                if el is not None:
                    try:
                        if (el.get_attribute("aria-disabled") or "").lower() == "true":
                            continue
                    except PlaywrightError:
                        continue
                    return el
        return None

    def captura(self, destino: Path) -> None:
        try:
            self.page.screenshot(path=str(destino), full_page=False)
        except PlaywrightError:
            pass

    # ------------------------------------------------------------ publicar
    def subir_fotos(self, rutas: list[Path]) -> None:
        limpias = []
        for r in rutas[:MAX_FOTOS]:
            limpias.append(str(lista_para_subir(r)))
        if not limpias:
            raise ErrorMarketplace("La prenda no tiene fotos.")
        inp = self.page.locator('input[type="file"][accept*="image"]').first
        try:
            inp.wait_for(state="attached", timeout=20000)
            inp.set_input_files(limpias)
        except PlaywrightError as exc:
            raise ErrorMarketplace(f"No pude subir las fotos ({exc}).") from exc
        time.sleep(2 + 1.5 * len(limpias))

    def llenar(self, ficha: dict, fotos: list[Path], pid: str, ubicacion: str = "") -> None:
        p = self.page
        p.goto(CREAR, wait_until="domcontentloaded")
        _pausa(3, 5)
        if self.bloqueo():
            raise ErrorSesion("Facebook pide " + ("verificar la cuenta." if self.bloqueo() == "verificacion" else "iniciar sesión."))
        fotos = almacen.ordenar_fotos_para_marketplace(almacen.carpeta(pid))
        self.subir_fotos(fotos)
        self._escribir(N_TITULO, ficha["titulo"])
        self._escribir(N_PRECIO, str(int(ficha["precio"])))
        cat = ficha["categoria"]
        self._desplegable(N_CATEGORIA, [cat, CATEGORIA_EN.get(cat, cat)])
        est = ficha["estado"]
        self._desplegable(N_ESTADO, [est, est.replace(" - ", ": "), ESTADO_EN.get(est, est)])
        self._escribir(N_DESCRIPCION, ficha["descripcion"])
        disp = ficha.get("disponibilidad")
        if disp in DISPONIBILIDAD:
            self._desplegable(N_DISPONIBILIDAD, DISPONIBILIDAD[disp], obligatorio=False)
        self._etiquetas(ficha.get("etiquetas") or [])
        if ubicacion:
            self._ubicacion(ubicacion)

    def _etiquetas(self, etiquetas: list[str]) -> None:
        el = self._campo(N_ETIQUETAS, ms=1500)
        if el is None:
            # a veces está dentro de "Más detalles"
            for n in ("Más detalles", "More details"):
                b = self._visible(self.page.get_by_text(n, exact=True), 800)
                if b:
                    b.click()
                    _pausa()
                    break
            el = self._campo(N_ETIQUETAS, ms=1500)
        if el is None:
            print("   [aviso] no encontré «Etiquetas de productos»: se publica sin etiquetas.")
            return
        # Las etiquetas son opcionales: si Facebook no deja escribirlas (campo tapado o deshabilitado),
        # se publica sin ellas en vez de cortar toda la publicación.
        try:
            for t in etiquetas:
                el.click(timeout=4000)
                el.type(t, delay=random.randint(30, 70), timeout=8000)
                self.page.keyboard.press("Enter")
                _pausa(0.3, 0.7)
        except (PlaywrightError, PlaywrightTimeout):
            print("   [aviso] Facebook no dejó escribir las etiquetas: se publica sin ellas.")
            try:
                self.page.keyboard.press("Escape")
            except PlaywrightError:
                pass

    def _ubicacion(self, texto: str) -> None:
        """Opcional como las etiquetas: si falla, queda la ubicación del perfil y se publica igual."""
        try:
            self._ubicacion_(texto)
        except (PlaywrightError, PlaywrightTimeout):
            print("   [aviso] no pude cambiar la ubicación: queda la de tu perfil.")

    def _ubicacion_(self, texto: str) -> None:
        el = self._campo(N_UBICACION, ms=1500)
        if el is None:
            print("   [aviso] no encontré «Ubicación»: queda la de tu perfil.")
            return
        actual = (el.input_value() or "").lower()
        if texto.lower().split(",")[0] in actual:
            return
        el.click()
        el.fill("")
        el.type(texto, delay=random.randint(40, 80))
        _pausa(2, 3)
        op = self._visible(self.page.locator('[role="listbox"] [role="option"], ul[role="listbox"] li'), 4000)
        if op is not None:
            op.click()
            _pausa()
        else:
            print("   [aviso] Facebook no sugirió la ubicación: revisa el campo.")

    def publicar(self) -> str:
        """Pulsa Siguiente/Publicar. Devuelve el enlace de tus artículos si salió bien."""
        for _ in range(5):
            b = self._boton(["Publicar", "Publish"])
            if b is not None:
                b.click()
                break
            s = self._boton(["Siguiente", "Next"])
            if s is None:
                raise ErrorMarketplace("Los botones Siguiente/Publicar no se activaron: falta algún dato obligatorio.")
            s.click()
            _pausa(3, 4)
        else:
            raise ErrorMarketplace("No apareció el botón Publicar.")
        fin = time.time() + 90
        while time.time() < fin:
            time.sleep(2)
            url = self.page.url or ""
            if "/marketplace/create" not in url:
                return url
            if self.bloqueo():
                raise ErrorSesion("Facebook pidió verificar la cuenta al publicar.")
        raise ErrorMarketplace("Pulsé Publicar pero la página no confirmó. Revisa en Marketplace > Tus artículos.")

    def enlace_de(self, titulo: str) -> str:
        """Busca el artículo en «Tus publicaciones» y devuelve su enlace /marketplace/item/<id> ('' si no está)."""
        try:
            self.page.goto(FB.rstrip("/") + "/marketplace/you/selling", wait_until="domcontentloaded")
            _pausa(5, 7)
            el = self.page.get_by_text(titulo, exact=True)
            if not el.count():
                el = self.page.get_by_text(titulo[:40])
                if el.count() != 1:  # ninguna, o varias parecidas: mejor sin enlace que con el de otra prenda
                    return ""
            el.first.click()
            _pausa(3, 5)
            ids = re.findall(r"marketplace/item/(\d+)", self.page.content())
            return f"https://www.facebook.com/marketplace/item/{ids[0]}" if ids else ""
        except (PlaywrightError, PlaywrightTimeout):
            return ""

    def quitar_publicacion(self, url_item: str, titulo: str) -> None:
        """Vendida: «Más opciones» → «Eliminar publicación» → confirmar. Si ya no está, no es error."""
        self.page.goto(VENDIENDO, wait_until="domcontentloaded")
        _pausa(5, 7)
        if self.bloqueo():
            raise ErrorSesion("Facebook pidió verificar la cuenta al quitar una publicación.")
        sel = f'[aria-label="Más opciones para {titulo}"], [aria-label="More options for {titulo}"]'
        menu = self._visible(self.page.locator(sel), 6000)
        if menu is None:
            for _ in range(4):  # la lista carga al bajar
                self.page.mouse.wheel(0, 4000)
                _pausa(1.5, 2.5)
            menu = self._visible(self.page.locator(sel), 3000)
        if menu is None:
            if titulo.lower()[:40] not in self.page.inner_text("body").lower():
                return  # ya no está en Marketplace (la quitaste a mano)
            raise ErrorMarketplace("Veo la publicación pero no su menú «Más opciones».")
        menu.click()
        _pausa()
        self.page.locator('[role="menuitem"]').filter(has_text=re.compile("Eliminar publicación|Delete listing")).first.click()
        _pausa(2, 3)
        dlg = self.page.locator('[role="dialog"]').filter(has_text=re.compile("Eliminar publicación|Delete listing")).last
        dlg.get_by_role("button", name=re.compile("^(Eliminar|Delete)$")).last.click()
        _pausa(4, 6)

    def cambiar_precio(self, url_item: str, titulo: str, precio: int, descripcion: str = "") -> None:
        """Edita una publicación ya hecha: precio (y descripción, que también lo menciona) → Actualizar."""
        m = re.search(r"item/(\d+)|listing_id=(\d+)", url_item or "")
        if m:
            self.page.goto(f"{FB}marketplace/edit/?listing_id={m.group(1) or m.group(2)}", wait_until="domcontentloaded")
        else:  # sin enlace guardado: por el menú «Más opciones» de Tus publicaciones
            self.page.goto(VENDIENDO, wait_until="domcontentloaded")
            _pausa(5, 7)
            menu = self._visible(self.page.locator(f'[aria-label="Más opciones para {titulo}"], [aria-label="More options for {titulo}"]'), 5000)
            if menu is None:
                raise ErrorMarketplace("No encontré la publicación en «Tus publicaciones» para cambiarle el precio.")
            menu.click()
            _pausa()
            self.page.locator('[role="menuitem"]').filter(has_text=re.compile("Editar publicación|Edit listing")).first.click()
        _pausa(5, 7)
        if self.bloqueo():
            raise ErrorSesion("Facebook pidió verificar la cuenta al editar.")
        self._escribir(N_PRECIO, str(int(precio)))
        if descripcion:
            self._escribir(N_DESCRIPCION, descripcion, obligatorio=False)
        b = self._boton(["Actualizar", "Update"])
        if b is None:
            raise ErrorMarketplace("No apareció el botón Actualizar (¿falta algún dato?).")
        b.click()
        # Al guardar, Facebook vuelve a «Tus publicaciones» sin cambiar la URL: se confirma porque el formulario
        # (botón Actualizar) desaparece.
        fin = time.time() + 60
        while time.time() < fin:
            time.sleep(2)
            if "/marketplace/edit" not in (self.page.url or "") or self._boton(["Actualizar", "Update"]) is None:
                return
            if self.bloqueo():
                raise ErrorSesion("Facebook pidió verificar la cuenta al editar.")
        raise ErrorMarketplace("Pulsé Actualizar pero la página no confirmó. Revisa el precio en Marketplace.")

    def anuncio_caido(self, url_item: str) -> bool:
        """True solo si Facebook dice que ese anuncio ya no existe (vencido o borrado); ante la duda, False."""
        m = re.search(r"item/(\d+)|listing_id=(\d+)", url_item or "")
        if not m:
            return False
        try:
            self.page.goto(f"{FB}marketplace/item/{m.group(1) or m.group(2)}/", wait_until="domcontentloaded")
            _pausa(4, 6)
            return "unavailable_product=1" in (self.page.url or "")
        except PlaywrightError:
            return False

    def _capturar_anuncio(self, item_id: str, carpeta: Path | None) -> str:
        """Guarda el recorte visible de un anuncio y devuelve una URL local segura."""
        if carpeta is None:
            return ""
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            nombre = f"facebook_marketplace_{item_id}.png"
            el = self.page.locator(f'a[href*="/marketplace/item/{item_id}"]').first
            if not el.count():
                return ""
            el.screenshot(path=str(carpeta / nombre), timeout=5000)
            return f"/captura-mercado/{nombre}"
        except (PlaywrightError, PlaywrightTimeout, OSError):
            return ""

    def buscar_marketplace(self, url: str, maximo: int = 90, bajadas: int = 5,
                           capturas_dir: Path | None = None) -> list[dict]:
        """Resultados de Marketplace con enlace y evidencia visual por anuncio.

        Es una búsqueda de solo lectura: no toca ni publica anuncios.
        """
        from mercado import leer_precio
        try:
            self.page.goto(url, wait_until="domcontentloaded")
            _pausa(4, 6)
            if self.bloqueo():
                raise ErrorSesion("Facebook pide " + ("verificar la cuenta." if self.bloqueo() == "verificacion" else "iniciar sesión."))
            for _ in range(bajadas):  # carga más resultados al bajar (más anuncios = precio más confiable)
                self.page.mouse.wheel(0, 3000)
                _pausa(1.5, 2.5)
        except (PlaywrightError, PlaywrightTimeout) as exc:
            raise ErrorMarketplace(f"Marketplace no respondió a la búsqueda ({exc}).") from exc
        try:
            crudos = self.page.locator('a[href*="/marketplace/item/"]').evaluate_all(
                "els => els.map(e => [e.getAttribute('href') || '', e.innerText || ''])")
        except PlaywrightError:
            return []
        vistos, salida = set(), []
        for href, texto in crudos:
            m = re.search(r"/marketplace/item/(\d+)", href)
            if not m or m.group(1) in vistos:
                continue
            vistos.add(m.group(1))
            lineas = [x.strip() for x in texto.splitlines() if x.strip()]
            precio = leer_precio(texto)
            # La tarjeta es: precio(s) · título · lugar. El título es la primera línea que no es un precio.
            titulo = next((x for x in lineas if not leer_precio(x) and not re.fullmatch(r"(?i)gratis|free", x)), "")
            if precio and titulo:
                anuncio = {"titulo": titulo[:120], "precio": precio,
                           "url": f"https://www.facebook.com/marketplace/item/{m.group(1)}"}
                captura = self._capturar_anuncio(m.group(1), capturas_dir)
                if captura:
                    anuncio["captura"] = captura
                salida.append(anuncio)
            if len(salida) >= maximo:
                break
        return salida

    # ------------------------------------------------------------ mensajes (bandeja de VENTA de Marketplace)
    BANDEJA = "https://www.facebook.com/marketplace/inbox/"

    def _filas_bandeja(self):
        return self.page.locator('[role="main"] [role="button"]')  # leer_fila descarta lo que no es conversación

    def bandeja(self) -> list[dict]:
        """Conversaciones de la pestaña «Venta» (solo de tus publicaciones): [{comprador, titulo, vista, hora}]."""
        from mensajes import leer_fila
        try:
            self.page.goto(self.BANDEJA, wait_until="domcontentloaded")
            _pausa(5, 7)
            if self.bloqueo():
                raise ErrorSesion("Facebook pide " + ("verificar la cuenta." if self.bloqueo() == "verificacion" else "iniciar sesión."))
            venta = self._visible(self.page.get_by_role("tab", name=re.compile("^(Venta|Selling)$")), 3000)
            if venta is not None and venta.get_attribute("aria-selected") != "true":
                venta.click()
                _pausa(2, 3)
            textos = self._filas_bandeja().all_inner_texts()
        except (PlaywrightError, PlaywrightTimeout) as exc:
            raise ErrorMarketplace(f"No pude abrir la bandeja de Marketplace ({exc}).") from exc
        return [f for f in (leer_fila(t) for t in textos) if f]

    def _fila(self, fila: dict):
        """La fila de la bandeja de ESA conversación: comprador y título idénticos (nunca por parecido).
        Si Facebook la lista sin título, se compara el último mensaje y la hora."""
        from mensajes import leer_fila
        filas = self._filas_bandeja()
        halladas = []
        for i in range(filas.count()):
            f = leer_fila(filas.nth(i).inner_text())
            if not f or f["comprador"] != fila["comprador"]:
                continue
            if f["titulo"] == fila["titulo"] if f["titulo"] else (f["vista"], f["hora"]) == (fila["vista"], fila["hora"]):
                halladas.append(filas.nth(i))
        if len(halladas) > 1:
            raise ErrorMarketplace("Hay dos conversaciones iguales en la bandeja: respóndela desde Facebook.")
        return halladas[0] if halladas else None

    def _nombre_chat(self, fila: dict) -> str:
        return f"{fila['comprador']} · {fila['titulo']}"

    def _caja_chat(self, fila: dict):
        """El cuadro «Escribe en <comprador> · <título>» de la ventanita de esa conversación (nombre exacto)."""
        nombre = f"Escribe en {self._nombre_chat(fila)}"
        cajas = self.page.locator('[role="textbox"]')
        halladas = [cajas.nth(i) for i in range(cajas.count()) if (cajas.nth(i).get_attribute("aria-label") or "") == nombre]
        return halladas[0] if len(halladas) == 1 else None

    def _etiquetas_chat(self, fila: dict) -> list[str]:
        """Etiquetas de los mensajes del log de ESA conversación (no de otras ventanitas abiertas)."""
        return self.page.evaluate("""nombre => {
          const log = [...document.querySelectorAll('[role="log"]')].find(l => (l.getAttribute('aria-label') || '') === nombre);
          if (!log) return [];
          return [...log.querySelectorAll('[aria-label^="Presionar Enter, Mensaje enviado"]')].map(e => e.getAttribute('aria-label'));
        }""", f"Mensajes de la conversación con el título {self._nombre_chat(fila)}")

    def _titulo_abierto(self, comprador: str) -> str:
        """Prenda del único chat abierto, si es de ese comprador."""
        prefijo = f"Mensajes de la conversación con el título {comprador} · "
        nombres = [x for x in self.page.locator('[role="log"]').evaluate_all(
            "els => els.map(e => e.getAttribute('aria-label') || '')") if x]
        return nombres[0][len(prefijo):].strip() if len(nombres) == 1 and nombres[0].startswith(prefijo) else ""

    def abrir_chat(self, fila: dict) -> list[str]:
        """Abre la conversación (ventanita de chat) y devuelve las etiquetas de sus mensajes.
        Si la fila venía sin prenda, completa fila["titulo"] con la que muestra el chat."""
        self.cerrar_chats()  # con otro chat abierto no se sabría cuál es el de esta fila
        el = self._fila(fila)
        if el is None:
            raise ErrorMarketplace("La conversación ya no aparece en la bandeja de Marketplace.")
        try:
            el.click()
            fin = time.time() + 15
            while time.time() < fin and not fila["titulo"]:
                time.sleep(0.5)
                fila["titulo"] = self._titulo_abierto(fila["comprador"])
            if not fila["titulo"]:
                raise ErrorMarketplace("Facebook no mostró de qué prenda es la conversación. Se intenta en la próxima revisión.")
            while time.time() < fin and self._caja_chat(fila) is None:
                time.sleep(0.5)
            _pausa(2, 3)  # que cargue el historial
            return self._etiquetas_chat(fila)
        except (PlaywrightError, PlaywrightTimeout) as exc:
            print(f"   [detalle] {exc}")
            raise ErrorMarketplace("Facebook tardó en abrir la conversación. Se intenta en la próxima revisión.") from exc

    def etiquetas_abiertas(self, fila: dict) -> list[str]:
        """Relee la conversación ya abierta. [] si Facebook no contesta (se lee en la próxima revisión)."""
        try:
            return self._etiquetas_chat(fila)
        except PlaywrightError:
            return []

    def _mias_con(self, fila: dict, texto: str) -> int:
        """Cuántos mensajes tuyos con ese texto hay en esa conversación (para confirmar que salió UNO más)."""
        from mensajes import _igual, leer_etiquetas
        return sum(1 for m in leer_etiquetas(self._etiquetas_chat(fila)) if m["yo"] and _igual(m["texto"], texto))

    def enviar_en_chat(self, fila: dict, texto: str) -> None:
        """Escribe y envía en la ventanita ya abierta de esa conversación.
        Confirma contando: tiene que aparecer un mensaje tuyo MÁS con ese texto en ESA conversación.
        Lanza ErrorSinConfirmar si ya se pulsó Enter y Facebook no lo mostró (puede haber salido: no se reintenta)."""
        caja = self._caja_chat(fila)
        if caja is None:
            raise ErrorMarketplace("No encontré dónde escribir en esa conversación. No se envió nada.")
        try:
            antes = self._mias_con(fila, texto)
            caja.click()
            _pausa(0.3, 0.6)
            self.page.keyboard.press("Control+A")  # si quedó un borrador en la caja, no se mezcla con tu respuesta
            self.page.keyboard.press("Backspace")
            lineas = texto.split("\n")
            for n, linea in enumerate(lineas):
                caja.type(linea, delay=random.randint(25, 55))
                if n < len(lineas) - 1:
                    self.page.keyboard.press("Shift+Enter")
            _pausa(0.4, 0.9)
        except (PlaywrightError, PlaywrightTimeout) as exc:
            print(f"   [detalle] {exc}")
            raise ErrorMarketplace("Facebook no dejó escribir la respuesta. No se envió nada.") from exc
        try:
            self.page.keyboard.press("Enter")
            fin = time.time() + 25
            while time.time() < fin:
                time.sleep(1)
                if self._mias_con(fila, texto) > antes:
                    return
        except (PlaywrightError, PlaywrightTimeout) as exc:
            print(f"   [detalle] {exc}")
        raise ErrorSinConfirmar(antes)

    def adjuntar_en_chat(self, fila: dict, ruta: Path) -> None:
        """Adjunta un archivo y lo envía en la ventanita ya abierta de esa conversación.
        Lanza ErrorMarketplace si no se adjuntó y ErrorSinConfirmar si se pulsó Enter y no apareció en el chat."""
        from mensajes import leer_etiquetas

        def mias() -> int:
            return sum(1 for m in leer_etiquetas(self._etiquetas_chat(fila)) if m["yo"])

        caja, campo = self._caja_chat(fila), self.page.locator('input[type="file"]')
        # Con más de una ventanita abierta no se sabe de quién es el campo: mejor no adjuntar.
        if caja is None or campo.count() != 1:
            raise ErrorMarketplace("No encontré dónde adjuntar el catálogo en esa conversación.")
        try:
            antes = mias()
            campo.set_input_files(str(ruta))
            self.page.get_by_role("listitem", name=ruta.name).first.wait_for(timeout=20000)
            _pausa(3, 5)  # Facebook termina de subir el archivo
            caja.click()
        except (PlaywrightError, PlaywrightTimeout) as exc:
            print(f"   [detalle] {exc}")
            raise ErrorMarketplace("Facebook no dejó adjuntar el catálogo.") from exc
        try:
            self.page.keyboard.press("Enter")
            fin = time.time() + 40
            while time.time() < fin:
                time.sleep(1)
                if mias() > antes:
                    return
        except (PlaywrightError, PlaywrightTimeout) as exc:
            print(f"   [detalle] {exc}")
        raise ErrorSinConfirmar(antes)

    def cerrar_chats(self) -> None:
        try:
            for _ in range(6):
                b = self._visible(self.page.locator('[aria-label="Cerrar chat"], [aria-label="Close chat"]'), 800)
                if b is None:
                    return
                b.click()
                _pausa(0.4, 0.8)
        except PlaywrightError:
            pass

    def esperar_cierre(self) -> None:
        """Modo revisar: deja la ventana abierta hasta que la persona la cierre."""
        try:
            self.page.wait_for_event("close", timeout=0)
        except (PlaywrightError, PlaywrightTimeout):
            pass

    def sin_campos(self) -> list[str]:
        """Diagnóstico: qué etiquetas ve en el formulario (para ajustar selectores)."""
        try:
            textos = self.page.locator("label span").all_inner_texts()
        except PlaywrightError:
            return []
        return sorted({re.sub(r"\s+", " ", t).strip() for t in textos if t.strip()})[:60]
