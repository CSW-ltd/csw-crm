"""МСП va konteyner qamrovi (GPS H3) — holatlar, sahifa ma'lumoti va Excel. Windows agentidagi `msp_qamrov.py` (e2e3f9b)
qoidalari aynan: day_status, day_sheet, week_sheet, check_sheet. Farqi — manbalar CRM'da:
- reja (agentdagi ТЕХ СВОДКА «МСП (гуруҳ)» / «Контейнер (гуруҳ)» ustunlari) — «Kunlik ish jadvali»dagi МСП/konteyner biriktirishi;
- guruhlar (agentdagi guruhlar fayli) — SmartGPS geozona guruhlari (`geozone_groups`);
- obyektlar ro'yxati — ro'yxat shablonlaridan (`gps_objects`); ikkala ro'yxatda bo'lsa — konteyner;
- tashriflar — gps-worker (app/gps/visits.py) yozgan `gps_visits`."""
import io
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.gps.visits import nkey, same_plate
from app.models import Geozone, GeozoneGroup, GpsObject, GpsSource, GpsVisit, GpsVisitDay, Mahalla, Vehicle, WorkSchedule
from app.services.gps import cov_settings

TZ = timezone(timedelta(hours=5))
TUR = {"msp": "МСП", "kon": "Контейнер"}
TITLE = {"msp": ("МСП қамрови", "МСП"), "kon": ("Контейнерлар қамрови", "Контейнер")}
KUNLAR = ["Душанба", "Сешанба", "Чоршанба", "Пайшанба", "Жума", "Шанба", "Якшанба"]
ORDER = {"bormadi": 0, "boshqa": 1, "bordi": 2, "qoshimcha": 3, "yoq": 4}
HOURS = list(range(7, 19))  # 07..18


def _ts(d: datetime | None) -> int | None:
    return int(d.replace(tzinfo=timezone.utc).timestamp()) if d else None


def hhmm(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, TZ).strftime("%H:%M") if ts else None


async def _ctx(db: AsyncSession, district_id: int) -> dict:
    """Obyektlar (tur bo'yicha, konteyner ustun), har obyekt guruhlari va SmartGPS guruhlari tarkibi."""
    objs = list((await db.execute(select(GpsObject).where(GpsObject.district_id == district_id,
                                                          GpsObject.is_active.is_(True)))).scalars())
    kon_keys = {nkey(o.name) for o in objs if o.kind == "kon"}
    zones = {z.id: z for z in (await db.execute(select(Geozone).where(
        Geozone.id.in_([o.geozone_id for o in objs] or [-1])))).scalars()}
    src_ids = {o.source_id for o in objs} | {s.id for s in (await db.execute(select(GpsSource).where(
        GpsSource.district_id == district_id))).scalars()}
    groups = [g for g in (await db.execute(select(GeozoneGroup).where(GeozoneGroup.source_id.in_(src_ids or {-1}),
                                                                      GeozoneGroup.is_active.is_(True)))).scalars()]
    gmem = {g.id: {(g.source_id, g.ext_resource_id, int(x)) for x in json.loads(g.zone_ids or "[]")} for g in groups}
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    out = {"msp": {}, "kon": {}, "groups": {"msp": {}, "kon": {}}, "gps_ok": bool(groups)}
    for o in sorted(objs, key=lambda x: x.name):
        if o.kind == "msp" and nkey(o.name) in kon_keys:
            continue  # konteyner ro'yxatidagi obyekt МСП ro'yxatida ham bo'lsa — konteyner
        z = zones.get(o.geozone_id)
        key = (o.source_id, z.ext_resource_id, z.ext_id) if z else None
        gl = sorted(g.name for g in groups if key in gmem[g.id])
        out[o.kind].setdefault(o.name, {"id": o.id, "mahalla": names.get(o.mahalla_id), "guruh": gl})
        for g in gl:
            lst = out["groups"][o.kind].setdefault(g, [])
            if o.name not in lst:
                lst.append(o.name)
    return out


