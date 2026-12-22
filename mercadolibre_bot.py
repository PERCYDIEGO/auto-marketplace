"""Publica un artículo en MercadoLibre usando la API oficial.

Requiere configuración en config.json > mercado_libre con token o cookies.
Documentación API: https://developers.mercadolibre.com.ar/
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

RAIZ = Path(__file__).resolve().parent


class ErrorMercadoLibre(RuntimeError):
    """Error general de la API de MercadoLibre."""


class ErrorSesionML(ErrorMercadoLibre):
    """Error de sesión: token expirado o cookies inválidas."""


@dataclass
class BotMercadoLibre:
    token: str = ""
    cookies: str = ""
    _session: requests.Session = None
    site_id: str = "MLA"  # Argentina, cambiar a MPE para Perú

    def __enter__(self) -> "BotMercadoLibre":
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": "AutoMarketplace/1.0",
            "Accept": "application/json",
        })
        if self.token:
            self._session.headers["Authorization"] = f"Bearer {self.token}"
        elif self.cookies:
            for c in self.cookies.split(";"):
                if "=" in c:
                    k, v = c.split("=", 1)
                    self._session.cookies.set(k.strip(), v.strip())
        return self

    def __exit__(self, *exc):
        if self._session:
            self._session.close()

    def _req(self, method: str, endpoint: str, **kwargs) -> Any:
        url = f"https://api.mercadolibre.com{endpoint}"
        try:
            resp = self._session.request(method, url, timeout=30, **kwargs)
            if resp.status_code == 401:
                raise ErrorSesionML("Token expirado o sesión inválida. Reautentica.")
            if resp.status_code >= 400:
                raise ErrorMercadoLibre(f"API {resp.status_code}: {resp.text}")
            return resp.json() if resp.content else {}
        except requests.RequestException as e:
            raise ErrorMercadoLibre(f"Error de red: {e}") from e

    def iniciar_sesion(self) -> None:
        """Verifica que la sesión/token funciona."""
        user = self._req("GET", "/users/me")
        if not user.get("id"):
            raise ErrorSesionML("No se pudo obtener información del usuario.")
        print(f" MercadoLibre: conectado como {user.get('nickname', user['id'])}")

    @staticmethod
    def login_interactivo() -> tuple[str, str]:
        """Abre el navegador para que el usuario inicie sesión en MercadoLibre y devuelve (token, cookies).

        Usa el perfil de Chrome ya existente para reutilizar sesiones previas.
        """
        from playwright.sync_api import sync_playwright
        from pathlib import Path
        import time

        perfil = Path(__file__).resolve().parent / "perfil_ml"
        perfil.mkdir(exist_ok=True)
        with sync_playwright() as p:
            try:
                ctx = p.chromium.launch_persistent_context(
                    user_data_dir=str(perfil), headless=False, locale="es-PE", viewport={"width": 1280, "height": 900},
                    args=["--start-maximized"])
            except Exception:
                ctx = p.chromium.launch_persistent_context(user_data_dir=str(perfil), headless=False, locale="es-PE",
                                                          viewport={"width": 1280, "height": 900})
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://www.mercadolibre.com.ar/", wait_until="domcontentloaded")
            print("\n" + "=" * 66)
            print("  INICIA SESIÓN EN MERCADOLIBRE en la ventana.")
            print("  Cuando estés logueado, cierra la ventana para continuar.")
            print("=" * 66 + "\n")
            fin = time.time() + 300
            while time.time() < fin:
                time.sleep(3)
                try:
                    # Comprobar si hay acceso a la API (cookie válida)
                    cookies = "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies() if c["domain"] == ".mercadolibre.com.ar")
                    if "access_token" not in cookies and "MAPCO" in cookies:
                        # Intentamos llamar a la API con las cookies
                        session = requests.Session()
                        for c in ctx.cookies():
                            if c["domain"] == ".mercadolibre.com.ar":
                                session.cookies.set(c["name"], c["value"])
                        r = session.get("https://api.mercadolibre.com/users/me", timeout=10)
                        if r.status_code == 200 and r.json().get("id"):
                            token = r.json().get("access_token")
                            # El token no está en la respuesta; intentamos obtenerlo de las cookies
                            at = next((c["value"] for c in ctx.cookies() if c["name"] == "access_token"), "")
                            print(" Sesión de MercadoLibre iniciada. Continuando...")
                            ctx.close()
                            return (at or "", cookies)
                except Exception:
                    pass
            ctx.close()
            raise ErrorSesionML("No se inició sesión en MercadoLibre a tiempo.")

    def _subir_fotos(self, rutas: list[Path]) -> list[str]:
        """Sube fotos a MercadoLibre y devuelve lista de IDs."""
        ids = []
        for ruta in rutas:
            with open(ruta, "rb") as f:
                files = {"file": (ruta.name, f, "image/jpeg")}
                resp = self._req("POST", "/pictures", files=files)
                if resp.get("id"):
                    ids.append(resp["id"])
                    time.sleep(0.5)
        return ids

    def _mapear_categoria(self, categoria: str) -> str:
        """Mapea categoría local a ID de MercadoLibre."""
        mapa = {
            "Ropa y calzado de mujer": "MLA1430",  # Ropa para mujer
            "Ropa y calzado de hombre": "MLA1431",  # Ropa para hombre
            "Bebés y niños": "MLA1432",  # Ropa para niños
            "Bolsos y equipaje": "MLA1434",  # Bolsos
            "Joyas y accesorios": "MLA1435",  # Accesorios
        }
        return mapa.get(categoria, "MLA1430")

    def _mapear_estado(self, estado: str) -> str:
        """Mapea estado local a condición de MercadoLibre."""
        mapa = {
            "Nuevo": "new",
            "Usado - Como nuevo": "used",
            "Usado - Buen estado": "used",
            "Usado - Aceptable": "used",
        }
        return mapa.get(estado, "new")

    def publicar(self, ficha: dict, fotos: list[Path]) -> str:
        """Publica el artículo y devuelve la URL."""
        foto_ids = self._subir_fotos(fotos)
        if not foto_ids:
            raise ErrorMercadoLibre("No se pudieron subir las fotos.")

        payload = {
            "title": ficha["titulo"][:60],
            "category_id": self._mapear_categoria(ficha["categoria"]),
            "price": float(ficha["precio"]),
            "currency_id": "PEN",
            "available_quantity": 999 if ficha.get("disponibilidad") == "En stock" else 1,
            "condition": self._mapear_estado(ficha["estado"]),
            "listing_type_id": "gold_special",
            "pictures": [{"id": pid} for pid in foto_ids],
            "description": {"plain_text": ficha["descripcion"]},
            "attributes": [],
        }

        if ficha.get("etiquetas"):
            for tag in ficha["etiquetas"][:10]:
                payload["attributes"].append({"id": "SELLER_SKU", "value_name": tag})

        resp = self._req("POST", f"/items", json=payload)
        item_id = resp.get("id")
        if not item_id:
            raise ErrorMercadoLibre(f"No se creó el artículo: {resp}")

        return f"https://articulo.mercadolibre.com.ar/{item_id}"


if __name__ == "__main__":
    import almacen
    cfg = almacen.config()
    ml = cfg.get("mercado_libre") or {}
    with BotMercadoLibre(token=ml.get("token"), cookies=ml.get("cookies")) as bot:
        bot.iniciar_sesion()
        print("Sesión OK")