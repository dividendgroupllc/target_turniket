# Copyright (c) 2026, Abdulloh Uchkunov and contributors
# For license information, please see license.txt
"""Turniket Yuz — turniketda ro'yxatdan o'tgan BITTA odam.

Bu doctype yagona kirish nuqtasi: ism + turi (O'quvchi/Xodim) + yuz rasmi shu
yerga kiritiladi, so'ng «6 terminalga yuborish» tugmasi odamni hamma faol
terminalga tarqatadi (turniket.push).
"""

import frappe
from frappe.model.document import Document

MAX_ISM = 32


class TurniketYuz(Document):
	def before_insert(self):
		# ID — autoname (field:fpid) dan oldin kerak
		if not self.fpid:
			from turniket.push import keyingi_id

			self.fpid = keyingi_id(self.person_type)

	def on_update(self):
		"""Avto-push: rasm bor va hali yuborilmagan (yoki ism/rasm o'zgargan) bo'lsa."""
		if self.flags.turniket_push_ichida or not self.photo:
			return
		if not frappe.db.get_single_value("Turniket Sozlamalari", "avto_push"):
			return
		from turniket.push import ishchi_bormi

		# Worker bo'lmasa avto-push'ni umuman boshlamaymiz: aks holda yozuv
		# «Navbatda» holatida qotib qoladi va hech kim sezmaydi.
		# Bunday holatda formadagi tugma (u o'zi bajaradi) ishlatiladi.
		if not ishchi_bormi():
			return
		ozgardi = self.has_value_changed("photo") or self.has_value_changed("terminal_name")
		if self.push_status in (None, "", "Yuborilmagan") or ozgardi:
			frappe.enqueue(
				"turniket.push.bajar",
				queue="long",
				timeout=900,
				job_name=f"turniket-push-{self.name}",
				enqueue_after_commit=True,
				yuz=self.name,
			)
			self.db_set("push_status", "Navbatda", update_modified=False)

	def validate(self):
		self._turini_aniqla()
		self._ismni_tayyorla()
		self._dublikatni_tekshir()

	def _turini_aniqla(self):
		"""Bog'lanishdan turini, turidan bog'lanishni to'ldiradi."""
		if self.student and self.employee:
			frappe.throw("Bitta yozuvda ham o'quvchi, ham xodim bo'lmaydi — bittasini tanlang.")
		if not self.person_type:
			if self.student:
				self.person_type = "O'quvchi"
			elif self.employee:
				self.person_type = "Xodim"
		# Tur almashtirilsa, eski bog'lanish qolib ketmasin
		if self.person_type == "O'quvchi":
			self.employee = None
		elif self.person_type == "Xodim":
			self.student = None

		if self.student or self.employee:
			self.match_status = "Bog'landi"

	def _ismni_tayyorla(self):
		"""Ism bo'sh bo'lsa bog'langan hujjatdan oladi; terminal chegarasiga siqadi."""
		if not self.terminal_name:
			if self.student:
				self.terminal_name = frappe.db.get_value("Student", self.student, "student_name")
			elif self.employee:
				self.terminal_name = frappe.db.get_value("Employee", self.employee, "employee_name")

		if self.terminal_name:
			self.terminal_name = " ".join(self.terminal_name.split())[:MAX_ISM]
		if self.student or self.employee:
			self.matched_name = self.terminal_name

	def _dublikatni_tekshir(self):
		"""Bitta o'quvchi/xodimga ikkita turniket yozuvi bo'lmasin."""
		for maydon, dt in (("student", "O'quvchi"), ("employee", "Xodim")):
			qiymat = self.get(maydon)
			if not qiymat:
				continue
			boshqa = frappe.db.get_value(
				"Turniket Yuz", {maydon: qiymat, "name": ["!=", self.name or ""]}, "name"
			)
			if boshqa:
				frappe.throw(
					f"Bu {dt} allaqachon turniketda ro'yxatdan o'tgan: "
					f"<a href='/app/turniket-yuz/{boshqa}'>{boshqa}</a>"
				)

	# -- Formadagi tugmalar ------------------------------------------------

	@frappe.whitelist()
	def terminalga_yubor(self, background=1):
		from turniket.push import yubor

		return yubor(self.name, background=background)

	@frappe.whitelist()
	def terminaldan_ochir(self, background=1):
		from turniket.push import ochir

		return ochir(self.name, background=background)

	@frappe.whitelist()
	def terminalda_tekshir(self):
		from turniket.push import tekshir

		return tekshir(self.name)
