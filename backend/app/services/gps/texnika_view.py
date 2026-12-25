"""Texnika kunlik hisoboti — o'qish va Excel (GPS PR-F). Natijani gps-worker yozadi (app/gps/texnika.py).

Turib qolgan kunlar (agent qoidasi): yurmagan kunda — to'xtagan sana = oxirgi yurgan kundan keyingi kun (qo'lda kiritilgan
sana ustun); GPS tarixida topilmagan bo'lsa — «maʼlumot yo'q». Kunlar soni to'xtagan sanadan shu kungacha (ikkalasi ham)."""
import io
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, invalid, not_found
from app.models import GpsSource, Mahalla, User, Vehicle, VehicleDay, VehicleEvent, VehicleIdle
from app.services.gps import cov_settings, passport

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


async def idle_since(db: AsyncSession, vids: list[int], day: date) -> dict[int, tuple[date | None, bool, bool]]:
    """{mashina: (to'xtagan sana, noma'lum, qo'lda)} — shu kunga nisbatan. Sana bor va «noma'lum» — kamida shu kundan beri
    (GPS tarixi shundan boshlanadi). Qo'lda kiritilgani kiritilgan kunidan oldingi yurishlardan ustun, o'sha kungi va keyingi yurish — undan ustun."""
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
        if r and r.manual_date and r.manual_date <= day and (lm is None or r.manual_date > lm or (r.manual_set is not None and lm < r.manual_set)):
            out[v] = (r.manual_date, False, True)
        elif lm:
            out[v] = (lm + timedelta(days=1), False, False)
        elif r and r.min_since and r.min_since <= day:
            out[v] = (r.min_since, True, False)
        else:
            out[v] = (None, True, False)
    return out


