# Copyright (c) 2026, Abdulloh Uchkunov and contributors
# For license information, please see license.txt
"""Hikvision ISAPI klienti.

Bu modul turniket terminallari bilan HTTPS + Digest auth orqali gaplashadi.
Hech qanday yuz tanish BU YERDA bo'lmaydi — tanishni terminal qiladi.
Ikki yo'nalish: o'qish (hodisa/odam/rasm) va yozish (odamni va etalon yuzni terminalga joylash).

Terminal parametrlari `Turniket Terminal` doctype'idan olinadi; admin parol
shifrlangan `admin_password` maydonida saqlanadi (get_password).
"""

import frappe
import requests
from requests.auth import HTTPDigestAuth
from urllib3.exceptions import InsecureRequestWarning

# Self-signed sertifikat ogohlantirishini o'chiramiz (terminallar o'z sertifikati bilan)
requests.packages.urllib3.disable_warnings(InsecureRequestWarning)

TIMEOUT = 20


def _terminal_doc(terminal):
	"""terminal — nomi (str) yoki Document bo'lishi mumkin."""
	if isinstance(terminal, str):
		return frappe.get_doc("Turniket Terminal", terminal)
	return terminal


def _conn(terminal):
	doc = _terminal_doc(terminal)
	scheme = "https" if int(doc.port) != 80 else "http"
	base = f"{scheme}://{doc.ip}:{doc.port}"
	user = doc.admin_user or "admin"
	pwd = doc.get_password("admin_password") if doc.admin_password else ""
	return base, HTTPDigestAuth(user, pwd)


def _post_json(terminal, path, payload):
	base, auth = _conn(terminal)
	r = requests.post(
		f"{base}{path}",
		json=payload,
		auth=auth,
		verify=False,
		timeout=TIMEOUT,
		headers={"Content-Type": "application/json"},
	)
	r.raise_for_status()
	return r.json()


def _xml_to_dict(text):
	"""ISAPI XML (namespace bilan) -> oddiy dict. Ba'zi endpointlar
	?format=json so'ralsa ham XML qaytaradi (masalan /System/deviceInfo)."""
	import xml.etree.ElementTree as ET

	def tag(el):
		return el.tag.split("}")[-1]

	def node(el):
		bolalar = list(el)
		if not bolalar:
			return (el.text or "").strip()
		out = {}
		for b in bolalar:
			qiymat = node(b)
			nom = tag(b)
			if nom in out:
				if not isinstance(out[nom], list):
					out[nom] = [out[nom]]
				out[nom].append(qiymat)
			else:
				out[nom] = qiymat
		return out

	root = ET.fromstring(text)
	return {tag(root): node(root)}


def _body(r):
	"""Javob tanasini dict ko'rinishida qaytaradi (JSON yoki XML)."""
	try:
		return r.json()
	except Exception:
		pass
	try:
		return _xml_to_dict(r.text)
	except Exception:
		return {}


def _get_json(terminal, path):
	base, auth = _conn(terminal)
	r = requests.get(f"{base}{path}", auth=auth, verify=False, timeout=TIMEOUT)
	r.raise_for_status()
	return _body(r)


def download_bytes(terminal, url):
	"""Terminaldagi faceURL (yoki boshqa havola) dan xom baytlarni yuklaydi."""
	_, auth = _conn(terminal)
	r = requests.get(url, auth=auth, verify=False, timeout=TIMEOUT)
	r.raise_for_status()
	return r.content


# ---------------------------------------------------------------------------
# O'QISH (read)
# ---------------------------------------------------------------------------

def device_info(terminal):
	"""Terminal tirikligini tekshiradi, deviceInfo qaytaradi."""
	try:
		data = _get_json(terminal, "/ISAPI/System/deviceInfo?format=json")
		return data.get("DeviceInfo", data)
	except Exception as e:
		frappe.log_error(f"device_info: {e}", "Turniket ISAPI")
		return None


def user_count(terminal):
	"""Ro'yxatdagi odamlar soni (userNumber, bindFaceUserNumber ...)."""
	data = _get_json(terminal, "/ISAPI/AccessControl/UserInfo/Count?format=json")
	return data.get("UserInfoCount", {})


