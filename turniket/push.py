# Copyright (c) 2026, Abdulloh Uchkunov and contributors
# For license information, please see license.txt
"""Push — bitta odamni (ism + yuz + turi) HAMMA faol terminalga joylash.

Bitta joy = `Turniket Yuz` formasi. Operator ismni, turini (O'quvchi/Xodim) va
rasmni kiritadi; shu modul har bir terminalga (hozir 6 ta) odamni va etalon
yuzni yozadi, natijani «Terminal holati» jadvalida ko'rsatadi.

Qo'lda ishga tushirish:
    bench --site target.local execute turniket.push.yubor --kwargs "{'yuz':'100001','background':0}"
"""

import frappe
from frappe.utils import now_datetime

from turniket import isapi, rasm

# ---------------------------------------------------------------------------
# Raqamli ID berish
# ---------------------------------------------------------------------------

def keyingi_id(person_type):
	"""Yangi odam uchun bo'sh turniket ID ajratadi (O'quvchi 1xxxxx, Xodim 3xxxxx)."""
	xodimmi = person_type == "Xodim"
	start_field = "employee_id_start" if xodimmi else "student_id_start"
	next_field = "next_employee_id" if xodimmi else "next_student_id"

	soz = frappe.get_single("Turniket Sozlamalari")
	start = int(getattr(soz, start_field) or (300000 if xodimmi else 100000))
	joriy = int(getattr(soz, next_field) or 0)
	nomzod = max(joriy, start)

	# Band ID'larni o'tkazib yuboramiz (bootstrap'dan kelganlari ham hisobga olinadi)
	while frappe.db.exists("Turniket Yuz", str(nomzod)):
		nomzod += 1

	frappe.db.set_single_value("Turniket Sozlamalari", next_field, nomzod + 1)
	return str(nomzod)


# ---------------------------------------------------------------------------
# Terminalga yozish
# ---------------------------------------------------------------------------

def ishchi_bormi(queue="long"):
	"""Navbatni bajaradigan worker bormi? Yo'q bo'lsa vazifa jim qotib qoladi."""
	try:
		from frappe.utils.background_jobs import get_queue
		from rq import Worker

		return Worker.count(queue=get_queue(queue)) > 0
	except Exception:
		# Aniqlay olmasak, navbatga ishonamiz (eski xatti-harakat)
		return True


def _faol_terminallar():
	return frappe.get_all(
		"Turniket Terminal", filters={"enabled": 1}, pluck="name", order_by="terminal_name"
	)


def _bitta_terminalga(terminal, fpid, ism, jpeg):
	"""Bitta terminalga odam + yuzni yozadi. (holat, xabar) qaytaradi."""
	isapi.add_user(terminal, fpid, ism)
	if jpeg:
		isapi.set_face(terminal, fpid, jpeg, name=ism)
		return "Yuborildi", "Odam + yuz yozildi"
	return "Yuborildi", "Odam yozildi (rasm yo'q)"


@frappe.whitelist()
def yubor(yuz, background=1):
	"""`Turniket Yuz` yozuvini hamma faol terminalga joylaydi."""
	# Worker yo'q bo'lsa navbatga qo'yish = «Navbatda» holatida abadiy qotish,
	# shuning uchun bunday holatda darhol o'zimiz bajaramiz
	background = int(background) and ishchi_bormi()
	if background:
		frappe.enqueue(
			"turniket.push.bajar",
			queue="long",
			timeout=900,
			job_name=f"turniket-push-{yuz}",
			yuz=yuz,
		)
		frappe.db.set_value("Turniket Yuz", yuz, "push_status", "Navbatda")
		return {"navbatda": True}
	return bajar(yuz)


