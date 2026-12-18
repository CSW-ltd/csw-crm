"""«Mening mashinalarim» — yillik hisob (5-bosqich, qaror 2026-12-16).

- Hisob `gps_coverage.year_from` oyidan boshlanadi (standart 2027-01); undan oldingi oylar ko'rsatilmaydi.
- Worker har texnika hisobidan keyin shu oyni `vehicle_months`ga qayta yig'adi (`refresh`), ishga tushganda barcha oylarni tekshiradi (`fill`).
- Ustunlar — agent «Жами» varag'i (stats_tex.JAMI). Hisob mashina bilan yuradi: firmasi almashsa — yil boshidan jami yangisida;
  boshqa tumanga ko'chirilsa (2026-12-18, `vehicle_transfers`) — ko'chirish kunigacha eski tumanda, keyin yangisida (oylar tuman bo'yicha).
- Firma — GPS rol rahbari va adminga; boshqalarga yuborilmaydi."""
import io
import json
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid
from app.db.base import utcnow
from app.models import District, Region, User, Vehicle, VehicleDay, VehicleFirm, VehicleMonth, VehiclePassport
from app.services import access, schedule, stats_tex
from app.services.gps import cov_settings
from app.services.gps import passport as pp


def _next(m: date) -> date:
    return (m + timedelta(days=32)).replace(day=1)


# ---------------- yig'ish (worker) ----------------
async def refresh(db: AsyncSession, vehicle_ids: list[int], month: date) -> None:
    """Shu oyni vehicle_days'dan qayta yig'adi (commit chaqiruvchida)."""
    month = month.replace(day=1)
    per: dict[tuple[int, int], list[VehicleDay]] = defaultdict(list)  # (mashina, tuman) — kunlik yozuvning o'z tumani
    for r in (await db.execute(select(VehicleDay).where(VehicleDay.vehicle_id.in_(vehicle_ids or [-1]), VehicleDay.day >= month,
                                                        VehicleDay.day < _next(month)))).scalars():
        per[(r.vehicle_id, r.district_id)].append(r)
    old = {(m.vehicle_id, m.district_id): m for m in (await db.execute(select(VehicleMonth).where(
        VehicleMonth.vehicle_id.in_(vehicle_ids or [-1]), VehicleMonth.month == month))).scalars()}
    for (vid, did), rows in per.items():
        m = old.pop((vid, did), None)
        if m is None:
            m = VehicleMonth(vehicle_id=vid, month=month, district_id=did)
            db.add(m)
        m.data = json.dumps(stats_tex.raw_sums(rows), separators=(",", ":"))
        m.last_day, m.updated_at = max(r.day for r in rows), utcnow()
    for m in old.values():
        await db.delete(m)


async def fill(db: AsyncSession) -> int:
    """Hisob boshidan beri barcha oylar (worker ishga tushganda, boshlanish oyi o'zgarganda) — oyma-oy commit."""
    first = start_of(await cov_settings.get(db))
    months: dict[date, set[int]] = defaultdict(set)
    for day, vid in (await db.execute(select(VehicleDay.day, VehicleDay.vehicle_id).where(VehicleDay.day >= first))).all():
        months[day.replace(day=1)].add(vid)
    for m, ids in sorted(months.items()):
        await refresh(db, sorted(ids), m)
        await db.commit()
    return len(months)


# ---------------- o'qish ----------------
def start_of(st: dict) -> date:
    y, m = st["year_from"].split("-")
    return date(int(y), int(m), 1)


async def _window(db: AsyncSession, year: int | None) -> dict:
    """Tanlangan yil oynasi: [d0, d1). Hisob hali boshlanmagan bo'lsa — started=False, oyna bo'sh."""
    first, today = start_of(await cov_settings.get(db)), schedule.today()
    years = list(range(first.year, max(today.year, first.year) + 1))
    year = year or years[-1]
    if year not in years:
        raise invalid("bad_year", "Bu yil bo'yicha hisob yo'q")
    d0 = max(date(year, 1, 1), first)
    d1 = max(d0, min(date(year + 1, 1, 1), today + timedelta(days=1)))
    return {"year": year, "years": years, "from": d0, "to": max(d0, d1 - timedelta(days=1)), "d1": d1, "started": today >= d0}


