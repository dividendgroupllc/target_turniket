# Copyright (c) 2026, Abdulloh Uchkunov and contributors
# For license information, please see license.txt
"""Turniket Yuz + push testlari. Terminallar mock qilinadi — tarmoq talab qilinmaydi."""

import io
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from turniket import push


def _jpeg_bytes(size=(480, 640)):
	from PIL import Image

	buf = io.BytesIO()
	Image.new("RGB", size, (200, 180, 160)).save(buf, format="JPEG")
	return buf.getvalue()


def _ochir(name):
	frappe.delete_doc("Turniket Yuz", name, force=1, ignore_permissions=True)
	frappe.db.commit()


class TestTurniketYuz(FrappeTestCase):
	def setUp(self):
		self.terminallar = frappe.get_all("Turniket Terminal", filters={"enabled": 1}, pluck="name")
		if not self.terminallar:
			self.skipTest("Faol terminal yo'q")

	def _yuz(self, **kwargs):
		doc = frappe.get_doc({
			"doctype": "Turniket Yuz",
			"person_type": "O'quvchi",
			"terminal_name": "Sinov Odam",
			**kwargs,
		}).insert(ignore_permissions=True)
		# push.bajar commit qiladi — tozalashni ham commit bilan tugatamiz,
		# aks holda teardown'dagi rollback o'chirishni bekor qiladi va yozuv qoladi
		self.addCleanup(lambda: _ochir(doc.name))
		return doc

	def _rasm_biriktir(self, doc):
		f = frappe.get_doc({
			"doctype": "File",
			"file_name": f"sinov_{doc.name}.jpg",
			"content": _jpeg_bytes(),
			"attached_to_doctype": "Turniket Yuz",
			"attached_to_name": doc.name,
			"is_private": 1,
		}).insert(ignore_permissions=True)
		doc.db_set("photo", f.file_url)
		doc.reload()
		return f.file_url

	# -- ID berish ---------------------------------------------------------

	def test_oquvchiga_1xxxxx_id_beriladi(self):
		doc = self._yuz()
		self.assertTrue(doc.name.isdigit())
		self.assertGreaterEqual(int(doc.name), 100000)

	def test_xodimga_3xxxxx_id_beriladi(self):
		doc = self._yuz(person_type="Xodim", terminal_name="Sinov Xodim")
		self.assertGreaterEqual(int(doc.name), 300000)

	def test_id_takrorlanmaydi(self):
		a = self._yuz()
		b = self._yuz(terminal_name="Sinov Odam 2")
		self.assertNotEqual(a.name, b.name)

	# -- Validatsiya -------------------------------------------------------

	def test_ism_boglanishdan_olinadi(self):
		student = frappe.get_all("Student", limit=1, pluck="name")
		if not student:
			self.skipTest("Student yo'q")
		ism = frappe.db.get_value("Student", student[0], "student_name")
		mavjud = frappe.db.exists("Turniket Yuz", {"student": student[0]})
		if mavjud:
			self.skipTest("Bu o'quvchi allaqachon ro'yxatda")
		doc = self._yuz(terminal_name=None, student=student[0])
		self.assertEqual(doc.terminal_name, (" ".join(ism.split()))[:32])
		self.assertEqual(doc.match_status, "Bog'landi")

	def test_ikki_marta_bitta_odam_bolmaydi(self):
		student = frappe.get_all(
			"Student", filters={"name": ["not in", frappe.get_all("Turniket Yuz", pluck="student") or [""]]},
			limit=1, pluck="name",
		)
		if not student:
			self.skipTest("Bo'sh Student yo'q")
		self._yuz(student=student[0])
		with self.assertRaises(frappe.ValidationError):
			self._yuz(student=student[0], terminal_name="Dublikat")

	def test_tur_almashsa_eski_boglanish_tozalanadi(self):
		doc = self._yuz()
		doc.student = frappe.get_all("Student", limit=1, pluck="name")[0]
		doc.person_type = "Xodim"
		doc.save()
		self.assertIsNone(doc.student)

	# -- Push --------------------------------------------------------------

	def test_push_hamma_terminalga_boradi(self):
		doc = self._yuz()
		self._rasm_biriktir(doc)
		chaqiruvlar = {"user": [], "face": []}

		def fake_add_user(terminal, fpid, ism, begin=None, end=None):
			chaqiruvlar["user"].append((terminal, fpid, ism))
			return {"statusCode": 1}

		def fake_set_face(terminal, fpid, image_bytes, name=None, face_lib_type="blackFD"):
			chaqiruvlar["face"].append((terminal, fpid, len(image_bytes)))
			return {"statusCode": 1}

		with patch.object(push.isapi, "add_user", fake_add_user), \
			patch.object(push.isapi, "set_face", fake_set_face):
			natija = push.bajar(doc.name)

		self.assertEqual(natija["xato"], 0)
		self.assertEqual(natija["ok"], len(self.terminallar))
		self.assertEqual({c[0] for c in chaqiruvlar["user"]}, set(self.terminallar))
		self.assertEqual({c[0] for c in chaqiruvlar["face"]}, set(self.terminallar))
		self.assertTrue(all(c[2] > 0 for c in chaqiruvlar["face"]))

		doc.reload()
		self.assertEqual(doc.push_status, "Yuborildi")
		self.assertEqual(doc.has_face, 1)
		self.assertEqual(len(doc.push_natija), len(self.terminallar))
		self.assertTrue(doc.last_push)

	def test_bitta_terminal_yiqilsa_qisman(self):
		doc = self._yuz()
		self._rasm_biriktir(doc)
		yomon = self.terminallar[0]

		def fake_add_user(terminal, fpid, ism, begin=None, end=None):
			if terminal == yomon:
				raise push.isapi.ISAPIError("401 badAuth", sub="badAuth", status=401)
			return {"statusCode": 1}

		with patch.object(push.isapi, "add_user", fake_add_user), \
			patch.object(push.isapi, "set_face", lambda *a, **k: {"statusCode": 1}):
			natija = push.bajar(doc.name)

		self.assertEqual(natija["xato"], 1)
		doc.reload()
		self.assertEqual(doc.push_status, "Qisman")
		xato_qator = next(r for r in doc.push_natija if r.terminal == yomon)
		self.assertEqual(xato_qator.holat, "Xato")
		self.assertIn("badAuth", xato_qator.xabar)

	def test_rasmsiz_push_ismni_yozadi(self):
		doc = self._yuz()
		with patch.object(push.isapi, "add_user", lambda *a, **k: {"statusCode": 1}) as _, \
			patch.object(push.isapi, "set_face") as yuz_mock:
			natija = push.bajar(doc.name)
		yuz_mock.assert_not_called()
		self.assertEqual(natija["xato"], 0)
		doc.reload()
		self.assertEqual(doc.push_status, "Yuborildi")
		self.assertEqual(doc.has_face, 0)

	def test_ochirish_hamma_terminaldan(self):
		doc = self._yuz()
		with patch.object(push.isapi, "delete_face", lambda *a, **k: {"statusCode": 1}), \
			patch.object(push.isapi, "delete_user", lambda *a, **k: {"statusCode": 1}):
			natija = push.ochir_bajar(doc.name)
		self.assertEqual(natija["xato"], 0)
		doc.reload()
		self.assertEqual(doc.push_status, "O'chirilgan")

	# -- Rasm tayyorlash ---------------------------------------------------

	def test_katta_rasm_kichraytiriladi(self):
		from turniket import rasm

		doc = self._yuz()
		f = frappe.get_doc({
			"doctype": "File",
			"file_name": f"katta_{doc.name}.jpg",
			"content": _jpeg_bytes((3000, 4000)),
			"attached_to_doctype": "Turniket Yuz",
			"attached_to_name": doc.name,
			"is_private": 1,
		}).insert(ignore_permissions=True)
		data = rasm.tayyorla(f.file_url)
		self.assertLessEqual(len(data), rasm.MAX_BYTES)
		from PIL import Image

		img = Image.open(io.BytesIO(data))
		self.assertLessEqual(max(img.size), rasm.MAX_SIDE)
		self.assertEqual(img.format, "JPEG")

	# -- Avto-push ---------------------------------------------------------

	def _avto_push(self, yoq):
		eski = frappe.db.get_single_value("Turniket Sozlamalari", "avto_push")
		frappe.db.set_single_value("Turniket Sozlamalari", "avto_push", yoq)
		self.addCleanup(
			lambda: frappe.db.set_single_value("Turniket Sozlamalari", "avto_push", eski)
		)

	def test_rasm_bilan_saqlansa_ozi_navbatga_tushadi(self):
		self._avto_push(1)
		doc = self._yuz()
		with patch("frappe.enqueue") as navbat:
			self._rasm_biriktir(doc)
			doc.photo = doc.photo  # db_set qilingan qiymatni saqlashda qayta yozamiz
			doc.save()
		navbat.assert_called_once()
		self.assertEqual(navbat.call_args.kwargs["yuz"], doc.name)
		self.assertEqual(navbat.call_args[0][0], "turniket.push.bajar")
		doc.reload()
		self.assertEqual(doc.push_status, "Navbatda")

	def test_avto_push_ochiq_bolmasa_navbat_yoq(self):
		self._avto_push(0)
		doc = self._yuz()
		with patch("frappe.enqueue") as navbat:
			self._rasm_biriktir(doc)
			doc.save()
		navbat.assert_not_called()

	def test_push_ichidagi_saqlash_qayta_navbat_ochmaydi(self):
		self._avto_push(1)
		doc = self._yuz()
		self._rasm_biriktir(doc)
		with patch.object(push.isapi, "add_user", lambda *a, **k: {"statusCode": 1}), \
			patch.object(push.isapi, "set_face", lambda *a, **k: {"statusCode": 1}), \
			patch("frappe.enqueue") as navbat:
			push.bajar(doc.name)
		navbat.assert_not_called()

	# -- Worker yo'q bo'lgan holat ----------------------------------------

	def test_worker_yoq_bolsa_darhol_bajariladi(self):
		"""Navbat ishlamayotganda tugma vazifani o'zi bajarishi kerak."""
		doc = self._yuz()
		self._rasm_biriktir(doc)
		with patch.object(push, "ishchi_bormi", return_value=False), \
			patch.object(push.isapi, "add_user", lambda *a, **k: {"statusCode": 1}), \
			patch.object(push.isapi, "set_face", lambda *a, **k: {"statusCode": 1}), \
			patch("frappe.enqueue") as navbat:
			natija = push.yubor(doc.name, background=1)
		navbat.assert_not_called()
		self.assertEqual(natija["xato"], 0)
		doc.reload()
		self.assertEqual(doc.push_status, "Yuborildi")

	def test_worker_yoq_bolsa_avto_push_navbatda_qoldirmaydi(self):
		self._avto_push(1)
		doc = self._yuz()
		with patch("turniket.push.ishchi_bormi", return_value=False), \
			patch("frappe.enqueue") as navbat:
			self._rasm_biriktir(doc)
			doc.save()
		navbat.assert_not_called()
		doc.reload()
		self.assertEqual(doc.push_status, "Yuborilmagan")