async def report(db: AsyncSession, district_id: int, day: date, user=None, *, places: bool = False) -> dict:
    """places — yurmagan mashinalarga joyi / signali (idle_view.places); user — firmani ko'ra olishini tekshirish uchun."""
    from app.services.gps import idle_view, transfers
    vehicles = await transfers.members(db, district_id, day)
    rows = {r.vehicle_id: r for r in (await db.execute(select(VehicleDay).where(VehicleDay.vehicle_id.in_([v.id for v in vehicles] or [-1]),
                                                                                VehicleDay.day == day))).scalars()}
    from app.models import District
    from app.services import schedule
    sched = {r.vehicle_id: r for r in await schedule.owner_rows(db, district_id, day)}  # hasharga berilgani ham
    away = {r.vehicle_id: r.district_id for r in sched.values() if r.hashar_id}
    hdist = dict((await db.execute(select(District.id, District.name).where(District.id.in_(list(away.values()) or [-1])))).all())
    mids = [i for r in sched.values() for i in r.mahalla_ids]
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(
        (Mahalla.district_id == district_id) | Mahalla.id.in_(mids or [-1])))).scalars()}
    from app.models import User
    drivers = {u.id: u.full_name for u in (await db.execute(select(User).where(
        User.id.in_([s.driver_id for s in sched.values() if s.driver_id] or [-1])))).scalars()}
    idle = await idle_since(db, [v.id for v in vehicles], day)
    from app.models import VehicleDayOff
    from app.services.gps import repairs
    broken = await repairs.active(db, district_id, day)
    offs = set((await db.execute(select(VehicleDayOff.vehicle_id).where(VehicleDayOff.district_id == district_id,
                                                                        VehicleDayOff.day == day))).scalars())

    def flag(vid: int, went: bool) -> str | None:
        """G2: GPS bo'yicha ishlagan, lekin grafikda holati yo'q — «unplanned» (qizil «!»); nosoz / «Chiqmaydi» bo'lib yurgan —
        «repair_went» / «off_went» (to'q sariq «!»)."""
        if not went or vid in sched:
            return None
        return "repair_went" if vid in broken else "off_went" if vid in offs else "unplanned"

    def stopped(vid: int) -> dict:
        since, unknown, manual = idle[vid]
        return {"since": since, "days": (day - since).days + 1 if since else None, "unknown": unknown, "manual": manual}
    out, segs = [], []
    for v in vehicles:
        r, s = rows.get(v.id), sched.get(v.id)
        vals = json.loads(r.report) if r else {}
        went = bool(r and r.went)
        if r is None and v.no_gps:  # GPS o'rnatilmagan (agent gps_siz): worker hisoblamagan kunlar ham — grafik / svodka bo'yicha
            out.append({"vehicle_id": v.id, "plate": v.plate, "model": v.model, "computed": True, "went": s is not None,
                        "has_gps": False, "error": None,
                        "driver": drivers.get(s.driver_id) if s and s.driver_id else (s.driver_text if s else None),
                        "mahallas": [names[i] for i in s.mahalla_ids if i in names] if s else [],
                        "service": s.service if s else None, "task": s.task if s else None,
                        "shift": None, "shift_ts": (None, None, False), "v": {}, "trip": None, "idle": None if s else stopped(v.id),
                        "repair": v.id in broken, "flag": None, "hashar": hdist.get(away[v.id]) if v.id in away else None})
            continue
        it = None
        if r is not None and not went:
            it = stopped(v.id)
        out.append({"vehicle_id": v.id, "plate": v.plate, "model": v.model, "computed": r is not None, "went": went,
                    "has_gps": bool(r.has_gps) if r else None, "error": r.error if r else None,
                    "driver": drivers.get(s.driver_id) if s and s.driver_id else None,
                    "mahallas": [names[i] for i in s.mahalla_ids if i in names] if s else [],
                    "service": s.service if s else None, "task": s.task if s else None,
                    "shift": {"start": _clock(r.shift_start, day), "end": None if r.shift_open else _clock(r.shift_end, day),
                              "open": r.shift_open} if r and r.shift_start else None,
                    "shift_ts": (_epoch(r.shift_start), _epoch(r.shift_end), r.shift_open) if r and r.shift_start else (None, None, False),
                    "v": vals, "trip": _trip(vals) if went else None, "idle": it,
                    "repair": v.id in broken, "flag": flag(v.id, went), "hashar": hdist.get(away[v.id]) if v.id in away else None})
        if r and r.shift_start:
            segs.append({"vehicle_id": v.id, "plate": v.plate, "segs": json.loads(r.timeline or "[]")})
    if places:
        ids = {x["vehicle_id"] for x in out if x["idle"]}
        pl = await idle_view.places(db, [v for v in vehicles if v.id in ids], day, user)
        for x in out:
            x["place"] = pl.get(x["vehicle_id"])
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
                    "stop10": int(S("toxtash_soni")), "stop10_s": int(S("toxtash_vaqt")), "speed": int(S("tezlik_soni")),
                    "bands": [sum((x["v"].get("tezlik_oraliq") or [0, 0, 0])[i] for x in went) for i in range(3)]}}


async def set_idle(db: AsyncSession, user: User, district_id: int, vehicle_id: int, manual: date | None) -> None:
    """Dispetcher tugmasi. GPS rahbari / admin kiritgan sanani dispetcher o'zgartirmaydi; har o'zgarish mashina tarixiga yoziladi."""
    v = await db.get(Vehicle, vehicle_id)
    if not v or v.district_id != district_id:
        raise not_found("vehicle")
    if manual and manual > datetime.now(TZ).date():
        raise invalid("bad_date", "Sana kelajakda bo'lishi mumkin emas")
    rec = await db.get(VehicleIdle, vehicle_id)
    if rec is None:
        rec = VehicleIdle(vehicle_id=vehicle_id)
        db.add(rec)
    if rec.manual_by_id and not passport.sees_firm(user) and passport.sees_firm(await db.get(User, rec.manual_by_id)):
        raise AppError(403, "idle_head_only", "To'xtagan sanani GPS rahbari kiritgan — uni faqat rahbar o'zgartiradi")
    if manual != rec.manual_date:
        db.add(VehicleEvent(vehicle_id=vehicle_id, actor_id=user.id, action="idle",
                            summary=f"To'xtagan sana kiritildi: {manual:%d.%m.%Y}" if manual else "Qo'lda kiritilgan to'xtagan sana olib tashlandi"))
    rec.manual_date, rec.manual_set = manual, datetime.now(TZ).date() if manual else None
    rec.manual_by_id = user.id if manual else None
    if manual is None and not v.no_gps:  # GPS'siz mashinaning joyi faqat shu yozuvda
        rec.manual_place = None
    await db.commit()


