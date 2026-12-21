"""Oylik ogohlantirishlar hisoboti (qaror 2026-12-16) — admin va GPS rol rahbari.

Tuman kesimi: jami, turlari, ko'rilgan / ko'rilmagan, o'rtacha javob vaqti (ogohlantirish yozilgandan «Ko'rdim»gacha).
Manager kesimi: doirasidagi tumanlar ogohlantirishlari va shulardan o'zi ko'rganlari. Izohlar — ro'yxatda va Excel'da."""
import io
from collections import defaultdict
from datetime import date, datetime, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.models import District, GpsAlert, Region, User
from app.models.enums import Role
from app.services import access
from app.services.gps import alerts_view
from app.services.normalize import key as search_key

KINDS = tuple(alerts_view.ORDER)
KIND_UZ = {"no_entry": "Texnika kirmagan", "cov_same": "Qamrov o'zgarmagan", "out_long": "Hududdan tashqarida", "no_gps": "GPS signali yo'q",
           "gps_missing": "GPS'da topilmadi", "sv_missing": "Svodka: topilmadi", "sv_letters": "Svodka: harflar",
           "zone_error": "SmartGPS: geozona yozilmadi", "zone_drift": "SmartGPS: geozona o'zgargan"}
SORTS = ("day", "district", "kind", "vehicles", "places", "minutes_to_ack", "by", "note")


def _span(month: str) -> tuple[date, date]:
    d0 = date(int(month[:4]), int(month[5:7]), 1)
    return d0, (d0 + timedelta(days=32)).replace(day=1)


def _wait(a: GpsAlert) -> int | None:
    """Javob vaqti, daqiqa. Eski yozuvda yaratilgan vaqt yo'q — hodisa boshidan."""
    if a.acked_at is None:
        return None
    return max(0, round((a.acked_at - (a.created_at or a.started_at)).total_seconds() / 60))


def _avg(xs: list[int]) -> int | None:
    return round(sum(xs) / len(xs)) if xs else None


async def _rows(db: AsyncSession, user: User, month: str, district_id: int | None = None) -> list[GpsAlert]:
    d0, d1 = _span(month)
    q = select(GpsAlert).where(GpsAlert.day >= d0, GpsAlert.day < d1)
    s = access.scope(user)
    if s is not None:
        q = q.where(GpsAlert.district_id.in_(s))
    if district_id is not None:
        q = q.where(GpsAlert.district_id == district_id)
    return list((await db.execute(q.order_by(GpsAlert.day.desc(), GpsAlert.started_at.desc(), GpsAlert.id.desc()))).scalars())


async def report(db: AsyncSession, user: User, month: str) -> dict:
    rows = await _rows(db, user, month)
    dists = {d.id: d for d in (await db.execute(select(District))).scalars()}
    regions = dict((await db.execute(select(Region.id, Region.name))).all())
    managers = list((await db.execute(select(User).where(User.role == Role.manager, User.is_active.is_(True),
                                                         User.approval_status == "approved").order_by(User.full_name))).scalars())
    by_d: dict[int, list[GpsAlert]] = defaultdict(list)
    by_u: dict[int, list[GpsAlert]] = defaultdict(list)
    for a in rows:
        by_d[a.district_id].append(a)
        if a.acked_by:
            by_u[a.acked_by].append(a)

    def stat(xs: list[GpsAlert]) -> dict:
        seen = [a for a in xs if a.acked_at]
        return {"total": len(xs), "seen": len(seen), "unseen": len(xs) - len(seen), "avg_min": _avg([_wait(a) for a in seen]),
                "kinds": {k: sum(1 for a in xs if a.kind == k) for k in KINDS}}

    districts = [{"district_id": i, "name": dists[i].name, "region": regions.get(dists[i].region_id),
                  "managers": [m.full_name for m in managers if i in m.district_ids], **stat(xs)} for i, xs in by_d.items()]
    districts.sort(key=lambda r: (-r["unseen"], r["name"]))
    people = []
    ids = {m.id for m in managers}
    for m in managers:
        mine = [a for i in m.district_ids for a in by_d.get(i, [])]
        if mine or by_u.get(m.id):
            own = by_u.get(m.id, [])
            people.append({"user_id": m.id, "name": m.full_name, "manager": True, "districts": [dists[i].name for i in m.district_ids if i in dists],
                           "total": len(mine), "unseen": sum(1 for a in mine if not a.acked_at), "seen": len(own), "avg_min": _avg([_wait(a) for a in own])})
    # oldin GPS xodimi ham «Ko'rdim» bosgan (yoki manager almashgan) — yig'indi to'g'ri chiqishi uchun alohida qator
    others = {u.id: u for u in (await db.execute(select(User).where(User.id.in_((set(by_u) - ids) or {-1})))).scalars()}
    for i, u in others.items():
        people.append({"user_id": i, "name": u.full_name, "manager": False, "districts": sorted({dists[a.district_id].name for a in by_u[i]}),
                       "total": None, "unseen": None, "seen": len(by_u[i]), "avg_min": _avg([_wait(a) for a in by_u[i]])})
    return {"month": month, "total": stat(rows), "districts": districts, "managers": people}


