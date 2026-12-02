"""Texnika kunlik hisoboti — o'qish va Excel (GPS PR-F). Natijani gps-worker yozadi (app/gps/texnika.py).

Turib qolgan kunlar (agent qoidasi): yurmagan kunda — to'xtagan sana = oxirgi yurgan kundan keyingi kun (qo'lda kiritilgan
sana ustun); GPS tarixida topilmagan bo'lsa — «maʼlumot yo'q». Kunlar soni to'xtagan sanadan shu kungacha (ikkalasi ham)."""
import io
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid, not_found
from app.models import GpsSource, Mahalla, Vehicle, VehicleDay, VehicleIdle, WorkSchedule
from app.services.gps import cov_settings

TZ = timezone(timedelta(hours=5))
OYLAR = ["", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]


def _clock(dt: datetime | None, day: date) -> str | None:
    if dt is None:
        return None
    d = dt.replace(tzinfo=timezone.utc).astimezone(TZ)
    k = (d.date() - day).days
    return d.strftime("%H:%M") + (f" (+{k})" if k > 0 else "")


def _trip(v: dict) -> dict | None:
    o = int(round(v.get("poligon") or 0))
    if not o:
        return None
    return {"time": int((v.get("umumiy") or 0) / o), "km": round((v.get("probeg") or 0) / o, 1),
            "fuel": round((v.get("yoqilgi") or 0) / o, 1)}


async def _idle_since(db: AsyncSession, vids: list[int], day: date) -> dict[int, tuple[date | None, bool, bool]]:
    """{mashina: (to'xtagan sana, noma'lum, qo'lda)} — shu kunga nisbatan."""
    last = dict((await db.execute(select(VehicleDay.vehicle_id, func.max(VehicleDay.day)).where(
        VehicleDay.vehicle_id.in_(vids or [-1]), VehicleDay.went.is_(True), VehicleDay.day < day)
        .group_by(VehicleDay.vehicle_id))).all())
    rec = {r.vehicle_id: r for r in (await db.execute(select(VehicleIdle).where(VehicleIdle.vehicle_id.in_(vids or [-1])))).scalars()}
    out = {}
    for v in vids:
        r = rec.get(v)
        lm = last.get(v)
        if r and r.last_move and r.last_move < day and (lm is None or r.last_move > lm):
            lm = r.last_move
        if r and r.manual_date and r.manual_date <= day and (lm is None or r.manual_date > lm):
            out[v] = (r.manual_date, False, True)
        elif lm:
            out[v] = (lm + timedelta(days=1), False, False)
        else:
            out[v] = (None, True, False)
    return out


async def report(db: AsyncSession, district_id: int, day: date) -> dict:
    vehicles = list((await db.execute(select(Vehicle).where(Vehicle.district_id == district_id, Vehicle.is_active)
                                      .order_by(Vehicle.plate))).scalars())
    rows = {r.vehicle_id: r for r in (await db.execute(select(VehicleDay).where(VehicleDay.district_id == district_id,
                                                                                VehicleDay.day == day))).scalars()}
    sched = {r.vehicle_id: r for r in (await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == district_id,
                                                                                   WorkSchedule.day == day))).scalars()}
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    from app.models import User
    drivers = {u.id: u.full_name for u in (await db.execute(select(User).where(
        User.id.in_([s.driver_id for s in sched.values() if s.driver_id] or [-1])))).scalars()}
    idle = await _idle_since(db, [v.id for v in vehicles], day)
    out, segs = [], []
    for v in vehicles:
        r, s = rows.get(v.id), sched.get(v.id)
        vals = json.loads(r.report) if r else {}
        went = bool(r and r.went)
        it = None
        if r is not None and not went:
            since, unknown, manual = idle[v.id]
            it = {"since": since, "days": (day - since).days + 1 if since else None, "unknown": unknown, "manual": manual}
        out.append({"vehicle_id": v.id, "plate": v.plate, "model": v.model, "computed": r is not None, "went": went,
                    "has_gps": bool(r.has_gps) if r else None, "error": r.error if r else None,
                    "driver": drivers.get(s.driver_id) if s and s.driver_id else None,
                    "mahallas": [names[i] for i in s.mahalla_ids if i in names] if s else [],
                    "service": s.service if s else None,
                    "shift": {"start": _clock(r.shift_start, day), "end": None if r.shift_open else _clock(r.shift_end, day),
                              "open": r.shift_open} if r and r.shift_start else None,
                    "v": vals, "trip": _trip(vals) if went else None, "idle": it})
        if r and r.shift_start:
            segs.append({"vehicle_id": v.id, "plate": v.plate, "segs": json.loads(r.timeline or "[]")})
    out.sort(key=lambda x: (x["went"] or x["idle"] is None, -(x["idle"]["days"] or 10 ** 6) if x["idle"] else 0, x["plate"]))
    went = [x for x in out if x["went"]]
    S = lambda k: sum((x["v"].get(k) or 0) for x in went)  # noqa: E731
    idles = [x for x in out if x["idle"]]
    computed = max((r.computed_at for r in rows.values()), default=None)
    return {"day": day, "district_id": district_id, "rows": out, "timeline": segs,
            "final": bool(rows) and all(r.final for r in rows.values()),
            "computed_at": computed.isoformat(timespec="seconds") if computed else None,
            "kpi": {"out": len(went), "all": len(vehicles), "idle": len(idles),
                    "idle_max": max((x["idle"]["days"] or 0 for x in idles), default=0),
                    "km": round(S("probeg"), 1), "fuel": round(S("yoqilgi"), 1), "poligon": int(S("poligon")),
                    "stop10": int(S("toxtash_soni")), "stop10_s": int(S("toxtash_vaqt")), "speed": int(S("tezlik_soni"))}}


