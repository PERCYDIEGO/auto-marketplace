"""Pruebas: python -m unittest test_auto_marketplace -v   (no abren Facebook)."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # los importadores imprimen • y ✗
import os
import unittest
from pathlib import Path
from unittest import mock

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

    def test_limites(self):
        f = self.g("polo " + "oversize " * 40 + " 20 soles")
        self.assertLessEqual(len(f["titulo"]), 100)
        self.assertLessEqual(len(f["etiquetas"]), ficha.ETIQUETAS_MAX)


def _jpeg() -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 30, 30)).save(b, "JPEG")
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
        self.assertEqual(p["estado"], "en_cola")
        self.assertEqual(self.c.get(p["fotos"][0]).status_code, 200)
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
        self.assertEqual(self.c.get("/inventario").status_code, 200)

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
        r = self.c.post(url, json={"accion": "aprobar", "titulo": "Vestido Guess negro", "precio": "120",
                                   "descripcion": "Vestido Guess negro nuevo. Precio: S/ 100"})
        p = r.get_json()["prenda"]
        self.assertEqual(p["estado"], "en_cola")
        self.assertEqual(p["ficha"]["titulo"], "Vestido Guess negro")
        self.assertEqual(p["ficha"]["precio"], 120)
        self.assertIn("S/ 120", p["ficha"]["descripcion"])
        p = self.c.post(url, json={"accion": "desaprobar"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "borrador")
        p = self.c.post(url, json={"accion": "descartar"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "descartado")
        p = self.c.post(url, json={"accion": "deshacer"}).get_json()["prenda"]
        self.assertEqual(p["estado"], "borrador")

    def test_texto_de_la_foto_completa_lo_que_la_ia_no_sabe(self):
        import importar_drive as i
        self.assertEqual(i.combinar("", "VESTIDO CUT-OUT ZARA TALLA S"), "VESTIDO CUT-OUT ZARA TALLA S")
        self.assertEqual(i.combinar("Prenda unisex", "VESTIDO ZARA"), "VESTIDO ZARA. Prenda unisex")
        self.assertEqual(i.combinar("Abrigo rojo para mujer", "CHALECO ZARA TALLA M"), "Abrigo rojo para mujer, marca Zara, talla M")
        self.assertEqual(i.combinar("Polo negro", ""), "Polo negro")

    def test_rechaza_sin_foto_y_sin_precio(self):
        f = ficha.generar("polo negro talla M 20 soles")
        r = self.c.post("/api/prendas", data={"ficha": json.dumps(f)}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        f["precio"] = None
        r = self.c.post("/api/prendas", data={"ficha": json.dumps(f), "fotos": [(io.BytesIO(_jpeg()), "a.jpg")]},
                        content_type="multipart/form-data")
        self.assertIn("precio", r.get_json()["error"])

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

    def test_no_sube_lo_que_ya_esta_en_marketplace(self):
        import publicar_marketplace as pm
        texto = "tus publicaciones casaca acolchada corta zara rosada para mujer · ta… s/ 100 activo"
        self.assertTrue(pm.ya_esta("Casaca acolchada corta Zara rosada para mujer · talla M", texto))
        self.assertFalse(pm.ya_esta("Abrigo largo Zara rojo para mujer", texto))
        self.assertFalse(pm.ya_esta("Polo", "polo negro"))  # títulos muy cortos no cuentan

    def test_zip_en_descargas_se_lee_una_vez(self):
        import zipfile
        self._foto(self.tmp / "f" / "prenda_1_100.jpg")
        (self.tmp / "descargas").mkdir()
        with zipfile.ZipFile(self.tmp / "descargas" / "drive.zip", "w") as z:
            z.write(self.tmp / "f" / "prenda_1_100.jpg", "carpeta/prenda_1_100.jpg")
        self.assertEqual(self.auto.importar_drive_nuevos(), 1)
        self.assertEqual(self.auto.importar_drive_nuevos(), 0)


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
        m = self.muestras(("Vestido Zara nuevo con etiqueta", 120), ("Vestido Zara nuevo", 110), ("Vestido Zara sin uso", 100),
                          ("Vestido Zara usado", 40), ("Vestido Zara", 50), ("Vestido Zara poco uso", 45))
        r = mercado.calcular(m, "Vestido", "zara", 10, nueva=True)
        self.assertEqual((r["n"], r["precio"], r["min"], r["max"]), (3, 100, 100, 120))  # mediana 110 − 10 %
        r = mercado.calcular(m[3:], "Vestido", "zara", 10, nueva=True)  # sin nuevas: avisa que la tuya vale más
        self.assertIn("segunda mano", r["razon"])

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
                                                         "fecha": almacen.ahora(), "muestras": [], "busqueda": "u"})
        s = precios.sugerir(d)
        self.assertEqual((s["precio"], s["fuente"]), (75, "mercado"))
        # si cambió la prenda (otra consulta), el precio de mercado viejo ya no vale
        d["ficha"]["titulo"] = "Vestido Guess blanco"
        self.assertNotEqual(precios.sugerir(d).get("fuente"), "mercado")

    def test_pendientes_solo_por_aprobar_y_sin_busqueda_reciente(self):
        import mercado
        nueva = self.prenda("Vestido Zara")
        hecha = self.prenda("Vestido Zara", mercado={"consulta": "vestido zara", "fecha": almacen.ahora()})
        vieja = self.prenda("Vestido Zara", mercado={"consulta": "vestido zara", "fecha": "2020-01-01T00:00:00"})
        publicada = self.prenda("Vestido Zara", estado="publicado")
        self.assertEqual(mercado.pendientes([nueva, hecha, vieja, publicada]), [nueva, vieja])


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

    def test_avisos_de_facebook_no_son_mensajes(self):
        ms = self.m.leer_etiquetas([self.etiqueta("Ana", "Ana inició este chat."),
                                    self.etiqueta("Ana", "Ana está esperando tu respuesta."),
                                    self.etiqueta("Ana", "¿Talla?")])
        self.assertEqual([x["texto"] for x in ms], ["¿Talla?"])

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
        self.assertFalse(cambio)  # misma vista y hora: no hace falta abrir el chat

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
                                                              "razon": "x", "min": 40, "max": 120}, **extra))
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

    def test_piso_para_prenda_nueva(self):
        import precios
        d = {"id": "x", "estado": "borrador", "ficha": {"titulo": "Vestido Guess blanco", "descripcion": "", "estado": "Nuevo"},
             "mercado": {"consulta": "vestido guess", "precio": 0, "fecha": almacen.ahora(),
                         "tienda": {"n": 3, "mediana": 590, "min": 490, "max": 690, "muestras": [], "tienda": "Falabella"}}}
        with mock.patch.object(precios, "piso_tienda", return_value=50.0):
            s = precios.sugerir(d)
        self.assertEqual((s["referencia"], s["fuente"]), (295, "tienda"))  # precio confiable
        self.assertEqual((s["descuento"], s["precio"]), (10, 265))          # y luego el descuento: 295 − 10 %
        self.assertGreaterEqual(s["confianza"], 2)
        d["ficha"]["estado"] = "Usado - Buen estado"  # usada: el piso de tienda no aplica
        with mock.patch.object(precios, "piso_tienda", return_value=50.0):
            self.assertNotEqual(precios.sugerir(d).get("fuente"), "tienda")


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


class DescuentoTests(unittest.TestCase):
    def test_descuento_por_prenda(self):
        import precios
        d = {"ficha": {"titulo": "Vestido Zara", "estado": "Nuevo"},
             "mercado": {"consulta": "vestido zara", "precio": 70, "mediana": 80, "min": 60, "max": 100, "razon": "x"}}
        with mock.patch.object(almacen, "config", return_value={"descuento_mercado": 10}):
            s = precios.sugerir(d)
            self.assertEqual((s["referencia"], s["descuento"], s["precio"]), (80, 10, 70))
            d["descuento"] = 0
            self.assertEqual(precios.sugerir(d)["precio"], 80)
            d["descuento"] = 25
            self.assertEqual(precios.sugerir(d)["precio"], 60)
            d["descuento"] = 500
            self.assertEqual(precios.descuento_de(d), 90)