def iter_all_users(terminal, page=30):
	"""Terminaldagi hamma odamni sahifalab qaytaradi (generator).

	Har element: {employeeNo, name, numOfFace, ...}
	"""
	pos = 0
	while True:
		payload = {
			"UserInfoSearchCond": {
				"searchID": "tz-users",
				"searchResultPosition": pos,
				"maxResults": page,
			}
		}
		res = _post_json(terminal, "/ISAPI/AccessControl/UserInfo/Search?format=json", payload)
		block = res.get("UserInfoSearch", {})
		users = block.get("UserInfo", []) or []
		yield from users
		got = len(users)
		pos += got
		if got == 0 or block.get("responseStatusStrg") == "OK" or pos >= int(block.get("totalMatches", pos)):
			break


def iter_faces(terminal, fdid=None, face_lib_type="blackFD", page=30):
	"""Kutubxonadagi hamma etalon yuzni sahifalab qaytaradi (generator).

	Har element: {FPID, faceURL, modelData}
	"""
	doc = _terminal_doc(terminal)
	fdid = fdid or doc.fdid or "1"
	pos = 0
	while True:
		payload = {
			"searchResultPosition": pos,
			"maxResults": page,
			"faceLibType": face_lib_type,
			"FDID": str(fdid),
		}
		res = _post_json(terminal, "/ISAPI/Intelligent/FDLib/FDSearch?format=json", payload)
		matches = res.get("MatchList", []) or []
		yield from matches
		got = len(matches)
		pos += got
		if got == 0 or res.get("responseStatusStrg") == "OK" or pos >= int(res.get("totalMatches", pos)):
			break


def list_face_libraries(terminal):
	data = _get_json(terminal, "/ISAPI/Intelligent/FDLib?format=json")
	return data.get("FDLib", [])


def _get_text(terminal, path):
	base, auth = _conn(terminal)
	r = requests.get(f"{base}{path}", auth=auth, verify=False, timeout=TIMEOUT)
	r.raise_for_status()
	return r.text


def get_http_hosts(terminal):
	"""Terminalning hozirgi webhook (httpHosts) sozlamasini O'QIYDI — XML matn.

	Bu endpoint ?format=json ga ham XML qaytaradi, shuning uchun xom matn olamiz.
	"""
	return _get_text(terminal, "/ISAPI/Event/notification/httpHosts")


# ---------------------------------------------------------------------------
# YOZISH (write) — odam va yuzni terminalga joylash
# ---------------------------------------------------------------------------

class ISAPIError(Exception):
	"""Terminal so'rovni rad etdi. `sub` — Hikvision subStatusCode (masalan employeeNoAlreadyExist)."""

	def __init__(self, message, sub=None, status=None):
		super().__init__(message)
		self.sub = sub or ""
		self.status = status


def _javob(r):
	"""HTTP javobni tekshiradi; xatoda ISAPIError (subStatusCode bilan) ko'taradi."""
	data = _body(r)
	# XML javobda holat <ResponseStatus> ichida bo'ladi
	if "ResponseStatus" in data and isinstance(data["ResponseStatus"], dict):
		rs = data["ResponseStatus"]
		data = {
			"statusCode": int(rs.get("statusCode") or 1),
			"statusString": rs.get("statusString"),
			"subStatusCode": rs.get("subStatusCode"),
		}
	sub = str(data.get("subStatusCode") or "")
	# Hikvision 200 bilan ham xato qaytarishi mumkin: statusCode != 1
	ok = r.ok and (data.get("statusCode") in (None, 1))
	if not ok:
		xabar = data.get("statusString") or data.get("errorMsg") or (r.text or "")[:200]
		raise ISAPIError(f"{r.status_code} {sub or xabar}", sub=sub, status=r.status_code)
	return data


def _send_json(terminal, method, path, payload):
	base, auth = _conn(terminal)
	r = requests.request(
		method,
		f"{base}{path}",
		json=payload,
		auth=auth,
		verify=False,
		timeout=TIMEOUT,
		headers={"Content-Type": "application/json"},
	)
	return _javob(r)


def _send_multipart(terminal, method, path, meta_field, meta, image_bytes):
	"""JSON metama'lumot + JPEG rasmni bitta multipart so'rovda yuboradi."""
	base, auth = _conn(terminal)
	import json as _json

	files = {
		meta_field: (None, _json.dumps(meta), "application/json"),
		"img": ("face.jpg", image_bytes, "image/jpeg"),
	}
	r = requests.request(
		method, f"{base}{path}", files=files, auth=auth, verify=False, timeout=TIMEOUT
	)
	return _javob(r)


def find_user(terminal, fpid):
	"""Terminalda shu employeeNo bor-yo'qligini qaytaradi (dict yoki None)."""
	payload = {
		"UserInfoSearchCond": {
			"searchID": "tz-one",
			"searchResultPosition": 0,
			"maxResults": 1,
			"EmployeeNoList": [{"employeeNo": str(fpid)}],
		}
	}
	res = _post_json(terminal, "/ISAPI/AccessControl/UserInfo/Search?format=json", payload)
	users = (res.get("UserInfoSearch", {}) or {}).get("UserInfo", []) or []
	return users[0] if users else None


