"""Statistika mavzusi — Excel: «Ko'rsatkichlar» (joriy va oldingi davr), «Viloyatlar» va «Tumanlar» (viloyati bilan) varaqlari."""
import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

TOPIC = {"r_all": "Xodimlar: Umumiy", "r_gps": "Xodimlar: Dispatch (GPS)", "r_legal": "Xodimlar: Legal", "r_operator": "Xodimlar: Call-center",
         "r_accountant": "Xodimlar: Buxgalter", "req": "Murojaatlar", "pay": "Tushum", "ctr": "Shartnomalar", "tex": "Texnika", "cov": "Qamrov", "wrk": "Ishchilar", "ident": "Abonentlar identifikatsiyasi"}
KPI = {"received": "Qabul qilingan", "repeat": "Takroriy, %", "pending": "Kutilmoqda", "overdue": "72 soatdan oshgan", "done": "Bajarildi",
       "close_days": "O'rtacha yopilish, kun", "paid": "Tushum, so'm", "count": "To'lovlar soni", "avg": "O'rtacha to'lov, so'm",
       "collection": "Yig'ilish, %", "cancelled": "Bekor qilingan to'lovlar", "debt": "Debitorlik, so'm",
       "signed": "Tuzilgan shartnomalar", "approved": "Tasdiqlangan", "awaiting": "Tasdiq kutilmoqda", "returned": "Qaytarilgan",
       "created": "Yaratilgan (loyiha)", "review": "Buxgalter tekshiruviga yuborilgan", "review_ok": "Didox'ga ruxsat berilgan",
       "sent": "Kontragentga yuborilgan (Didox)", "in_process": "Jarayonda (hozir)", "returned_acc": "Buxgalter qaytargan",
       "returned_dx": "Didox'da rad etilgan", "d_review": "Tekshiruv, o'rtacha kun", "d_counterparty": "Kontragent imzosi, o'rtacha kun",
       "d_approve": "Yakuniy tasdiq, o'rtacha kun", "d_total": "To'liq jarayon, o'rtacha kun",
       "expiring": "30 kunda muddati tugaydi", "debit": "Debet, so'm", "credit": "Kredit, so'm", "plan_pct": "Yillik reja bajarilishi, %",
       "coverage": "Reestr qamrovi, %", "uncovered": "Shartnomasiz (reestr)",
       # Texnika — agent Excel'i ustunlari
       "went_avg": "Ишлаган техника (кунига ўртача)", "idle_avg": "Ишламаган техника (кунига ўртача)", "days": "Чиққан кунлар",
       "km": "Умумий масофа (км)", "poligon": "Полигонга кириш", "gaz": "Газ заправкага кириш", "fuel": "Умумий ёқилғи",
       "t_total": "Иш вақти: умумий", "t_stop": "Иш вақти: тўхтаб туриш", "t_motor": "Иш вақти: мотор ишлаган",
       "t_move": "Иш вақти: ҳаракатдаги", "t_idle": "Иш вақти: холостой ход", "trip_time": "Битта қатнов: вақт",
       "trip_km": "Битта қатнов: масофа (км)", "trip_fuel": "Битта қатнов: ёқилғи", "stop_n": "Тўхташ меъёри бузилган: сони",
       "stop_t": "Тўхташ меъёри бузилган: давомийлиги", "speed_n": "Тезлик режими бузилган: сони", "sp1": "Тезлик 65–75 км/соат: сони",
       "sp2": "Тезлик 76–90 км/соат: сони", "sp3": "Тезлик 91+ км/соат: сони",
       "stuck": "Туриб қолган техника", "stuck_max": "Туриб қолган кунлар (энг кўп)", "nogps": "GPS ўрнатилмаган",
       # Qamrov — agent Excel'lari (MFY haftalik «Жами», «Соатлик» «Жами (туман)», МСП / konteyner infografikasi)
       "c_pct": "МФЙ: Қамров даражаси %", "c_sticks": "МФЙ: Жами тайоқча", "c_passed": "МФЙ: Ўтилган", "c_left": "МФЙ: Ўтилмаган",
       "c_fast": "МФЙ: тез ўтилган тайоқчалар", "c_y": "Кечаги якун %", "c_day": "Кунлик қамров %",
       "c_out": "МФЙ ҳудудидан ташқари вақт", "c_in": "МФЙ ҳудудида вақт",
       **{f"{k}_{o}": f"{t}: {n}" for k, t in (("msp", "МСП"), ("kon", "Контейнер")) for o, n in (
           ("plan", "Режада"), ("done", "Борилди"), ("other", "Бошқа техника борди"), ("missed", "Борилмади"),
           ("extra", "Режада йўқ борилган"), ("pct", "Бажарилиш %"))},
       # Ishchilar
       "staff": "Xodimlar (faol)", "logged": "Tizimga kirgan, %", "shifts": "Haydovchi smenalari", "late": "Smenani kech ochgan",
       "actions": "Amallar",
       # Abonentlar identifikatsiyasi
       "abon": "Abonentlar (amaldagi shartnoma)", "contracts": "Amaldagi shartnomalar", "loc_pct": "Joylashuv tasdiqlangan, %",
       "loc_pending": "Joylashuv kutilmoqda", "loc_none": "Joylashuvsiz", "loc_confirmed": "Davrda tasdiqlangan",
       "loc_changed": "Joylashuv o'zgartirilgan", "pid_pct": "Platforma ID kiritilgan, %", "pid_missing": "Platforma ID'siz shartnomalar",
       # Xodimlar bo'yicha (S5)
       "g_assigned": "GPS: murojaat biriktirdi", "g_printed": "GPS: varaqa chop etdi", "g_closed72": "GPS: 72 soatda yopildi, %",
       "g_acked": "GPS: ogohlantirish «Ko'rdim»", "g_sched_days": "GPS: ish jadvali to'ldirilgan kunlar", "g_loc": "GPS: joylashuv tasdiqladi",
       "l_created": "Legal: shartnoma tuzdi", "l_approved": "Legal: tasdiqlandi", "l_returned": "Legal: qaytarildi",
       "l_days": "Legal: tekshiruvdan tasdiqqacha o'rtacha kun",
       "l_review": "Legal: tekshiruvga yubordi", "l_sent": "Legal: Didox'ga yubordi", "l_paper": "Legal: qog'oz imzo (istisno)", "l_deleted": "Legal: o'chirildi (izoh bilan)",
       "o_received": "Call-center: qabul qildi", "o_repeat": "Call-center: takroriy", "o_overdue": "Call-center: 72 soatdan oshgan",
       "o_done": "Call-center: bajarildi", "o_new_company": "Call-center: yangi korxona murojaati",
       "a_payments": "Buxgalter: to'lov kiritdi", "a_imported": "Buxgalter: ko'chirma importi", "a_sum": "Buxgalter: summa, so'm",
       "a_approved": "Buxgalter: shartnoma tasdiqladi", "a_pid": "Buxgalter: Platforma ID bilan", "a_returned": "Buxgalter: qaytardi",
       "a_review_ok": "Buxgalter: oldindan ruxsat berdi", "a_review_ret": "Buxgalter: tekshiruvda qaytardi",
       "a_review_hours": "Buxgalter: tekshiruv, o'rtacha soat"}