async def _plan(db: AsyncSession, district_id: int, days: list[date]) -> dict[date, dict[int, list[str]]]:
    """{kun: {obyekt_id: [rejadagi mashina raqamlari]}} — «Kunlik ish jadvali»."""
    rows = list((await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == district_id,
                                                             WorkSchedule.day.in_(days or [date(1970, 1, 1)])))).scalars())
    plates = {v.id: v.plate for v in (await db.execute(select(Vehicle).where(
        Vehicle.id.in_([r.vehicle_id for r in rows] or [-1])))).scalars()}
    out: dict[date, dict[int, list[str]]] = {}
    for r in rows:
        for oid in r.object_ids:
            lst = out.setdefault(r.day, {}).setdefault(oid, [])
            p = plates.get(r.vehicle_id)
            if p and p not in lst:
                lst.append(p)
    return out


def day_status(visits: list[GpsVisit], zones: dict, plan: dict[int, list[str]], min_s: int, kind: str) -> dict:
    """{nom: {...}} — faqat shu turdagi obyektlar (agent day_status).
    holat: bordi — rejadagi texnika borgan; boshqa — rejada, lekin boshqa texnika borgan;
           bormadi — rejada, hech kim bormagan; qoshimcha — rejada yo'q, borilgan; yoq — rejada yo'q."""
    names_by_key = {nkey(n): n for n in zones}
    st = {n: {"tur": TUR[kind], "id": z["id"], "mahalla": z["mahalla"], "guruh": list(z["guruh"]),
              "reja": list(plan.get(z["id"], [])), "tashrif": []} for n, z in zones.items()}
    for v in visits:
        if v.kind != kind:
            continue
        n = names_by_key.get(nkey(v.zone_name), v.zone_name)
        st.setdefault(n, {"tur": TUR[kind], "id": None, "mahalla": None, "guruh": [], "reja": [], "tashrif": []})["tashrif"].append(
            {"mashina": v.unit_name, "kirish": _ts(v.entered_at), "chiqish": _ts(v.exited_at), "davom": v.dur_s})
    for s in st.values():
        ok = [v for v in s["tashrif"] if (v["davom"] or 0) >= min_s]
        s["xizmat"] = ok
        mine = [v for v in ok if any(same_plate(v["mashina"], t) for t in s["reja"])]
        s["boshqa_texnika"] = sorted({v["mashina"] for v in ok if v not in mine})
        if s["reja"]:
            s["holat"] = "bordi" if mine else "boshqa" if ok else "bormadi"
        else:
            s["holat"] = "qoshimcha" if ok else "yoq"
    return st


def kpi(st: dict) -> dict:
    plan = [s for s in st.values() if s["reja"]]
    done = sum(1 for s in plan if s["holat"] == "bordi")
    other = sum(1 for s in plan if s["holat"] == "boshqa")
    return {"plan": len(plan), "done": done, "other": other, "missed": len(plan) - done - other,
            "extra": sum(1 for s in st.values() if s["holat"] == "qoshimcha"),
            "pct": round(100 * done / len(plan), 1) if plan else None}


async def _days(db: AsyncSession, district_id: int, days: list[date]) -> tuple[dict, dict]:
    vrows = list((await db.execute(select(GpsVisit).where(GpsVisit.district_id == district_id,
                                                          GpsVisit.day.in_(days or [date(1970, 1, 1)])))).scalars())
    by_day: dict[date, list[GpsVisit]] = {}
    for v in vrows:
        by_day.setdefault(v.day, []).append(v)
    meta = {r.day: r for r in (await db.execute(select(GpsVisitDay).where(
        GpsVisitDay.district_id == district_id, GpsVisitDay.day.in_(days or [date(1970, 1, 1)])))).scalars()}
    return by_day, meta


