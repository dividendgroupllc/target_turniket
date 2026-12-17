# Copyright (c) 2026, Abdulloh Uchkunov and contributors
# For license information, please see license.txt
"""Diagnostika — terminallarni bir-biri bilan va baza bilan solishtirish.

FAQAT O'QISH. Hamma faol terminaldan odam (employeeNo + ism) va etalon yuz
(FPID) ro'yxatini tortib, farqlarni, dublikat ismlarni va ID naqshlarini
chiqaradi.

    bench --site target.local execute turniket.tekshiruv.solishtir \
        --kwargs "{'fayl':'/tmp/turniket_solishtirish.json'}"
"""

import json
from collections import Counter, defaultdict

import frappe

from turniket import isapi


@frappe.whitelist()
def tort(terminal, fayl, yuzlar=0, page=50):
	"""Bitta terminal ro'yxatini JSON faylga yozadi (bo'lak-bo'lak diagnostika uchun).

	Katta ro'yxatni bitta so'rovda olish uzoq davom etadi, shuning uchun har
	terminal alohida chaqiriladi va natija faylda qoladi.
	"""
	import time

	t0 = time.time()
	odamlar = {}
	for u in isapi.iter_all_users(terminal, page=int(page)):
		no = str(u.get("employeeNo"))
		odamlar[no] = {
			"ism": (u.get("name") or "").strip(),
			"yuz_soni": int(u.get("numOfFace", 0) or 0),
		}
	natija = {
		"terminal": terminal,
		"odam": len(odamlar),
		"sekund": round(time.time() - t0, 1),
		"odamlar": odamlar,
	}
	if int(yuzlar):
		natija["yuzlar"] = sorted({str(m.get("FPID")) for m in isapi.iter_faces(terminal, page=int(page))})
	with open(fayl, "w") as f:
		json.dump(natija, f, ensure_ascii=False)
	return {k: v for k, v in natija.items() if k != "odamlar" and k != "yuzlar"}


def _terminal_royxati(terminal):
	"""Bitta terminaldan (odamlar, yuzlar) ro'yxatini qaytaradi."""
	odamlar = {}
	for u in isapi.iter_all_users(terminal):
		no = str(u.get("employeeNo"))
		odamlar[no] = {
			"ism": (u.get("name") or "").strip(),
			"yuz_soni": int(u.get("numOfFace", 0) or 0),
		}
	yuzlar = {str(m.get("FPID")) for m in isapi.iter_faces(terminal)}
	return odamlar, yuzlar


@frappe.whitelist()
def solishtir(fayl=None):
	"""Hamma faol terminalni solishtiradi. Qisqa xulosani qaytaradi."""
	terminallar = frappe.get_all(
		"Turniket Terminal", filters={"enabled": 1}, pluck="name", order_by="terminal_name"
	)

	malumot = {}
	xatolar = {}
	for t in terminallar:
		try:
			odamlar, yuzlar = _terminal_royxati(t)
			malumot[t] = {"odamlar": odamlar, "yuzlar": sorted(yuzlar)}
		except Exception as e:
			xatolar[t] = f"{type(e).__name__}: {str(e)[:200]}"

	if not malumot:
		return {"xatolar": xatolar, "xulosa": "Hech bir terminaldan ma'lumot olinmadi"}

	# --- ID to'plamlari bo'yicha farq ---
	toplamlar = {t: set(d["odamlar"]) for t, d in malumot.items()}
	hammasida = set.intersection(*toplamlar.values())
	birortasida = set.union(*toplamlar.values())
	farq = birortasida - hammasida

	qayerda_yoq = {}
	for no in sorted(farq):
		yoq = [t for t in toplamlar if no not in toplamlar[t]]
		bor = [t for t in toplamlar if no in toplamlar[t]]
		ism = next((malumot[t]["odamlar"][no]["ism"] for t in bor), "")
		qayerda_yoq[no] = {"ism": ism, "yoq": yoq, "bor": bor}

	# --- Dublikat ismlar (har terminal ichida) ---
	dublikatlar = {}
	for t, d in malumot.items():
		hisob = Counter(v["ism"].lower() for v in d["odamlar"].values() if v["ism"])
		takror = {ism: n for ism, n in hisob.items() if n > 1}
		if takror:
			ichki = {}
			for ism in takror:
				ichki[ism] = sorted(
					no for no, v in d["odamlar"].items() if v["ism"].lower() == ism
				)
			dublikatlar[t] = ichki

	# --- Yuzsiz odamlar ---
	yuzsiz = {
		t: sorted(no for no, v in d["odamlar"].items() if not v["yuz_soni"])
		for t, d in malumot.items()
	}

	# --- Baza bilan solishtirish ---
	bazada = set(frappe.get_all("Turniket Yuz", pluck="name"))
	xulosa = {
		"terminallar": {
			t: {
				"odam": len(d["odamlar"]),
				"yuz": len(d["yuzlar"]),
				"yuzsiz_odam": len(yuzsiz[t]),
			}
			for t, d in malumot.items()
		},
		"hammasida_bor": len(hammasida),
		"birortasida_bor": len(birortasida),
		"farqli_id": len(farq),
		"dublikat_ism": {t: len(v) for t, v in dublikatlar.items()},
		"bazada": len(bazada),
		"bazada_yoq_terminalda_bor": len(birortasida - bazada),
		"bazada_bor_terminalda_yoq": len(bazada - birortasida),
		"xatolar": xatolar,
	}

	if fayl:
		with open(fayl, "w") as f:
			json.dump(
				{
					"xulosa": xulosa,
					"qayerda_yoq": qayerda_yoq,
					"dublikatlar": dublikatlar,
					"yuzsiz": yuzsiz,
					"terminal_malumoti": malumot,
					"bazada_yoq_terminalda_bor": sorted(birortasida - bazada),
					"bazada_bor_terminalda_yoq": sorted(bazada - birortasida),
				},
				f,
				ensure_ascii=False,
				indent=1,
			)
		xulosa["fayl"] = fayl

	return xulosa