async def _months(db: AsyncSession, ids: list[int], w: dict, districts: list[int] | None = None) -> dict[tuple[int, int], dict[date, VehicleMonth]]:
    """(mashina, tuman) → {oy: yozuv}; districts — faqat shu tumanlardagi oylar."""
    q = select(VehicleMonth).where(VehicleMonth.vehicle_id.in_(ids or [-1]), VehicleMonth.month >= w["from"], VehicleMonth.month < w["d1"])
    if districts is not None:
        q = q.where(VehicleMonth.district_id.in_(districts or [-1]))
    out: dict[tuple[int, int], dict[date, VehicleMonth]] = defaultdict(dict)
    for m in (await db.execute(q)).scalars():
        out[(m.vehicle_id, m.district_id)][m.month] = m
    return out


async def _stuck(db: AsyncSession, ids: list[int], w: dict) -> dict[int, int | None]:
    rows = list((await db.execute(select(VehicleDay).where(VehicleDay.vehicle_id.in_(ids or [-1]), VehicleDay.day >= w["d1"] - timedelta(days=3),
                                                           VehicleDay.day >= w["from"], VehicleDay.day < w["d1"]))).scalars())
    return await stats_tex._stuck(db, rows)


def _values(months: dict[date, VehicleMonth]) -> dict:
    s = stats_tex.derive(stats_tex.merge([json.loads(m.data) for m in months.values()]))
    return {k: s.get(k) for k in stats_tex.JAMI if k != "stuck"}


async def listing(db: AsyncSession, user: User, *, year: int | None = None, district_id: int | None = None) -> dict:
    from app.services.gps.vehicles_view import ROLES
    if user.role not in ROLES:
        raise forbidden("Mashinalar ro'yxati sizga ochiq emas")
    if district_id is not None:
        access.check_scope(user, district_id)
    scope, w = access.scope(user), await _window(db, year)
    dists = {d.id: d for d in (await db.execute(select(District).where(District.is_active.is_(True)))).scalars() if scope is None or d.id in scope}
    regions = dict((await db.execute(select(Region.id, Region.name))).all())
    want = [district_id] if district_id is not None else list(dists)
    moved = select(VehicleMonth.vehicle_id).where(VehicleMonth.district_id.in_(want or [-1]), VehicleMonth.month >= w["from"],
                                                  VehicleMonth.month < w["d1"])  # boshqa tumanga ko'chirilgan — o'z oylari bilan
    vs = list((await db.execute(select(Vehicle).where(or_(Vehicle.district_id.in_(want or [-1]), Vehicle.id.in_(moved)))
                                .order_by(Vehicle.plate))).scalars())
    ids = [v.id for v in vs]
    months, stuck = await _months(db, ids, w, want), await _stuck(db, ids, w)
    byid = {v.id: v for v in vs}
    pairs = sorted({k for k in months} | {(v.id, v.district_id) for v in vs if v.district_id in want},
                   key=lambda k: (byid[k[0]].plate, k[1] != byid[k[0]].district_id, k[1]))
    pas = {p.vehicle_id: p for p in (await db.execute(select(VehiclePassport).where(VehiclePassport.vehicle_id.in_(ids or [-1])))).scalars()}
    see = pp.sees_firm(user)
    hidden = () if pp.sees_price(user) else ("price", "price_on")
    of = len(pp.FIELDS) - len(hidden)
    items = []
    for vid, did in pairs:
        v, ms = byid[vid], months.get((vid, did), {})
        here = did == v.district_id  # mashina hozir shu tumanda; aks holda — ko'chirilgunicha bo'lgan oylari
        if not ms and (not here or not v.is_active):
            continue
        d = dists.get(did)
        items.append({"id": v.id, "key": f"{v.id}-{did}", "plate": v.plate, "model": v.model, "gps_name": v.gps_name,
                      "is_active": v.is_active and here, "moved": not here, "district_id": did, "district": d.name if d else None,
                      "passport": of - sum(k not in hidden for k in pp.missing(pas.get(v.id))), "passport_of": of,
                      "values": _values(ms) | {"stuck": stuck.get(v.id) if here else None}} | ({"firm_id": v.firm_id} if see else {}))
    upd = max((m.updated_at for ms in months.values() for m in ms.values()), default=None)
    out = {**{k: w[k] for k in ("year", "years", "from", "to", "started")}, "updated_at": upd, "items": items, "columns": list(stats_tex.JAMI),
           "districts": sorted(({"id": d.id, "name": d.name, "region": regions.get(d.region_id)} for d in dists.values()), key=lambda x: x["name"])}
    if see:
        out["firms"] = [{"id": i, "name": n} for i, n in (await db.execute(select(VehicleFirm.id, VehicleFirm.name).order_by(VehicleFirm.name))).all()]
    return out