async def status(db: AsyncSession, district_id: int, day: date) -> dict:
    """«МСП va konteynerlar» sahifasi: ikkala tur — KPI, obyektlar (holat, reja, xizmat tashriflari), guruhlar."""
    st_ = await cov_settings.get(db)
    ctx = await _ctx(db, district_id)
    plan = (await _plan(db, district_id, [day])).get(day, {})
    by_day, meta = await _days(db, district_id, [day])
    m = meta.get(day)
    out = {"day": day, "district_id": district_id, "final": bool(m and m.final), "error": m.error if m else None,
           "computed_at": m.computed_at.isoformat(timespec="seconds") if m else None,
           "rule": {"min_s": st_["visit_min_s"], "day_start": st_["visit_day"]}, "kinds": {}}
    for kind in ("msp", "kon"):
        st = day_status(by_day.get(day, []), ctx[kind], plan, int(st_["visit_min_s"]), kind)
        items = []
        for name, s in sorted(st.items(), key=lambda kv: (ORDER[kv[1]["holat"]], kv[0])):
            items.append({"name": name, "id": s["id"], "mahalla": s["mahalla"], "groups": s["guruh"], "plan": s["reja"],
                          "status": s["holat"], "other": s["boshqa_texnika"], "served": len(s["xizmat"]),
                          "short": len(s["tashrif"]) - len(s["xizmat"]),
                          "visits": [{"unit": v["mashina"], "in": hhmm(v["kirish"]), "out": hhmm(v["chiqish"]), "dur_s": v["davom"]}
                                     for v in sorted(s["xizmat"], key=lambda v: v["kirish"] or 0)]})
        groups = [{"group": g, "total": len(mem), "done": sum(1 for n in mem if st.get(n, {}).get("holat") in ("bordi", "qoshimcha"))}
                  for g, mem in sorted(ctx["groups"][kind].items())]
        out["kinds"][kind] = {"kpi": kpi(st), "items": items, "groups": groups}
    return out


def check_rows(ctx: dict, kind: str) -> list[tuple[str, str, str, str]]:
    """«Гуруҳлар текшируви» (CRM'da guruhlar fayli yo'q — qaror 2026-12-04): har SmartGPS guruhi va guruhsiz obyektlar."""
    rows = [(g, "SmartGPS", "✓ SmartGPS'да бор", f"{len(mem)} та: " + ", ".join(sorted(mem)))
            for g, mem in sorted(ctx["groups"][kind].items())]
    lone = sorted(n for n, z in ctx[kind].items() if not z["guruh"])
    if lone:
        rows.append(("Гуруҳсиз", "Рўйхат шаблони", "ℹ Гуруҳга кирмаган", f"{len(lone)} та: " + ", ".join(lone)))
    return rows


