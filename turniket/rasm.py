# Copyright (c) 2026, Abdulloh Uchkunov and contributors
# For license information, please see license.txt
"""Etalon rasmni terminal talablariga moslash.

Hikvision yuz kutubxonasi JPEG kutadi va fayl hajmiga chegara qo'yadi
(amalda ~200 KB). Foydalanuvchi istalgan rasmni (PNG, katta JPEG, telefon
surati) yuklashi mumkin — bu modul uni JPEG'ga aylantirib, kerak bo'lsa
kichraytiradi.
"""

import io

import frappe

MAX_BYTES = 180 * 1024
MAX_SIDE = 960
MIN_SIDE = 160


def fayl_baytlari(file_url):
	"""File doctype'dagi file_url bo'yicha xom baytlarni qaytaradi."""
	name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not name:
		frappe.throw(f"Rasm fayli topilmadi: {file_url}")
	return frappe.get_doc("File", name).get_content()


def tayyorla(file_url):
	"""file_url -> terminalga yuborishga tayyor JPEG baytlari."""
	raw = fayl_baytlari(file_url)
	if isinstance(raw, str):
		raw = raw.encode("latin-1", "ignore")

	from PIL import Image

	img = Image.open(io.BytesIO(raw))
	img = img.convert("RGB")

	if min(img.size) < MIN_SIDE:
		frappe.throw(
			f"Rasm juda kichik ({img.size[0]}x{img.size[1]}). "
			f"Yuz aniq ko'rinishi uchun kamida {MIN_SIDE}px kerak."
		)

	if max(img.size) > MAX_SIDE:
		nisbat = MAX_SIDE / max(img.size)
		img = img.resize((int(img.size[0] * nisbat), int(img.size[1] * nisbat)), Image.LANCZOS)

	for sifat in (92, 85, 75, 65, 55):
		buf = io.BytesIO()
		img.save(buf, format="JPEG", quality=sifat, optimize=True)
		data = buf.getvalue()
		if len(data) <= MAX_BYTES:
			return data
	return data
