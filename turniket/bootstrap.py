# Copyright (c) 2026, Abdulloh Uchkunov and contributors
# For license information, please see license.txt
"""Bootstrap — egalikni Next'ga o'tkazish uchun BIR MARTALIK ko'chirish.

Terminaldagi mavjud ro'yxatni (odam nomi + FPID + etalon yuz rasmi) ERPNext'ga
tortib, `Turniket Yuz` doctype'iga saqlaydi. Bu FAQAT O'QISH — terminalga hech
narsa yozilmaydi.

Keyingi qadamlar (alohida): Turniket Yuz yozuvlarini Student/Employee ga moslash,
har kimga toza raqamli turniket_id berish, keyin push (ikki tomonlama).

Ishga tushirish (bir nechta terminaldan ketma-ket — faqat_yangi bilan):
    bench --site target.local execute turniket.bootstrap.pull_from_terminal \
        --kwargs '{"terminal_name": "Kirish-1", "faqat_yangi": 1}'
"""

import frappe
from frappe.utils.file_manager import save_file

from turniket import isapi


def tur_id_dan(fpid):
	"""FPID seriyasidan odam turini aniqlaydi (yagona qoida — matching.py da)."""
	from turniket.matching import XODIM_SERIYALARI

	return "Xodim" if str(fpid).startswith(XODIM_SERIYALARI) else "O'quvchi"

# Shuncha odamdan kam bo'lsa, rasm havolasi bittalab so'raladi (tezroq)
BITTALAB_CHEGARA = 80

# 6 terminal topologiyasi: (nom, port, yo'nalish). Juft port = Kirish, toq = Chiqish.
TERMINAL_TOPOLOGIYA = [
	("Kirish-1", 4442, "Kirish"),
	("Chiqish-1", 4441, "Chiqish"),
	("Kirish-2", 4444, "Kirish"),
	("Chiqish-2", 4443, "Chiqish"),
	("Kirish-3", 4446, "Kirish"),
	("Chiqish-3", 4445, "Chiqish"),
]


@frappe.whitelist()
def setup_terminals(ip="178.218.200.21", fdid="1", password=None):
	"""Yetishmayotgan terminal yozuvlarini yaratadi.

	Parol berilmasa — mavjud (masalan Kirish-1) terminaldan oladi, qayta
	kiritish shart emas. Allaqachon mavjud terminallarni o'tkazib yuboradi.
	"""
	if not password:
		for t in frappe.get_all("Turniket Terminal", pluck="name"):
			pw = frappe.get_doc("Turniket Terminal", t).get_password("admin_password")
			if pw:
				password = pw
				break
	if not password:
		frappe.throw("Parol topilmadi — avval bitta terminal (Kirish-1) parol bilan yarating yoki password bering.")

	created, skipped = [], []
	for name, port, direction in TERMINAL_TOPOLOGIYA:
		if frappe.db.exists("Turniket Terminal", name):
			skipped.append(name)
			continue
		t = frappe.new_doc("Turniket Terminal")
		t.terminal_name = name
		t.direction = direction
		t.ip = ip
		t.port = port
		t.fdid = fdid
		t.admin_user = "admin"
		t.admin_password = password
		t.enabled = 1
		t.insert(ignore_permissions=True)
		created.append(name)
	frappe.db.commit()
	return {"created": created, "skipped": skipped}