def _user_payload(fpid, name, begin=None, end=None):
	return {
		"UserInfo": {
			"employeeNo": str(fpid),
			"name": (name or "")[:32],
			"userType": "normal",
			"Valid": {
				"enable": True,
				"beginTime": begin or "2020-01-01T00:00:00",
				"endTime": end or "2037-12-31T23:59:59",
				"timeType": "local",
			},
			"doorRight": "1",
			"RightPlan": [{"doorNo": 1, "planTemplateNo": "1"}],
			"localUIRight": False,
		}
	}


def add_user(terminal, fpid, name, begin=None, end=None):
	"""Odamni terminalga qo'shadi; allaqachon bo'lsa ma'lumotini yangilaydi."""
	try:
		return _send_json(
			terminal,
			"POST",
			"/ISAPI/AccessControl/UserInfo/Record?format=json",
			_user_payload(fpid, name, begin, end),
		)
	except ISAPIError as e:
		if "exist" in (e.sub or "").lower():
			return modify_user(terminal, fpid, name, begin, end)
		raise


def modify_user(terminal, fpid, name, begin=None, end=None):
	return _send_json(
		terminal,
		"PUT",
		"/ISAPI/AccessControl/UserInfo/Modify?format=json",
		_user_payload(fpid, name, begin, end),
	)


def delete_user(terminal, fpid):
	return _send_json(
		terminal,
		"PUT",
		"/ISAPI/AccessControl/UserInfo/Delete?format=json",
		{"UserInfoDelCond": {"EmployeeNoList": [{"employeeNo": str(fpid)}]}},
	)


def find_face(terminal, fpid, face_lib_type="blackFD"):
	"""Yuz kutubxonasida shu FPID uchun etalon bormi."""
	doc = _terminal_doc(terminal)
	payload = {
		"searchResultPosition": 0,
		"maxResults": 1,
		"faceLibType": face_lib_type,
		"FDID": str(doc.fdid or "1"),
		"FPID": str(fpid),
	}
	res = _post_json(terminal, "/ISAPI/Intelligent/FDLib/FDSearch?format=json", payload)
	matches = res.get("MatchList", []) or []
	return matches[0] if matches else None


def set_face(terminal, fpid, image_bytes, name=None, face_lib_type="blackFD"):
	"""Etalon yuzni yuklaydi. Avval qo'shishga urinadi, bo'lmasa almashtiradi."""
	doc = _terminal_doc(terminal)
	meta = {
		"faceLibType": face_lib_type,
		"FDID": str(doc.fdid or "1"),
		"FPID": str(fpid),
	}
	if name:
		meta["name"] = name[:32]
	try:
		return _send_multipart(
			terminal,
			"POST",
			"/ISAPI/Intelligent/FDLib/FaceDataRecord?format=json",
			"FaceDataRecord",
			meta,
			image_bytes,
		)
	except ISAPIError as e:
		if "exist" not in (e.sub or "").lower():
			raise
		# Allaqachon bor — FDSetUp bilan almashtiramiz
		return _send_multipart(
			terminal,
			"PUT",
			f"/ISAPI/Intelligent/FDLib/FDSetUp?format=json&FDID={meta['FDID']}&faceLibType={face_lib_type}&FPID={fpid}",
			"FaceDataModifyRecord",
			meta,
			image_bytes,
		)


def delete_face(terminal, fpid, face_lib_type="blackFD"):
	doc = _terminal_doc(terminal)
	path = (
		f"/ISAPI/Intelligent/FDLib/FDSearch/Delete?format=json"
		f"&FDID={doc.fdid or '1'}&faceLibType={face_lib_type}"
	)
	return _send_json(terminal, "PUT", path, {"FPID": [{"value": str(fpid)}]})


@frappe.whitelist()
def ping(terminal):
	"""Diagnostika: terminalga ulanib, HTTP kodi va javobini xom holda qaytaradi."""
	base, auth = _conn(terminal)
	url = f"{base}/ISAPI/System/deviceInfo?format=json"
	try:
		r = requests.get(url, auth=auth, verify=False, timeout=TIMEOUT)
		return {"url": url, "http": r.status_code, "javob": (r.text or "")[:400]}
	except Exception as e:
		return {"url": url, "xato": f"{type(e).__name__}: {str(e)[:300]}"}