DUR = {"t_total", "t_stop", "t_motor", "t_move", "t_idle", "trip_time", "stop_t", "c_out", "c_in"}


def _cell(k: str, v):
    """Vaqt (soniya) — Excel'da [h]:mm:ss (kun ulushi)."""
    return v / 86400 if k in DUR and isinstance(v, (int, float)) else v
HEAD = Font(bold=True)
FILL = PatternFill("solid", fgColor="E8EFF8")


def to_xlsx(data: dict) -> bytes:
    cps = {f"cp{i}": f"Қамров {c} гача %" for i, c in enumerate(data.get("checkpoints") or [], 1)}
    KPI_ = KPI | cps
    wb = Workbook()
    ws = wb.active
    ws.title = "Ko'rsatkichlar"
    ws.append([f"{TOPIC.get(data['topic'], data['topic'])}: {data['from']} — {data['to']}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([])
    ws.append(["Ko'rsatkich", f"{data['from']} — {data['to']}", f"Oldingi: {data['prev_from']} — {data['prev_to']}"])
    for c in ws[3]:
        c.font, c.fill = HEAD, FILL
    for k in data["kpis"]:
        ws.append([KPI_.get(k["key"], k["key"]), _cell(k["key"], k["value"]), _cell(k["key"], k["prev"])])
        if k["key"] in DUR:
            for c in ws[ws.max_row][1:]:
                c.number_format = "[h]:mm:ss"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 32, 24, 30
    keys = list(data["districts"][0]["values"]) if data["districts"] else []
    reg = {r["region_id"]: r["name"] for r in data.get("regions", [])}
    for title, rows, lead in (("Viloyatlar", data.get("regions", []), ["Viloyat", "Tumanlar soni"]), ("Tumanlar", data["districts"], ["Viloyat", "Tuman"])):
        ds = wb.create_sheet(title)
        ds.append(lead + [KPI_.get(k, k) for k in keys])
        for c in ds[1]:
            c.font, c.fill = HEAD, FILL
        for r in rows:
            first = [r["name"], r["districts"]] if title == "Viloyatlar" else [reg.get(r.get("region_id"), ""), r["name"]]
            ds.append(first + [_cell(k, r["values"][k]) for k in keys])
            for i, k in enumerate(keys, 3):
                if k in DUR:
                    ds.cell(ds.max_row, i).number_format = "[h]:mm:ss"
        ds.column_dimensions["A"].width = 24
        ds.column_dimensions["B"].width = 24
    if data.get("oked_table"):
        _oked_sheet(wb, data["oked_table"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _oked_sheet(wb: Workbook, t: dict) -> None:
    """B4: «OKED» varag'i — Tuman × OKED bo'limi; har bo'lim uchun: reestrda, imzolangan, %, jarayonda."""
    from openpyxl.utils import get_column_letter
    ws = wb.create_sheet("OKED")
    cols = t["cols"] + ["total"]
    sub = ["Reestrda", "Imzolangan", "%", "Jarayonda"]
    ws.append(["Viloyat", "Tuman"] + [x for c in cols for x in ([("OKEDsiz" if c == "?" else "Jami" if c == "total" else c)] + [None] * 3)])
    ws.append([None, None] + sub * len(cols))
    for i in range(len(cols)):
        c0 = 3 + i * 4
        ws.merge_cells(start_row=1, start_column=c0, end_row=1, end_column=c0 + 3)
    for r in (1, 2):
        for c in ws[r]:
            c.font, c.fill = HEAD, FILL
    def line(a: str, b: str, row: dict, bold: bool = False) -> None:
        vals = []
        for c in cols:
            v = row["cells"].get(c)
            vals += [v[0], v[1], round(100 * v[1] / v[0], 1) if v[0] else None, v[2]] if v else [None] * 4
        ws.append([a, b] + vals)
        if bold:
            for x in ws[ws.max_row]:
                x.font = HEAD
    for rg in t["regions"]:
        for d in t["districts"]:
            if d["region_id"] == rg["id"]:
                line(rg["name"], d["name"] if d["has_reg"] else f"{d['name']} (reestr yo'q)", d)
        line(rg["name"], "Viloyat jami", rg, True)
    line("Jami", "", t["total"], True)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 22, 26
    for i in range(3, 3 + 4 * len(cols)):
        ws.column_dimensions[get_column_letter(i)].width = 9
    ws.freeze_panes = "C3"