@frappe.whitelist()
def pull_from_terminal(terminal_name, dry_run=0, limit=None, faqat_yangi=0, rasmni_toldir=0, page=50):
	"""Bitta terminaldagi ODAMLARNI (va bor bo'lsa etalon rasmini) bazaga tortadi.

	Asos — odamlar ro'yxati, yuz emas: terminalda yuzi yo'q odam ham bazaga
	tushadi (ilgari ular tushib qolardi).

	dry_run=1     — hech narsa yozmaydi, faqat hisoblaydi.
	faqat_yangi=1   — bazada bor yozuvga tegmaydi (rasm takrorlanmasligi uchun;
	                  bir nechta terminaldan ketma-ket tortishda shu rejim kerak).
	rasmni_toldir=1 — faqat_yangi bilan birga: bazada bor, lekin RASMI YO'Q
	                  yozuvlar uchun ham shu terminaldan etalon rasm qidiriladi
	                  (odam bir terminalda yuzsiz, boshqasida yuzli bo'lishi mumkin).
	limit         — faqat shuncha odamni oladi (sinov uchun).
	"""
	dry_run = int(dry_run)
	faqat_yangi = int(faqat_yangi)
	rasmni_toldir = int(rasmni_toldir)
	limit = int(limit) if limit else None

	terminal = frappe.get_doc("Turniket Terminal", terminal_name)

	# 1) FPID -> ism/yuz soni (hamma odam)
	user_map = {}
	for u in isapi.iter_all_users(terminal, page=int(page)):
		fpid = str(u.get("employeeNo"))
		user_map[fpid] = {
			"name": (u.get("name") or "").strip(),
			"numOfFace": int(u.get("numOfFace", 0) or 0),
		}

	# 2) Qaysi odamlar ustida ishlaymiz
	rasmsiz = set()
	if rasmni_toldir:
		rasmsiz = set(
			frappe.get_all(
				"Turniket Yuz",
				filters=[["photo", "in", ["", None]]],
				pluck="name",
			)
		)
	nishon = [
		f for f in user_map
		if not (faqat_yangi and frappe.db.exists("Turniket Yuz", f)) or f in rasmsiz
	]
	if limit:
		nishon = nishon[:limit]

	# 3) FPID -> etalon rasm havolasi.
	# Butun kutubxonani sahifalab o'qish og'ir (har yozuvda modelData keladi),
	# shuning uchun odam kam bo'lsa bittalab so'raymiz.
	face_map = {}
	if not dry_run:
		if len(nishon) <= BITTALAB_CHEGARA:
			for fpid in nishon:
				try:
					m = isapi.find_face(terminal, fpid)
					if m and m.get("faceURL"):
						face_map[fpid] = m["faceURL"]
				except Exception:
					pass
		else:
			for m in isapi.iter_faces(terminal, page=int(page)):
				fpid = str(m.get("FPID"))
				if m.get("faceURL"):
					face_map[fpid] = m["faceURL"]

	count = isapi.user_count(terminal)
	log = {
		"terminal": terminal_name,
		"userNumber": count.get("userNumber"),
		"bindFaceUserNumber": count.get("bindFaceUserNumber"),
		"users_fetched": len(user_map),
		"nishon": len(nishon),
		"faces_found": len(face_map),
		"faces_pulled": 0,
		"faces_failed": 0,
		"created": 0,
		"updated": 0,
		"skipped": 0,
		"dry_run": bool(dry_run),
		"faqat_yangi": bool(faqat_yangi),
		"errors": [],
	}

	log["skipped"] = len(user_map) - len(nishon)
	n = 0
	for fpid in nishon:
		info = user_map[fpid]
		mavjud = frappe.db.exists("Turniket Yuz", fpid)
		n += 1

		if dry_run:
			log["created" if not mavjud else "updated"] += 1
			continue

		# Rasmni faqat kerak bo'lganda yuklaymiz
		content = None
		face_url = face_map.get(fpid)
		kerak = face_url and not (mavjud and frappe.db.get_value("Turniket Yuz", fpid, "photo"))
		if kerak:
			try:
				content = isapi.download_bytes(terminal, face_url)
			except Exception as e:
				log["faces_failed"] += 1
				if len(log["errors"]) < 10:
					log["errors"].append(f"{fpid}: yuklab bo'lmadi: {e}")

		if mavjud:
			yuz = frappe.get_doc("Turniket Yuz", fpid)
			log["updated"] += 1
		else:
			yuz = frappe.new_doc("Turniket Yuz")
			yuz.fpid = fpid
			log["created"] += 1

		yuz.terminal_name = info["name"][:32]
		yuz.source_terminal = terminal_name
		yuz.has_face = 1 if (content or face_url or (yuz.photo if mavjud else None)) else 0
		if not yuz.match_status:
			yuz.match_status = "Bog'lanmagan"
		if not yuz.person_type:
			yuz.person_type = tur_id_dan(fpid)
		# Bootstrap — terminaldan O'QISH; avto-push bu yerda ishlamasin
		yuz.flags.turniket_push_ichida = True
		yuz.flags.ignore_permissions = True
		yuz.save()

		if content:
			f = save_file(
				f"etalon_{fpid}.jpg",
				content,
				"Turniket Yuz",
				yuz.name,
				is_private=1,
			)
			yuz.db_set("photo", f.file_url)
			log["faces_pulled"] += 1

		if n % 25 == 0:
			frappe.db.commit()

	if not dry_run:
		frappe.db.commit()
		frappe.db.set_value(
			"Turniket Sozlamalari", "Turniket Sozlamalari", "last_bootstrap", frappe.utils.now()
		)

	frappe.logger().info(f"Turniket bootstrap: {log}")
	return log


@frappe.whitelist()
def turini_toldir(dry_run=0):
	"""Bo'sh `person_type` ni to'ldiradi: avval bog'lanishdan, bo'lmasa ID naqshidan.

	ID naqshi `matching.XODIM_SERIYALARI` dan olinadi (30xxx, 00000xxx, 70xxx).
	"""
	dry_run = int(dry_run)
	stat = {"bosh": 0, "boglanishdan": 0, "id_naqshidan": 0, "dry_run": bool(dry_run)}

	for r in frappe.get_all(
		"Turniket Yuz",
		filters=[["person_type", "in", ["", None]]],
		fields=["name", "student", "employee"],
	):
		stat["bosh"] += 1
		if r.student:
			tur, manba = "O'quvchi", "boglanishdan"
		elif r.employee:
			tur, manba = "Xodim", "boglanishdan"
		else:
			tur, manba = tur_id_dan(r.name), "id_naqshidan"
		stat[manba] += 1
		if not dry_run:
			frappe.db.set_value("Turniket Yuz", r.name, "person_type", tur, update_modified=False)

	if not dry_run:
		frappe.db.commit()
	return stat