# ---------------------------------------------------------------- Excel — agent formatida (texnika_hisobot.py, e2e3f9b):
# har kun — A–AD varag'i (har tuman alohida blok: ishlamagan → ishlagan → «Жами»), oxirida 21 ustunli «Жами» (oylik).
NC = 30  # A..AD
WIDTHS = [4, 15, 18, 15, 22, 26, 9, 9, 9, 9, 9, 9, 9, 9, 9, 10, 10, 9, 8, 8, 7, 10, 7, 7, 7, 7, 11, 11, 6, 22]
DUR_COLS = {9, 10, 11, 12, 13, 18, 22}
NUM1 = {16, 17, 19, 20}
JAMI_HD = ["№", "Давлат рақами", "Чиққан кунлар", "Жами масофа (км)", "Полигонга кириш", "Газ заправкага кириш",
           "Иш вақти (умумий)", "Матор ишлаган", "Ҳаракатдаги", "Холостой ход", "Ёқилғи (Кб)",
           "Битта қатнов: вақт", "Битта қатнов: масофа (км)", "Битта қатнов: ёқилғи",
           "Тўхташ меъёри бузилган: сони", "Тўхташ: давомийлиги", "Тезлик бузилган: сони",
           "Тезлик 65–75 км/соат: сони", "Тезлик 76–90 км/соат: сони", "Тезлик 91+ км/соат: сони",
           "Туриб қолган кунлар (ой охирида)"]
SUM_KEYS = ("probeg", "poligon", "gaz", "umumiy", "motor", "harakat", "xolostoy", "yoqilgi", "toxtash_soni", "toxtash_vaqt", "tezlik_soni")


def _dur(s):
    """Vaqt (soniya) → Excel kun ulushi. 1 daqiqadan kam vaqt umuman ko'rsatilmaydi."""
    return None if s is None or s < 60 else s / 86400


def _place_text(p: dict, no_gps: bool) -> str:
    area = ", ".join(x for x in (p["mahalla"], p["district"]) if x) or (f"{p['lat']:.5f}, {p['lng']:.5f}" if p["lat"] is not None else "")
    return "; ".join(x for x in ("GPS ўрнатилмаган" if no_gps else f"GPS сигнали йўқ — {p['no_signal']} кун" if p["no_signal"] else "", p["note"] or "", area) if x)


def _hms(ts, day: date) -> str | None:
    """Epoch → «HH:MM:SS», keyingi kun bo'lsa « (+1)»."""
    if not ts:
        return None
    d = datetime.fromtimestamp(ts, TZ)
    k = (d.date() - day).days
    return d.strftime("%H:%M:%S") + (f" (+{k})" if k > 0 else "")


def _epoch(dt: datetime | None) -> int | None:
    return int(dt.replace(tzinfo=timezone.utc).timestamp()) if dt else None


async def org_title(db: AsyncSession, district_ids: list[int]) -> str:
    """Sarlavhadagi kompaniya nomi (agentda «BIO TEX EKO») — tuman viloyatining xizmat ko'rsatuvchisi."""
    from app.models import District, Provider
    d = await db.get(District, district_ids[0]) if district_ids else None
    p = (await db.execute(select(Provider).where(Provider.region_id == d.region_id))).scalars().first() if d else None
    return (p.name if p else "CSW").upper()