async def export_month(db: AsyncSession, district_id: int, day: date, kind: str, now: datetime | None = None) -> bytes:
    """Agent formatidagi oylik fayl: kun varaqlari (eng yangi birinchi), haftalik varaqlar, «Гуруҳлар текшируви»."""
    from openpyxl import Workbook
    from openpyxl.chart import DoughnutChart, Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.chart.series import DataPoint
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style="thin", color="808080")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    fill = lambda c: PatternFill("solid", fgColor=c)  # noqa: E731
    HDR, F_OK, F_BAD, F_BAD_L, F_EXTRA, F_NO, F_OTHER, F_HOUR = (fill(c) for c in (
        "DDEBF7", "C6EFCE", "FFC7CE", "FDE9EA", "E2EFDA", "EDEDED", "FFE699", "63BE7B"))
    CEN = Alignment(horizontal="center", vertical="center", wrap_text=True)
    LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
    HOLAT = {"bormadi": ("✗ Борилмади", F_BAD, Font(bold=True, color="9C0006")),
             "bordi": ("✓ Борилди", F_OK, Font(bold=True, color="006100")),
             "boshqa": ("⚠ Бошқа техника борди", F_OTHER, Font(bold=True, color="7F6000")),
             "qoshimcha": ("✓ Режада йўқ, борилган", F_EXTRA, Font(color="375623")),
             "yoq": ("— Режада йўқ", F_NO, Font(color="808080"))}

    def landscape(ws):
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0

    st_ = await cov_settings.get(db)
    min_s = int(st_["visit_min_s"])
    ctx = await _ctx(db, district_id)
    first = day.replace(day=1)
    lo = first - timedelta(days=first.weekday())
    span = [lo + timedelta(days=i) for i in range((day - lo).days + 1)]
    by_day, meta = await _days(db, district_id, span)
    plans = await _plan(db, district_id, [d for d in span if d in meta])
    st_by_day = {d: day_status(by_day.get(d, []), ctx[kind], plans.get(d, {}), min_s, kind) for d in sorted(meta)}
    updated = (now or utcnow()).replace(tzinfo=timezone.utc).astimezone(TZ).strftime("%d.%m.%Y %H:%M")
    wb = Workbook()
    wb.remove(wb.active)
    days = [d for d in sorted(meta) if d.year == day.year and d.month == day.month]

    for d in reversed(days):  # ---------------- kun varag'i (agent day_sheet)
        st = st_by_day[d]
        ws = wb.create_sheet(d.strftime("%d.%m.%Y"))
        k = kpi(st)
        ncol = 11 + len(HOURS)
        ws.merge_cells(start_row=1, start_column=2, end_row=1, end_column=ncol)
        ws.cell(1, 2, f"{TITLE[kind][0]} — {d.strftime('%d.%m.%Y')} ({KUNLAR[d.weekday()]})   ·   "
                      f"Охирги янгиланиш: {updated}   ·   {'ЯКУНИЙ' if meta[d].final else 'ЯКУНЛАНМАГАН'}").font = Font(bold=True, size=13)
        tiles = [("Режада", k["plan"], HDR), ("Борилди", k["done"], F_OK), ("Бошқа техника борди", k["other"], F_OTHER),
                 ("Борилмади", k["missed"], F_BAD), ("Режада йўқ, борилган", k["extra"], F_EXTRA)]
        for i, (lab, val, f) in enumerate(tiles):
            c0 = 3 + i * 2
            ws.merge_cells(start_row=2, start_column=c0, end_row=2, end_column=c0 + 1)
            ws.merge_cells(start_row=3, start_column=c0, end_row=3, end_column=c0 + 1)
            a, b = ws.cell(2, c0, lab), ws.cell(3, c0, val)
            for cell in (a, b):
                cell.fill, cell.alignment = f, CEN
            a.font, b.font = Font(size=9, bold=True), Font(size=20, bold=True)
        ws.row_dimensions[3].height = 34
        if k["plan"]:
            pct = k["done"] / k["plan"]
            ws.cell(2, 13, "Бажарилиш").font = Font(size=9, bold=True)
            ws.cell(3, 13, pct).number_format = "0%"
            ws.cell(3, 13).font = Font(size=20, bold=True, color="006100" if pct >= 0.9 else "9C0006")
            ws.merge_cells(start_row=2, start_column=13, end_row=2, end_column=16)
            ws.merge_cells(start_row=3, start_column=13, end_row=3, end_column=16)
            ws.cell(2, 13).alignment = ws.cell(3, 13).alignment = CEN
        for i, (lab, val) in enumerate((("Борилди", k["done"]), ("Бошқа техника", k["other"]), ("Борилмади", k["missed"]))):
            ws.cell(2 + i, 40, lab)
            ws.cell(2 + i, 41, val)
        ws.column_dimensions["AN"].hidden = ws.column_dimensions["AO"].hidden = True
        if k["plan"]:
            ch = DoughnutChart()
            ch.add_data(Reference(ws, min_col=41, min_row=2, max_row=4), titles_from_data=False)
            ch.set_categories(Reference(ws, min_col=40, min_row=2, max_row=4))
            s = ch.series[0]
            for idx, color in ((0, "63BE7B"), (1, "FFC000"), (2, "F8696B")):
                pt = DataPoint(idx=idx)
                pt.graphicalProperties.solidFill = color
                s.dPt.append(pt)
            s.dLbls = DataLabelList()
            s.dLbls.showVal = True
            ch.holeSize = 55
            ch.visible_cells_only = False
            ch.legend.position = "r"
            ch.height, ch.width = 4.2, 7.5
            ws.add_chart(ch, f"{get_column_letter(ncol + 2)}2")
        hr = 5
        heads = ["№", "Группировка", "Геозона", "Время входа", "Время выхода", "Общее время", "Посещений",
                 "Тури", "Гуруҳ", "Бириктирилган техника", "Ҳолат"] + [f"{h:02d}" for h in HOURS]
        for i, h in enumerate(heads, 2):
            c = ws.cell(hr, i, h)
            c.font, c.fill, c.alignment, c.border = Font(bold=True, size=9), HDR, CEN, box
        ws.merge_cells(start_row=hr - 1, start_column=13, end_row=hr - 1, end_column=12 + len(HOURS))
        ws.cell(hr - 1, 13, "Соат бўйича (яшил — шу соатда борилган)").font = Font(size=9, italic=True, color="595959")
        ws.cell(hr - 1, 13).alignment = CEN
        r = hr + 1
        for n, (name, s) in enumerate(sorted(st.items(), key=lambda kv: (ORDER[kv[1]["holat"]], kv[0])), 1):
            lab, f, font = HOLAT[s["holat"]]
            if s["holat"] == "boshqa":
                lab = f"{lab}: {', '.join(s['boshqa_texnika'])}"
            ok = sorted(s["xizmat"], key=lambda v: v["kirish"] or 0)
            vis = ok or [None]
            common = {2: n, 4: name, 8: len(ok) or None, 9: s["tur"], 10: ", ".join(s["guruh"]) or None,
                      11: ", ".join(s["reja"]) or None, 12: lab}
            for j, v in enumerate(vis):
                rr = r + j
                per = {3: v["mashina"] if v else None, 5: hhmm(v["kirish"]) if v else None,
                       6: hhmm(v["chiqish"]) if v else None, 7: (v["davom"] / 86400) if v and v["davom"] else None}
                for i in range(2, 13):
                    c = ws.cell(rr, i, per[i] if i in per else (common[i] if j == 0 else None))
                    c.border, c.alignment = box, (LEFT if i in (3, 4, 10, 11) else CEN)
                    if s["holat"] == "yoq":
                        c.font = Font(color="808080")
                ws.cell(rr, 7).number_format = "[h]:mm:ss"
                ws.cell(rr, 12).fill, ws.cell(rr, 12).font = f, font
                for q, hh in enumerate(HOURS):
                    c = ws.cell(rr, 13 + q)
                    c.border = box
                    hit = bool(v and v["kirish"] and datetime.fromtimestamp(v["kirish"], TZ).hour <= hh <=
                               datetime.fromtimestamp(v["chiqish"] or v["kirish"], TZ).hour)
                    if hit:
                        c.fill = F_HOUR
                    elif s["holat"] == "bormadi":
                        c.fill = F_BAD_L
            if len(vis) > 1:
                for i in common:
                    ws.merge_cells(start_row=r, start_column=i, end_row=r + len(vis) - 1, end_column=i)
            r += len(vis)
        ws.cell(r + 2, 2, f"Хизмат қилинган — геозонада камида {round(min_s / 60)} дақиқа турилган ташриф. Барча техника "
                          "ҳисобга олинади; «Бириктирилган техника» — CRM иш жадвали бўйича.").font = Font(italic=True, color="808080")
        for col_, w in {"A": 2, "B": 4.6, "C": 15, "D": 34, "E": 9.6, "F": 13.4, "G": 12.7, "H": 9, "I": 10, "J": 18, "K": 18,
                        "L": 30}.items():
            ws.column_dimensions[col_].width = w
        for q in range(len(HOURS)):
            ws.column_dimensions[get_column_letter(13 + q)].width = 3.6
        ws.freeze_panes = ws.cell(hr + 1, 5)
        landscape(ws)

    sym = {"bordi": ("✓", F_OK), "boshqa": ("⚠", F_OTHER), "bormadi": ("✗", F_BAD), "qoshimcha": ("✓", F_EXTRA), "yoq": ("—", F_NO)}
    for mon in sorted({d - timedelta(days=d.weekday()) for d in days}, reverse=True):  # ---- haftalik (agent week_sheet)
        wdays = [mon + timedelta(i) for i in range(7)]
        days_st = {d: st_by_day[d] for d in st_by_day if mon <= d < mon + timedelta(7)}
        ws = wb.create_sheet(f"{mon.strftime('%d')}-{wdays[-1].strftime('%d.%m.%Y')}")
        ws.merge_cells("B1:K1")
        ws["B1"] = f"{TITLE[kind][0]} — ҳафталик: {mon.strftime('%d.%m')} — {wdays[-1].strftime('%d.%m.%Y')}"
        ws["B1"].font = Font(bold=True, size=13)
        heads = ["№", TITLE[kind][1], "Тури"] + [f"{KUNLAR[d.weekday()][:3]}\n{d.strftime('%d.%m')}" for d in wdays] + \
                ["Режада", "Борилди", "Бошқа техника"]
        for i, h in enumerate(heads, 2):
            c = ws.cell(3, i, h)
            c.font, c.fill, c.alignment, c.border = Font(bold=True, size=9), HDR, CEN, box
        names = sorted({n for st in days_st.values() for n in st})
        for n, name in enumerate(names, 1):
            r = 3 + n
            ws.cell(r, 2, n)
            ws.cell(r, 3, name)
            ws.cell(r, 4, next((st[name]["tur"] for st in days_st.values() if name in st), TUR[kind]))
            plan = done = other = 0
            for j, d in enumerate(wdays):
                c = ws.cell(r, 5 + j)
                st = days_st.get(d)
                if st and name in st:
                    s_, f = sym[st[name]["holat"]]
                    c.value, c.fill = s_, f
                    plan += 1 if st[name]["reja"] else 0
                    done += 1 if st[name]["holat"] == "bordi" else 0
                    other += 1 if st[name]["holat"] == "boshqa" else 0
            ws.cell(r, 12, plan)
            ws.cell(r, 13, done)
            ws.cell(r, 14, other or None)
            for i in range(2, 15):
                ws.cell(r, i).border = box
                ws.cell(r, i).alignment = LEFT if i == 3 else CEN
        r = 4 + len(names)
        ws.cell(r, 3, "Борилмаган (режадагилар)").font = Font(bold=True)
        for j, d in enumerate(wdays):
            if (st := days_st.get(d)) is not None:
                ws.cell(r, 5 + j, sum(1 for s in st.values() if s["holat"] == "bormadi")).font = Font(bold=True, color="9C0006")
        r += 1
        ws.cell(r, 3, "Бошқа техника борган (режадагилар)").font = Font(bold=True)
        for j, d in enumerate(wdays):
            if (st := days_st.get(d)) is not None:
                ws.cell(r, 5 + j, sum(1 for s in st.values() if s["holat"] == "boshqa")).font = Font(bold=True, color="7F6000")
        ws.cell(r + 1, 3, "✓ яшил — режадаги техника борган; ⚠ сариқ — режада, лекин бошқа техника борган; "
                          "✗ қизил — режада, борилмаган; ✓ оч яшил — режада йўқ, борилган; — режада йўқ.").font = \
            Font(italic=True, color="808080")
        for col_, w in {"A": 2, "B": 4.6, "C": 36, "D": 10}.items():
            ws.column_dimensions[col_].width = w
        for j in range(10):
            ws.column_dimensions[get_column_letter(5 + j)].width = 8
        ws.row_dimensions[3].height = 30
        ws.freeze_panes = "E4"
        landscape(ws)

    ws = wb.create_sheet("Гуруҳлар текшируви")  # ---------------- agent check_sheet
    ws.merge_cells("B1:F1")
    ws["B1"] = f"{TITLE[kind][1]} гуруҳлари — SmartGPS геозона гуруҳлари билан солиштириш"
    ws["B1"].font = Font(bold=True, size=13)
    if not ctx["gps_ok"]:
        ws["B2"] = "SmartGPS'дан гуруҳлар олинмади (уланиш йўқ) — текширув охирги сақланган маълумот бўйича."
        ws["B2"].font = Font(italic=True, color="C00000")
    for i, h in enumerate(["№", "Гуруҳ", "Манба", "Ҳолат", "Изоҳ"], 2):
        c = ws.cell(3, i, h)
        c.font, c.fill, c.alignment, c.border = Font(bold=True, size=9), HDR, CEN, box
    fills = {"✓": F_OK, "⚠": F_OTHER, "✗": F_BAD, "ℹ": F_EXTRA}
    rows = check_rows(ctx, kind)
    for n, (g, src, stt, izoh) in enumerate(rows, 1):
        for i, v in enumerate([n, g, src, stt, izoh], 2):
            c = ws.cell(3 + n, i, v)
            c.border, c.alignment = box, (CEN if i == 2 else LEFT)
        ws.cell(3 + n, 5).fill = fills.get(stt[:1], F_NO)
    if not rows:
        ws.cell(4, 3, "Гуруҳлар йўқ").font = Font(italic=True, color="808080")
    for col_, w in {"A": 2, "B": 4.6, "C": 30, "D": 16, "E": 30, "F": 80}.items():
        ws.column_dimensions[col_].width = w
    ws.freeze_panes = "B4"
    landscape(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