async def set_idle(db: AsyncSession, district_id: int, vehicle_id: int, manual: date | None) -> None:
    v = await db.get(Vehicle, vehicle_id)
    if not v or v.district_id != district_id:
        raise not_found("vehicle")
    if manual and manual > datetime.now(TZ).date():
        raise invalid("bad_date", "Sana kelajakda bo'lishi mumkin emas")
    rec = await db.get(VehicleIdle, vehicle_id)
    if rec is None:
        rec = VehicleIdle(vehicle_id=vehicle_id)
        db.add(rec)
    rec.manual_date = manual
    await db.commit()


# ---------------------------------------------------------------- Excel (agent formatida: kunlik A–AB listlari + «Жами»)
NC = 28
WIDTHS = [4, 15, 18, 15, 22, 26, 9, 9, 9, 9, 9, 9, 9, 9, 9, 10, 10, 9, 8, 8, 7, 10, 7, 9, 11, 11, 6, 22]
DUR_COLS = {9, 10, 11, 12, 13, 18, 22}
NUM1 = {16, 17, 19, 20}


def _dur(s):
    return None if s is None or s < 60 else s / 86400


async def export_month(db: AsyncSession, district_id: int, district_name: str, day: date) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style="thin", color="808080")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    grn, hdr, tum, idl = (PatternFill("solid", fgColor=c) for c in ("92D050", "DDEBF7", "F2F2F2", "FCE4D6"))
    gry = Font(color="808080", italic=True)
    cen = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    first = day.replace(day=1)
    days = sorted({d for (d,) in (await db.execute(select(VehicleDay.day).where(
        VehicleDay.district_id == district_id, VehicleDay.day >= first, VehicleDay.day <= day))).all()})
    src = (await db.execute(select(GpsSource).where(GpsSource.district_id == district_id))).scalars().first()
    from app.gps import objects
    tp = objects.templates_of(src) if src else {}
    wb = Workbook()
    wb.remove(wb.active)
    acc: dict[int, dict] = {}
    for d in days:
        rep = await report(db, district_id, d)
        ws = wb.create_sheet(d.strftime("%d.%m.%Y"))
        L = get_column_letter(NC)
        ws.merge_cells(f"A1:{L}1")
        ws["A1"] = f"{district_name} — техникалар кунлик ҳисоботи"
        ws.merge_cells(f"A2:{L}2")
        ws["A2"] = (f"{d:%d.%m.%Y} й.   ·   ҳар бир техника ўз сменаси бўйича (биринчи ҳаракатдан тўхтагунича)   ·   "
                    + ("ЯКУНИЙ" if rep["final"] else "ЯКУНЛАНМАГАН (кун давомида янгиланади)"))
        for a in ("A1", "A2"):
            ws[a].font, ws[a].alignment = Font(bold=True, size=13 if a == "A1" else 11), cen
        top = [("A3:A4", "№"), ("B3:C3", "Йўналишга бириктирилган"), ("D3:E3", "Йўналишга чиққан"), ("F3:F4", "МФЙ номи"),
               ("G3:H3", "Автокорхонадан йўналишга"), ("I3:M3", "Иш вақти \n(соат)"), ("N3:N4", "Газ заправкага кириш "),
               ("O3:O4", "Полигонга кириш "), ("P3:P4", "Умумий босиб ўтилган масофа (км)"), ("Q3:Q4", "Умумий Ёқилғи (Кб)"),
               ("R3:T3", "Битта қатнов учун сарфланган"), ("U3:V3", "Тўхтаб туриш меъёри бузилган\n(меъёр 10 дақ.)"),
               ("W3:X3", "Тезлик режими бузилган"), ("Y3:AA3", "Туриб қолган кунлар сони"), ("AB3:AB4", "Изох")]
        for rng, txt in top:
            ws.merge_cells(rng)
            ws[rng.split(":")[0]] = txt
        sub4 = {"B4": "Махсус техника давлат рақам белгиси", "C4": "Ҳайдовчи ф.и.ш.", "D4": "Махсус техника давлат рақам белгиси",
                "E4": "Ҳайдовчи ф.и.ш.", "G4": " Чиққан вақт", "H4": " Кирган вақт", "I4": "умумий", "J4": "тўхтаб туриш",
                "K4": "матор ишлаган холати", "L4": "ҳаракатдаги", "M4": "Холостой ход", "R4": "Вақт", "S4": "Масофа",
                "T4": "Ёқилғи", "U4": "сони", "V4": "давомийлиги", "W4": "сони", "X4": "энг катта тезлик (км/с)",
                "Y4": "тўхтаган\nсана", "Z4": "ҳозирги\nсана", "AA4": "кун"}
        for a, txt in sub4.items():
            ws[a] = txt
        for r in (3, 4):
            for c in range(1, NC + 1):
                cell = ws.cell(r, c)
                cell.font, cell.alignment, cell.border, cell.fill = Font(bold=True, size=9), cen, box, hdr
        for i, w in enumerate(WIDTHS, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "G5"
        r = 5
        idle_rows = [x for x in rep["rows"] if not x["went"]]
        work_rows = [x for x in rep["rows"] if x["went"]]
        for title, part, fill, color in ((f"Ишламаган техника — {len(idle_rows)} та", idle_rows, idl, "C00000"),
                                         (f"Ишлаган техника — {len(work_rows)} та", work_rows, PatternFill("solid", fgColor="E2EFDA"), "375623")):
            if not part:
                continue
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=NC)
            ws.cell(r, 1, title).font = Font(bold=True, color=color)
            ws.cell(r, 1).fill = fill
            r += 1
            for x in part:
                n = rep["rows"].index(x) + 1
                v = x["v"]
                ws.cell(r, 1, n)
                ws.cell(r, 2, x["plate"])
                ws.cell(r, 6, ", ".join(x["mahallas"]) or ("Юридик" if x["service"] == "legal" else None))
                ws.cell(r, 3, x["driver"])
                if x["went"]:
                    ws.cell(r, 2).fill = grn
                    ws.cell(r, 4, x["plate"]).fill = grn
                    ws.cell(r, 5, x["driver"])
                if x["has_gps"] is False:
                    ws.cell(r, 28, "GPS ўрнатилмаган").font = gry
                if x["went"] and x["has_gps"]:
                    sh = x["shift"] or {}
                    ws.cell(r, 7, sh.get("start"))
                    ws.cell(r, 8, sh.get("end"))
                    for c, k in ((9, "umumiy"), (10, "turish"), (11, "motor"), (12, "harakat"), (13, "xolostoy")):
                        ws.cell(r, c, _dur(v.get(k)))
                    O = int(round(v.get("poligon") or 0))
                    ws.cell(r, 14, int(round(v.get("gaz") or 0)))
                    ws.cell(r, 15, O)
                    P, Q, I = v.get("probeg") or 0, v.get("yoqilgi") or 0, v.get("umumiy") or 0
                    ws.cell(r, 16, round(P, 1))
                    ws.cell(r, 17, round(Q, 1))
                    ws.cell(r, 18, _dur(I / O) if O else 0)
                    ws.cell(r, 19, round(P / O, 1) if O else 0)
                    ws.cell(r, 20, round(Q / O, 1) if O else 0)
                    ws.cell(r, 21, int(round(v.get("toxtash_soni") or 0)))
                    ws.cell(r, 22, _dur(v.get("toxtash_vaqt") or 0))
                    ws.cell(r, 23, int(round(v.get("tezlik_soni") or 0)))
                    if v.get("maxv"):
                        ws.cell(r, 24, round(v["maxv"]))
                    a = acc.setdefault(x["vehicle_id"], {"nom": x["plate"], "days": 0, "maxv": 0})
                    a["days"] += 1
                    for k in ("probeg", "poligon", "gaz", "umumiy", "motor", "harakat", "xolostoy", "yoqilgi", "toxtash_soni",
                              "toxtash_vaqt", "tezlik_soni"):
                        a[k] = a.get(k, 0) + (v.get(k) or 0)
                    a["maxv"] = max(a["maxv"], v.get("maxv") or 0)
                elif x["idle"]:
                    it = x["idle"]
                    ws.cell(r, 25, it["since"].strftime("%d.%m.%Y") if it["since"] else "маълумот йўқ")
                    ws.cell(r, 26, d.strftime("%d.%m.%Y"))
                    if it["days"]:
                        ws.cell(r, 27, it["days"])
                    for c in (25, 26, 27):
                        ws.cell(r, c).fill = idl
                    acc.setdefault(x["vehicle_id"], {"nom": x["plate"], "days": 0, "maxv": 0})["idle"] = it["days"]
                for c in range(1, NC + 1):
                    cell = ws.cell(r, c)
                    cell.border = box
                    cell.alignment = left if c in (2, 3, 4, 5, 6, 28) else cen
                    if c in DUR_COLS:
                        cell.number_format = "[h]:mm:ss"
                    elif c in NUM1:
                        cell.number_format = "0.0"
                r += 1
        ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=NC)
        ws.cell(r + 1, 1, "Ҳар бир техника ўз сменаси оралиғида: биринчи ҳаракатдан — тўхтаган кунининг охиригача 1 км дан кўп "
                          "юрмаган тўхташгача. «(+1)» — эртаси куни. G–V — «" + (tp.get("texnika") or "мотосоат") + "», W–X — «"
                          + (tp.get("tezlik") or "тезлик") + "» ҳисоботидан. Y–AA — техника юрмаган кунларда.").font = gry
    ws = wb.create_sheet("Жами")
    hd = ["№", "Давлат рақами", "Чиққан кунлар", "Жами масофа (км)", "Полигонга кириш", "Газ заправкага кириш",
          "Иш вақти (умумий)", "Матор ишлаган", "Ҳаракатдаги", "Холостой ход", "Ёқилғи (Кб)", "Битта қатнов: вақт",
          "Битта қатнов: масофа (км)", "Битта қатнов: ёқилғи", "Тўхташ меъёри бузилган: сони", "Тўхташ: давомийлиги",
          "Тезлик бузилган: сони", "Энг катта тезлик (км/с)", "Туриб қолган кунлар (ой охирида)"]
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(hd))
    ws["A1"] = f"{district_name}: {OYLAR[day.month]} {day.year} — ҳар бир техника бўйича жами"
    ws["A1"].font, ws["A1"].alignment = Font(bold=True, size=13), cen
    for c, h in enumerate(hd, 1):
        cell = ws.cell(3, c, h)
        cell.font, cell.alignment, cell.border, cell.fill = Font(bold=True, size=9), cen, box, hdr
    for n, (_, s) in enumerate(sorted(acc.items(), key=lambda kv: kv[1]["nom"]), 4):
        O = s.get("poligon", 0)
        vals = [n - 3, s["nom"], s["days"], round(s.get("probeg", 0), 1), int(O), int(s.get("gaz", 0)), _dur(s.get("umumiy", 0)),
                _dur(s.get("motor", 0)), _dur(s.get("harakat", 0)), _dur(s.get("xolostoy", 0)), round(s.get("yoqilgi", 0), 1),
                _dur(s.get("umumiy", 0) / O) if O else 0, round(s.get("probeg", 0) / O, 1) if O else 0,
                round(s.get("yoqilgi", 0) / O, 1) if O else 0, int(s.get("toxtash_soni", 0)), _dur(s.get("toxtash_vaqt", 0)),
                int(s.get("tezlik_soni", 0)), round(s["maxv"]) or None, s.get("idle")]
        for c, val in enumerate(vals, 1):
            cell = ws.cell(n, c, val)
            cell.border, cell.alignment = box, (left if c == 2 else cen)
            if c in (7, 8, 9, 10, 12, 16):
                cell.number_format = "[h]:mm:ss"
            elif c in (4, 11, 13, 14):
                cell.number_format = "0.0"
    ws.freeze_panes = "C4"
    if not days:
        wb.move_sheet("Жами", 0)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