async def export_month(db: AsyncSession, districts: list[tuple[int, str]], day: date, org: str | None = None) -> bytes:
    """Oylik fayl: tanlangan kun oyining 1-kunidan shu kungacha. districts — [(id, nom)]; bitta bo'lsa — tuman fayli."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style="thin", color="808080")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    grn, hdr, tum, idl = (PatternFill("solid", fgColor=c) for c in ("92D050", "DDEBF7", "F2F2F2", "FCE4D6"))
    gry = Font(color="808080", italic=True)
    cen = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    org = org or await org_title(db, [d for d, _ in districts])
    updated = datetime.now(TZ).strftime("%d.%m.%Y %H:%M")
    first = day.replace(day=1)
    ids = [d for d, _ in districts]
    days = sorted({d for (d,) in (await db.execute(select(VehicleDay.day).where(
        VehicleDay.district_id.in_(ids or [-1]), VehicleDay.day >= first, VehicleDay.day <= day))).all()}) or [day]  # GPS hisobi yo'q tuman — GPS'siz mashinalar bilan bitta varaq
    tp = {}
    if len(districts) == 1:
        src = (await db.execute(select(GpsSource).where(GpsSource.district_id == ids[0]))).scalars().first()
        from app.gps import objects
        tp = objects.templates_of(src) if src else {}
    wb = Workbook()
    wb.remove(wb.active)
    reps: dict[date, list[tuple[str, dict]]] = {}
    for d in days:
        reps[d] = [(name, await report(db, did, d, places=True)) for did, name in districts]

    def style(ws, r, fill=None, bold=False):
        for c in range(1, NC + 1):
            cell = ws.cell(r, c)
            cell.border = box
            cell.alignment = left if c in (2, 3, 4, 5, 6, NC) and not bold else cen
            if fill is not None:
                cell.fill = fill
            if bold:
                cell.font = Font(bold=True)
            if c in DUR_COLS:
                cell.number_format = "[h]:mm:ss"
            elif c in NUM1:
                cell.number_format = "0.0"

    for d in reversed(days):
        ws = wb.create_sheet(d.strftime("%d.%m.%Y"))
        L = get_column_letter(NC)
        fin = all(rep["final"] for _, rep in reps[d])
        ws.merge_cells(f"A1:{L}1")
        ws["A1"] = f"{org} — техникалар кунлик ҳисоботи   ·   Охирги янгиланиш: {updated}"
        ws.merge_cells(f"A2:{L}2")
        ws["A2"] = (f"{d:%d.%m.%Y} й.   ·   ҳар бир техника ўз сменаси бўйича (биринчи ҳаракатдан тўхтагунича)   ·   "
                    + ("ЯКУНИЙ" if fin else "ЯКУНЛАНМАГАН (кун давомида янгиланади)"))
        for a, sz in (("A1", 13), ("A2", 11)):
            ws[a].font, ws[a].alignment = Font(bold=True, size=sz), cen
        top = [("A3:A4", "№"), ("B3:C3", "Йўналишга бириктирилган"), ("D3:E3", "Йўналишга чиққан"), ("F3:F4", "МФЙ номи"),
               ("G3:H3", "Автокорхонадан йўналишга"), ("I3:M3", "Иш вақти \n(соат)"), ("N3:N4", "Газ заправкага кириш "),
               ("O3:O4", "Полигонга кириш "), ("P3:P4", "Умумий босиб ўтилган масофа (км)"), ("Q3:Q4", "Умумий Ёқилғи (Кб)"),
               ("R3:T3", "Битта қатнов учун сарфланган"), ("U3:V3", "Тўхтаб туриш меъёри бузилган\n(меъёр 10 дақ.)"),
               ("W3:Z3", "Тезлик режими бузилган (км/соат)"), ("AA3:AC3", "Туриб қолган кунлар сони"), ("AD3:AD4", "Изох")]
        for rng, txt in top:
            ws.merge_cells(rng)
            ws[rng.split(":")[0]] = txt
        sub4 = {"B4": "Махсус техника давлат рақам белгиси", "C4": "Ҳайдовчи ф.и.ш.", "D4": "Махсус техника давлат рақам белгиси",
                "E4": "Ҳайдовчи ф.и.ш.", "G4": " Чиққан вақт", "H4": " Кирган вақт", "I4": "умумий", "J4": "тўхтаб туриш",
                "K4": "матор ишлаган холати", "L4": "ҳаракатдаги", "M4": "Холостой ход", "R4": "Вақт", "S4": "Масофа",
                "T4": "Ёқилғи", "U4": "сони", "V4": "давомийлиги", "W4": "жами\nсони", "X4": "65–75", "Y4": "76–90", "Z4": "91+",
                "AA4": "тўхтаган\nсана", "AB4": "ҳозирги\nсана", "AC4": "кун"}
        for a, txt in sub4.items():
            ws[a] = txt
        for r in (3, 4):
            for c in range(1, NC + 1):
                cell = ws.cell(r, c)
                cell.font, cell.alignment, cell.border, cell.fill = Font(bold=True, size=9), cen, box, hdr
        ws.row_dimensions[3].height, ws.row_dimensions[4].height = 40, 44
        for i, w in enumerate(WIDTHS, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "G5"
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        r = 5
        for name, rep in reps[d]:
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=NC)
            ws.cell(r, 1, name).font = Font(bold=True)
            ws.cell(r, 1).fill, ws.cell(r, 1).alignment = tum, left
            r += 1
            idle_rows = [x for x in rep["rows"] if not x["went"]]  # report() tartibi: eng uzoq turgani (noma'lumlar) birinchi
            work_rows = [x for x in rep["rows"] if x["went"]]
            if idle_rows:
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=NC)
                ws.cell(r, 1, f"Ишламаган техника — {len(idle_rows)} та").font = Font(bold=True, color="C00000")
                ws.cell(r, 1).fill = idl
                r += 1
            for n, x in enumerate(idle_rows + work_rows, 1):
                if idle_rows and n == len(idle_rows) + 1:
                    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=NC)
                    ws.cell(r, 1, f"Ишлаган техника — {len(work_rows)} та").font = Font(bold=True, color="375623")
                    ws.cell(r, 1).fill = PatternFill("solid", fgColor="E2EFDA")
                    r += 1
                v = x["v"]
                ws.cell(r, 1, n)
                ws.cell(r, 2, x["plate"])
                if x["went"]:
                    ws.cell(r, 2).fill = grn
                    ws.cell(r, 4, x["plate"]).fill = grn
                ws.cell(r, 5, x["driver"])
                ws.cell(r, 6, ", ".join(x["mahallas"]) or ("Юридик" if x["service"] == "legal" else None))
                if x["has_gps"] is False:
                    ws.cell(r, NC, "GPS ўрнатилмаган").font = gry
                if x["went"] and x["has_gps"]:
                    sh = x["shift_ts"]
                    ws.cell(r, 7, _hms(v.get("boshi") or sh[0], d))
                    ws.cell(r, 8, None if sh[2] else _hms(v.get("oxiri") or sh[1], d))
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
                    for i, k in enumerate(v.get("tezlik_oraliq") or []):
                        ws.cell(r, 24 + i, k)
                elif x["idle"]:
                    it = x["idle"]
                    ws.cell(r, 27, it["since"].strftime("%d.%m.%Y") if it["since"] else "маълумот йўқ")
                    ws.cell(r, 28, d.strftime("%d.%m.%Y"))
                    if it["days"]:
                        ws.cell(r, 29, f"≥ {it['days']}" if it["unknown"] else it["days"])
                    if x.get("place"):
                        ws.cell(r, NC, _place_text(x["place"], x["has_gps"] is False)).font = gry
                    for c in (27, 28, 29):
                        ws.cell(r, c).fill = idl
                style(ws, r)
                r += 1
            ok = [x["v"] for x in work_rows if x["has_gps"]]
            S = lambda k: sum((v.get(k) or 0) for v in ok)  # noqa: E731
            ws.cell(r, 2, "Жами")
            ws.cell(r, 4, len(work_rows))
            for c, k in ((9, "umumiy"), (10, "turish"), (11, "motor"), (12, "harakat"), (13, "xolostoy"), (22, "toxtash_vaqt")):
                ws.cell(r, c, _dur(S(k)))
            for c, k in ((14, "gaz"), (15, "poligon"), (21, "toxtash_soni"), (23, "tezlik_soni")):
                ws.cell(r, c, int(round(S(k))))
            ws.cell(r, 16, round(S("probeg"), 1))
            ws.cell(r, 17, round(S("yoqilgi"), 1))
            for i in range(3):
                ws.cell(r, 24 + i, sum((v.get("tezlik_oraliq") or [0, 0, 0])[i] for v in ok))
            ws.cell(r, 29, len(idle_rows))
            style(ws, r, tum, bold=True)
            r += 1
        ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=NC)
        ws.row_dimensions[r + 1].height = 30
        ws.cell(r + 1, 1).alignment = left
        ws.cell(r + 1, 1, "Ҳар бир техника ўз сменаси оралиғида: биринчи ҳаракатдан — тўхтаган кунининг охиригача 1 км дан кўп "
                          "юрмаган тўхташгача. «(+1)» — эртаси куни. G–V — «" + (tp.get("texnika") or "мотосоат") + "», W–Z — «"
                          + (tp.get("tezlik") or "тезлик") + "» ҳисоботидан (X–Z — ҳар бир бузилиш энг катта тезлиги бўйича: "
                          "65–75, 76–90, 91+ км/соат). AA–AC — техника юрмаган кунларда (1 км дан кам).").font = gry
    # «Жами» — oylik, har tuman bloki
    ws = wb.create_sheet("Жами")
    L = get_column_letter(len(JAMI_HD))
    ws.merge_cells(f"A1:{L}1")
    ws["A1"] = f"{OYLAR[day.month]} {day.year} — ҳар бир техника бўйича жами   ·   Охирги янгиланиш: {updated}"
    ws["A1"].font, ws["A1"].alignment = Font(bold=True, size=13), cen
    for c, h in enumerate(JAMI_HD, 1):
        cell = ws.cell(3, c, h)
        cell.font, cell.alignment, cell.border, cell.fill = Font(bold=True, size=9), cen, box, hdr
    ws.row_dimensions[3].height = 48
    r = 4
    for k, (did, name) in enumerate(districts):
        if days and not any(rep["rows"] for _, rep in [reps[x][k] for x in days]):
            continue
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(JAMI_HD))
        ws.cell(r, 1, name).font = Font(bold=True)
        ws.cell(r, 1).fill = tum
        r += 1
        acc: dict[int, dict] = {}
        last: dict[int, object] = {}
        for d in days:
            for x in reps[d][k][1]["rows"]:
                s = acc.setdefault(x["vehicle_id"], {"nom": x["plate"], "days": 0, "oraliq": [0, 0, 0]})
                ok = x["went"] and x["has_gps"]
                s["days"] += 1 if x["went"] else 0
                v = x["v"] if ok else {}
                for key in SUM_KEYS:
                    s[key] = s.get(key, 0) + (v.get(key) or 0)
                for i, n in enumerate(v.get("tezlik_oraliq") or []):
                    s["oraliq"][i] += n
                if d == days[-1]:
                    last[x["vehicle_id"]] = 0 if x["went"] else (f"≥ {x['idle']['days']}" if x["idle"]["unknown"] else x["idle"]["days"]) if x["idle"] and x["idle"]["days"] else "маълумот йўқ"
        here = {x["vehicle_id"] for x in reps[days[-1]][k][1]["rows"]} if days else set()  # oxirgi kunda yo'g'i — ko'chirilgan: pastda
        order = [i for i in acc if i in here] + [i for i in acc if i not in here]
        for n, (vid, s) in enumerate(((i, acc[i]) for i in order), 1):
            if vid not in here and (n == 1 or order[n - 2] in here):
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(JAMI_HD))
                ws.cell(r, 1, f"Бошқа туманга кўчирилган — {len(acc) - len(here & set(acc))} та").font = Font(bold=True)
                ws.cell(r, 1).fill = tum
                r += 1
            O = s.get("poligon", 0)
            vals = [n, s["nom"], s["days"], round(s.get("probeg", 0), 1), int(O), int(s.get("gaz", 0)),
                    _dur(s.get("umumiy", 0)), _dur(s.get("motor", 0)), _dur(s.get("harakat", 0)), _dur(s.get("xolostoy", 0)),
                    round(s.get("yoqilgi", 0), 1),
                    _dur(s.get("umumiy", 0) / O) if O else 0, round(s.get("probeg", 0) / O, 1) if O else 0,
                    round(s.get("yoqilgi", 0) / O, 1) if O else 0,
                    int(s.get("toxtash_soni", 0)), _dur(s.get("toxtash_vaqt", 0)), int(s.get("tezlik_soni", 0)),
                    *s["oraliq"], last.get(vid)]
            for c, val in enumerate(vals, 1):
                cell = ws.cell(r, c, val)
                cell.border, cell.alignment = box, (left if c == 2 else cen)
                if c in (7, 8, 9, 10, 12, 16):
                    cell.number_format = "[h]:mm:ss"
                elif c in (4, 11, 13, 14):
                    cell.number_format = "0.0"
            r += 1
    for i, w in enumerate([4, 18, 9, 11, 10, 10, 12, 12, 12, 11, 10, 11, 11, 11, 11, 12, 11, 11, 11, 11, 12], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "C4"
    if not days:
        wb.move_sheet("Жами", 0)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