def _nom_xaritasi(odamlar):
	"""normalize(ism) -> [employeeNo] xaritasi."""
	from turniket.matching import normalize

	xarita = defaultdict(list)
	for no, v in odamlar.items():
		xarita[normalize(v["ism"])].append(no)
	return xarita


@frappe.whitelist()
def tahlil(papka, fayl=None):
	"""`tort()` yozgan t_*.json fayllarini solishtirib, nomuvofiqlikni tahlil qiladi.

	Asosiy savol: terminallardagi odam soni farqi DUBLIKAT hisobigami yoki
	odamlar haqiqatan ayrim terminalda yo'qmi? Har yetishmayotgan ID uchun
	o'sha terminalda SHU ISM boshqa ID bilan bor-yo'qligi tekshiriladi.
	"""
	import glob
	import os

	from turniket.matching import normalize, token_match_count, tokens

	T = {}
	for f in glob.glob(os.path.join(papka, "t_*.json")):
		d = json.load(open(f))
		T[d["terminal"]] = d["odamlar"]
	if len(T) < 2:
		frappe.throw("Kamida ikkita terminal fayli kerak (turniket.tekshiruv.tort bilan tortiladi).")

	nomlar = sorted(T)
	toplam = {t: set(T[t]) for t in nomlar}
	hamma = set.union(*toplam.values())
	umumiy = set.intersection(*toplam.values())
	xarita = {t: _nom_xaritasi(T[t]) for t in nomlar}

	# Bir ismga bir nechta ID — dublikat nomzodlar
	ism_idlari = defaultdict(set)
	for t in nomlar:
		for no, v in T[t].items():
			ism_idlari[normalize(v["ism"])].add(no)
	dublikatlar = {i: sorted(ids) for i, ids in ism_idlari.items() if len(ids) > 1}

	sabab = Counter()
	haqiqatan_yoq = defaultdict(list)
	dublikat_tufayli = defaultdict(list)

	for no in sorted(hamma - umumiy):
		ism = next(T[x][no]["ism"] for x in nomlar if no in T[x])
		n, tt = normalize(ism), tokens(ism)
		for t in nomlar:
			if no in toplam[t]:
				continue
			if n in xarita[t]:
				sabab["dublikat_aniq"] += 1
				dublikat_tufayli[t].append({"id": no, "ism": ism, "boshqa_id": xarita[t][n]})
			elif any(token_match_count(tt, n2.split()) >= 2 for n2 in xarita[t]):
				sabab["dublikat_fuzzy"] += 1
				dublikat_tufayli[t].append({"id": no, "ism": ism, "boshqa_id": "fuzzy"})
			else:
				sabab["haqiqatan_yoq"] += 1
				haqiqatan_yoq[t].append({"id": no, "ism": ism})

	xulosa = {
		"terminal_odam": {t: len(T[t]) for t in nomlar},
		"noyob_id": len(hamma),
		"hammasida_bor": len(umumiy),
		"yetishmovchilik_juftligi": sum(sabab.values()),
		"sabab": dict(sabab),
		"dublikat_ism_guruhi": len(dublikatlar),
		"ortiqcha_id": sum(len(v) - 1 for v in dublikatlar.values()),
		"haqiqatan_yoq_terminalda": {t: len(v) for t, v in haqiqatan_yoq.items()},
		"haqiqatan_yoq_noyob_odam": len({r["id"] for v in haqiqatan_yoq.values() for r in v}),
	}

	if fayl:
		with open(fayl, "w") as f:
			json.dump(
				{
					"xulosa": xulosa,
					"dublikatlar": dublikatlar,
					"haqiqatan_yoq": haqiqatan_yoq,
					"dublikat_tufayli": dublikat_tufayli,
				},
				f,
				ensure_ascii=False,
				indent=1,
			)
		xulosa["fayl"] = fayl
	return xulosa
