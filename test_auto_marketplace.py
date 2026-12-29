"""Pruebas: python -m unittest test_auto_marketplace -v   (no abren Facebook)."""

from __future__ import annotations

import io
import json
import re
import shutil
import tempfile
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # los importadores imprimen • y ✗
import os
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

# Las pruebas SIEMPRE con archivos temporales: nunca tocar los datos reales en Supabase (modo nube).
os.environ["AM_NUBE"] = "0"
os.environ.pop("AM_REMOTO", None)

import almacen
import ficha


class FichaTests(unittest.TestCase):
    def g(self, texto, **cfg):
        return ficha.generar(texto, cfg)

    def test_polo_basico(self):
        f = self.g("polo oversize algodón 20/1 negro y blanco tallas S M L XL a 25 soles")
        self.assertEqual(f["titulo"], "Polo oversize de algodón 20/1 unisex · tallas S a XL")
        self.assertEqual(f["precio"], 25)
        self.assertEqual(f["datos"]["colores"], ["negro", "blanco"])
        self.assertEqual(f["estado"], "Nuevo")
        self.assertEqual(f["faltan"], [])
        self.assertEqual(ficha.validar(f), [])

    def test_rango_de_tallas_en_letras(self):
        self.assertEqual(self.g("casaca tallas S al XL 60 soles")["datos"]["tallas"], ["S", "M", "L", "XL"])

    def test_rango_numerico_de_ninos(self):
        f = self.g("conjunto deportivo niños tallas 4 al 14 a 35 soles")
        self.assertEqual(f["datos"]["tallas"], ["4", "6", "8", "10", "12", "14"])
        self.assertEqual(f["categoria"], ficha.CAT_NINOS)

    def test_por_mayor_con_minimo(self):
        d = self.g("casaca dama precio S/ 65, por mayor 50 desde 6 unidades")["datos"]
        self.assertEqual((d["precio"], d["precio_mayor"], d["minimo_mayor"]), (65, 50, 6))

    def test_docena_no_es_precio_unitario(self):
        d = self.g("polo docena a 180 soles, a 18 la unidad")["datos"]
        self.assertEqual((d["precio"], d["precio_docena"]), (18, 180))

    def test_hilo_no_se_confunde_con_precio(self):
        f = self.g("polo algodón 30/1 tallas S M")
        self.assertIsNone(f["precio"])
        self.assertIn("precio", f["faltan"])
        self.assertTrue(ficha.validar(f))

    def test_genero_y_categoria(self):
        self.assertEqual(self.g("jogger hombre 45 soles")["categoria"], ficha.CAT_HOMBRE)
        self.assertEqual(self.g("blusa de chalis 40 soles")["categoria"], ficha.CAT_MUJER)
        self.assertEqual(self.g("polo unisex 20 soles", categoria_unisex=ficha.CAT_HOMBRE)["categoria"], ficha.CAT_HOMBRE)

    def test_usado(self):
        f = self.g("vestido usado como nuevo talla M 40 soles")
        self.assertEqual(f["estado"], "Usado - Como nuevo")
        self.assertNotIn("Producción propia", f["descripcion"])

    def test_concordancia_femenina(self):
        f = self.g("polera con capucha tallas S M L 55 soles", )
        self.assertIn("Polera unisex nueva", f["descripcion"])

    def test_datos_del_vendedor_en_descripcion(self):
        f = ficha.generar("polo 20 soles talla M", {"vendedor": {"whatsapp": "987654321", "zona": "Mangomarca, SJL"}, "pie": "Hacemos tu modelo."})
        self.assertIn("📲 WhatsApp: 987 654 321", f["descripcion"])
        self.assertIn("📍 Recojo en Mangomarca, SJL", f["descripcion"])
        self.assertIn("Hacemos tu modelo.", f["descripcion"])
        sin = ficha.generar("polo 20 soles", {"vendedor": {"whatsapp": "987654321"}, "incluir_whatsapp": False})
        self.assertNotIn("WhatsApp:", sin["descripcion"])
        self.assertTrue(sin["descripcion"].endswith("Escríbenos por aquí y te pasamos nuestro WhatsApp."))
        self.assertTrue(f["descripcion"].endswith("o por WhatsApp y te respondemos al toque."))

    def test_limites(self):
        f = self.g("polo " + "oversize " * 40 + " 20 soles")
        self.assertLessEqual(len(f["titulo"]), 100)
        self.assertLessEqual(len(f["etiquetas"]), ficha.ETIQUETAS_MAX)