def bajar(yuz):
	"""Push'ning asosiy ishi (fon vazifasi shuni chaqiradi)."""
	doc = frappe.get_doc("Turniket Yuz", yuz)
	terminallar = _faol_terminallar()
	if not terminallar:
		frappe.throw("Faol terminal yo'q — avval «Turniket Terminal» ro'yxatini to'ldiring.")

	ism = (doc.terminal_name or doc.matched_name or "").strip()
	if not ism:
		frappe.throw("Ism bo'sh — terminalda odam ismsiz ko'rinadi.")

	jpeg = rasm.tayyorla(doc.photo) if doc.photo else None

	doc.set("push_natija", [])
	natija = {"yuz": doc.name, "ok": 0, "xato": 0, "terminallar": {}}

	for t in terminallar:
		try:
			holat, xabar = _bitta_terminalga(t, doc.name, ism, jpeg)
			natija["ok"] += 1
		except Exception as e:
			holat, xabar = "Xato", str(e)[:400]
			natija["xato"] += 1
			frappe.log_error(frappe.get_traceback(), f"Turniket push: {doc.name} -> {t}")
		natija["terminallar"][t] = xabar
		doc.append("push_natija", {
			"terminal": t,
			"holat": holat,
			"xabar": xabar,
			"vaqt": now_datetime(),
		})

	if natija["xato"] == 0:
		doc.push_status = "Yuborildi"
	elif natija["ok"] == 0:
		doc.push_status = "Xato"
	else:
		doc.push_status = "Qisman"

	doc.last_push = now_datetime()
	if jpeg:
		doc.has_face = 1
	doc.flags.turniket_push_ichida = True
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.commit()

	frappe.publish_realtime(
		"turniket_push_tugadi",
		{"yuz": doc.name, "status": doc.push_status, **natija},
		doctype="Turniket Yuz",
		docname=doc.name,
	)
	return natija


@frappe.whitelist()
def ochir(yuz, background=1):
	"""Odamni hamma faol terminaldan o'chiradi (yuz + foydalanuvchi)."""
	background = int(background) and ishchi_bormi()
	if background:
		frappe.enqueue(
			"turniket.push.ochir_bajar",
			queue="long",
			timeout=900,
			job_name=f"turniket-ochir-{yuz}",
			yuz=yuz,
		)
		return {"navbatda": True}
	return ochir_bajar(yuz)


def ochir_bajar(yuz):
	doc = frappe.get_doc("Turniket Yuz", yuz)
	natija = {"yuz": doc.name, "ok": 0, "xato": 0}
	doc.set("push_natija", [])

	for t in _faol_terminallar():
		xabarlar = []
		holat = "O'chirildi"
		for nom, fn in (("yuz", isapi.delete_face), ("odam", isapi.delete_user)):
			try:
				fn(t, doc.name)
				xabarlar.append(f"{nom}: o'chdi")
			except Exception as e:
				holat = "Xato"
				xabarlar.append(f"{nom}: {str(e)[:150]}")
		natija["ok" if holat != "Xato" else "xato"] += 1
		doc.append("push_natija", {
			"terminal": t,
			"holat": holat,
			"xabar": "; ".join(xabarlar),
			"vaqt": now_datetime(),
		})

	doc.push_status = "O'chirilgan" if natija["xato"] == 0 else "Qisman"
	doc.last_push = now_datetime()
	doc.flags.turniket_push_ichida = True
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.commit()
	return natija


@frappe.whitelist()
def tekshir(yuz):
	"""Har bir terminalda odam va yuz haqiqatan bor-yo'qligini tekshiradi."""
	natija = {}
	for t in _faol_terminallar():
		try:
			u = isapi.find_user(t, yuz)
			f = isapi.find_face(t, yuz)
			natija[t] = {
				"odam": bool(u),
				"ism": (u or {}).get("name"),
				"yuz": bool(f),
			}
		except Exception as e:
			natija[t] = {"xato": str(e)[:200]}
	return natija


@frappe.whitelist()
def terminallar_holati():
	"""Hamma faol terminalga ulanib, holat/MAC/odam sonini yangilaydi."""
	natija = {}
	for t in _faol_terminallar():
		doc = frappe.get_doc("Turniket Terminal", t)
		info = isapi.device_info(doc)
		if info:
			doc.db_set("status", "Onlayn")
			if info.get("macAddress"):
				doc.db_set("mac", info["macAddress"].lower())
			try:
				son = isapi.user_count(doc)
			except Exception:
				son = {}
			natija[t] = {
				"holat": "Onlayn",
				"model": info.get("model"),
				"mac": info.get("macAddress"),
				"odam": son.get("userNumber"),
				"yuz": son.get("bindFaceUserNumber"),
			}
		else:
			doc.db_set("status", "Javob bermadi")
			natija[t] = {"holat": "Javob bermadi"}
	frappe.db.commit()
	return natija
