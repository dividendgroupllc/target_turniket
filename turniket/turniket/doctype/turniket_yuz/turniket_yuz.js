// Copyright (c) 2026, Abdulloh Uchkunov and contributors
// For license information, please see license.txt

const HOLAT_RANGI = {
	Yuborilmagan: "gray",
	Navbatda: "blue",
	Yuborildi: "green",
	Qisman: "orange",
	Xato: "red",
	"O'chirilgan": "gray",
};

frappe.ui.form.on("Turniket Yuz", {
	refresh(frm) {
		frm.trigger("holat_indikatori");
		frm.trigger("tugmalar");
		frm.trigger("realtime");
	},

	holat_indikatori(frm) {
		if (frm.is_new()) return;
		const h = frm.doc.push_status || "Yuborilmagan";
		frm.dashboard.clear_headline();
		frm.page.set_indicator(h, HOLAT_RANGI[h] || "gray");
		if (h === "Yuborilmagan") {
			frm.dashboard.set_headline(
				__("Bu odam hali terminallarga yuborilmagan — «6 terminalga yuborish» tugmasini bosing.")
			);
		}
	},

	tugmalar(frm) {
		if (frm.is_new()) return;

		frm.add_custom_button(__("Terminallarga yuborish"), () => {
			if (!frm.doc.photo) {
				frappe.msgprint(__("Avval yuz rasmini biriktiring."));
				return;
			}
			frm.call({
				doc: frm.doc,
				method: "terminalga_yubor",
				args: { background: 1 },
				freeze: true,
				freeze_message: __("Terminallarga yuborilmoqda..."),
			}).then(() => {
				frappe.show_alert({
					message: __("Navbatga qo'yildi — natija «Terminal holati» jadvalida ko'rinadi."),
					indicator: "blue",
				});
				frm.reload_doc();
			});
		}).addClass("btn-primary");

		frm.add_custom_button(__("Terminalda tekshirish"), () => {
			frm.call({ doc: frm.doc, method: "terminalda_tekshir", freeze: true }).then((r) => {
				const natija = r.message || {};
				const qatorlar = Object.keys(natija)
					.map((t) => {
						const v = natija[t];
						if (v.xato) return `<tr><td>${t}</td><td colspan="2" class="text-danger">${v.xato}</td></tr>`;
						const belgi = (x) => (x ? "<span class='text-success'>✓</span>" : "<span class='text-danger'>✕</span>");
						return `<tr><td>${t}</td><td>${belgi(v.odam)} ${frappe.utils.escape_html(v.ism || "")}</td><td>${belgi(v.yuz)}</td></tr>`;
					})
					.join("");
				frappe.msgprint({
					title: __("Terminaldagi holat"),
					indicator: "blue",
					message: `<table class="table table-bordered"><thead><tr>
						<th>${__("Terminal")}</th><th>${__("Odam")}</th><th>${__("Yuz")}</th>
						</tr></thead><tbody>${qatorlar}</tbody></table>`,
				});
			});
		}, __("Amallar"));

		frm.add_custom_button(__("Terminallardan o'chirish"), () => {
			frappe.confirm(
				__("Bu odam hamma terminaldan o'chiriladi. Davom etasizmi?"),
				() => {
					frm.call({
						doc: frm.doc,
						method: "terminaldan_ochir",
						args: { background: 1 },
						freeze: true,
					}).then(() => frm.reload_doc());
				}
			);
		}, __("Amallar"));
	},

	realtime(frm) {
		if (frm.__turniket_realtime) return;
		frm.__turniket_realtime = true;
		frappe.realtime.on("turniket_push_tugadi", (d) => {
			if (!d || d.yuz !== frm.doc.name) return;
			frappe.show_alert({
				message: __("Yuborildi: {0} ta terminal, xato: {1}", [d.ok, d.xato]),
				indicator: d.xato ? "orange" : "green",
			});
			frm.reload_doc();
		});
	},

	person_type(frm) {
		if (frm.doc.person_type === "O'quvchi") frm.set_value("employee", null);
		if (frm.doc.person_type === "Xodim") frm.set_value("student", null);
	},

	student(frm) {
		if (!frm.doc.student) return;
		frappe.db.get_value("Student", frm.doc.student, "student_name").then((r) => {
			if (r.message && r.message.student_name) frm.set_value("terminal_name", r.message.student_name);
		});
	},

	employee(frm) {
		if (!frm.doc.employee) return;
		frappe.db.get_value("Employee", frm.doc.employee, "employee_name").then((r) => {
			if (r.message && r.message.employee_name) frm.set_value("terminal_name", r.message.employee_name);
		});
	},
});