def _jpeg(tamano=(40, 30)) -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", tamano, (200, 30, 30)).save(b, "JPEG")
    return b.getvalue()


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(almacen.CONFIG, self.tmp / "config.json")
        self.parches = [mock.patch.object(almacen, "PRENDAS", self.tmp / "prendas"),
                        mock.patch.object(almacen, "CONFIG", self.tmp / "config.json")]
        for p in self.parches:
            p.start()
        import app as modulo
        self.app = modulo
        self.c = modulo.app.test_client()

    def test_la_cola_explica_por_que_no_sale(self):
        from datetime import datetime
        url = "https://www.facebook.com/marketplace/item/123"
        casos = ((datetime(2026, 12, 27, 20), 8, "", "máximo por día"), (datetime(2026, 12, 27, 22), 0, "", "Se publica de"),
                 (datetime(2026, 12, 27, 20), 0, "", ""), (datetime(2026, 12, 27, 20), 8, url, ""))
        for hora, subidas, enlace, motivo in casos:
            with self.subTest(hora=hora.hour, subidas=subidas, enlace=enlace), \
                    mock.patch.object(almacen, "todas", return_value=[{"estado": "en_cola", "url": enlace}]), \
                    mock.patch.object(almacen, "config", return_value={}), \
                    mock.patch.object(almacen, "ya", return_value=hora), \
                    mock.patch.object(almacen, "publicadas_hoy", return_value=subidas), \
                    mock.patch.object(self.app, "corriendo", return_value=None), \
                    mock.patch.object(self.app, "_lanzar") as lanzar:
                r = self.c.post("/api/aplicar", json={})
                self.assertEqual(r.status_code, 409 if motivo else 200)
                self.assertIn(motivo, r.get_data(as_text=True) if not motivo else r.get_json()["error"])
                self.assertEqual(lanzar.called, not motivo)

    def tearDown(self):
        for p in self.parches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_flujo_completo(self):
        r = self.c.post("/api/generar", json={"descripcion": "polo negro tallas S M L 25 soles"})
        f = r.get_json()["ficha"]
        r = self.c.post("/api/prendas", data={"descripcion": "polo", "ficha": json.dumps(f), "cola": "1",
                                              "fotos": [(io.BytesIO(_jpeg()), "a.jpg")]}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.get_json())
        p = r.get_json()["prenda"]
        self.assertEqual(p["estado"], "borrador")
        self.assertIn("aprobación de admin", p["detalle"])
        foto_resp = self.c.get(p["fotos"][0])
        self.assertEqual(foto_resp.status_code, 200)
        foto_resp.close()
        lista = self.c.get("/api/prendas").get_json()["prendas"]
        self.assertEqual(len(lista), 1)
        f2 = dict(p["ficha"], titulo="Polo negro editado", precio=30)
        r = self.c.post(f"/api/prendas/{p['id']}", json={"accion": "ficha", "ficha": f2})
        self.assertEqual(r.get_json()["prenda"]["ficha"]["precio"], 30)
        self.assertEqual(self.c.delete(f"/api/prendas/{p['id']}").status_code, 200)
        self.assertEqual(self.c.get("/api/prendas").get_json()["prendas"], [])

    def test_inventario_precio_vendida_y_deshacer(self):
        r = self.c.post("/api/generar", json={"descripcion": "casaca Zara rosada talla M nueva 100 soles"})
        f = r.get_json()["ficha"]
        r = self.c.post("/api/prendas", data={"descripcion": "casaca Zara rosada talla M nueva 100 soles", "ficha": json.dumps(f),
                                              "fotos": [(io.BytesIO(_jpeg()), "a.jpg")]}, content_type="multipart/form-data")
        pid = r.get_json()["prenda"]["id"]
        inv = self.c.get("/api/inventario").get_json()["prendas"]
        self.assertTrue(inv[0]["sugerido"]["precio"] > 0)
        self.assertIn("Zara", inv[0]["sugerido"]["razon"])
        # borrador: el precio cambia sin marcar nada para Marketplace
        p = self.c.post(f"/api/inventario/{pid}", json={"accion": "precio", "precio": 120}).get_json()["prenda"]
        self.assertEqual(p["ficha"]["precio"], 120)
        self.assertIn("S/ 120", p["ficha"]["descripcion"])
        self.assertFalse(p["precio_pendiente"])
        self.assertEqual(self.c.post(f"/api/inventario/{pid}", json={"accion": "precio", "precio": "x"}).status_code, 400)
        # publicada: cambiar precio la marca; vendida pasa a por_quitar y se puede deshacer
        almacen.poner_estado(pid, "publicado", "ok", url="https://www.facebook.com/marketplace/item/9")
        p = self.c.post(f"/api/inventario/{pid}", json={"accion": "precio", "precio": 110}).get_json()["prenda"]
        self.assertTrue(p["precio_pendiente"])
        p = self.c.post(f"/api/inventario/{pid}", json={"accion": "vendida"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "por_quitar")
        self.assertEqual(self.c.post(f"/api/inventario/{pid}", json={"accion": "precio", "precio": 90}).status_code, 400)
        p = self.c.post(f"/api/inventario/{pid}", json={"accion": "deshacer"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "publicado")
        # nunca publicada + vendida → vendida directo; luego se puede publicar de nuevo
        almacen.poner_estado(pid, "borrador", "")
        p = self.c.post(f"/api/inventario/{pid}", json={"accion": "vendida"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "vendido")
        p = self.c.post(f"/api/inventario/{pid}", json={"accion": "republicar"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "en_cola")
        inventario_resp = self.c.get("/inventario")
        self.assertEqual(inventario_resp.status_code, 200)
        inventario_resp.close()

    def test_precio_del_inventario_manda_sobre_drive_sin_cambios(self):
        import importar_drive
        tmp = self.tmp / "d"
        tmp.mkdir()
        (tmp / "Prenda_1_100").write_bytes(_jpeg())  # sin extensión, como lo deja Drive
        with mock.patch.object(importar_drive, "_texto_ia", lambda fb, cfg: "Polo negro de algodón para hombre talla M"), \
                mock.patch.object(importar_drive, "_texto_ocr", lambda fotos: ""):
            self.assertEqual(importar_drive.importar(tmp, a_cola=True), 1)
            pid = almacen.todas()[0]["id"]
            almacen.fijar_precio(pid, 90)
            importar_drive.importar(tmp, a_cola=True)  # Drive sigue en 100: no pisa el 90 del inventario
            self.assertEqual(almacen.leer(pid)["ficha"]["precio"], 90)
            (tmp / "Prenda_1_100").rename(tmp / "Prenda_1_130")
            importar_drive.importar(tmp, a_cola=True)  # renombraste en Drive: ese manda
            self.assertEqual(almacen.leer(pid)["ficha"]["precio"], 130)
        self.assertEqual(len(almacen.todas()), 1)

    def test_aprobar_descartar_y_desaprobar(self):
        r = self.c.post("/api/generar", json={"descripcion": "prenda 100 soles"})
        f = dict(r.get_json()["ficha"], titulo="Prenda unisex")
        r = self.c.post("/api/prendas", data={"descripcion": "prenda", "ficha": json.dumps(f),
                                              "fotos": [(io.BytesIO(_jpeg()), "a.jpg")]}, content_type="multipart/form-data")
        pid = r.get_json()["prenda"]["id"]
        url = f"/api/inventario/{pid}"
        # sin decir qué prenda es, no se aprueba
        r = self.c.post(url, json={"accion": "aprobar", "titulo": "Prenda unisex", "precio": 90})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.c.post(url, json={"accion": "aprobar", "titulo": "Vestido", "precio": 9.5}).status_code, 400)
        base = {"accion": "aprobar", "titulo": "Vestido Guess negro", "precio": "120",
                "descripcion": "Vestido Guess negro nuevo. Precio: S/ 120"}
        import mercado
        from revision_precio import debatir, fuentes

        def guardar_fuentes(d):
            d["ficha"]["titulo"] = base["titulo"]
            d["mercado"] = {"consulta": mercado.consulta_de(d), "fecha": almacen.ahora(), "precio": 108,
                            "muestras": [{"titulo": "Vestido Guess negro nuevo", "precio": precio,
                                          "url": f"https://www.facebook.com/marketplace/item/{i}/"}
                                         for i, precio in enumerate((100, 120, 140), 1)]}

        d = almacen.actualizar(pid, guardar_fuentes)
        rev = fuentes(d)
        self.assertEqual(len(rev["enlaces"]), 3)
        base["fuentes"] = rev["firma"]
        self.assertTrue(base["fuentes"])
        # el debate ahora usa Hermes web; mockeamos _hermes
        with mock.patch("revision_precio._hermes", side_effect=[
            '{"precio":110,"argumento":"Comparé precios similares."}',
            '{"precio":120,"argumento":"Doy más peso al rango medio."}',
            '{"precio":130,"argumento":"Respaldo precio intermedio."}',
        ]):
            informe = debatir(d, rev)
        self.assertEqual(informe["recomendado"], 120)
        self.assertEqual(len(informe["opiniones"]), 3)
        r = self.c.post(url, json={**base, "fuentes": "viejas", "dispositivo_id": "celular-uno-123"})
        self.assertEqual(r.status_code, 200, r.get_json())
        p = r.get_json()["prenda"]
        self.assertEqual(p["estado"], "en_cola")
        self.assertEqual(p["aprobaciones"], 1)
        self.assertTrue(p["puede_publicar"])
        aprobacion = almacen.leer(pid)["aprobaciones"][0]
        self.assertTrue(aprobacion["admin"])
        self.assertEqual(aprobacion["fuentes"], rev["firma"])
        self.assertEqual(self.c.post(url, json={**base, "dispositivo_id": "celular-uno-123"}).status_code, 409)
        p = self.c.post(url, json={"accion": "desaprobar"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "borrador")
        p = self.c.post(url, json={"accion": "descartar"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "descartado")
        p = self.c.post(url, json={"accion": "deshacer"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "borrador")

    def test_aprobar_sin_busqueda_o_con_busqueda_vencida(self):
        import mercado
        from revision_precio import fuentes

        vencida = (datetime.now() - timedelta(days=mercado.VIGENCIA_DIAS + 1)).isoformat()
        for fecha in (None, vencida):
            with self.subTest(fecha=fecha):
                f = ficha.generar("vestido negro talla M a 100 soles")
                d = almacen.crear("Vestido negro", f, [("01.jpg", _jpeg())])
                pid = d["id"]
                if fecha:
                    d = almacen.actualizar(pid, lambda x: x.update(mercado={
                        "consulta": mercado.consulta_de(x), "fecha": fecha, "muestras": [],
                    }))
                self.assertFalse(fuentes(d)["firma"])
                r = self.c.post(f"/api/inventario/{pid}", json={
                    "accion": "aprobar", "precio": 100, "dispositivo_id": "celular-uno",
                })
                self.assertEqual(r.status_code, 200, r.get_json())
                self.assertTrue(r.get_json()["prenda"]["puede_publicar"])

    def test_aprobacion_sigue_valida_si_cambia_o_vence_la_busqueda(self):
        import mercado
        from revision_precio import fuentes

        f = ficha.generar("vestido negro talla M a 100 soles")
        pid = almacen.crear("Vestido negro", f, [("01.jpg", _jpeg())])["id"]
        ahora = datetime.now()
        d = almacen.actualizar(pid, lambda x: x.update(mercado={
            "consulta": mercado.consulta_de(x), "fecha": (ahora - timedelta(days=1)).isoformat(), "muestras": [],
        }))
        firma = fuentes(d)["firma"]
        self.assertTrue(firma)
        r = self.c.post(f"/api/inventario/{pid}", json={
            "accion": "aprobar", "precio": 100, "dispositivo_id": "celular-uno", "fuentes": firma,
        })
        self.assertEqual(r.status_code, 200, r.get_json())

        for dias, vigente in ((0, True), (mercado.VIGENCIA_DIAS + 1, False)):
            with self.subTest(vigente=vigente):
                fecha = (ahora - timedelta(days=dias)).isoformat()
                d = almacen.actualizar(pid, lambda x: x["mercado"].update(fecha=fecha))
                rev = fuentes(d)
                self.assertEqual(rev["vigente"], vigente)
                self.assertNotEqual(rev["firma"], firma)
                self.assertTrue(almacen.puede_publicar(d))
                self.assertEqual(d["aprobaciones"][0]["fuentes"], firma)

    def test_publicar_requiere_aprobacion_de_la_ficha_actual(self):
        from publicar_marketplace import publicacion_habilitada

        f = ficha.generar("vestido negro talla M a 100 soles")
        d = almacen.crear("Vestido negro", f, [("01.jpg", _jpeg())])
        self.assertFalse(publicacion_habilitada(d))
        pid = d["id"]
        r = self.c.post(f"/api/inventario/{pid}", json={
            "accion": "aprobar", "precio": 100, "dispositivo_id": "celular-uno",
        })
        self.assertEqual(r.status_code, 200, r.get_json())
        d = almacen.leer(pid)
        self.assertTrue(publicacion_habilitada(d))
        for campo, valor in (("titulo", "Vestido negro largo"), ("precio", 110)):
            with self.subTest(campo=campo):
                self.assertFalse(publicacion_habilitada({**d, "ficha": {**d["ficha"], campo: valor}}))

    def test_texto_de_la_foto_completa_lo_que_la_ia_no_sabe(self):
        import importar_drive as i
        self.assertEqual(i.combinar("", "VESTIDO CUT-OUT ZARA TALLA S"), "VESTIDO CUT-OUT ZARA TALLA S")
        self.assertEqual(i.combinar("Prenda unisex", "VESTIDO ZARA"), "VESTIDO ZARA. Prenda unisex")
        self.assertEqual(i.combinar("Abrigo rojo para mujer", "CHALECO ZARA TALLA M"), "Abrigo rojo para mujer, marca Zara, talla M")
        self.assertEqual(i.combinar("Polo negro", ""), "Polo negro")

    def test_aprobar_estimado_y_catalogo(self):
        from datetime import datetime, timedelta
        import mercado
        import precios
        from revision_precio import fuentes

        f = ficha.generar("vestido Zara negro talla M a 100 soles")
        pid = almacen.crear("Vestido Zara negro", f, [("01.jpg", _jpeg())])["id"]
        inventario = f"/api/inventario/{pid}"
        venta = f"/api/catalogo/{pid}"
        aprobado = {"accion": "aprobar", "precio": 100, "dispositivo_id": "celular-uno"}
        partes = {"gancho": "  Mira   este vestido. ", "beneficio": "Está nuevo.", "pregunta": "¿Te lo separo?"}
        d = almacen.actualizar(pid, lambda x: x.update(mercado={"consulta": mercado.consulta_de(x),
                                                               "fecha": almacen.ahora(), "muestras": []}))
        self.assertTrue(fuentes(d)["vigente"])
        estimado_reglas = fuentes(d)
        self.assertTrue(estimado_reglas["firma"])
        self.assertTrue(estimado_reglas["estimado"])
        self.assertEqual(self.c.post(venta, json={"accion": "vendida"}).status_code, 409)

        d = almacen.actualizar(pid, lambda x: x.update(sugerido_manual={"precio": 100}))
        rev = fuentes(d)
        self.assertTrue(rev["estimado"])
        self.assertTrue(rev["firma"])
        for invalido in (None, 0, True, "100", 100.5):
            self.assertEqual(fuentes({**d, "sugerido_manual": {"precio": invalido}})["firma"], estimado_reglas["firma"])
        self.assertNotEqual(fuentes({**d, "sugerido_manual": {"precio": 101}})["firma"], rev["firma"])
        viejo = (datetime.now() - timedelta(days=mercado.VIGENCIA_DIAS + 1)).isoformat()
        self.assertFalse(fuentes({**d, "mercado": {**d["mercado"], "fecha": viejo}})["firma"])
        with mock.patch.object(self.app, "_lanzar") as lanzar:
            self.assertEqual(self.c.post(inventario + "/debate-precio").status_code, 200)
            lanzar.assert_called_once_with(["--debate-precio", "--ids", pid])

        r = self.c.post(inventario, json={**aprobado, "speech": {**partes, "gancho": "Llévalo por S/ 90."}})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "No escribas el precio en el speech: se agrega solo.")
        r = self.c.post(inventario, json={**aprobado, "speech": partes})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["prenda"]["speech"]["gancho"], "Mira este vestido.")
        self.assertEqual(self.c.post(inventario, json=aprobado).status_code, 409)
        # una sola aprobación de admin ya publica
        self.assertEqual(r.get_json()["prenda"]["estado"], "en_cola")
        self.assertEqual(r.get_json()["prenda"]["aprobaciones"], 1)
        self.assertTrue(r.get_json()["prenda"]["puede_publicar"])
        self.assertTrue(all(a["estimado"] for a in almacen.leer(pid)["aprobaciones"]))

        almacen.crear("Otro vestido", f, [])
        descartado = almacen.crear("Vestido descartado", f, [])["id"]
        almacen.poner_estado(descartado, "descartado")
        with mock.patch.object(precios, "sincronizar") as sincronizar:
            r = self.c.get("/api/catalogo")
            sincronizar.assert_not_called()
        self.assertEqual(r.headers["Cache-Control"], "no-store")
        datos = r.get_json()
        self.assertEqual((datos["rol"], datos["remoto"]), ("admin", False))
        self.assertEqual([t["id"] for t in datos["prendas"]], [pid])
        tarjeta = datos["prendas"][0]
        self.assertEqual(set(tarjeta), {"id", "codigo", "titulo", "precio", "talla", "tipo", "condicion",
                                        "fotos", "speech", "estado", "publicada"})
        self.assertEqual(tarjeta["talla"], "M")
        self.assertFalse(tarjeta["publicada"])
        self.assertIn("S/ 100.", tarjeta["speech"])
        self.assertEqual(self.c.post(venta, json={"accion": "vendida"}).get_json()["prenda"]["estado"], "vendida")
        self.assertEqual(self.c.post(venta, json={"accion": "vendida"}).status_code, 409)
        self.assertEqual(self.c.get("/api/catalogo").get_json()["vendidas"][0]["id"], pid)
        self.assertEqual(self.c.post(venta, json={"accion": "deshacer"}).status_code, 200)
        self.assertEqual(almacen.leer(pid)["estado"], "en_cola")

        almacen.poner_estado(pid, "error", "Falló la publicación")
        almacen.actualizar(pid, lambda x: x["mercado"].update(fecha=viejo))
        self.assertEqual([t["id"] for t in self.c.get("/api/catalogo").get_json()["prendas"]], [pid])
        almacen.fijar_precio(pid, 110)
        self.assertEqual(self.c.get("/api/catalogo").get_json()["prendas"], [])
        almacen.poner_estado(pid, "publicando")
        r = self.c.post(venta, json={"accion": "vendida"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "Se está publicando ahora: espera a que termine.")

        almacen.poner_estado(pid, "publicado")
        self.assertIn("S/ 110.", self.c.get("/api/catalogo").get_json()["prendas"][0]["speech"])
        r = self.c.post(inventario, json={"accion": "speech", "speech": {**partes, "pregunta": "¿Te interesa por 90 soles?"}})
        self.assertEqual(r.status_code, 400)
        r = self.c.post(inventario, json={"accion": "speech", "speech": None})
        self.assertFalse(r.get_json()["prenda"]["speech_propio"])
        self.assertEqual(self.c.post(venta, json={"accion": "vendida"}).status_code, 200)
        self.assertEqual(almacen.leer(pid)["estado"], "por_quitar")
        self.assertEqual(self.c.post(venta, json={"accion": "deshacer"}).status_code, 200)
        self.assertEqual(almacen.leer(pid)["estado"], "publicado")
        self.assertEqual(self.c.post(venta, json={"accion": "vendida"}).status_code, 200)
        almacen.poner_estado(pid, "vendido", "quitada de Marketplace")
        r = self.c.post(venta, json={"accion": "deshacer"})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"], "Ya se quitó de Marketplace. Avisa a quien administra para volver a publicarla.")
        almacen.actualizar(pid, lambda x: x.update(vendido=viejo))
        self.assertEqual(self.c.get("/api/catalogo").get_json()["vendidas"], [])

    def _prenda_pdf(self, tamano=(300, 400), estado="publicado"):
        f = ficha.generar("vestido negro talla M nuevo a 100 soles")
        d = almacen.crear("Vestido negro", f, [("01.jpg", _jpeg(tamano))])
        return almacen.poner_estado(d["id"], estado)

    def test_catalogo_pdf_portada_y_dos_paginas_de_prendas(self):
        for _ in range(7):
            self._prenda_pdf()
        cfg = {"marca": "ModaStore", "vendedor": {"whatsapp": "", "zona": "Lima"}}
        with mock.patch.object(almacen, "config", return_value=cfg):
            with self.c.get("/api/catalogo.pdf") as r:
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.mimetype, "application/pdf")
                self.assertEqual(r.headers["Content-Disposition"], "attachment; filename=catalogo-modastore.pdf")
                self.assertEqual(r.headers["Cache-Control"], "no-store")
                self.assertEqual(r.headers["X-Omitidas"], "0")
                self.assertTrue(r.data.startswith(b"%PDF"))
                self.assertEqual(len(re.findall(rb"/Type\s+/Page\b", r.data)), 3)

    def test_catalogo_pdf_una_seccion_por_rango_de_precio(self):
        import catalogo_pdf
        for precio in (120, 60, None, 85, 61, 86):
            d = self._prenda_pdf()
            almacen.actualizar(d["id"], lambda x, precio=precio: x["ficha"].update(precio=precio))
        with mock.patch.object(catalogo_pdf, "_interior", wraps=catalogo_pdf._interior) as interior, \
                mock.patch.object(catalogo_pdf, "_tarjeta", wraps=catalogo_pdf._tarjeta) as tarjeta:
            pdf, omitidas = catalogo_pdf.generar(almacen.todas(), "ModaStore")
        self.assertEqual([x.args[3] for x in interior.call_args_list],
                         ["Hasta S/ 60", "De S/ 61 a S/ 85", "De S/ 86 a más", "Consulta el precio"])
        self.assertEqual([x.args[2]["precio"] for x in tarjeta.call_args_list], [60, 61, 85, 86, 120, None])

    def test_catalogo_pdf_ids_excluye_borradores_y_vendidas(self):
        borrador = self._prenda_pdf(estado="borrador")
        vendida = self._prenda_pdf(estado="vendido")
        self._prenda_pdf()
        r = self.c.get("/api/catalogo.pdf", query_string={"ids": f"{borrador['id']},{vendida['id']}"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.get_json(), {"ok": False, "error": "No hay prendas con foto para el catálogo."})

    def test_catalogo_pdf_omite_foto_pequena(self):
        pequena = self._prenda_pdf((100, 100))
        self._prenda_pdf()
        with self.c.get("/api/catalogo.pdf") as r:
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers["X-Omitidas"], "1")
        r = self.c.get("/api/catalogo.pdf", query_string={"ids": pequena["id"]})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.get_json(), {"ok": False, "error": "No hay prendas con foto para el catálogo."})

    def test_catalogo_pdf_permite_descargar_a_vendedora(self):
        self._prenda_pdf()
        vendedora = "identidad-v"
        with mock.patch.object(self.app.nube, "remoto", return_value=True), \
                mock.patch.object(self.app, "CORREOS", set()), \
                mock.patch.object(self.app, "VENDEDORAS", {vendedora}), \
                mock.patch.dict(self.app.app.config, SECRET_KEY=os.urandom(16)):
            with self.c.session_transaction() as sesion:
                sesion["correo"] = vendedora
            with self.c.get("/api/catalogo.pdf") as r:
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.data.startswith(b"%PDF"))

    def test_permisos_vendedora(self):
        import re

        f = ficha.generar("vestido Zara negro talla M a 100 soles")
        d = almacen.crear("Vestido Zara negro", f, [("01.jpg", _jpeg())])
        pid, foto = d["id"], d["fotos"][0]
        permitidas = {
            "GET": {"/vender", "/api/catalogo", "/api/catalogo.pdf", "/ui/<path:archivo>", "/foto/<pid>/<nombre>",
                    "/manifest.json", "/service-worker.js", "/salir"},
            "POST": {"/api/catalogo/<pid>", "/salir"},
        }
        valores = {"pid": pid, "nombre": foto, "archivo": "estilo.css"}
        vendedora, admin = "identidad-v", "identidad-a"
        with mock.patch.object(self.app.nube, "remoto", return_value=True), \
                mock.patch.object(self.app.nube, "entrar", side_effect=lambda identidad, clave: identidad), \
                mock.patch.object(self.app, "CORREOS", {admin}), \
                mock.patch.object(self.app, "VENDEDORAS", {vendedora, admin}), \
                mock.patch.dict(self.app.app.config, SECRET_KEY=os.urandom(16)):
            r = self.c.post("/entrar", data={"correo": vendedora, "clave": "prueba"})
            self.assertEqual(r.location, "/vender")
            self.assertEqual(self.c.get("/salir").location, "/vender")
            self.assertEqual(self.c.get("/api/catalogo").get_json()["prendas"], [])
            for regla in self.app.app.url_map.iter_rules():
                for metodo in regla.methods:
                    if (regla.rule in permitidas.get(metodo, ())
                            or metodo in ("GET", "HEAD") and regla.rule in self.app.PUBLICAS):
                        continue
                    ruta = re.sub(r"<(?:\w+:)?(\w+)>", lambda m: valores[m.group(1)], regla.rule)
                    with self.subTest(ruta=ruta, metodo=metodo):
                        r = self.c.open(ruta, method=metodo)
                        if metodo != "GET" or ruta.startswith("/api/"):
                            self.assertEqual(r.status_code, 403)
                            if metodo != "HEAD":
                                self.assertEqual(r.get_json()["error"], "Tu cuenta solo puede usar Vender.")
                        else:
                            self.assertEqual(r.location, "/vender")
            self.assertEqual(self.c.get(f"/foto/{pid}/{foto}").status_code, 404)
            self.assertEqual(self.c.get("/api/catalogo").get_json()["rol"], "vendedora")
            self.assertEqual(self.c.get("/api/catalogo").get_json()["prendas"], [])
            almacen.poner_estado(pid, "publicado")
            self.assertEqual(self.c.get(f"/foto/{pid}/error.png").status_code, 404)
            r = self.c.get(f"/foto/{pid}/{foto}")
            self.assertEqual(r.status_code, 200)
            r.close()
            self.assertEqual(self.c.post("/salir").location, "/entrar")
            self.assertEqual(self.c.post("/entrar", data={"correo": admin, "clave": "prueba"}).location, "/inventario")
            self.assertEqual(self.c.get("/salir").location, "/inventario")
            self.assertEqual(self.c.get("/api/catalogo").get_json()["rol"], "admin")
            with mock.patch.object(self.app, "_pc", return_value={"conectada": True}):
                self.assertEqual(self.c.get("/api/pc").status_code, 200)

    def test_aprobaciones_aparecen_en_la_vista_de_la_vendedora(self):
        import mercado
        from revision_precio import fuentes
        f = ficha.generar("vestido Zara negro talla M a 100 soles")
        d = almacen.crear("Vestido Zara negro", f, [("01.jpg", _jpeg())])
        pid, foto = d["id"], d["fotos"][0]
        inventario = f"/api/inventario/{pid}"
        aprobado = {"accion": "aprobar", "precio": 100, "dispositivo_id": "celular-uno"}
        d = almacen.actualizar(pid, lambda x: x.update(mercado={"consulta": mercado.consulta_de(x),
                                                               "fecha": almacen.ahora(),
                                                               "muestras": []}))
        rev = fuentes(d)
        self.assertTrue(rev["estimado"])
        # la vendedora NO puede aprobar (403)
        with mock.patch.object(self.app.nube, "remoto", return_value=True), \
                mock.patch.object(self.app.nube, "entrar", side_effect=lambda identidad, clave: identidad), \
                mock.patch.object(self.app, "CORREOS", {"admin@ciudad.pe"}), \
                mock.patch.object(self.app, "VENDEDORAS", {"vendedora@ciudad.pe", "admin@ciudad.pe"}), \
                mock.patch.dict(self.app.app.config, SECRET_KEY=os.urandom(16)):
            self.c.post("/entrar", data={"correo": "vendedora@ciudad.pe", "clave": "prueba"})
            self.assertEqual(self.c.post(inventario, json={**aprobado, "fuentes": rev["firma"]}).status_code, 403)
            # un admin sí aprueba con 1 aprobación
            with self.c.session_transaction() as ses:
                ses["correo"] = "admin@ciudad.pe"
            r = self.c.post(inventario, json={**aprobado, "fuentes": rev["firma"]})
            self.assertEqual(r.status_code, 200)
            datos = self.c.get("/api/catalogo").get_json()
            self.assertEqual(datos["rol"], "admin")
            tarjeta = datos["prendas"][0]
        self.assertEqual(tarjeta["id"], pid)
        self.assertEqual(len(almacen.leer(pid)["aprobaciones"]), 1)
        self.assertEqual(tarjeta["estado"], "disponible")
        self.assertFalse(tarjeta["publicada"])
        self.assertEqual(almacen.leer(pid)["estado"], "en_cola")
        self.assertEqual(self.c.get(f"/foto/{pid}/{foto}").status_code, 200)

    def test_speech_ia_sin_guardar(self):
        f = ficha.generar("vestido Zara negro talla M a 100 soles")
        pid = almacen.crear("Vestido Zara negro", f, [])["id"]
        url = f"/api/inventario/{pid}/speech-ia"
        partes = {"gancho": "Mira este vestido.", "beneficio": "", "pregunta": "¿Te lo separo?"}
        with mock.patch.object(self.app.ia, "redactar_speech", return_value=partes) as redactar:
            self.assertEqual(self.c.post(url).get_json(), {"ok": True, "speech": partes})
            self.assertEqual(set(redactar.call_args.args[0]), {"titulo", "talla", "condicion", "descripcion"})
        self.assertNotIn("speech", almacen.leer(pid))
        with mock.patch.object(self.app.ia, "motor_de", return_value="hermes"), \
                mock.patch.object(self.app.ia, "hermes_exe", return_value=None):
            r = self.c.post(url)
        self.assertEqual(r.status_code, 400)
        self.assertIn("Hermes", r.get_json()["error"])

    def test_costo_guarda_y_borra_sin_cambiar_la_ficha_ni_salir_en_catalogo(self):
        f = ficha.generar("vestido negro talla M a 100 soles")
        d = almacen.crear("Vestido negro", f, [])
        pid = d["id"]
        aprobaciones = [{"huella": almacen.huella_ficha(f), "dispositivo_id": "celular-uno"}]
        almacen.poner_estado(pid, "publicado", aprobaciones=aprobaciones)
        url = f"/api/inventario/{pid}"
        for invalido in (True, -1, 100000, 12.5, "12"):
            self.assertEqual(self.c.post(url, json={"accion": "costo", "costo": invalido}).status_code, 400)
        for monto, borrar in ((0, None), (61, "")):
            p = self.c.post(url, json={"accion": "costo", "costo": monto}).get_json()["prenda"]
            self.assertEqual(p["costo"], monto)
            datos = almacen.leer(pid)
            self.assertEqual((datos["ficha"], datos["aprobaciones"], datos["costo"]), (f, aprobaciones, monto))
            tarjeta = self.c.get("/api/catalogo").get_json()["prendas"][0]
            self.assertEqual(tarjeta["id"], pid)
            self.assertNotIn("costo", tarjeta)
            p = self.c.post(url, json={"accion": "costo", "costo": borrar}).get_json()["prenda"]
            self.assertNotIn("costo", p)
            self.assertNotIn("costo", almacen.leer(pid))

    def test_debate_de_estimado_vigente(self):
        import mercado
        from revision_precio import fuentes

        f = ficha.generar("vestido negro talla M a 100 soles")
        pid = almacen.crear("Vestido negro", f, [])["id"]
        muestras = [{"titulo": "Vestido usado", "precio": 50,
                     "url": f"https://www.facebook.com/marketplace/item/{i}"} for i in range(1, 4)]
        d = almacen.actualizar(pid, lambda x: x.update(mercado={
            "consulta": mercado.consulta_de(x), "fecha": almacen.ahora(), "muestras": muestras}))
        rev = fuentes(d)
        self.assertTrue(rev["estimado"])
        with mock.patch.object(self.app, "_lanzar", return_value=True) as lanzar, \
                mock.patch.object(self.app, "corriendo", return_value=None):
            self.assertEqual(self.c.post(f"/api/inventario/{pid}/debate-precio").status_code, 200)
            lanzar.assert_called_once_with(["--debate-precio", "--ids", pid])

    def test_titulo_visto_requiere_resolver_el_posible_duplicado(self):
        import cuenta_facebook
        import mercado
        import publicar_marketplace as pm
        from revision_precio import fuentes

        f = ficha.generar("vestido verde talla M a 100 soles")
        pid = almacen.crear("Vestido verde", f, [])["id"]

        def preparar(d):
            d["mercado"] = {"consulta": mercado.consulta_de(d), "fecha": almacen.ahora()}
            d["aprobaciones"] = [{"dispositivo_id": "admin-uno", "huella": almacen.huella_ficha(d["ficha"]),
                                  "fuentes": fuentes(d)["firma"], "admin": True}]
            d["estado"] = "en_cola"

        d = almacen.actualizar(pid, preparar)
        titulo = d["ficha"]["titulo"]
        cuenta = f"qa-{pid}"
        bot = mock.MagicMock()
        bot.__enter__.return_value = bot
        bot.sesion = {"cuenta": cuenta}
        def publicador():
            with mock.patch.object(sys, "argv", ["publicar_marketplace.py", "--ids", pid]), \
                    mock.patch.multiple(pm, corriendo=mock.Mock(return_value=None), tomar_turno=mock.Mock(return_value=True),
                                        reparar_trabadas=mock.Mock(), estado=mock.Mock(), log=mock.Mock(),
                                        BotMarketplace=mock.Mock(return_value=bot)), \
                    mock.patch.object(cuenta_facebook, "hipertex_ocupado", return_value=None), \
                    mock.patch.object(almacen, "config", return_value={"ritmo": {"hora_desde": 0, "hora_hasta": 24}}):
                self.assertEqual(pm.main(), 0)

        bot.ya_publicadas.return_value = None  # no se pudo leer la lista: no se sube a ciegas
        publicador()
        bot.publicar.assert_not_called()
        self.assertEqual(almacen.leer(pid)["estado"], "en_cola")
        bot.ya_publicadas.return_value = titulo.lower()
        publicador()
        bot.llenar.assert_not_called()
        bot.publicar.assert_not_called()
        d = almacen.leer(pid)
        self.assertEqual(d["estado"], "error")
        self.assertFalse(d.get("publicado"))
        duplicado = d["posible_duplicado"]
        self.assertEqual((duplicado["titulo"], duplicado["cuenta_fb"]), (titulo, cuenta))
        self.assertTrue(duplicado["fecha"])
        self.assertIsNone(pm.tomar_ficha_para_publicar(pid))
        url = f"/api/inventario/{pid}"
        self.assertEqual(self.c.post(url, json={"accion": "publicar"}).status_code, 409)
        r = self.c.post(url, json={"accion": "es_otra"})
        self.assertEqual(r.get_json()["prenda"]["estado"], "en_cola")
        self.assertEqual(almacen.leer(pid)["duplicado_descartado"], titulo)
        self.assertEqual(self.c.post(url, json={"accion": "es_otra"}).status_code, 409)
        almacen.poner_estado(pid, "error", posible_duplicado=duplicado, aprobaciones=[])
        self.assertEqual(self.c.post(url, json={"accion": "es_otra"}).get_json()["prenda"]["estado"], "borrador")
        almacen.poner_estado(pid, "error", posible_duplicado=duplicado)
        r = self.c.post(url, json={"accion": "ya_publicada"})
        self.assertEqual(r.get_json()["prenda"]["estado"], "publicado")
        actual = almacen.leer(pid)
        self.assertTrue(actual["publicado"])
        self.assertEqual(actual["cuenta_fb"], cuenta)
        self.assertNotIn("posible_duplicado", actual)
        self.assertEqual(self.c.post(url, json={"accion": "ya_publicada"}).status_code, 409)

    def test_relanzar_con_anuncio_existente_lo_edita_y_no_gasta_el_tope(self):
        import cuenta_facebook
        import publicar_marketplace as pm

        f = ficha.generar("vestido lila talla M a 100 soles")
        url = "https://www.facebook.com/marketplace/item/123"
        pid = almacen.crear("Vestido lila", f, [])["id"]
        bot = mock.MagicMock()
        bot.__enter__.return_value = bot
        bot.sesion = {"cuenta": "qa-1"}

        def correr(**cambios):
            almacen.actualizar(pid, lambda d: d.update(estado="en_cola", url=url, **cambios))
            bot.reset_mock()
            with mock.patch.object(sys, "argv", ["publicar_marketplace.py", "--ids", pid]), \
                    mock.patch.multiple(pm, corriendo=mock.Mock(return_value=None), tomar_turno=mock.Mock(return_value=True),
                                        reparar_trabadas=mock.Mock(), estado=mock.Mock(), log=mock.Mock(),
                                        publicacion_habilitada=mock.Mock(return_value=True),
                                        BotMarketplace=mock.Mock(return_value=bot)), \
                    mock.patch.object(pm.time, "sleep"), \
                    mock.patch.object(cuenta_facebook, "hipertex_ocupado", return_value=None), \
                    mock.patch.object(almacen, "config", return_value={"ritmo": {"tope_diario": 0}}):
                self.assertEqual(pm.main(), 0)
            bot.llenar.assert_not_called()
            bot.publicar.assert_not_called()
            return almacen.leer(pid)

        antes = almacen.publicadas_hoy()
        d = correr()
        bot.cambiar_precio.assert_called_once_with(url, d["ficha"]["titulo"], 100, d["ficha"]["descripcion"])
        self.assertEqual((d["estado"], d["url"], d["cuenta_fb"]), ("publicado", url, "qa-1"))
        self.assertTrue(d["publicado"])
        almacen.poner_estado(pid, "publicado", "Publicada por el usuario")
        self.assertEqual(almacen.publicadas_hoy(), antes)
        almacen.poner_estado(pid, "publicado", "publicado en Marketplace")
        self.assertEqual(almacen.publicadas_hoy(), antes + 1)

        d = correr(cuenta_fb="otra")
        bot.cambiar_precio.assert_not_called()
        self.assertEqual(d["estado"], "error")
        bot.cambiar_precio.side_effect = pm.ErrorMarketplace("no abre")
        bot.anuncio_caido.return_value = False
        self.assertEqual(correr(cuenta_fb="qa-1")["estado"], "error")
        bot.anuncio_caido.return_value = True  # venció en Facebook: vuelve a la cola como anuncio nuevo
        d = correr(cuenta_fb="qa-1")
        self.assertEqual((d["estado"], d["url"], d["url_anterior"]), ("en_cola", "", url))

    def test_anuncio_caido_solo_con_la_senal_de_facebook(self):
        import marketplace_bot as mb
        bot = mb.BotMarketplace.__new__(mb.BotMarketplace)
        enlace = "https://www.facebook.com/marketplace/item/123"
        with mock.patch.object(mb, "_pausa"):
            for destino, caido in (("https://www.facebook.com/marketplace/lima/?unavailable_product=1", True),
                                   (enlace + "/", False), ("https://www.facebook.com/login/", False)):
                bot.page = mock.Mock(url=destino)
                self.assertEqual(bot.anuncio_caido(enlace), caido)
            bot.page.goto.side_effect = mb.PlaywrightError("sin red")
            self.assertFalse(bot.anuncio_caido(enlace))
            self.assertFalse(bot.anuncio_caido(""))

    def test_aprobaciones_simultaneas_y_validacion_final(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from revision_precio import fuentes
        import mercado

        f = ficha.generar("vestido Zara negro talla M a 100 soles")
        d = almacen.crear("Vestido Zara negro", f, [("01.jpg", _jpeg())])
        pid = d["id"]
        originales = [{"titulo": "Vestido Zara negro nuevo", "precio": monto,
                        "url": f"https://www.facebook.com/marketplace/item/{i + 10}"}
                       for i, monto in enumerate((80, 100, 120))]
        d = almacen.actualizar(pid, lambda d: d.update(mercado={"consulta": mercado.consulta_de(d),
                                "fecha": almacen.ahora(), "precio": 90, "muestras": originales}))
        firma = fuentes(d)["firma"]
        url = f"/api/inventario/{pid}"
        publicacion = {"marketplace": "facebook", "ids": [pid]}
        with mock.patch.object(self.app.monitor_sesion, "verificar", return_value=(True, "")), \
                mock.patch.object(self.app, "_lanzar", return_value=True) as lanzar, \
                mock.patch.object(self.app, "corriendo", return_value=None):
            self.assertEqual(self.c.post("/api/publicar", json=publicacion).status_code, 409)
            self.assertEqual(almacen.leer(pid)["estado"], "borrador")
            barrera = Barrier(1, timeout=5)

            def confirmar(device):
                barrera.wait()
                with self.app.app.test_client() as c:
                    return c.post(url, json={"accion": "aprobar", "precio": 100,
                                  "fuentes": firma, "dispositivo_id": device}).status_code

            with ThreadPoolExecutor(max_workers=1) as ejecutor:
                self.assertEqual(list(ejecutor.map(confirmar, ("admin-uno",))), [200])
            self.assertEqual(confirmar("admin-uno"), 409)  # ya está en cola
            almacen.poner_estado(pid, "borrador", "Enviada a Por aprobar")  # vuelve con su aprobación vieja
            self.assertEqual(confirmar("admin-uno"), 200)
            self.assertEqual((almacen.leer(pid)["estado"], len(almacen.leer(pid)["aprobaciones"])), ("en_cola", 1))
            self.assertTrue(almacen.puede_publicar(almacen.leer(pid)))
            self.assertEqual(self.c.post("/api/publicar", json=publicacion).status_code, 200)
            lanzar.assert_called_once()
            almacen.fijar_precio(pid, 110, "test", precio_manual=True)
            self.assertEqual(self.c.post("/api/publicar", json=publicacion).status_code, 409)
            self.assertEqual(lanzar.call_count, 1)
            from publicar_marketplace import tomar_ficha_para_publicar
            self.assertIsNone(tomar_ficha_para_publicar(pid))

    def test_monitor_bloqueado_y_mercado_libre_sin_previsualizacion(self):
        import monitor_sesion
        import publicar_marketplace
        from types import SimpleNamespace

        config = {"monitor": {"activo": True, "cuenta": "qa-market"}}
        registrada = {"id": "qa-market", "perfil": {"ruta": str(self.tmp)}}
        with mock.patch.object(monitor_sesion, "_registro", return_value=registrada), \
                mock.patch.object(monitor_sesion, "cuentas") as cuentas:
            cuentas.return_value = []
            self.assertFalse(monitor_sesion.verificar(config)[0])
            self.assertFalse(monitor_sesion.verificar({})[0])
            for estado in ("captcha", "descanso", "ocupada", "falla", "apagada"):
                cuentas.return_value = [{"id": "qa-market", "estado": estado, "sesion": "cargada"}]
                self.assertFalse(monitor_sesion.verificar(config)[0], estado)
            cuentas.return_value = [{"id": "qa-market", "estado": "activa", "sesion": "no"}]
            self.assertFalse(monitor_sesion.verificar(config)[0])
            cuentas.return_value[0]["sesion"] = "cargada"
            self.assertTrue(monitor_sesion.verificar(config)[0])
            cuentas.return_value[0]["estado"] = "parcial"  # lee solo parte de sus grupos: la sesión sí sirve
            self.assertTrue(monitor_sesion.verificar(config)[0])
        with mock.patch.object(self.app, "_lanzar") as lanzar, mock.patch.object(self.app, "corriendo", return_value=None):
            self.assertEqual(self.c.post("/api/publicar", json={"marketplace": "otro"}).status_code, 400)
            self.assertEqual(self.c.post("/api/publicar", json={"marketplace": "mercadolibre", "modo": "revisar"}).status_code, 409)
            lanzar.assert_not_called()
        with mock.patch.object(publicar_marketplace, "log"):
            self.assertEqual(publicar_marketplace.publicar_mercadolibre(SimpleNamespace(revisar=True)), 1)

    def test_opciones_inicio_no_depende_del_monitor(self):
        with mock.patch.object(self.app.monitor_sesion, "cuentas", return_value=[]) as consultar:
            r = self.c.get("/api/opciones?inicio=1")
            self.assertEqual(r.status_code, 200)
            self.assertIn("categorias", r.get_json())
            self.assertIsNone(r.get_json()["monitor_estado"])
            consultar.assert_not_called()
            self.assertEqual(self.c.get("/api/opciones").status_code, 200)
            consultar.assert_called_once()

    def test_guardar_la_cuenta_no_borra_los_demas_ajustes(self):
        previo = {"vendedor": {"nombre": "Ana", "whatsapp": "999", "zona": "Lima", "horario": "9 a 6"},
                  "ubicacion_marketplace": "Lima", "pie": "Gracias", "incluir_whatsapp": True, "delivery": True,
                  "mercado_libre": {"activo": True, "cookies": "c", "token": "t"},
                  "monitor": {"activo": True, "cuenta": "qa-1", "servicio_precios": "s"}}
        c = json.loads(json.dumps(previo))
        with mock.patch.object(almacen, "guardar_config", side_effect=lambda cambio: (cambio(c), c)[1]):
            r = self.c.post("/api/config", json={"monitor_activo": True, "monitor_cuenta": ""})
        self.assertEqual(r.status_code, 200)
        c.pop("ritmo")
        self.assertEqual(c, {**previo, "monitor": {"activo": True, "cuenta": "", "servicio_precios": "s"}})

    def test_opciones_solo_cuentas_disponibles(self):
        monitor = self.app.monitor_sesion
        filas = [{"id": cid, "estado": estado, "sesion": "cargada"}
                 for cid, estado in (("qa-activa", "activa"), ("qa-ocupada", "ocupada"), ("marketplace", "activa"))]
        registros = {fila["id"]: {"id": fila["id"], "perfil": {"ruta": str(self.tmp)}} for fila in filas[:2]}
        cfg = {"monitor": {"activo": True, "cuenta": "qa-ocupada"}}
        with mock.patch.object(monitor, "_registro", side_effect=lambda cid: registros.get(cid, {})), \
                mock.patch.object(monitor, "cuentas", return_value=filas), \
                mock.patch.object(almacen, "config", return_value=cfg):
            datos = self.c.get("/api/opciones").get_json()
        self.assertEqual([c["id"] for c in datos["monitor_cuentas"]], ["qa-activa"])
        self.assertEqual(datos["monitor_estado"]["texto"], "Cuenta no disponible por su estado en el Monitor")

    def test_rechaza_sin_foto_y_crea_borrador_sin_precio(self):
        f = ficha.generar("polo negro talla M 20 soles")
        r = self.c.post("/api/prendas", data={"ficha": json.dumps(f)}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        f["precio"] = None
        r = self.c.post("/api/prendas", data={"ficha": json.dumps(f), "fotos": [(io.BytesIO(_jpeg()), "a.jpg")]},
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["prenda"]["estado"], "borrador")
        self.assertEqual(r.get_json()["prenda"]["ficha"]["precio"], 0)

    def test_rechaza_archivo_que_no_es_foto(self):
        f = ficha.generar("polo negro talla M 20 soles")
        r = self.c.post("/api/prendas", data={"ficha": json.dumps(f), "fotos": [(io.BytesIO(b"hola"), "a.jpg")]},
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)

    def test_bloquea_otro_origen(self):
        r = self.c.post("/api/generar", json={"descripcion": "polo"}, headers={"Origin": "https://malo.example", "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)

    def test_foto_quita_metadata_y_endereza(self):
        from PIL import Image
        import fotos
        im = Image.new("RGB", (40, 20))
        exif = Image.Exif()
        exif[0x0112] = 6  # rotada 90°
        b = io.BytesIO()
        im.save(b, "JPEG", exif=exif.tobytes())
        salida = Image.open(io.BytesIO(fotos.normalizar(b.getvalue())))
        self.assertEqual(salida.size, (20, 40))
        self.assertFalse(salida.getexif())


class VenderPantallaTests(unittest.TestCase):
    def test_el_numero_de_la_prenda_no_sale_en_el_titulo(self):
        import catalogo
        for titulo, limpio in (("Vestido Zara · 071", "Vestido Zara"), ("Vestido Zara · 071 · talla M", "Vestido Zara · talla M"),
                               ("Pantalón Levi's 501", "Pantalón Levi's 501"), ("Jean · 1998", "Jean · 1998")):
            self.assertEqual(catalogo._sin_numero(titulo), limpio)
        texto = catalogo.speech({"ficha": {"titulo": "Vestido Zara · 071", "precio": 80}})
        self.assertNotIn("071", texto)

    def test_nada_externo_bloquea_la_lista(self):
        html = (Path(__file__).resolve().parent / "ui" / "vender.html").read_text(encoding="utf-8")
        externos = re.findall(r"<(?:script|link)[^>]*https://[^>]*>", html)
        cargan = [e for e in externos if "preconnect" not in e]
        self.assertTrue(cargan)
        for etiqueta in cargan:
            self.assertRegex(etiqueta, r'<script async |media="print"')


class IaTests(unittest.TestCase):
    """La API de Claude se simula: estas pruebas no gastan saldo ni usan internet."""

    def setUp(self):
        import ia
        self.ia = ia
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(almacen.CONFIG, self.tmp / "config.json")  # nunca tocar el config.json real
        cfg = json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))
        cfg["ia_motor"] = "claude"
        (self.tmp / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.parches = [mock.patch.object(ia, "ARCHIVO_CLAVE", self.tmp / "clave_ia.txt"),
                        mock.patch.object(almacen, "CONFIG", self.tmp / "config.json"),
                        mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""})]
        for p in self.parches:
            p.start()
        import app as modulo
        self.c = modulo.app.test_client()

    def tearDown(self):
        for p in self.parches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sin_clave_avisa(self):
        self.assertFalse(self.ia.disponible())
        r = self.c.post("/api/describir", data={"fotos": [(io.BytesIO(_jpeg()), "a.jpg")]}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertIn("clave", r.get_json()["error"])

    def test_clave_se_valida_y_no_se_devuelve(self):
        r = self.c.post("/api/config", json={"vendedor": {}, "clave_ia": "hola"})
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/api/config", json={"vendedor": {}, "clave_ia": "sk-ant-prueba"})
        self.assertTrue(r.get_json()["ia"])
        self.assertNotIn("sk-ant-prueba", r.get_data(as_text=True))
        self.c.post("/api/config", json={"vendedor": {}, "clave_ia": "-"})
        self.assertFalse(self.ia.disponible())

    def test_describe_con_respuesta_simulada(self):
        self.ia.guardar_clave("sk-ant-prueba")
        bloque = mock.Mock(type="text", text='  "Polo oversize para hombre,\nnegro y blanco"  ')
        respuesta = mock.Mock(stop_reason="end_turn", content=[bloque])
        with mock.patch("anthropic.Anthropic") as cliente:
            cliente.return_value.beta.messages.create.return_value = respuesta
            texto = self.ia.describir([_jpeg(), _jpeg(), _jpeg(), _jpeg(), _jpeg()])
            kw = cliente.return_value.beta.messages.create.call_args.kwargs
        self.assertEqual(texto, "Polo oversize para hombre, negro y blanco")
        imagenes = [b for b in kw["messages"][0]["content"] if b["type"] == "image"]
        self.assertEqual(len(imagenes), 4)  # nunca más de 4 fotos
        self.assertIn("Nunca escribas precio", kw["system"])
        # y ficha.py entiende la línea de la IA + el precio que pone el dueño
        f = ficha.generar(texto + ", a 30 soles", {})
        self.assertEqual((f["precio"], f["datos"]["colores"]), (30, ["negro", "blanco"]))

    def test_hermes_simulado(self):
        salida = mock.Mock(returncode=0, stdout="Mirando...\n\nPolo manga corta azul marino, cuello redondo\n", stderr="")
        with mock.patch.object(self.ia, "hermes_exe", return_value="hermes.exe"), \
                mock.patch("subprocess.run", return_value=salida) as run:
            texto = self.ia.describir([_jpeg()] * 5, "hermes")
        self.assertEqual(texto, "Polo manga corta azul marino, cuello redondo")
        orden = run.call_args.args[0]
        self.assertEqual((orden[1], orden[3], orden[4]), ("-z", "-t", "vision"))
        self.assertEqual(orden[2].count(".jpg"), 3)  # máximo 3 fotos para Hermes
        self.assertEqual(run.call_args.kwargs["timeout"], 240)

    def test_hermes_falla_con_mensaje(self):
        with mock.patch.object(self.ia, "hermes_exe", return_value="hermes.exe"), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="sin conexión")):
            with self.assertRaises(self.ia.ErrorIA) as e:
                self.ia.describir([_jpeg()], "hermes")
        self.assertIn("sin conexión", str(e.exception))
        with mock.patch.object(self.ia, "hermes_exe", return_value=None):
            self.assertFalse(self.ia.disponible("hermes"))

    def test_motor_por_defecto_es_hermes(self):
        self.assertEqual(self.ia.motor_de({}), "hermes")
        self.assertEqual(self.ia.motor_de({"ia_motor": "otro"}), "hermes")

    def test_speech_con_motores_simulados(self):
        datos = {"titulo": "Vestido Zara", "talla": "M", "condicion": "Nuevo",
                 "descripcion": "Vestido negro. Precio: S/ 100.", "id": "interno", "precio": 100}
        partes = {"gancho": "Mira este vestido Zara.", "beneficio": "Está nuevo.", "pregunta": "¿Te lo separo?"}
        salida = mock.Mock(returncode=0, stdout=json.dumps(partes, indent=2), stderr="")
        with mock.patch.object(self.ia, "hermes_exe", return_value="hermes.exe"), \
                mock.patch("subprocess.run", return_value=salida) as run:
            self.assertEqual(self.ia.redactar_speech(datos, "hermes"), partes)
            prompt = run.call_args.args[0][2]
            self.assertNotIn("S/ 100", prompt)
            self.assertNotIn("interno", prompt)
        with mock.patch.object(self.ia, "clave", return_value="clave-de-prueba"), \
                mock.patch("anthropic.Anthropic") as cliente:
            bloque = mock.Mock(type="text", text=json.dumps(partes))
            consulta = cliente.return_value.beta.messages.create
            consulta.return_value = mock.Mock(stop_reason="end_turn", content=[bloque])
            self.assertEqual(self.ia.redactar_speech(datos), partes)
            entrada = consulta.call_args.kwargs["messages"][0]["content"][0]["text"]
            self.assertEqual(set(json.loads(entrada)), {"titulo", "talla", "condicion", "descripcion"})
            self.assertNotIn("S/ 100", entrada)
            bloque.text = json.dumps({**partes, "beneficio": "Solo 30 soles."})
            with self.assertRaisesRegex(self.ia.ErrorIA, "No escribas el precio"):
                self.ia.redactar_speech(datos)

    def test_rechazo_da_mensaje_claro(self):
        self.ia.guardar_clave("sk-ant-prueba")
        with mock.patch("anthropic.Anthropic") as cliente:
            cliente.return_value.beta.messages.create.return_value = mock.Mock(stop_reason="refusal", content=[])
            with self.assertRaises(self.ia.ErrorIA):
                self.ia.describir([_jpeg()])


class AutomaticoTests(unittest.TestCase):
    """Bandeja drive/: con descripción completa va directo a la cola; sin descripción queda en borrador."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(almacen.CONFIG, self.tmp / "config.json")
        cfg = json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))
        cfg["carpeta_drive"] = ""  # nunca leer el Drive real en las pruebas
        (self.tmp / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        import automatico
        import importar_drive
        self.auto = automatico
        self.parches = [mock.patch.object(almacen, "PRENDAS", self.tmp / "prendas"),
                        mock.patch.object(almacen, "CONFIG", self.tmp / "config.json"),
                        mock.patch.object(automatico, "BANDEJA", self.tmp / "drive"),
                        mock.patch.object(automatico, "HECHOS", self.tmp / "drive" / "importados"),
                        mock.patch.object(automatico, "VISTOS", self.tmp / "vistos.json"),
                        mock.patch.object(automatico, "DESCARGAS", self.tmp / "descargas"),
                        mock.patch.object(automatico, "log", lambda m: None),
                        mock.patch.object(importar_drive, "_texto_ia", lambda fb, cfg: ""),
                        mock.patch.object(importar_drive, "_texto_ocr", lambda fotos: "")]
        for p in self.parches:
            p.start()

    def tearDown(self):
        for p in self.parches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _foto(self, ruta: Path):
        from PIL import Image
        ruta.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 40), "red").save(ruta)

    def test_carpeta_en_bandeja(self):
        import importar_drive
        carpeta = self.tmp / "drive" / "lote"
        self._foto(carpeta / "prenda_1_100.jpg")
        self._foto(carpeta / "prenda_2_80.jpg")
        with mock.patch.object(importar_drive, "_texto_ia",
                               lambda fb, cfg: "Polo de algodón negro para hombre, tallas S a XL" if len(fb) else ""):
            n = self.auto.importar_drive_nuevos()
        self.assertEqual(n, 2)
        estados = sorted(d["estado"] for d in almacen.todas())
        self.assertEqual(estados, ["borrador", "borrador"])  # nada de Drive se publica sin aprobar
        self.assertTrue((self.tmp / "drive" / "importados" / "lote").is_dir())
        self.assertEqual(self.auto.importar_drive_nuevos(), 0)  # no repite

    def test_carpeta_sincronizada_cambia_precio_sin_duplicar(self):
        sinc = self.tmp / "MiDrive"
        self._foto(sinc / "prenda_1_100.jpg")
        cfg = json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))
        cfg["carpeta_drive"] = str(sinc)
        (self.tmp / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        texto = lambda fb, cfg: "Polo de algodón negro para hombre, tallas S a XL"
        import importar_drive
        with mock.patch.object(importar_drive, "_texto_ia", texto):
            self.assertEqual(self.auto.importar_drive_nuevos(), 1)
            d = almacen.todas()[0]
            almacen.poner_estado(d["id"], "publicado", "ok", url="https://www.facebook.com/marketplace/item/1")
            self.assertEqual(self.auto.importar_drive_nuevos(), 0)  # misma carpeta, nada cambia
            (sinc / "prenda_1_100.jpg").rename(sinc / "prenda_1_120.jpg")
            self.assertEqual(self.auto.importar_drive_nuevos(), 0)  # no crea otra prenda
        todas = almacen.todas()
        self.assertEqual(len(todas), 1)
        d = todas[0]
        self.assertEqual(d["ficha"]["precio"], 120)
        self.assertIn("S/ 120", d["ficha"]["descripcion"])
        self.assertNotIn("S/ 100", d["ficha"]["descripcion"])
        self.assertTrue(d["precio_pendiente"])
        self.assertEqual(d["estado"], "publicado")
        self.assertEqual(d["origen"], "drive:prenda_1_120")

    def test_sin_descripcion_queda_en_borrador(self):
        self._foto(self.tmp / "drive" / "lote" / "prenda_1_100.jpg")
        self.auto.importar_drive_nuevos()
        self.assertEqual([d["estado"] for d in almacen.todas()], ["borrador"])

    def test_lee_todas_las_publicaciones_hasta_el_final(self):
        import marketplace_bot as mb
        for total, completa in ((30, True), (10_000, False)):
            with self.subTest(total=total):
                bot = mb.BotMarketplace.__new__(mb.BotMarketplace)
                bot.page = mock.MagicMock(url="https://www.facebook.com/marketplace/you/selling")
                vistas = [5]
                bot.page.keyboard.press.side_effect = lambda _t: vistas.__setitem__(0, min(total, vistas[0] + 5))
                bot.page.get_by_text.return_value.count.side_effect = lambda: vistas[0]
                bot.page.inner_text.side_effect = lambda _s: " ".join(f"prenda-{n}" for n in range(vistas[0]))
                with mock.patch.object(mb, "_pausa"):
                    texto = bot.ya_publicadas()
                self.assertEqual(texto is not None, completa)  # si no llegó al final, no se da por leída
                if completa:
                    self.assertIn("prenda-29", texto)

    def test_lista_de_publicaciones_reintenta_si_facebook_corta_la_carga(self):
        import marketplace_bot as mb
        bot = mb.BotMarketplace.__new__(mb.BotMarketplace)
        corte = mb.PlaywrightError("net::ERR_ABORTED")
        with mock.patch.object(mb, "_pausa"), mock.patch("builtins.print"):
            with mock.patch.object(bot, "_leer_publicaciones", side_effect=[corte, "lista"], create=True):
                self.assertEqual(bot.ya_publicadas(), "lista")
            with mock.patch.object(bot, "_leer_publicaciones", side_effect=corte, create=True):
                self.assertIsNone(bot.ya_publicadas())

    def test_no_sube_lo_que_ya_esta_en_marketplace(self):
        import publicar_marketplace as pm
        texto = "tus publicaciones casaca acolchada corta zara rosada para mujer · ta… s/ 100 activo"
        self.assertTrue(pm.ya_esta("Casaca acolchada corta Zara rosada para mujer · talla M", texto))
        self.assertFalse(pm.ya_esta("Abrigo largo Zara rojo para mujer", texto))
        self.assertFalse(pm.ya_esta("Polo", "polo negro"))  # títulos muy cortos no cuentan
        # otra prenda con el mismo título más su código no es la misma publicación
        largo = "Vestido de satén para mujer · talla única"
        self.assertFalse(pm.ya_esta(largo + " · 042", largo.lower() + " s/ 90 activo"))
        self.assertTrue(pm.ya_esta(largo + " · 042", largo.lower() + " · 042 s/ 90 activo"))
        self.assertFalse(pm.ya_esta(largo + " · 042", largo.lower() + " · 022 s/ 90 activo polo largo… s/ 20"))

    def test_titulo_repetido_no_toca_otra_publicacion(self):
        import publicar_marketplace as pm
        f = {"titulo": "Vestido para mujer · talla única", "precio": 90, "descripcion": "Vestido"}
        a, b = (almacen.crear("Vestido", dict(f), [])["id"] for _ in range(2))
        almacen.poner_estado(a, "publicado", url="https://www.facebook.com/marketplace/item/1")
        almacen.poner_estado(b, "por_quitar")
        bot = mock.Mock()
        with mock.patch.object(pm, "log", lambda m: None), mock.patch.object(pm.time, "sleep", lambda s: None):
            pm.ajustar(bot, [almacen.leer(b)], [])
            bot.quitar_publicacion.assert_not_called()
            self.assertEqual(almacen.leer(b)["estado"], "vendido")
            self.assertIn("no se pudo quitar", almacen.leer(b)["detalle"])
            almacen.poner_estado(a, "por_quitar")
            pm.ajustar(bot, [almacen.leer(a)], [])  # ya no hay otra publicada igual
            bot.quitar_publicacion.assert_called_once()

    def test_ajustar_no_toca_prendas_de_otra_cuenta(self):
        import publicar_marketplace as pm
        f = {"titulo": "Vestido para mujer", "precio": 90, "descripcion": "Vestido"}
        quitar, precio = (almacen.crear("Vestido", dict(f), [])["id"] for _ in range(2))
        almacen.poner_estado(quitar, "por_quitar", cuenta_fb="qa-1")
        almacen.poner_estado(precio, "publicado", cuenta_fb="qa-1", precio_pendiente=True)
        bot = mock.Mock(sesion={"cuenta": "qa-2"})
        pm.ajustar(bot, [almacen.leer(quitar)], [almacen.leer(precio)])
        self.assertEqual(bot.mock_calls, [])
        self.assertEqual(almacen.leer(quitar)["estado"], "por_quitar")
        self.assertTrue(almacen.leer(precio)["precio_pendiente"])
        for pid in (quitar, precio):
            self.assertEqual(almacen.leer(pid)["detalle"], "Se publicó con otra cuenta de Facebook (qa-1); "
                             "conéctala para quitarla o cambiar su precio.")

    def test_titulo_unico_al_aprobar(self):
        import app
        igual = "Vestido para mujer Zara · talla S"
        d = {"codigo_prenda": "Prenda 071", "ficha": {"titulo": igual}}
        otra = [{"ficha": {"titulo": igual}}]
        self.assertEqual(app._titulo_unico(d, igual, []), igual)
        nuevo = app._titulo_unico(d, igual, otra)
        self.assertEqual(nuevo, igual + " · 071")
        self.assertEqual(app._titulo_unico(d, nuevo, otra), nuevo)  # no se repite el código
        self.assertEqual(app._titulo_unico({**d, "ficha": {"titulo": nuevo}}, igual, []), nuevo)  # segundo celular sin recargar
        self.assertLessEqual(len(app._titulo_unico(d, "x" * 100, [{"ficha": {"titulo": "x" * 100}}])), 99)

    def test_acceso_remoto_deja_pasar_solo_los_recursos_de_entrar(self):
        import app
        with mock.patch.object(app.nube, "remoto", return_value=True):
            c = app.app.test_client()
            for ruta in ("/ui/tema.js", "/ui/icon.svg", "/ui/instalar.js", "/ui/icon-192.png", "/ui/icon-512.png", "/manifest.json", "/service-worker.js",
                         "/ui/iconos.css", "/ui/fuentes/Phosphor.woff2", "/ui/fuentes/Phosphor-Fill.woff2",
                         "/ui/tienda.css", "/ui/tienda.js", "/ui/whatsapp.svg", "/ui/fuentes/Archivo.woff2"):
                r = c.get(ruta)
                self.assertEqual(r.status_code, 200, ruta)
                self.assertEqual(r.headers["X-Frame-Options"], "DENY")
                self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
                r.close()
            for ruta in ("/cargar", "/inventario", "/vender", "/ui/inventario.js"):
                self.assertEqual(c.get(ruta).location, "/entrar", ruta)
            for ruta in ("/api/catalogo", "/api/catalogo.pdf"):
                self.assertEqual(c.get(ruta).status_code, 401, ruta)

    def test_zip_en_descargas_se_lee_una_vez(self):
        import zipfile
        self._foto(self.tmp / "f" / "prenda_1_100.jpg")
        (self.tmp / "descargas").mkdir()
        with zipfile.ZipFile(self.tmp / "descargas" / "drive.zip", "w") as z:
            z.write(self.tmp / "f" / "prenda_1_100.jpg", "carpeta/prenda_1_100.jpg")
        self.assertEqual(self.auto.importar_drive_nuevos(), 1)
        self.assertEqual(self.auto.importar_drive_nuevos(), 0)


class TiendaPublicaTests(unittest.TestCase):
    @staticmethod
    def prenda(n, titulo, precio=70, **datos):
        return {
            "id": f"20261223-120000-{n:06x}", "estado": "publicado", "fotos": ["foto.jpg"],
            "ficha": {"titulo": titulo, "precio": precio, "descripcion": "🎨 Colores: rosa, naranja, crema", "estado": "Nuevo"},
            "descripcion_original": "texto privado", "codigo_prenda": "código privado",
            "detalle": "detalle privado", "aprobaciones": [{"dispositivo_id": "dispositivo privado"}], **datos,
        }

    def setUp(self):
        import app
        self.app = app
        self.items = [self.prenda(1, "vestido rosa para mujer <script>alert(1)</script> · talla Única · S/ 70")]
        self.cfg = {"vendedor": {}}
        self.c = app.app.test_client()
        contextos = ExitStack()
        self.addCleanup(contextos.close)
        self.carpeta = Path(contextos.enter_context(tempfile.TemporaryDirectory()))
        contextos.enter_context(mock.patch.object(almacen, "PRENDAS", self.carpeta))
        contextos.enter_context(mock.patch.object(almacen, "_todas", return_value=self.items))
        contextos.enter_context(mock.patch.object(almacen, "leer", side_effect=self.leer))
        contextos.enter_context(mock.patch.object(almacen, "config", return_value=self.cfg))
        contextos.enter_context(mock.patch.object(app.nube, "remoto", return_value=True))
        self.firmar = contextos.enter_context(mock.patch.object(app.nube, "foto_url", return_value="https://fotos.example/foto.jpg"))
        contextos.enter_context(mock.patch.dict(app.app.config, SECRET_KEY=os.urandom(16)))
        contextos.enter_context(mock.patch.object(app, "CORREOS", {"identidad-admin"}))
        contextos.enter_context(mock.patch.object(app, "VENDEDORAS", {"identidad-vendedora"}))

    def leer(self, pid):
        return next((d for d in self.items if d["id"] == pid), None)

    def test_solo_prendas_publicas_y_fotos_autorizadas(self):
        self.items.extend([
            self.prenda(2, "Vestido borrador", estado="borrador"),
            self.prenda(3, "Vestido en cola", estado="en_cola"),
            self.prenda(4, "Vestido vendido", estado="vendido"),
            self.prenda(5, "Vestido pendiente", precio_pendiente=90),
            self.prenda(6, "Vestido sin foto", fotos=[]),
        ])
        r = self.c.get("/tienda")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["Cache-Control"], "public, max-age=0, s-maxage=60")
        self.assertNotIn("Cookie", r.headers.get("Vary", ""))
        self.assertEqual(self.c.get("/").data, r.data)
        self.assertEqual(self.c.get("/tienda/").status_code, 200)
        self.assertEqual(self.c.get("/?editar=abc").location, "/cargar?editar=abc")
        html = r.get_data(as_text=True)
        self.assertIn("Ver 1 prenda", html)
        self.assertIn("Talla única, color rosa, naranja, crema", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        for texto in ("<script>", "descripcion_original", "dispositivo_id", "detalle", "codigo", "texto privado", "noindex"):
            self.assertNotIn(texto, html)
        for d in self.items[1:]:
            pid = d["id"]
            with self.subTest(pid=pid):
                self.assertNotIn(d["ficha"]["titulo"], html)
                self.assertNotIn(pid, html)
                self.assertEqual(self.c.get(f"/prenda/{pid}").status_code, 404)
                self.assertEqual(self.c.get(f"/tienda/foto/{pid}/foto.jpg").status_code, 404)
        pid = self.items[0]["id"]
        carpeta = almacen.carpeta(pid)
        carpeta.mkdir()
        (carpeta / "privada.jpg").write_bytes(b"foto privada")
        self.assertEqual(self.c.get(f"/tienda/foto/{pid}/privada.jpg").status_code, 404)
        self.firmar.assert_not_called()
        r = self.c.get(f"/tienda/foto/{pid}/foto.jpg")
        self.assertEqual(r.location, "https://fotos.example/foto.jpg")
        self.assertEqual(r.headers["Cache-Control"], "public, max-age=600, s-maxage=2400")
        self.assertEqual(self.c.head(f"/prenda/{pid}").status_code, 200)
        self.assertEqual(self.c.get("/api/catalogo").status_code, 401)
        self.assertEqual(self.c.get(f"/foto/{pid}/foto.jpg").location, "/entrar")
        self.assertEqual(self.c.get("/tienda/privada").location, "/entrar")

    def test_miniatura_de_la_portada(self):
        from PIL import Image
        pid = self.items[0]["id"]
        url = f"/tienda/foto/{pid}/foto.jpg?mini=1"
        self.assertIn(url, self.c.get("/").get_data(as_text=True))
        foto = io.BytesIO()
        Image.new("RGB", (1200, 1600), "red").save(foto, "JPEG")
        with mock.patch.object(self.app.nube, "activa", return_value=True), \
                mock.patch.object(self.app.nube, "foto_bajar", return_value=foto.getvalue()) as bajar:
            r = self.c.get(url)
            self.assertEqual((r.status_code, r.mimetype), (200, "image/webp"))
            self.assertEqual(r.headers["Cache-Control"], "public, max-age=3600, s-maxage=86400")
            self.assertEqual(Image.open(io.BytesIO(r.data)).size, (600, 800))
            bajar.reset_mock()
            self.assertEqual(self.c.get(f"/tienda/foto/{pid}/privada.jpg?mini=1").status_code, 404)
            self.assertEqual(self.c.get(url + "&x=1").location, "https://fotos.example/foto.jpg")
            bajar.assert_not_called()
            self.assertNotIn("Cookie", r.headers.get("Vary", ""))
            bajar.return_value = b"no es una foto"
            self.assertEqual(self.c.get(url).location, "https://fotos.example/foto.jpg")
            bajar.side_effect = self.app.nube.ErrorNube("sin red")
            self.assertEqual(self.c.get(url).location, "https://fotos.example/foto.jpg")

    def test_ficha_fotos_metadatos_y_errores(self):
        prenda = self.items[0]
        prenda["fotos"].append("segunda.jpg")
        pid = prenda["id"]
        html = self.c.get(f"/prenda/{pid}", base_url="https://tienda.example").get_data(as_text=True)
        self.assertIn(f'https://tienda.example/tienda/foto/{pid}/foto.jpg', html)
        self.assertIn(f'https://tienda.example/prenda/{pid}', html)
        self.assertIn(f'/tienda/foto/{pid}/segunda.jpg', html)
        self.assertIn("Nuevo", html)
        for ruta in ("/prenda/invalida", "/prenda/20261223-120000-ffffff"):
            r = self.c.get(ruta)
            self.assertEqual(r.status_code, 404)
            self.assertIn("Esta prenda ya no está disponible", r.get_data(as_text=True))
            self.assertIn("noindex", r.get_data(as_text=True))
        with mock.patch.object(almacen, "_todas", side_effect=self.app.nube.ErrorNube):
            r = self.c.get("/tienda")
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.headers["Cache-Control"], "private, no-cache")
        self.assertIn("No pudimos cargar las prendas. Vuelve a intentarlo en un momento.", r.get_data(as_text=True))
        self.assertIn("tiktok.com/@modatex_store", r.get_data(as_text=True))
        self.assertIn('<footer class="licares"><span>Hecho por</span><img src="/ui/licares.svg"', r.get_data(as_text=True))
        self.assertIn("noindex", r.get_data(as_text=True))
        self.assertIn('href="/tienda">Volver a intentar', r.get_data(as_text=True))

    def test_contacto_prioriza_whatsapp_marketplace_y_tiktok(self):
        prenda = self.items[0]
        pid = prenda["id"]
        ruta = f"/prenda/{pid}"
        marketplace = "https://www.facebook.com/marketplace/item/123"
        prenda.update(url=marketplace)
        self.cfg["vendedor"] = {"whatsapp": "987654321", "tiktok": "tienda.qa"}
        for numero in ("987654321", "51987654321", "987 654 321", "+51 987 654 321"):
            self.cfg["vendedor"]["whatsapp"] = numero
            html = self.c.get(ruta, base_url="https://tienda.example").get_data(as_text=True)
            enlaces = re.findall(r'href="(https://wa\.me/[^"]+)"', html)
            self.assertEqual(len(enlaces), 3)
            self.assertNotIn("987 654 321", html)  # el número no se muestra: solo el ícono con su enlace
            self.assertEqual(enlaces[0], enlaces[1])
            enlace_prenda = urlsplit(enlaces[1])
            self.assertEqual(enlace_prenda.path, "/51987654321")
            nombre = self.app.catalogo.tarjeta_publica(prenda)["nombre"]
            self.assertEqual(parse_qs(enlace_prenda.query)["text"],
                             [f"Hola, me interesa: {nombre}, S/ 70. ¿Sigue disponible? https://tienda.example{ruta}"])
            self.assertNotIn("Marketplace", html)
        self.cfg["vendedor"]["whatsapp"] = "98765"
        html = self.c.get(ruta).get_data(as_text=True)
        self.assertIn(f'href="{marketplace}" target="_blank" rel="noopener noreferrer"', html)
        self.assertIn("Preguntar en Marketplace", html)
        self.assertNotIn("wa.me", html)
        for url in ("http://facebook.com/marketplace/item/123", "https://facebook.com.example/marketplace/item/123",
                    "https://facebook.com/marketplace/you/selling", "https://example.com\\@facebook.com/marketplace/item/123"):
            with self.subTest(url=url):
                prenda["url"] = url
                html = self.c.get(ruta).get_data(as_text=True)
                self.assertIn("Ver TikTok de la tienda", html)
                self.assertIn("https://www.tiktok.com/@tienda.qa", html)
                self.assertNotIn("Marketplace", html)
        self.cfg["vendedor"].clear()
        html = self.c.get(ruta).get_data(as_text=True)
        self.assertNotIn("Preguntar", html)
        self.assertNotIn("Marketplace", html)
        self.assertIn("Elige una prenda y pregunta por ella antes de comprar.", self.c.get("/tienda").get_data(as_text=True))

    def test_titular_usa_minimos_reales_y_el_perchero_empieza_por_tipos_menos_comunes(self):
        self.items.extend([
            self.prenda(2, "Vestido verde", 155, publicado="2026-12-23T11:00:00"),
            self.prenda(3, "Vestido azul", 90, creado="2026-12-23T10:00:00"),
            self.prenda(4, "Casaca rosa", 115),
            self.prenda(5, "Abrigo rojo", 230),
        ])
        tarjetas = self.app.catalogo.publicas(self.items)
        self.assertEqual([t["nombre"] for t in tarjetas], ["Casaca rosa", "Abrigo rojo", "Vestido verde", "Vestido azul",
                                                         "Vestido rosa <script>alert(1)</script>"])
        html = self.c.get("/tienda").get_data(as_text=True)
        self.assertIn("Vestidos desde S/ 70 y casacas desde S/ 115", html)
        self.items.clear()
        html = self.c.get("/tienda").get_data(as_text=True)
        self.assertIn("Pronto habrá prendas nuevas", html)
        self.assertNotIn('class="riel"', html)
        self.assertNotIn('class="grid"', html)

    def test_perchero_muestra_hasta_diez_prendas(self):
        self.items[:] = [self.prenda(n, f"Vestido {n}") for n in range(1, 13)]
        html = self.c.get("/tienda").get_data(as_text=True)
        self.assertEqual(html.count('class="cuelga'), 10)
        self.assertEqual(html.count('class="cuelga act"'), 1)
        self.assertEqual(html.count('class="carta"'), 12)
        self.assertIn('src="/ui/tienda.js"', html)

    def test_nombre_de_una_palabra_lleva_color_y_sin_talla_se_pregunta(self):
        self.items[:] = [self.prenda(7, "Vestido para mujer · 071")]
        tarjeta = self.app.catalogo.tarjeta_publica(self.items[0])
        self.assertEqual(tarjeta["nombre"], "Vestido color rosa, naranja, crema")
        with self.app.app.test_request_context():
            contacto = self.app._contacto_prenda({**tarjeta, "talla": ""}, "51900000000", "")
        self.assertIn("¿Qué talla es?", parse_qs(urlsplit(contacto["url"]).query)["text"][0])

    def test_tiktok_acepta_usuario_o_perfil_y_rechaza_enlace_corto(self):
        for valor in ("@tienda.qa", "https://www.tiktok.com/@tienda.qa?lang=es", "tiktok.com/@tienda.qa"):
            self.assertEqual(self.app._usuario_tiktok(valor), "tienda.qa")
        self.assertEqual(self.app._usuario_tiktok("https://vm.tiktok.com/ZMabc/"), "")
        self.cfg["vendedor"] = {"tiktok": ""}
        self.assertEqual(self.app._contactos_tienda()[1], "modatex_store")
        with mock.patch.object(self.app.nube, "remoto", return_value=False), \
                mock.patch.object(almacen, "guardar_config") as guardar:
            r = self.c.post("/api/config", json={"vendedor": {"tiktok": "https://vm.tiktok.com/ZMabc/"}})
        self.assertEqual(r.status_code, 400)
        guardar.assert_not_called()

    def test_panel_enlaza_a_la_tienda(self):
        for pantalla in ("index", "inventario", "mensajes", "vender"):
            with self.subTest(pantalla=pantalla):
                html = (Path(self.app.__file__).parent / "ui" / f"{pantalla}.html").read_text(encoding="utf-8")
                self.assertIn('href="/tienda"', html)

    def test_portada_es_la_tienda_tambien_con_sesion(self):
        for correo, inicio in (("identidad-admin", "/inventario"), ("identidad-vendedora", "/vender")):
            with self.subTest(correo=correo):
                with self.c.session_transaction() as sesion:
                    sesion["correo"] = correo
                self.assertEqual(self.c.get("/").status_code, 200)
                self.assertEqual(self.c.get("/entrar").location, inicio)
                self.assertEqual(self.c.get("/tienda").status_code, 200)

    def test_config_guarda_y_conserva_tiktok(self):
        with self.c.session_transaction() as sesion:
            sesion["correo"] = "identidad-admin"
        self.cfg["vendedor"] = {"whatsapp": "987654321"}
        with mock.patch.object(almacen, "guardar_config", side_effect=lambda cambio: (cambio(self.cfg), self.cfg)[1]):
            r = self.c.post("/api/config", json={"vendedor": {"whatsapp": "987654321", "tiktok": "https://www.tiktok.com/@tienda.qa?lang=es"}})
            self.assertEqual(r.get_json()["config"]["vendedor"]["tiktok"], "tienda.qa")
            r = self.c.post("/api/config", json={"vendedor": {"whatsapp": "987654321"}})
            self.assertEqual(r.get_json()["config"]["vendedor"]["tiktok"], "tienda.qa")


class CuentaFacebookSeleccionTests(unittest.TestCase):
    def setUp(self):
        import monitor_sesion
        self.monitor = monitor_sesion
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        registro = mock.patch.object(monitor_sesion, "_registro", side_effect=lambda cid: {
            "id": cid, "perfil": {"ruta": tmp.name},
        })
        registro.start()
        self.addCleanup(registro.stop)
        self.config = {"monitor": {"activo": True, "cuenta": ""}}

    def test_automatica_elige_primera_disponible_con_permiso(self):
        filas = [{"id": f"qa-{i}", "nombre": f"Cuenta {i}", "estado": estado, "sesion": "cargada",
                  "permisos": {"publicar": permiso}}
                 for i, (estado, permiso) in enumerate(
                     [("caída", True), ("activa", 1), ("activa", True), ("activa", True)], 1)]
        with mock.patch.object(self.monitor, "cuentas", return_value=filas) as consultar:
            e = self.monitor.estado(self.config)
        consultar.assert_called_once_with()
        self.assertTrue(e["automatica"])
        self.assertTrue(e["disponible"])
        self.assertEqual((e["cuenta"], e["nombre"], e["texto"]), ("qa-3", "Cuenta 3", "Automática: usa Cuenta 3"))

    def test_automatica_indica_cuales_funcionan_sin_permiso(self):
        filas = [{"id": cid, "nombre": nombre, "sesion": "cargada"}
                 for cid, nombre in (("qa-1", "Cuenta A"), ("qa-2", "Cuenta B"))]
        e = self.monitor.estado(self.config, filas)
        self.assertTrue(e["automatica"])
        self.assertFalse(e["disponible"])
        self.assertEqual(e["cuenta"], "")
        self.assertEqual(e["texto"], "Funcionan ahora: Cuenta A, Cuenta B. Ninguna tiene permiso de publicar en el Monitor: "
                         "actívalo allí o elige una en Ajustes.")

    def test_automatica_sin_cuentas_o_con_todas_caidas(self):
        e = self.monitor.estado(self.config, [])
        self.assertTrue(e["automatica"])
        self.assertFalse(e["disponible"])
        self.assertEqual(e["texto"], "El Monitor no responde o no tiene cuentas de Facebook.")
        e = self.monitor.estado(self.config, [{"id": "qa-1", "estado": "caída", "sesion": "cargada"}])
        self.assertFalse(e["disponible"])
        self.assertEqual(e["texto"], "Ninguna cuenta de Facebook funciona ahora en el Monitor.")

    def test_manual_caida_no_cambia_de_cuenta(self):
        self.config["monitor"]["cuenta"] = "qa-1"
        filas = [{"id": "qa-1", "estado": "caída", "sesion": "cargada"},
                 {"id": "qa-2", "sesion": "cargada", "permisos": {"publicar": True}}]
        e = self.monitor.estado(self.config, filas)
        self.assertFalse(e["automatica"])
        self.assertFalse(e["disponible"])
        self.assertEqual(e["cuenta"], "qa-1")

    def test_bot_suelta_turno_si_falla_la_apertura(self):
        from marketplace_bot import BotMarketplace, ErrorMarketplace

        sesion = {"cuenta": "qa-1", "nombre": "Cuenta A", "perfil": "p", "perfil_directorio": "", "motivo": ""}
        reparto = mock.Mock(tomar_perfil=mock.Mock(return_value=True))

        def fallar_apertura():
            reparto.tomar_perfil.assert_called_once_with("p", "")
            raise ErrorMarketplace("No se pudo abrir")

        with mock.patch.object(almacen, "config", return_value=self.config), \
                mock.patch.object(self.monitor, "sesion_publicar", return_value=sesion), \
                mock.patch.object(self.monitor, "_reparto", return_value=reparto), \
                mock.patch.object(BotMarketplace, "_abrir_lectura", side_effect=fallar_apertura):
            with self.assertRaisesRegex(ErrorMarketplace, "No se pudo abrir"):
                with BotMarketplace():
                    self.fail("no debía entrar")
        reparto.soltar_perfil.assert_called_once_with("p", "")
        reparto.retirar_pedido.assert_called_once_with("p", "")

    def test_oculto_no_espera_inicio_de_sesion(self):
        import marketplace_bot as mb
        for activa, bloqueo, entra in (([False, True], "", True), ([False] * 9, "login", False)):
            bot = mb.BotMarketplace(headless=True)
            bot.page = mock.Mock()
            with mock.patch.object(bot, "sesion_activa", side_effect=activa), \
                    mock.patch.object(bot, "bloqueo", return_value=bloqueo), \
                    mock.patch.object(mb, "_pausa"), mock.patch.object(mb.time, "sleep") as dormir:
                if entra:  # la PC lenta: carga en la segunda mirada
                    bot.abrir()
                else:
                    with self.assertRaises(mb.ErrorSesion):
                        bot.abrir()
                    dormir.assert_not_called()


class SesionPreciosTests(unittest.TestCase):
    """Buscar precios usa la sesión del Monitor, por turnos y sin cambiar de cuenta."""

    SESION = {"cuenta": "cuenta-x", "nombre": "X", "perfil": "p", "perfil_directorio": "", "motivo": ""}

    def test_sin_servicio_o_con_monitor_caido_da_motivo(self):
        import monitor_sesion
        self.assertTrue(monitor_sesion.sesion_precios({"monitor": {}})["motivo"])
        reparto = mock.Mock(sesion_de_servicio=mock.Mock(return_value={"motivo": "el monitor no respondió"}))
        with mock.patch.object(monitor_sesion, "_reparto", return_value=reparto):
            r = monitor_sesion.sesion_precios({"monitor": {"servicio_precios": "s"}})
        self.assertEqual(r["motivo"], "el monitor no respondió")

    def test_turno_se_suelta_aunque_falle(self):
        import monitor_sesion
        reparto = mock.Mock(tomar_perfil=mock.Mock(side_effect=[False, True]))
        with mock.patch.object(monitor_sesion, "_reparto", return_value=reparto), \
                mock.patch.object(monitor_sesion.time, "sleep"):
            with self.assertRaises(ValueError):
                with monitor_sesion.turno_perfil(self.SESION):
                    raise ValueError
        reparto.soltar_perfil.assert_called_once_with("p", "")
        reparto.retirar_pedido.assert_called_once_with("p", "")

    def test_turno_ocupado_no_suelta_lo_ajeno(self):
        import monitor_sesion
        reparto = mock.Mock(tomar_perfil=mock.Mock(return_value=False))
        with mock.patch.object(monitor_sesion, "_reparto", return_value=reparto):
            with self.assertRaises(TimeoutError):
                with monitor_sesion.turno_perfil(self.SESION, espera=0):
                    self.fail("no debía entrar")
        reparto.soltar_perfil.assert_not_called()
        reparto.retirar_pedido.assert_called_once()

    def test_no_abre_perfil_con_chromium_mas_viejo(self):
        import marketplace_bot
        with tempfile.TemporaryDirectory() as d:
            perfil, chrome = Path(d) / "perfil", Path(d) / "chrome"
            perfil.mkdir(); chrome.mkdir()
            (perfil / "Last Version").write_text("159.0.1.2", encoding="utf-8")
            (chrome / "158.0.1.2.manifest").touch()
            with self.assertRaises(marketplace_bot.ErrorMarketplace):
                marketplace_bot._exigir_version(perfil, chrome / "chrome.exe")
            (chrome / "159.0.1.2.manifest").touch()
            marketplace_bot._exigir_version(perfil, chrome / "chrome.exe")


if __name__ == "__main__":
    unittest.main()


class ImportarDriveTests(unittest.TestCase):
    def test_lee_nombre_y_precio(self):
        import importar_drive as imp
        self.assertEqual(imp.leer_nombre("prenda_1_100"), ("prenda_1", 100))
        self.assertEqual(imp.leer_nombre("prenda_1_100 (2)"), ("prenda_1", 100))
        self.assertEqual(imp.leer_nombre("preda_2_45"), ("prenda_2", 45))
        self.assertEqual(imp.leer_nombre("Prenda 3 120(1)"), ("prenda_3", 120))
        self.assertEqual(imp.leer_nombre("prenda10_80"), ("prenda_10", 80))
        self.assertIsNone(imp.leer_nombre("WhatsApp Image 2026"))
        self.assertIsNone(imp.leer_nombre("prenda_1_0"))

    def test_portada_es_la_foto_sin_numero(self):
        import importar_drive as imp
        from pathlib import Path
        nombres = ["prenda_1_100 (2).jpg", "prenda_1_100 (10).jpg", "prenda_1_100.jpg", "prenda_1_100 (1).jpg"]
        orden = sorted((Path(n) for n in nombres), key=imp._orden)
        self.assertEqual([p.name for p in orden],
                         ["prenda_1_100.jpg", "prenda_1_100 (1).jpg", "prenda_1_100 (2).jpg", "prenda_1_100 (10).jpg"])

    def test_una_foto_sin_nombre_clasico_es_una_prenda(self):
        """Fotos finales sin «prenda_<n>_<precio>» no se mezclan: una imagen = una ficha."""
        import importar_drive as imp
        from pathlib import Path
        from PIL import Image
        import tempfile

        tmp = Path(tempfile.mkdtemp())
        (tmp / "vestido").mkdir()
        Image.new("RGB", (20, 20), "red").save(tmp / "vestido" / "IMG_1.jpg")
        Image.new("RGB", (20, 20), "blue").save(tmp / "vestido" / "IMG_2.jpg")
        (tmp / "vestido" / "precio.txt").write_text("80", encoding="utf-8")
        (tmp / "pantalon").mkdir()
        Image.new("RGB", (20, 20), "green").save(tmp / "pantalon" / "a.jpg")
        (tmp / "precios.csv").write_text("carpeta,precio\npantalon,120\n", encoding="utf-8")
        # foto suelta en la raíz: no agrupa
        Image.new("RGB", (20, 20), "yellow").save(tmp / "suelta.jpg")

        grupos, sueltos = imp.agrupar(tmp)
        self.assertEqual(len(grupos), 4)  # dos vestidos distintos, un pantalón y una foto suelta
        self.assertTrue(all(len(g["fotos"]) == 1 for g in grupos.values()))
        # El precio viene de precio.txt / precios.csv
        precios = {next(iter(g["precios"])) if g["precios"] else None: [p.name for p in g["fotos"]]
                   for g in grupos.values()}
        self.assertIn(80, precios)
        self.assertIn(120, precios)
        self.assertIn("suelta.jpg", [p.name for g in grupos.values() for p in g["fotos"]])
        self.assertEqual(sueltos, [])

    def test_una_foto_drive_no_se_duplica_si_cambia_el_nombre(self):
        """La huella de contenido conserva la ficha aunque Drive renombre el archivo."""
        import importar_drive as imp
        import almacen
        from pathlib import Path
        from PIL import Image

        espacio = tempfile.TemporaryDirectory()
        self.addCleanup(espacio.cleanup)
        tmp = Path(espacio.name)
        prendas = tmp / "prendas"
        config = tmp / "config.json"
        config.write_text(json.dumps({"vendedor": {}}, ensure_ascii=False), encoding="utf-8")
        foto = tmp / "lote" / "IMG_001.jpg"
        foto.parent.mkdir(parents=True)
        Image.new("RGB", (20, 20), "green").save(foto)
        parches = [
            mock.patch.object(almacen, "PRENDAS", prendas),
            mock.patch.object(almacen, "CONFIG", config),
            mock.patch.object(imp, "_texto_ia", lambda fb, cfg: "Vestido azul talla S"),
            mock.patch.object(imp, "_texto_ocr", lambda fotos: ""),
        ]
        for p in parches:
            p.start()
        try:
            copia = foto.with_name("copia.jpg")
            shutil.copyfile(foto, copia)
            self.assertEqual(imp.importar(foto.parent), 1)
            renombrada = foto.with_name("otro_nombre.jpg")
            foto.rename(renombrada)
            self.assertEqual(imp.importar(foto.parent), 0)
            self.assertEqual(len(almacen.todas()), 1)
            actual = almacen.todas()[0]
            # Simula una ficha migrada que conserva su clave anterior y su número.
            almacen.actualizar(actual["id"], lambda d: d.update(origen="drive:prenda_62806d_30_0"))
            self.assertEqual(imp.pendientes_drive(foto.parent), [])
            self.assertEqual(imp.importar(foto.parent, solo_ver=True), 0)
            self.assertEqual(imp.importar(foto.parent), 0)
            d = almacen.leer(actual["id"])
            self.assertEqual(d["origen"], "drive:prenda_62806d_30_0")
            self.assertEqual(d["numero_prenda"], actual["numero_prenda"])
            self.assertEqual(d["fotos"], ["01.jpg"])
        finally:
            for p in parches:
                p.stop()

    def test_carpeta_sin_precio_queda_en_borrador_con_precio_cero(self):
        """Carpeta sin precio: se importa con precio 0 y NO marcado a mano, para que la búsqueda de
        precio de mercado (internet) lo proponga; no se publica a 0 porque validar() exige precio > 0."""
        import importar_drive as imp
        import almacen
        import precios
        from pathlib import Path
        from unittest import mock
        from PIL import Image
        import tempfile, json

        tmp = Path(tempfile.mkdtemp())
        (tmp / "camisa").mkdir()
        Image.new("RGB", (20, 20), "green").save(tmp / "camisa" / "f1.jpg")
        prendas = tmp / "prendas"
        config = tmp / "config.json"
        config.write_text(json.dumps({"vendedor": {}}, ensure_ascii=False), encoding="utf-8")
        parches = [
            mock.patch.object(almacen, "PRENDAS", prendas),
            mock.patch.object(almacen, "CONFIG", config),
            mock.patch.object(imp, "_texto_ia", lambda fb, cfg: "Camisa azul de algodón para hombre"),
            mock.patch.object(imp, "_texto_ocr", lambda fotos: ""),
        ]
        for p in parches:
            p.start()
        try:
            n = imp.importar(tmp)
            self.assertEqual(n, 1)
            d = almacen.todas()[0]
            self.assertEqual(d["ficha"]["precio"], 0)
            self.assertFalse(d.get("precio_manual"))  # no manual: deja que internet lo proponga
            self.assertEqual(d["estado"], "borrador")
            # validar() lo bloquea para publicar mientras no tenga precio (no se publica a 0)
            self.assertTrue(any("precio" in e for e in __import__("ficha").validar(d["ficha"])))
        finally:
            for p in parches:
                p.stop()

    def test_sin_precio_se_propone_con_mercado(self):
        """Una prenda sin precio (no manual) sí recibe propuesta cuando hay dato de mercado de internet."""
        import ficha
        d = {"id": "X", "estado": "borrador", "precio_manual": False, "descuento": None,
             "ficha": {"titulo": "Vestido largo azul para mujer", "precio": 0,
                       "descripcion": "Vestido largo azul para mujer talla S", "estado": "Nuevo"},
             "descripcion_original": "Vestido largo azul para mujer, talla S",
             "mercado": {"precio": 120, "mediana": 130, "descuento": 10, "n": 15, "solo_nuevas": True,
                         "min": 100, "max": 160, "consulta": "vestido", "fecha": "2026-12-18T10:00:00"}}
        import precios
        s = precios.sugerir(d, [d])
        self.assertGreater(s["precio"], 0)
        self.assertEqual(s["fuente"], "mercado")

    def test_descripcion_lleva_fecha_de_carga(self):
        """La descripción que se publica incluye «📅 Fecha de carga» y no se duplica."""
        import ficha
        f = ficha.generar("Polo oversize algodón negro y blanco tallas S M L XL a 25 soles")
        f["creado"] = "2026-12-18T18:30:00"
        ficha.con_fecha_carga(f)
        self.assertIn("📅 Fecha de carga:", f["descripcion"])
        self.assertIn("18 dic 2026", f["descripcion"])
        antes = f["descripcion"]
        ficha.con_fecha_carga(f)  # idempotente
        self.assertEqual(f["descripcion"], antes)


class AbrigoTests(unittest.TestCase):
    def test_abrigo_se_reconoce(self):
        import ficha
        f = ficha.generar("Abrigo largo rojo para mujer, botones dorados, a 200 soles", {})
        self.assertTrue(f["titulo"].startswith("Abrigo"))
        self.assertNotIn("tipo de prenda", f["faltan"])


class MercadoTests(unittest.TestCase):
    """Precio de mercado: mediana de Marketplace Lima menos el descuento (sin abrir Facebook)."""

    def prenda(self, titulo, **extra):
        return {"id": "x", "estado": "borrador", "ficha": {"titulo": titulo, "descripcion": "", "estado": "Nuevo"}, **extra}

    def muestras(self, *pares):
        return [{"titulo": t, "precio": p, "url": f"https://www.facebook.com/marketplace/item/{i}"}
                for i, (t, p) in enumerate(pares)]

    def test_leer_precio(self):
        import mercado
        self.assertEqual(mercado.leer_precio("S/ 80\nVestido Zara"), 80)
        self.assertEqual(mercado.leer_precio("S/80S/120\nVestido"), 80)  # rebajado: vale el primero
        self.assertEqual(mercado.leer_precio("PEN1,200"), 1200)
        self.assertEqual(mercado.leer_precio("S/. 45.90"), 46)
        self.assertEqual(mercado.leer_precio("Gratis"), 0)

    def test_consulta_tipo_y_marca(self):
        import mercado
        self.assertEqual(mercado.consulta_de(self.prenda("Vestido Zara cut-out verde neón · talla S")), "vestido zara")
        self.assertEqual(mercado.consulta_de(self.prenda("Cosa Zara rara")), "")  # tipo desconocido: no se busca

    def test_consulta_mercado_indicada(self):
        import mercado
        d = self.prenda("Vestido Guess", consulta_mercado="  Cárdigan  de Punto ZARA ")
        self.assertEqual(mercado.consulta_de(d), "cárdigan de punto zara")
        self.assertEqual(mercado.palabra_de(d), "cardigan")
        self.assertEqual(mercado.marca_de(d), "zara")
        self.assertEqual(mercado.detalles_de(d), ("punto",))
        d["consulta_mercado"] = "vestido satinado"
        self.assertEqual(mercado.marca_de(d), "guess")

    def test_detalles_se_aplican_desde_tres_coincidencias(self):
        import mercado
        m = self.muestras(("Mono Zara satinado", 60), ("Enterizo Zara satín", 65),
                          ("Mono Zara satén", 70), ("Enterizo Zara casual", 85),
                          ("Mono Zara azul", 90))
        r = mercado.calcular(m, "mono", "zara", detalles=("satinado",))
        self.assertEqual((r["n"], r["mediana"]), (3, 65))
        self.assertIn("detalles de la consulta", r["razon"])
        r = mercado.calcular(m[1:], "enterizo", "zara", detalles=("satinado",))
        self.assertEqual((r["n"], r["mediana"]), (4, 77.5))
        self.assertNotIn("detalles de la consulta", r["razon"])

    def test_mediana_menos_diez(self):
        import mercado
        m = self.muestras(("Vestido Zara S", 60), ("Vestido zara negro", 80), ("Vestidos ZARA", 100),
                          ("Vestido Zara M", 90), ("Polo Zara", 20), ("Lote vestido zara x10", 900))
        r = mercado.calcular(m, "Vestido", "zara", 10)
        self.assertEqual(r["n"], 4)            # sin el polo (otro tipo) ni el lote (extremo)
        self.assertEqual(r["mediana"], 85)
        self.assertEqual(r["precio"], 75)      # 85 × 0.9 = 76.5 → múltiplo de 5
        self.assertIn("la mitad cuesta menos de S/ 85", r["razon"])  # el descuento va aparte (precios.sugerir)

    def test_con_marca_no_compara_con_otras_marcas(self):
        import mercado
        m = self.muestras(("Vestido Guess", 150), ("Vestido negro", 30), ("Vestido largo", 40), ("Vestido corto", 35))
        r = mercado.calcular(m, "Vestido", "guess", 10)
        self.assertEqual(r["precio"], 0)        # un Guess no se tasa con vestidos cualquiera
        self.assertIn("solo hubo 1 vestidos Guess", r["razon"])
        self.assertEqual(mercado.calcular(m, "Vestido", "", 10)["precio"], 30)  # sin marca sí: mediana 35 − 10 %

    def test_prenda_nueva_se_compara_con_nuevas(self):
        import mercado
        m = self.muestras(("Vestido Zara nuevo con etiqueta", 120), ("Vestido Zara nuevo", 110),
                          ("Vestido Zara sin uso", 100), ("Vestido Zara satinado sin estrenar", 115),
                          ("Vestido Zara satinado con etiqueta", 105), ("Vestido Zara usado", 45))
        d = self.prenda("Vestido Zara")
        for cantidad, fija in ((4, False), (5, True)):
            r = mercado.calcular(m[:cantidad] + m[-1:], "Vestido", "zara", 10, nueva=True, detalles=("satinado",))
            d["mercado"] = dict(r, consulta="vestido zara")
            self.assertEqual(r["nuevas"], cantidad)
            self.assertEqual(mercado.fija_precio(d), fija)
            del d["mercado"]["nuevas"]
            self.assertEqual(mercado.cuantas_nuevas(d), cantidad)
            self.assertEqual(mercado.fija_precio(d), fija)
        self.assertEqual((r["n"], r["precio"], r["min"], r["max"]), (5, 100, 100, 120))

    def test_estimado_por_reglas_firma_estable_si_cambia_precio(self):
        from revision_precio import fuentes
        d = self.prenda("Vestido Zara", mercado={"consulta": "vestido zara", "fecha": almacen.ahora()})
        rev = fuentes(d)
        self.assertTrue(rev["estimado"])
        self.assertTrue(rev["firma"])
        self.assertEqual(fuentes({**d, "ficha": {**d["ficha"], "precio": 123}})["firma"], rev["firma"])

    def test_descarta_otras_prendas_lotes_y_ninas(self):
        import mercado
        m = self.muestras(("Vestido Zara", 60), ("Vestido Zara S", 60), ("Vestido Zara M", 60),
                          ("Blazer vestido ZARA", 90), ("Lote vestidos zara", 70), ("Vestido Zara niña 8 años", 70))
        self.assertEqual(mercado.calcular(m, "Vestido", "zara", 10)["n"], 3)

    def test_marca_sin_importar_signos(self):
        import mercado
        m = self.muestras(("Casaca Pull&Bear", 80), ("Casaca PULL & BEAR negra", 90), ("Casaca pull and bear", 70),
                          ("Casaca Pull & Bear M", 85))
        self.assertGreater(mercado.calcular(m, "Casaca", "pull & bear", 10)["n"], 2)

    def test_descuento_mal_escrito(self):
        import mercado
        with mock.patch.object(almacen, "config", return_value={"descuento_mercado": "15%"}):
            self.assertEqual(mercado.descuento(), 15)
        with mock.patch.object(almacen, "config", return_value={"descuento_mercado": "diez"}):
            self.assertEqual(mercado.descuento(), 10)
        with mock.patch.object(almacen, "config", return_value={"descuento_mercado": 200}):
            self.assertEqual(mercado.descuento(), 50)

    def test_muy_pocos_no_propone(self):
        import mercado
        r = mercado.calcular(self.muestras(("Vestido Zara", 100)), "Vestido", "zara", 10)
        self.assertEqual(r["precio"], 0)

    def test_sugerir_prefiere_mercado(self):
        import precios
        d = self.prenda("Vestido Zara blanco", mercado={"precio": 75, "consulta": "vestido zara", "razon": "En Marketplace…",
                                                         "fecha": almacen.ahora(), "muestras": [], "busqueda": "u",
                                                         "n": 5, "solo_nuevas": True})
        s = precios.sugerir(d)
        self.assertEqual((s["precio"], s["fuente"]), (75, "mercado"))
        # si cambió la prenda (otra consulta), el precio de mercado viejo ya no vale
        d["ficha"]["titulo"] = "Vestido Guess blanco"
        self.assertNotEqual(precios.sugerir(d).get("fuente"), "mercado")

    def test_ia_es_segunda_opinion(self):
        import precios
        import revision_precio
        d = self.prenda("Vestido Zara", descuento=0,
                        mercado={"precio": 90, "mediana": 100, "consulta": "vestido zara", "min": 50, "max": 150,
                                 "n": 5, "solo_nuevas": True},
                        debate_precio={"recomendado": 60, "firma": "qa"})
        with mock.patch.object(revision_precio, "fuentes", return_value={"firma": "qa"}):
            s = precios.sugerir(d)
            self.assertEqual((s["precio"], s["ia_recomendado"]), (100, 60))
            self.assertTrue(s["revisar_ia"])
            self.assertIn("Precio sugerido por las 3 IA con búsqueda web: S/ 60.", s["razon"])
            d["debate_precio"]["recomendado"] = 75
            self.assertFalse(precios.sugerir(d).get("revisar_ia", False))

    def test_pendientes_solo_por_aprobar_y_sin_busqueda_reciente(self):
        import mercado
        nueva = self.prenda("Vestido Zara")
        hecha = self.prenda("Vestido Zara", mercado={"consulta": "vestido zara", "fecha": almacen.ahora()})
        vieja = self.prenda("Vestido Zara", mercado={"consulta": "vestido zara", "fecha": "2020-01-01T00:00:00"})
        publicada = self.prenda("Vestido Zara", estado="publicado")
        self.assertEqual(mercado.pendientes([nueva, hecha, vieja, publicada]), [nueva, vieja])


class ConsejoSesionTests(unittest.TestCase):
    def test_monitor_lento_no_pide_reconectar(self):
        import monitor_sesion
        import publicar_marketplace as pub
        cfg = {"monitor": {"activo": True, "cuenta": "fb-005"}}
        callado = monitor_sesion.estado(cfg, [])["texto"]
        ajena = monitor_sesion.estado(cfg, [{"id": "otra"}])["texto"]
        self.assertIn("Se vuelve a intentar", pub._consejo_sesion(callado))
        self.assertIn("conecta Facebook", pub._consejo_sesion(ajena))


class MensajesTests(unittest.TestCase):
    """Bandeja de Marketplace: lectura, cola de envío y respuestas sugeridas (sin abrir Facebook)."""

    def setUp(self):
        import mensajes
        self.m = mensajes
        self.tmp = Path(tempfile.mkdtemp())
        self.parches = [mock.patch.object(mensajes, "CARPETA", self.tmp),
                        mock.patch.object(mensajes, "CONVERSACIONES", self.tmp / "conversaciones.json"),
                        mock.patch.object(mensajes, "SALIDA", self.tmp / "salida.json"),
                        mock.patch.object(mensajes, "ESTADO", self.tmp / "estado.json")]
        for p in self.parches:
            p.start()

    def tearDown(self):
        for p in self.parches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def etiqueta(self, de, texto, cuando="jueves 21:59"):
        return f"Presionar Enter, Mensaje enviado {cuando} por {de}: {texto}"

    def test_fila_de_bandeja(self):
        f = self.m.leer_fila("Karla\n\xa0\n · Casaca Zara rosada · talla M\nHola, ¿sigue disponible?\n7:22 am")
        self.assertEqual(f, {"comprador": "Karla", "titulo": "Casaca Zara rosada · talla M",
                             "vista": "Hola, ¿sigue disponible?", "hora": "7:22 am"})
        self.assertIsNone(self.m.leer_fila("Explorar todo"))

    def test_fila_sin_prenda(self):
        f = self.m.leer_fila("No leído\nZabeth\nTie es talla smoll\n5 de dic")
        self.assertEqual(f, {"comprador": "Zabeth", "titulo": "", "vista": "Tie es talla smoll", "hora": "5 de dic"})

    def _revisar(self, chats, max_abrir=8):
        """revisar_mensajes con una bandeja sin prendas: chats = [(comprador, vista, prenda)]. Devuelve (abiertos, enviados)."""
        import publicar_marketplace as pm
        abiertos, enviados = [], []

        class Bot:
            def __init__(self, **_): pass
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def bandeja(self): return [{"comprador": c, "titulo": "", "vista": v, "hora": "9 de dic"} for c, v, _ in chats]
            def abrir_chat(self, f):
                f["titulo"] = next(t for c, v, t in chats if (c, v) == (f["comprador"], f["vista"]))
                abiertos.append(f["titulo"])
                return [f"Presionar Enter, Mensaje enviado jueves 21:59 por {f['comprador']}: {f['vista']}"]
            def enviar_en_chat(self, f, texto): enviados.append((f["comprador"], f["titulo"], texto))
            def etiquetas_abiertas(self, f): return []
            def cerrar_chats(self): pass

        with mock.patch.object(pm, "BotMarketplace", Bot), mock.patch.object(pm, "estado"), \
                mock.patch.object(pm, "log"), mock.patch.object(pm.time, "sleep"):
            pm.revisar_mensajes(max_abrir)
        return abiertos, enviados

    def test_dos_compradoras_con_el_mismo_nombre(self):
        chats = [("Karen", "¿Talla?", "Vestido"), ("Karen", "SI", "Abrigo")]
        self.assertEqual(self._revisar(chats)[0], ["Vestido", "Abrigo"])
        self.assertEqual(self._revisar(chats)[0], [])  # sin novedades no se abre ninguna
        k = self.m.clave("Karen", "Abrigo")
        self.assertEqual(self.m.conversaciones()[k]["mensajes"][-1]["texto"], "SI")
        self.m.encolar(k, "Hola")
        self.assertEqual(self._revisar(chats)[1], [("Karen", "Abrigo", "Hola")])

    def test_no_envia_si_no_sabe_cual_es(self):
        self._revisar([("Karen", "SI", "Abrigo")])
        k = self.m.clave("Karen", "Abrigo")
        self.m.encolar(k, "Hola")
        # Otra Karen sin identificar todavía: la respuesta espera
        dos = [("Karen", "¿Precio?", "Abrigo"), ("Karen", "SI", "Abrigo")]
        self.assertEqual(self._revisar(dos, max_abrir=0)[1], [])
        self.assertEqual(self.m.salida()[0]["estado"], "pendiente")
        # Mismo nombre y misma prenda: no se envía ni se mezclan los mensajes
        self.assertEqual(self._revisar(dos)[1], [])
        self.assertEqual(self.m.salida()[0]["estado"], "error")
        self.assertEqual([x["texto"] for x in self.m.conversaciones()[k]["mensajes"]], ["SI"])

    def test_con_nube_manda_la_nube_y_no_la_copia_de_la_pc(self):
        pid = "20261222-120000-abc123"
        nube = {"estado": "en_cola", "numero_prenda": 7}
        with mock.patch.object(almacen, "PRENDAS", self.tmp), \
                mock.patch.object(almacen.nube, "activa", return_value=True), \
                mock.patch.object(almacen.nube, "doc_leer", return_value=nube), \
                mock.patch.object(almacen.nube, "doc_listar", return_value=[(f"prendas/{pid}/prenda.json", dict(nube))]):
            local = almacen.PRENDAS / pid / "prenda.json"
            local.parent.mkdir(parents=True)
            local.write_text('{"estado": "borrador"}', encoding="utf-8")
            self.assertEqual(almacen.leer_json(local)["estado"], "en_cola")
            self.assertEqual([d["estado"] for d in almacen._todas()], ["en_cola"])

    def test_avisos_de_facebook_no_son_mensajes(self):
        ms = self.m.leer_etiquetas([self.etiqueta("Ana", "Ana inició este chat."),
                                    self.etiqueta("Ana", "Ana está esperando tu respuesta."),
                                    self.etiqueta("Ana", "¿Talla?")])
        self.assertEqual([x["texto"] for x in ms], ["¿Talla?"])

    def test_fecha_de_cada_chat(self):
        leido = datetime(2026, 12, 27, 20, 9)  # domingo
        for texto, esperado in (("29 de noviembre de 2026, 12:05\u202fam", "2026-11-29T00:05:00"),
                                ("3 de dic de 2026, 3:12 p. m.", "2026-12-03T15:12:00"),
                                ("8:04\u202fpm", "2026-12-27T20:04:00"), ("11:16 pm", "2026-12-26T23:16:00"),
                                ("jueves 22:09", "2026-12-24T22:09:00"), ("domingo 9:00", "2026-12-20T09:00:00"),
                                ("Sí", ""), ("", ""), ("31 de febrero de 2026, 1:00 pm", "")):
            self.assertEqual(self.m.fecha_de(texto, leido), esperado, texto)
        self.assertEqual(self.m.fecha_de("8:04 pm"), "")  # sin saber cuándo se leyó no se inventa el día

    def test_fila_con_linea_extra_no_pone_texto_como_hora(self):
        base = "Ana\n · Vestido Zara\nHola\nEnviaste una foto."
        self.assertEqual(self.m.leer_fila(base + "\n1:44 pm")["hora"], "1:44 pm")
        self.assertEqual(self.m.leer_fila(base)["hora"], "")

    def test_la_lista_va_del_chat_mas_reciente_al_mas_antiguo(self):
        fila = lambda q, hora: self.m.actualizar_fila({"comprador": q, "titulo": "Vestido", "vista": "Hola", "hora": hora})[0]  # noqa: E731
        fila("Viejo", "21/12/2023")
        medio = fila("Medio", "17 de nov")
        self.m.guardar_mensajes(medio, [{"de": "Medio", "yo": False, "texto": "Hola", "cuando": "17 de noviembre de 2024, 7:22 am"}])
        fila("Nuevo", "26/12/2025")
        convs = self.m.para_pagina({})["conversaciones"]
        self.assertEqual([c["comprador"] for c in convs if c["comprador"] != "Medio"], ["Nuevo", "Viejo"])
        self.assertEqual({c["comprador"]: c["fecha"] for c in convs}["Viejo"], "2023-12-21")
        visto = "2026-12-27T20:09:00"
        for hora, esperado in (("8:04 pm", "2026-12-27T20:04:00"), ("22 de nov", "2026-11-22"), ("30 de dic", "2025-12-30"),
                               ("21/12/2023", "2023-12-21"), ("Enviaste una foto.", ""), ("", "")):
            self.assertEqual(self.m.fecha_de_fila(hora, visto), esperado, hora)

    def test_la_pantalla_no_consulta_la_nube_por_cada_chat(self):
        prenda = {"id": "20261219-213608-676d5f", "fotos": ["foto_1.jpg"], "ficha": {"titulo": "Vestido Zara", "precio": 90}}
        self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido Zara", "vista": "Hola", "hora": "Jue"})
        with mock.patch.object(self.m.almacen, "todas", return_value=[prenda]), \
                mock.patch.object(self.m.almacen, "fotos", side_effect=AssertionError("una consulta por chat")):
            c = self.m.para_pagina({})["conversaciones"][0]
        self.assertEqual(c["foto"], "/foto/20261219-213608-676d5f/foto_1.jpg")

    def test_releer_un_chat_corrige_la_fecha_sin_duplicar(self):
        k, _ = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido Zara", "vista": "Hola", "hora": "Jue"})
        self.m.guardar_mensajes(k, [{"de": "Ana", "yo": False, "texto": "Hola", "cuando": "jueves 22:09"}])
        self.m.guardar_mensajes(k, [{"de": "Ana", "yo": False, "texto": "Hola", "cuando": "17 de diciembre de 2026, 10:09 pm"}])
        self.assertEqual([x["fecha"] for x in self.m.conversaciones()[k]["mensajes"]], ["2026-12-17T22:09:00"])

    def test_guardar_suma_lo_nuevo_sin_duplicar(self):
        k, cambio = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido Zara", "vista": "Hola", "hora": "Jue"})
        self.assertTrue(cambio)
        uno = self.m.leer_etiquetas([self.etiqueta("Ana", "Hola"), self.etiqueta("Tú", "Hola, sí")])
        self.m.guardar_mensajes(k, uno)
        # Facebook ya no muestra el primero, pero sí uno nuevo
        dos = self.m.leer_etiquetas([self.etiqueta("Tú", "Hola, sí"), self.etiqueta("Ana", "¿Precio?")])
        self.m.guardar_mensajes(k, dos)
        textos = [x["texto"] for x in self.m.conversaciones()[k]["mensajes"]]
        self.assertEqual(textos, ["Hola", "Hola, sí", "¿Precio?"])
        c = self.m.conversaciones()[k]
        self.assertTrue(self.m.por_responder(c) and self.m.sin_leer(c))
        self.m.marcar_vista(k)
        self.assertFalse(self.m.sin_leer(self.m.conversaciones()[k]))
        _, cambio = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido Zara", "vista": "Hola", "hora": "Jue"})
        self.assertTrue(cambio)  # el chat aún no se leyó con esa vista: no se pierde el mensaje
        fila = {"comprador": "Ana", "titulo": "Vestido Zara", "vista": "Hola", "hora": "Jue"}
        self.m.guardar_lectura(fila, k, [])  # Facebook no cargó: sigue sin leerse
        self.assertTrue(self.m.actualizar_fila(fila)[1])
        self.m.guardar_lectura(fila, k, [self.etiqueta("Ana", "¿Precio?")])
        self.assertFalse(self.m.actualizar_fila(fila)[1])  # misma vista y hora ya leídas: no hace falta abrirlo

    def test_cola_de_envio(self):
        k, _ = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido", "vista": "", "hora": ""})
        with self.assertRaises(ValueError):
            self.m.encolar(k, "   ")
        x = self.m.encolar(k, "Hola, sí está disponible")
        self.assertEqual([p["id"] for p in self.m.pendientes(k)], [x["id"]])
        self.assertTrue(self.m.cancelar(x["id"]))
        self.assertEqual(self.m.pendientes(), [])
        y = self.m.encolar(k, "Hola")
        self.m.marcar(y["id"], "enviando")
        self.assertFalse(self.m.cancelar(y["id"]))  # ya se está enviando: no se cancela

    def test_respuesta_vieja_no_se_envia(self):
        k, _ = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido", "vista": "", "hora": ""})
        x = self.m.encolar(k, "Hola")
        cola = self.m.salida(); cola[0]["creado"] = "2020-01-01T00:00:00"; almacen.escribir_json(self.m.SALIDA, cola)
        self.assertEqual(self.m.pendientes(), [])
        self.assertEqual(self.m.salida()[0]["estado"], "error")

    def test_sin_confirmar_solo_pasa_a_enviado_si_aparece_uno_mas(self):
        k, _ = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido", "vista": "", "hora": ""})
        yo, ana = self.etiqueta("Tú", "Gracias"), self.etiqueta("Ana", "¿Precio?")
        self.m.guardar_mensajes(k, self.m.leer_etiquetas([yo, ana]))
        x = self.m.encolar(k, "Gracias")
        self.assertEqual(self.m.tomar(x["id"])["veces_antes"], 1)
        self.m.marcar(x["id"], "sin_confirmar")
        self.m.confirmar_por_lectura(k)
        self.assertEqual(self.m.salida()[0]["estado"], "sin_confirmar")
        self.m.guardar_mensajes(k, self.m.leer_etiquetas([yo, ana, yo]))
        self.m.confirmar_por_lectura(k)
        self.assertEqual(self.m.salida()[0]["estado"], "enviado")

    def test_no_envia_si_ya_contestaste_desde_facebook(self):
        k, _ = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido", "vista": "", "hora": ""})
        ana = self.etiqueta("Ana", "¿Precio?")
        self.m.guardar_mensajes(k, self.m.leer_etiquetas([ana]))
        uno, dos = self.m.encolar(k, "S/ 80"), self.m.encolar(k, "Entrego en  San Borja")
        self.assertFalse(self.m.respondida_aparte(uno))
        self.m.guardar_mensajes(k, self.m.leer_etiquetas([ana, self.etiqueta("Tú", "S/ 80")]))
        self.assertFalse(self.m.respondida_aparte(dos))  # lo último es la otra respuesta de la página
        self.m.guardar_mensajes(k, self.m.leer_etiquetas([ana, self.etiqueta("Tú", "S/ 80"), self.etiqueta("Tú", "Ya te lo separé")]))
        self.assertTrue(self.m.respondida_aparte(dos))

    def test_no_reintenta_sin_pausa(self):
        k, _ = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido", "vista": "", "hora": ""})
        self.assertFalse(self.m.toca_enviar())
        self.m.encolar(k, "Hola")
        self.assertTrue(self.m.toca_enviar())
        self.m.guardar_estado(empezo=(almacen.ya() + timedelta(seconds=2)).isoformat(timespec="seconds"))
        self.assertFalse(self.m.toca_enviar())  # la última vuelta ya la vio y no salió: espera
        self.m.guardar_estado(empezo=(almacen.ya() - timedelta(minutes=11)).isoformat(timespec="seconds"))
        self.assertTrue(self.m.toca_enviar())

    def test_bandeja_vacia_o_chat_ausente_no_pierde_la_respuesta(self):
        import publicar_marketplace as pub
        k, _ = self.m.actualizar_fila({"comprador": "Ana", "titulo": "Vestido", "vista": "", "hora": ""})
        self.m.encolar(k, "Hola")
        bot = mock.MagicMock(); bot.__enter__.return_value = bot
        with mock.patch.object(pub, "BotMarketplace", return_value=bot), mock.patch.object(pub, "estado"), \
                mock.patch.object(pub, "log"), mock.patch.object(pub.time, "sleep"):
            bot.bandeja.return_value = []
            pub.revisar_mensajes()
            self.assertEqual(self.m.salida()[0]["estado"], "pendiente")
            self.assertIn("no cargó", self.m.estado()["error"])
            bot.bandeja.return_value = [{"comprador": "Luz", "titulo": "Casaca", "vista": "Hola", "hora": "Jue"}]
            bot.abrir_chat.return_value = [self.etiqueta("Luz", "Hola")]
            pub.revisar_mensajes()
        x = self.m.salida()[0]
        self.assertEqual(x["estado"], "pendiente"); self.assertIn("No encontré", x["detalle"])
        bot.enviar_en_chat.assert_not_called()

    def test_sugerida_segun_la_pregunta(self):
        prenda = {"estado": "publicado", "ficha": {"precio": 100, "datos": {"tallas": ["M"]}}}
        cfg = {"vendedor": {"zona": "San Borja", "horario": "de 9 a 6"}}
        c = {"mensajes": [{"yo": False, "de": "Ana", "texto": "Hola ¿sigue disponible?", "cuando": ""}]}
        self.assertEqual(self.m.sugerir(c, prenda, cfg), "Hola, sí, todavía está disponible. ¿Te interesa?")
        c["mensajes"].append({"yo": False, "de": "Ana", "texto": "cuánto es lo último y dónde entregas", "cuando": ""})
        s = self.m.sugerir(c, prenda, cfg)
        self.assertIn("S/ 100", s); self.assertIn("San Borja, de 9 a 6", s)
        c["mensajes"].append({"yo": True, "de": "Tú", "texto": "ok", "cuando": ""})
        self.assertEqual(self.m.sugerir(c, prenda, cfg), "")  # ya respondiste
        c["mensajes"].append({"yo": False, "de": "Ana", "texto": "gracias", "cuando": ""})
        self.assertIn("vendió", self.m.sugerir(c, {"estado": "vendido", "ficha": {}}, cfg))

    def _chat(self, quien, mensajes, titulo="Vestido"):
        """Chat guardado con mensajes [(de, texto, fecha)]."""
        k, _ = self.m.actualizar_fila({"comprador": quien, "titulo": titulo, "vista": "", "hora": ""})
        todas = self.m.conversaciones()
        todas[k]["mensajes"] = [{"yo": d == "Tú", "de": d, "texto": t, "cuando": "", "fecha": f} for d, t, f in mensajes]
        almacen.escribir_json(self.m.CONVERSACIONES, todas)
        return k

    def test_respuesta_automatica_solo_a_mensajes_nuevos_y_una_vez(self):
        cfg = {"vendedor": {"whatsapp": "924 426 606"},
               "respuesta_auto": {"activa": True, "texto": "Escríbenos", "catalogo": True, "desde": "2026-12-28T10:00:30"}}
        nueva = self._chat("Ana", [("Ana", "¿Talla?", "2026-12-28T10:00:00")])
        self._chat("Vieja", [("Vieja", "Hola", "2026-12-28T09:59:00")])
        self._chat("SinFecha", [("SinFecha", "Hola", "")])
        self._chat("Respondida", [("Respondida", "Hola", "2026-12-28T10:05:00"), ("Tú", "Sí", "2026-12-28T10:06:00")])
        self._chat("ConNumero", [("Tú", "924426606", "2026-12-28T10:05:00"), ("ConNumero", "Gracias", "2026-12-28T10:06:00")])
        self._chat("Otra", [("Otra", "Hola", "2026-12-28T10:05:00")], titulo="Dermaroller")
        manual = self._chat("Manual", [("Manual", "Hola", "2026-12-28T10:05:00")])
        self.m.encolar(manual, "Ya te atiendo")
        claves = set(self.m.conversaciones())
        with mock.patch.object(almacen, "todas", return_value=[{"ficha": {"titulo": "Vestido"}}]):
            self.assertEqual(self.m.encolar_autos(claves, {**cfg, "respuesta_auto": {"activa": False}}), 0)
            self.assertEqual(self.m.encolar_autos(claves - {nueva}, cfg), 0)  # no se vio en esta revisión
            self.assertEqual(self.m.encolar_autos(claves, cfg), 1)
            x = next(x for x in self.m.salida() if x.get("auto"))
            self.assertEqual((x["clave"], x["texto"], x["catalogo"]), (nueva, "Escríbenos", True))
            self.m.marcar(x["id"], "enviado")
            self.assertEqual(self.m.encolar_autos(claves, cfg), 0)  # nunca dos veces al mismo chat
            self.assertNotIn("{", x["texto"])
            poner = self.m.personalizar
            self.assertEqual(poner("¡Hola, {nombre}! {prenda}", "Ana Paz", "Vestido Zara"), "¡Hola, Ana! Vestido Zara")
            self.assertEqual(poner("¡Hola, {nombre}! {prenda}", "Usuario de Facebook", "Blusa"), "¡Hola! Blusa")
            self.assertEqual(poner("¡Hola, {nombre}!", "", "Blusa"), "¡Hola!")
            n, t = self.m.nombre_prenda, "Vestido para mujer · talla M · 027"
            self.assertEqual(n("Vestido para mujer Zara · talla M · 039"), "Vestido para mujer marca Zara")
            self.assertEqual(n("Vestido Zara blanco"), "Vestido marca Zara blanco")
            self.assertEqual(n(t, {"ficha": {"titulo": t}, "texto_foto": "GUESS@ U.S.A."}), "Vestido para mujer marca Guess")
            self.assertEqual(n(t, {"ficha": {"titulo": t}, "consulta_mercado": "vestido zara"}), "Vestido para mujer marca Zara")
            self.assertEqual(n(t, {"ficha": {"titulo": t}}), "Vestido para mujer")
            self.assertEqual(n(t, {"ficha": {"titulo": "Vestido para mujer · talla S"}, "texto_foto": "ZARA"}), "Vestido para mujer")

    def test_guardar_respuesta_automatica(self):
        cfg = {}
        with mock.patch.object(almacen, "guardar_config", side_effect=lambda f: (f(cfg), cfg)[1]):
            for malo in ("  ", "a" * (self.m.MAX_TEXTO + 1)):
                with self.assertRaises(ValueError):
                    self.m.guardar_auto(True, malo, True)
            desde = self.m.guardar_auto(True, "Uno\r\nDos", True)["desde"]
            self.assertEqual(cfg["respuesta_auto"]["texto"], "Uno\nDos")
            cfg["respuesta_auto"]["desde"] = "2026-01-01T00:00:00"
            self.assertEqual(self.m.guardar_auto(True, "Tres", False)["desde"], "2026-01-01T00:00:00")  # editar no la reinicia
            k = self._chat("Ana", [("Ana", "Hola", "")])
            self.m.encolar(k, "Tres", auto=True); self.m.encolar(k, "A mano")
            self.assertFalse(self.m.guardar_auto(False, "Tres", False)["activa"])
            self.assertEqual([x["texto"] for x in self.m.salida()], ["A mano"])  # al apagarla no sale lo que esperaba
            self.assertGreaterEqual(self.m.guardar_auto(True, "Tres", False)["desde"], desde)  # vuelve a contar desde ahora

    def test_respuesta_automatica_manda_texto_y_catalogo(self):
        import publicar_marketplace as pub
        hora = almacen.ya()
        cfg = {"respuesta_auto": {"activa": True, "texto": "Escríbenos\nal WhatsApp", "catalogo": True,
                                  "desde": (hora - timedelta(minutes=5)).isoformat()}}
        fila = {"comprador": "Ana", "titulo": "Vestido", "vista": "Hola", "hora": "Hoy"}
        for falla in (False, True):
            for r in (self.m.CONVERSACIONES, self.m.SALIDA):
                r.unlink(missing_ok=True)
            bot = mock.MagicMock(); bot.__enter__.return_value = bot
            bot.bandeja.return_value = [dict(fila)]
            bot.abrir_chat.return_value = bot.etiquetas_abiertas.return_value = [self.etiqueta("Ana", "Hola", f"{hora:%H:%M}")]
            bot.adjuntar_en_chat.side_effect = pub.ErrorMarketplace("no") if falla else None
            with mock.patch.object(pub, "BotMarketplace", return_value=bot), mock.patch.object(pub, "estado"), \
                    mock.patch.object(pub, "log"), mock.patch.object(pub.time, "sleep"), \
                    mock.patch.object(pub.almacen, "config", return_value=cfg), \
                    mock.patch.object(pub.almacen, "todas", return_value=[{"ficha": {"titulo": "Vestido"}}]), \
                    mock.patch.object(pub, "_catalogo_hoy", return_value=Path("catalogo.pdf")):
                pub.revisar_mensajes()
                pub.revisar_mensajes()
            bot.enviar_en_chat.assert_called_once_with(mock.ANY, "Escríbenos\nal WhatsApp")
            bot.adjuntar_en_chat.assert_called_once()
            self.assertEqual(self.m.salida()[0]["estado"], "sin_confirmar" if falla else "enviado")

    def test_adjuntar_confirma_que_el_archivo_salio(self):
        import marketplace_bot as mb
        bot = mb.BotMarketplace.__new__(mb.BotMarketplace)
        bot.page = mock.MagicMock()
        uno, dos = [self.etiqueta("Tú", "Hola", "10:00")], [self.etiqueta("Tú", "Hola", "10:00"), self.etiqueta("Tú", "Un archivo adjunto", "10:01")]
        reloj = iter(range(0, 1000, 10))
        with mock.patch.object(bot, "_caja_chat", return_value=mock.MagicMock()), mock.patch.object(mb, "_pausa"), \
                mock.patch.object(mb.time, "sleep"), mock.patch.object(mb.time, "time", side_effect=lambda: next(reloj)):
            campo = bot.page.locator.return_value
            campo.count.return_value = 1
            with mock.patch.object(bot, "_etiquetas_chat", side_effect=[uno, uno, dos]):
                bot.adjuntar_en_chat({}, Path("c.pdf"))
            with mock.patch.object(bot, "_etiquetas_chat", return_value=uno), self.assertRaises(mb.ErrorSinConfirmar):
                bot.adjuntar_en_chat({}, Path("c.pdf"))
            campo.count.return_value = 2  # dos ventanitas: no se adivina
            campo.set_input_files.reset_mock()
            with self.assertRaises(mb.ErrorMarketplace):
                bot.adjuntar_en_chat({}, Path("c.pdf"))
            campo.set_input_files.assert_not_called()

    def test_igual_ignora_saltos_y_emojis(self):
        self.assertTrue(self.m._igual("¡Hola! 👋\nWhatsApp: 924", "¡Hola! WhatsApp: 924"))
        self.assertFalse(self.m._igual("S/ 80", "S/ 90"))

    def test_trabajador_revisa_solo_si_esta_prendida(self):
        import publicar_marketplace as pub
        import trabajador
        for activa, ocupado, veces in ((True, None, 1), (False, None, 0), (True, {"modo": "publicar"}, 0)):
            with mock.patch.object(almacen, "config", return_value={"respuesta_auto": {"activa": activa}}), \
                    mock.patch.object(self.m, "toca_revisar", return_value=True), mock.patch.object(trabajador.time, "sleep"), \
                    mock.patch.object(pub, "corriendo", return_value=ocupado), mock.patch.object(trabajador, "lanzar") as lanzar:
                trabajador.respuesta_automatica()
            self.assertEqual(lanzar.call_count, veces)

    def test_rapidas_solo_con_datos(self):
        r = [x["t"] for x in self.m.rapidas(None, {})]
        self.assertEqual(r, ["Sí, disponible", "Gracias"])
        r = [x["t"] for x in self.m.rapidas({"estado": "publicado", "ficha": {"precio": 80}},
                                            {"vendedor": {"whatsapp": "999"}, "ubicacion_marketplace": "SJL"})]
        self.assertEqual(r, ["Sí, disponible", "Precio S/ 80", "Dónde entrego", "Mi WhatsApp", "Gracias"])

    def test_horario_de_revision(self):
        from datetime import datetime
        cfg = {"ritmo": {"hora_desde": 8, "hora_hasta": 21}}
        self.assertTrue(self.m.toca_revisar(cfg, datetime(2026, 11, 17, 10, 0)))
        self.assertFalse(self.m.toca_revisar(cfg, datetime(2026, 11, 17, 23, 0)))
        self.m.guardar_estado(revisado=almacen.ahora())
        self.assertFalse(self.m.toca_revisar(cfg))


class SincronizarPrecioTests(unittest.TestCase):
    """El precio propuesto se guarda en la ficha (mismo precio en todas las páginas); el manual manda."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = mock.patch.object(almacen, "PRENDAS", self.tmp)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def crear(self, **extra):
        f = {"titulo": "Vestido Zara blanco", "descripcion": "Lindo vestido.\n💲 Precio: S/ 100 por unidad", "precio": 100,
             "estado": "Nuevo", "categoria": "Ropa y calzado de mujer"}
        d = almacen.crear("vestido zara", f, [])
        almacen.actualizar(d["id"], lambda x: x.update(origen="drive:prenda_1_100",
                                                     mercado={"precio": 50, "consulta": "vestido zara", "fecha": almacen.ahora(),
                                                              "razon": "x", "min": 40, "max": 120,
                                                              "solo_nuevas": True, "n": 5}, **extra))
        return d["id"]

    def test_borrador_toma_el_propuesto_con_su_texto(self):
        import precios
        pid = self.crear()
        self.assertEqual(precios.sincronizar(), 1)
        f = almacen.leer(pid)["ficha"]
        self.assertEqual(f["precio"], 50)
        self.assertIn("S/ 50", f["descripcion"])
        self.assertEqual(precios.sincronizar(), 0)  # ya está: no vuelve a escribir

    def test_precio_manual_y_aprobadas_no_se_tocan(self):
        import precios
        manual = self.crear(precio_manual=True)
        en_cola = self.crear(estado="en_cola")
        precios.sincronizar()
        self.assertEqual(almacen.leer(manual)["ficha"]["precio"], 100)
        self.assertEqual(almacen.leer(en_cola)["ficha"]["precio"], 100)


class ConfianzaTests(unittest.TestCase):
    def test_niveles(self):
        import precios
        m = lambda **k: ({"fuente": "mercado", "precio": 50}, {"mercado": {"min": 40, "max": 80, **k}})  # noqa: E731
        self.assertEqual(precios.confianza(*m(n=15, solo_nuevas=True))[0], 5)
        self.assertEqual(precios.confianza(*m(n=8))[0], 3)
        self.assertEqual(precios.confianza(*m(n=4, razon="…segunda mano…"))[0], 1)
        s, d = m(n=15); d["mercado"].update(min=10, max=100)
        self.assertEqual(precios.confianza(s, d)[0], 3)  # muy disperso baja uno
        self.assertEqual(precios.confianza({"fuente": "estimado", "razon": ""}, {})[0], 1)


class TiendaTests(unittest.TestCase):
    """Precio nuevo en tienda (Falabella) y piso para prendas nuevas."""

    def resultados(self):
        return [{"titulo": "Vestido Mujer", "marca": "GUESS", "precio": p, "url": "u"} for p in (490, 590, 690)] + \
               [{"titulo": "Vestido casual", "marca": "GIOIO", "precio": 129, "url": "u"},
                {"titulo": "Polo Mujer", "marca": "GUESS", "precio": 199, "url": "u"}]

    def test_solo_misma_marca_y_prenda(self):
        import tiendas
        t = tiendas.calcular(self.resultados(), "vestido", "guess")
        self.assertEqual((t["n"], t["mediana"], t["min"], t["max"]), (3, 590, 490, 690))
        self.assertEqual(tiendas.calcular(self.resultados(), "vestido", "zara")["n"], 0)

    def test_descarta_ninos_bebes_y_packs(self):
        import tiendas
        validos = self.resultados()
        otros = [{**validos[0], "titulo": titulo}
                 for titulo in ("Vestido de niña", "Vestidos de bebé", "Pack de vestidos")]
        self.assertEqual(tiendas.calcular(validos + otros, "vestido", "guess")["n"], 3)

    def prenda(self):
        return {"id": "x", "estado": "borrador", "descuento": 10, "marca_confirmada": "guess",
                "ficha": {"titulo": "Vestido Guess blanco", "descripcion": "", "estado": "Nuevo"},
                "mercado": {"consulta": "vestido guess", "precio": 280, "mediana": 310,
                            "n": 5, "solo_nuevas": True, "fecha": almacen.ahora(),
                            "tienda": {"n": 5, "mediana": 591, "min": 490, "max": 690, "muestras": [],
                                       "tienda": "Falabella"}}}

    def test_piso_para_prenda_nueva_tras_descuento(self):
        import precios
        d = self.prenda()
        with mock.patch.object(precios, "piso_tienda", return_value=50.0):
            s = precios.sugerir(d)
        self.assertEqual((s["referencia"], s["descuento"], s["fuente"]), (310, 10, "mercado"))
        self.assertEqual((s["piso"], s["precio"]), (300, 300))  # 310 − 10 % → 280, piso de 295.5 → 300
        self.assertTrue(s["piso_aplicado"])
        self.assertTrue(s["redondeado"])
        self.assertGreaterEqual(s["confianza"], 2)
        d["mercado"]["precio"] = 0
        d["sugerido_manual"] = {"precio": 140}
        with mock.patch.object(precios, "piso_tienda", return_value=50.0):
            s = precios.sugerir(d)
        self.assertEqual((s["fuente"], s["referencia"], s["precio"]), ("estimado", 140, 300))
        self.assertIn("Falabella", s["razon"])
        del d["sugerido_manual"]
        d.update(consulta_mercado="vestido guess", ficha={"titulo": "Artículo", "estado": "Nuevo"})
        with mock.patch.object(precios, "piso_tienda", return_value=50.0):
            self.assertEqual(precios.sugerir(d)["fuente"], "tienda")

    def test_piso_requiere_marca_confirmada(self):
        import precios
        d = self.prenda()
        for marca in ("", "zara"):
            d["marca_confirmada"] = marca
            with mock.patch.object(precios, "piso_tienda", return_value=50.0):
                s = precios.sugerir(d)
            self.assertEqual((s["precio"], s["piso"], s["piso_posible"]), (280, 0, 300))
            self.assertFalse(s["piso_aplicado"])
            self.assertIn("tienda", s)

    def test_piso_requiere_prenda_nueva_y_suficientes_precios_de_tienda_cercanos(self):
        import precios
        for condicion, n, maximo in (("Usado - Buen estado", 5, 690), ("Nuevo", 4, 690), ("Nuevo", 5, 1500)):
            d = self.prenda()
            d["ficha"]["estado"] = condicion
            d["mercado"]["tienda"].update(n=n, max=maximo)
            with mock.patch.object(precios, "piso_tienda", return_value=50.0):
                s = precios.sugerir(d)
            self.assertEqual((s["precio"], s["piso_posible"]), (280, 0))
            self.assertFalse(s["piso_aplicado"])


class PapeleraTests(unittest.TestCase):
    def test_borrar_con_nube_mueve_tambien_carpeta_local(self):
        for remoto in ({"ficha": {"titulo": "Vestido"}}, None):
            with self.subTest(remoto=remoto), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(almacen, "PRENDAS", Path(tmp)), \
                    mock.patch.object(almacen.nube, "activa", return_value=True), \
                    mock.patch.object(almacen.nube, "doc_leer", return_value=remoto) as leer, \
                    mock.patch.object(almacen.nube, "doc_guardar") as guardar, \
                    mock.patch.object(almacen.nube, "doc_borrar") as borrar:
                pid = "20261222-100000-abcdef"
                carpeta = almacen.carpeta(pid)
                carpeta.mkdir()
                (carpeta / "prenda.json").write_text("{}", encoding="utf-8")
                almacen.borrar(pid)
                self.assertFalse(carpeta.exists())
                self.assertTrue((Path(tmp) / "_borradas" / pid / "prenda.json").is_file())
                leer.assert_called_once_with(f"prendas/{pid}/prenda.json")
                if remoto is None:
                    guardar.assert_not_called()
                    borrar.assert_not_called()
                else:
                    guardar.assert_called_once_with(f"prendas/_borradas/{pid}/prenda.json", remoto)
                    borrar.assert_called_once_with(f"prendas/{pid}/prenda.json")


class CuentaFacebookTests(unittest.TestCase):
    """Misma cuenta de Facebook que Hipertex: si Hipertex la está usando, Auto Marketplace espera (solo lee su candado)."""

    def candado(self, **datos):
        tmp = Path(tempfile.mkdtemp()); ruta = tmp / "uso.json"
        ruta.write_text(json.dumps(datos), encoding="utf-8")
        self.addCleanup(shutil.rmtree, tmp, True)
        return ruta

    def test_ocupado_solo_si_el_proceso_vive_y_es_reciente(self):
        import os
        import cuenta_facebook as cf
        vivo = self.candado(pid=os.getpid(), motivo="publicar en grupos", desde=almacen.ahora())
        self.assertEqual(cf.hipertex_ocupado(vivo), "publicar en grupos")
        self.assertEqual(cf.hipertex_ocupado(self.candado(pid=999999, motivo="x", desde=almacen.ahora())), "")
        self.assertEqual(cf.hipertex_ocupado(self.candado(pid=os.getpid(), motivo="x", desde="2020-01-01T00:00:00")), "")
        self.assertEqual(cf.hipertex_ocupado(Path(tempfile.gettempdir()) / "no_existe_123.json"), "")
        self.assertTrue(vivo.exists())  # nunca se borra el archivo de Hipertex

    def test_prenda_trabada_vuelve_a_la_cola(self):
        import publicar_marketplace as pm
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(almacen, "PRENDAS", tmp), mock.patch.object(pm, "log"):
            d = almacen.crear("x", {"titulo": "Vestido", "precio": 50, "descripcion": "", "estado": "Nuevo",
                                    "categoria": "Ropa y calzado de mujer"}, [])
            almacen.poner_estado(d["id"], "publicando", "")
            pm.reparar_trabadas()
            self.assertEqual(almacen.leer(d["id"])["estado"], "en_cola")
        shutil.rmtree(tmp, ignore_errors=True)


class LecturasNubeTests(unittest.TestCase):
    def test_listar_solo_baja_lo_que_cambio(self):
        nube = almacen.nube
        base = {"prendas/a/prenda.json": ("t1", {"n": 1}), "prendas/b/prenda.json": ("t1", {"n": 1})}
        bajadas = []

        def filas(params):
            con_datos = "datos" in params["select"]
            claves = [c for c in base if params["clave"].startswith("like.") or f'"{c}"' in params["clave"]]
            if con_datos:
                bajadas.append(claves)
            return [{"clave": c, "actualizado": base[c][0], **({"datos": dict(base[c][1])} if con_datos else {})}
                    for c in claves]

        with mock.patch.object(nube, "_filas", side_effect=filas), mock.patch.dict(nube._VISTOS, clear=True):
            nube.doc_listar("prendas/")[0][1]["n"] = 99  # modificar lo devuelto no ensucia la caché
            self.assertEqual([d["n"] for _, d in nube.doc_listar("prendas/")], [1, 1])
            self.assertEqual(len(bajadas), 1)  # sin cambios no vuelve a bajar datos
            base["prendas/b/prenda.json"] = ("t2", {"n": 2})
            self.assertEqual(dict(nube.doc_listar("prendas/"))["prendas/b/prenda.json"], {"n": 2})
            self.assertEqual(bajadas[1], ["prendas/b/prenda.json"])
            del base["prendas/a/prenda.json"]
            self.assertEqual(len(nube.doc_listar("prendas/")), 1)  # lo borrado desaparece


class DescuentoTests(unittest.TestCase):
    def test_descuento_por_prenda(self):
        import precios
        d = {"ficha": {"titulo": "Vestido Zara", "estado": "Nuevo"},
             "mercado": {"consulta": "vestido zara", "precio": 70, "mediana": 80, "min": 60, "max": 100, "razon": "x",
                         "n": 5, "solo_nuevas": True}}
        with mock.patch.object(almacen, "config", return_value={"descuento_mercado": 10}):
            s = precios.sugerir(d)
            self.assertEqual((s["referencia"], s["descuento"], s["precio"]), (80, 10, 70))
            d["descuento"] = 0
            self.assertEqual(precios.sugerir(d)["precio"], 80)
            d["descuento"] = 25
            self.assertEqual(precios.sugerir(d)["precio"], 60)
            d["descuento"] = 500
            self.assertEqual(precios.descuento_de(d), 90)
