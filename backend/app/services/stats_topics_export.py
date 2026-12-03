"""Statistika mavzusi — Excel: «Ko'rsatkichlar» (joriy va oldingi davr) va «Tumanlar» varaqlari."""
import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

TOPIC = {"req": "Murojaatlar", "pay": "Tushum", "ctr": "Shartnomalar", "cov": "Qamrov", "tex": "Texnika", "wrk": "Ishchilar", "ident": "Abonentlar identifikatsiyasi"}
KPI = {"received": "Qabul qilingan", "repeat": "Takroriy, %", "pending": "Kutilmoqda", "overdue": "72 soatdan oshgan", "done": "Bajarildi",
       "close_days": "O'rtacha yopilish, kun", "paid": "Tushum, so'm", "count": "To'lovlar soni", "avg": "O'rtacha to'lov, so'm",
       "collection": "Yig'ilish, %", "cancelled": "Bekor qilingan to'lovlar", "debt": "Debitorlik, so'm",
       "signed": "Tuzilgan shartnomalar", "approved": "Tasdiqlangan", "awaiting": "Tasdiq kutilmoqda", "returned": "Qaytarilgan",
       "expiring": "30 kunda muddati tugaydi", "debit": "Debet, so'm", "credit": "Kredit, so'm", "plan_pct": "Yillik reja bajarilishi, %",
       "coverage": "Reestr qamrovi, %", "uncovered": "Shartnomasiz (reestr)"}
HEAD = Font(bold=True)
FILL = PatternFill("solid", fgColor="E8EFF8")


def to_xlsx(data: dict) -> bytes:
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
        ws.append([KPI.get(k["key"], k["key"]), k["value"], k["prev"]])
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 32, 24, 30
    ds = wb.create_sheet("Tumanlar")
    keys = list(data["districts"][0]["values"]) if data["districts"] else []
    ds.append(["Tuman"] + [KPI.get(k, k) for k in keys])
    for c in ds[1]:
        c.font, c.fill = HEAD, FILL
    for r in data["districts"]:
        ds.append([r["name"]] + [r["values"][k] for k in keys])
    ds.column_dimensions["A"].width = 28
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