async def _details(db: AsyncSession, rows: list[GpsAlert]) -> list[dict]:
    names = dict((await db.execute(select(District.id, District.name))).all())
    waits = {a.id: _wait(a) for a in rows}
    acked = {a.id: a.acked_at for a in rows}
    out = []
    for x in await alerts_view._items(db, rows):
        at = acked[x["id"]]
        out.append(x | {"district": names.get(x["district_id"], ""), "minutes_to_ack": waits[x["id"]],
                        "acked_at": (at + timedelta(hours=5)).isoformat(timespec="minutes") if at else None})
    return out


async def items(db: AsyncSession, user: User, month: str, district_id: int | None, manager_id: int | None, state: str, q: str | None,
                sort: str | None, desc: bool, page: int, page_size: int) -> dict:
    if sort and sort not in SORTS:
        raise invalid("bad_sort", "Tartib: " + ", ".join(SORTS))
    rows = await _rows(db, user, month, district_id)
    if manager_id is not None:
        rows = [a for a in rows if a.acked_by == manager_id]
    if state != "all":
        rows = [a for a in rows if (a.acked_at is not None) == (state == "seen")]
    words = search_key(q or "").split()
    if not words and not sort:  # oddiy holat — faqat sahifadagilar to'ldiriladi
        return {"total": len(rows), "items": await _details(db, rows[(page - 1) * page_size: page * page_size])}
    out = await _details(db, rows)
    if words:
        def hay(x: dict) -> str:
            return search_key(" ".join([x["district"], KIND_UZ[x["kind"]], *x["vehicles"], *x["places"],
                                        *((x["ack"]["by"], x["ack"]["note"] or "") if x["ack"] else ())]))
        out = [x for x in out if all(w in hay(x) for w in words)]
    if sort:
        def val(x: dict):
            if sort in ("by", "note"):
                return (x["ack"] or {}).get(sort) or None
            v = KIND_UZ[x["kind"]] if sort == "kind" else (x["day"], x["started"]) if sort == "day" else x[sort]
            return ", ".join(v) or None if isinstance(v, list) else v
        full = [x for x in out if val(x) is not None]
        out = sorted(full, key=lambda x: val(x).lower() if isinstance(val(x), str) else val(x), reverse=desc) + [x for x in out if val(x) is None]
    return {"total": len(out), "items": out[(page - 1) * page_size: page * page_size]}


def _sheet(wb: Workbook, title: str, heads: list[str], rows: list[list], widths: list[int]) -> None:
    ws = wb.create_sheet(title)
    ws.append(heads)
    for c in ws[1]:
        c.font, c.alignment = Font(bold=True), Alignment(wrap_text=True, vertical="center")
    for r in rows:
        ws.append([("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in r])  # izoh formula bo'lib ochilmasin
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"


async def export(db: AsyncSession, user: User, month: str) -> bytes:
    rep = await report(db, user, month)
    det = await _details(db, await _rows(db, user, month))
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, "Tumanlar", ["Viloyat", "Tuman", "Managerlar", "Jami", "Ko'rilgan", "Ko'rilmagan", "O'rtacha javob, daqiqa", *KIND_UZ.values()],
           [[d["region"], d["name"], ", ".join(d["managers"]), d["total"], d["seen"], d["unseen"], d["avg_min"], *d["kinds"].values()]
            for d in rep["districts"]], [20, 22, 32, 9, 11, 13, 16] + [14] * len(KINDS))
    _sheet(wb, "Managerlar", ["Xodim", "Tumanlar", "Tumanlarida jami", "O'zi ko'rgan", "Ko'rilmagan", "O'rtacha javob, daqiqa"],
           [[p["name"], ", ".join(p["districts"]), p["total"], p["seen"], p["unseen"], p["avg_min"]] for p in rep["managers"]],
           [32, 40, 16, 14, 14, 16])
    _sheet(wb, "Izohlar", ["Sana", "Boshlandi", "Tugadi", "Tuman", "Turi", "Texnika", "Obyekt", "Ko'rgan", "Ko'rilgan vaqt", "Javob, daqiqa", "Izoh"],
           [[date.fromisoformat(x["day"]).strftime("%d.%m.%Y"), x["started"], x["ended"], x["district"], KIND_UZ[x["kind"]],
             ", ".join(x["vehicles"]), ", ".join(x["places"]), x["ack"]["by"] if x["ack"] else None,
             datetime.fromisoformat(x["acked_at"]).strftime("%d.%m.%Y %H:%M") if x["acked_at"] else None, x["minutes_to_ack"],
             x["ack"]["note"] if x["ack"] else None] for x in det], [12, 11, 10, 22, 22, 24, 40, 28, 18, 12, 60])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