async def vehicle(db: AsyncSession, vehicle_id: int, year: int | None = None) -> dict:
    """Bento karta: yil boshidan jami va oylar bo'yicha masofa (ruxsat — chaqiruvchida)."""
    w = await _window(db, year)
    ms: dict[date, VehicleMonth] = {}
    by_month: dict[date, list] = defaultdict(list)
    for (_, _), part in (await _months(db, [vehicle_id], w)).items():  # barcha tumanlar — kartada mashinaning yili to'liq
        for mo, x in part.items():
            by_month[mo].append(x)
    for mo, xs in by_month.items():
        ms[mo] = xs[0] if len(xs) == 1 else VehicleMonth(vehicle_id=vehicle_id, month=mo, district_id=xs[0].district_id, last_day=max(x.last_day for x in xs),
                                                         data=json.dumps(stats_tex.merge([json.loads(x.data) for x in xs]), separators=(",", ":")))
    km = {m: round(json.loads(x.data).get("probeg") or 0, 1) for m, x in ms.items()}
    return {**{k: w[k] for k in ("year", "from", "to", "started")}, "values": _values(ms) | {"stuck": (await _stuck(db, [vehicle_id], w)).get(vehicle_id)},
            "km_months": [km.get(date(w["year"], i, 1)) for i in range(1, 13)]}


def _totals(rows: list[dict]) -> dict:
    """«Жами»: qatnov ko'rsatkichlari — umumiydan poligonga bo'lib; turib qolgan — mashinalar soni."""
    t = {k: sum(r["values"].get(k) or 0 for r in rows) for k in stats_tex.JAMI}
    o = t["poligon"]
    return t | {"trip_time": t["t_total"] / o if o else None, "trip_km": round(t["km"] / o, 1) if o else None,
                "trip_fuel": round(t["fuel"] / o, 1) if o else None, "stuck": sum(1 for r in rows if (r["values"].get("stuck") or 0) > 0)}


async def export(db: AsyncSession, user: User, *, year: int | None = None, district_id: int | None = None) -> tuple[bytes, int]:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from app.services.stats_topics_export import DUR, KPI, _cell
    x = await listing(db, user, year=year, district_id=district_id)
    firms = {f["id"]: f["name"] for f in x.get("firms", [])}
    head = ["№"] + (["Фирма"] if "firms" in x else []) + ["Туман", "Давлат рақами"] + [KPI[k] for k in stats_tex.JAMI[:-1]] + ["Туриб қолган кунлар"]
    base = len(head) - len(stats_tex.JAMI)
    wb = Workbook()
    ws = wb.active
    ws.title = str(x["year"])
    ws.append([f"{x['from']:%d.%m.%Y} – {x['to']:%d.%m.%Y}"])
    ws.append(head)
    rows = sorted(x["items"], key=lambda r: (firms.get(r.get("firm_id"), "￿"), r["district"] or "", r["plate"])) if firms else x["items"]
    for i, r in enumerate(rows, 1):
        ws.append([i] + ([firms.get(r["firm_id"], "—")] if "firms" in x else []) + [r["district"], r["plate"]] + [_cell(k, r["values"].get(k)) for k in stats_tex.JAMI])
    t = _totals(rows)
    ws.append([None] * (base - 1) + ["Жами"] + [_cell(k, t[k]) for k in stats_tex.JAMI])
    for row in (2, ws.max_row):
        for c in ws[row]:
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="DDEBF7")
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center" if row == 2 else None)
    for i, k in enumerate(stats_tex.JAMI, base + 1):
        for r in range(3, ws.max_row + 1):
            ws.cell(r, i).number_format = "[h]:mm:ss" if k in DUR else "0.0" if k in ("km", "fuel", "trip_km", "trip_fuel") else "0"
    for i in range(1, len(head) + 1):
        ws.column_dimensions[get_column_letter(i)].width = 6 if i == 1 else 26 if i < base else 16
    ws.freeze_panes = ws.cell(3, base + 1)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), x["year"]
