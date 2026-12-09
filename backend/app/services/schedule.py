"""Kunlik ish jadvali va mashina joylashuvi.

GPS xodimi har kuni tumani uchun mashinalarni haydovchi va xizmat turi (yuridik bo'lim yoki jismoniy abonentlar — mahallalar)
bilan biriktiradi. Mashina biriktirilganda arizaning haydovchisi shu jadvaldan olinadi.
Kelajakdagi GPS-monitoring tizimi jadvalni va mashina joylashuvini integratsiya API'si orqali o'qiydi va yozadi.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import conflict, invalid, not_found
from app.db.base import utcnow
from app.models import (Customer, GpsObject, Mahalla, Request, User, Vehicle, VehicleDayOff, VehiclePosition, WorkSchedule, WorkScheduleMahalla,
                        WorkScheduleObject)
from app.models.enums import Role
from app.services import access
from app.services.geo import distance_m, valid_coords

SERVICES = ("legal", "individual")
TASHKENT = timezone(timedelta(hours=5))


def today() -> date:
    return utcnow().replace(tzinfo=timezone.utc).astimezone(TASHKENT).date()


async def day_rows(db: AsyncSession, district_id: int, day: date) -> list[WorkSchedule]:
    q = (select(WorkSchedule).where(WorkSchedule.district_id == district_id, WorkSchedule.day == day)
         .options(selectinload(WorkSchedule.vehicle), selectinload(WorkSchedule.driver)).order_by(WorkSchedule.id))
    return list((await db.execute(q)).scalars())


def row_out(r: WorkSchedule, names: dict[int, str] | None = None) -> dict:
    """mahalla_ids — ro'yxatdan tanlangan mahallalar; mahallas — izoh (topilmagan nomlar / erkin matn);
    mahalla_names — tanlanganlar nomi (names berilsa), tashqi integratsiya va ko'rinish uchun."""
    out = {"id": r.id, "day": r.day, "district_id": r.district_id, "vehicle_id": r.vehicle_id, "plate": r.vehicle.plate,
           "model": r.vehicle.model, "driver_id": r.driver_id, "driver_name": r.driver.full_name if r.driver else None,
           "service": r.service, "mahalla_ids": r.mahalla_ids, "mahallas": r.mahallas, "object_ids": r.object_ids}
    if names is not None:
        out["mahalla_names"] = [names[i] for i in r.mahalla_ids if i in names]
    return out


async def day_off(db: AsyncSession, district_id: int, day: date) -> list[VehicleDayOff]:
    """W3a: shu kuni «Chiqmaydi» mashinalar (sabab bilan)."""
    return list((await db.execute(select(VehicleDayOff).where(VehicleDayOff.district_id == district_id, VehicleDayOff.day == day)
                                  .order_by(VehicleDayOff.id))).scalars())


async def mahalla_map(db: AsyncSession, district_id: int, active_only: bool = True) -> dict[int, str]:
    """Tuman mahallalari {id: nom} — nom bo'yicha tartibda."""
    q = select(Mahalla).where(Mahalla.district_id == district_id)
    if active_only:
        q = q.where(Mahalla.is_active.is_(True))
    return {m.id: m.name for m in (await db.execute(q.order_by(Mahalla.name))).scalars()}


async def object_list(db: AsyncSession, district_id: int) -> list[GpsObject]:
    """Tumanning faol МСП va konteynerlari (PR-E1): turi, guruhi, nomi bo'yicha tartibda."""
    q = (select(GpsObject).where(GpsObject.district_id == district_id, GpsObject.is_active.is_(True))
         .order_by(GpsObject.kind.desc(), GpsObject.group_name, GpsObject.name))
    return list((await db.execute(q)).scalars())


def resolve_text(names: dict[int, str], text: str | None) -> tuple[list[int], str | None]:
    """Erkin matn (tashqi integratsiya, eski jadval) → (mahalla id'lari, topilmagan nomlar izohi)."""
    from app.services.gps.names import mfy_key, resolve_mfy, split_mfy_names
    keys: dict[str, int] = {}
    for i, n in names.items():
        keys.setdefault(mfy_key(n), i)
    found, rest = [], []
    for nm in split_mfy_names(text):
        k = resolve_mfy(keys, nm)
        (found if k else rest).append(keys[k] if k else nm)
    if not found:  # mahalla nomi umuman topilmadi — matn o'zgarmasdan izohda qoladi
        return [], (text or "").strip() or None
    return list(dict.fromkeys(found)), ", ".join(rest)[:500] or None


async def save_day(db: AsyncSession, actor: User | None, district_id: int, day: date, rows: list[dict],
                   off: list[dict] | None = None) -> list[WorkSchedule]:
    """Kunning jadvalini to'liq almashtiradi. Har mashina va har haydovchi kuniga bir marta.
    Qator: mahalla_ids (faqat jismoniy xizmatda, shu tumanning faol mahallalari) va mahallas (izoh). Tashqi integratsiya
    faqat matn yuborsa (mahalla_ids yo'q) — matn mahallalarga moslanadi, topilmagani izohda qoladi.
    object_ids — МСП/konteynerlar (har ikki xizmatda); berilmasa (ТЕХ СВОДКА, tashqi integratsiya) — shu mashinaning
    shu kundagi eski biriktirishi saqlanadi.
    off (W3a Grafik) — «Chiqmaydi» mashinalar [{vehicle_id, reason}]; berilsa kunning ro'yxati to'liq almashtiriladi,
    berilmasa (ТЕХ СВОДКА, tashqi integratsiya) — ishga qo'yilgan mashina ro'yxatdan chiqadi, qolgani saqlanadi."""
    vehicles = {v.id: v for v in (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id))).scalars()}
    drivers = {u.id: u for u in (await db.execute(select(User).where(User.role == Role.driver, User.district_id == district_id))).scalars()}
    seen_v, seen_d = set(), set()
    for r in rows:
        v = vehicles.get(r["vehicle_id"])
        if not v or not v.is_active:
            raise invalid("bad_vehicle", "Mashina shu tumanga tegishli emas yoki faol emas")
        if r["vehicle_id"] in seen_v:
            raise conflict("vehicle_twice", f"{v.plate} jadvalda ikki marta")
        seen_v.add(r["vehicle_id"])
        d = r.get("driver_id")
        if d is not None:
            if d not in drivers or not drivers[d].is_active:
                raise invalid("bad_driver", "Haydovchi shu tumanga tegishli emas yoki faol emas")
            if d in seen_d:
                raise conflict("driver_twice", f"{drivers[d].full_name} bir kunda ikki mashinada")
            seen_d.add(d)
        if r.get("service", "legal") not in SERVICES:
            raise invalid("bad_service", "Xizmat turi: legal yoki individual")
    off_rows = []
    for o in off or []:
        v = vehicles.get(o["vehicle_id"])
        if not v:
            raise invalid("bad_vehicle", "Mashina shu tumanga tegishli emas")
        if o["vehicle_id"] in seen_v:
            raise conflict("vehicle_off_and_row", f"{v.plate} ham ishda, ham «Chiqmaydi»")
        reason = (o.get("reason") or "").strip()[:200]
        if not reason:
            raise invalid("off_reason_required", f"{v.plate}: chiqmaslik sababi kerak")
        seen_v.add(o["vehicle_id"])
        off_rows.append((o["vehicle_id"], reason))
    actor_id = actor.id if actor else None
    names = await mahalla_map(db, district_id)
    prepared = []
    for r in rows:
        note = (r.get("mahallas") or "").strip()[:500] or None
        ids = r.get("mahalla_ids")
        if ids is None:
            ids, note = resolve_text(names, note) if r.get("service") == "individual" else ([], note)
        ids = list(dict.fromkeys(ids))
        if any(i not in names for i in ids):
            raise invalid("bad_mahalla", "Mahalla shu tumanga tegishli emas yoki faol emas")
        if ids and r.get("service", "legal") != "individual":
            raise invalid("mahalla_for_legal", "Mahalla faqat jismoniy xizmatdagi mashinaga biriktiriladi")
        prepared.append((r, ids, note))
    old_rows = await day_rows(db, district_id, day)
    old_objs = {w.vehicle_id: w.object_ids for w in old_rows}
    objs = {o.id for o in await object_list(db, district_id)}
    final = []
    for r, ids, note in prepared:
        oids = r.get("object_ids")
        oids = [i for i in old_objs.get(r["vehicle_id"], []) if i in objs] if oids is None else list(dict.fromkeys(oids))
        if any(i not in objs for i in oids):
            raise invalid("bad_object", "МСП / konteyner shu tumanga tegishli emas yoki faol emas")
        final.append((r, ids, note, oids))
    old = [w.id for w in old_rows]
    if old:  # SQLite'da FK kaskad o'chiq bo'lishi mumkin — bog'lanishlar aniq o'chiriladi
        await db.execute(delete(WorkScheduleMahalla).where(WorkScheduleMahalla.work_schedule_id.in_(old)))
        await db.execute(delete(WorkScheduleObject).where(WorkScheduleObject.work_schedule_id.in_(old)))
        await db.execute(delete(WorkSchedule).where(WorkSchedule.id.in_(old)))
        for w in old_rows:
            db.expunge(w)
    old_off = list((await db.execute(select(VehicleDayOff).where(VehicleDayOff.district_id == district_id,
                                                                  VehicleDayOff.day == day))).scalars())
    if off is None:  # eski ro'yxat saqlanadi, faqat endi ishga qo'yilganlar chiqariladi
        off_rows = [(o.vehicle_id, o.reason) for o in old_off if o.vehicle_id not in seen_v]
    if old_off:
        await db.execute(delete(VehicleDayOff).where(VehicleDayOff.id.in_([o.id for o in old_off])))
        for o in old_off:
            db.expunge(o)
    for vid, reason in off_rows:
        db.add(VehicleDayOff(day=day, district_id=district_id, vehicle_id=vid, reason=reason, created_by_id=actor_id))
    for r, ids, note, oids in final:
        db.add(WorkSchedule(day=day, district_id=district_id, vehicle_id=r["vehicle_id"], driver_id=r.get("driver_id"),
                            service=r.get("service", "legal"), mahallas=note, created_by_id=actor_id,
                            mahalla_rows=[WorkScheduleMahalla(mahalla_id=i) for i in ids],
                            object_rows=[WorkScheduleObject(object_id=i) for i in oids]))
    await db.commit()
    return await day_rows(db, district_id, day)


async def copy_day(db: AsyncSession, actor: User, district_id: int, day: date, from_day: date) -> list[WorkSchedule]:
    src = await day_rows(db, district_id, from_day)
    if not src:
        raise not_found("schedule")
    names = await mahalla_map(db, district_id)  # kechadan beri faolsizlangan mahalla / obyekt ko'chirilmaydi
    objs = {o.id for o in await object_list(db, district_id)}
    off = [{"vehicle_id": o.vehicle_id, "reason": o.reason} for o in await day_off(db, district_id, from_day)]
    return await save_day(db, actor, district_id, day, off=off, rows=[
        {"vehicle_id": r.vehicle_id, "driver_id": r.driver_id, "service": r.service, "mahallas": r.mahallas,
         "mahalla_ids": [i for i in r.mahalla_ids if i in names], "object_ids": [i for i in r.object_ids if i in objs]}
        for r in src if r.vehicle.is_active])


async def for_vehicle_today(db: AsyncSession, vehicle_id: int) -> WorkSchedule | None:
    q = select(WorkSchedule).where(WorkSchedule.vehicle_id == vehicle_id, WorkSchedule.day == today()) \
        .options(selectinload(WorkSchedule.driver), selectinload(WorkSchedule.vehicle))
    return (await db.execute(q)).scalar_one_or_none()


async def for_driver_today(db: AsyncSession, driver_id: int) -> WorkSchedule | None:
    q = select(WorkSchedule).where(WorkSchedule.driver_id == driver_id, WorkSchedule.day == today()) \
        .options(selectinload(WorkSchedule.vehicle))
    return (await db.execute(q)).scalars().first()


# --- mashina joylashuvi ---
async def set_position(db: AsyncSession, vehicle_id: int, lat: float, lng: float, at: datetime | None, source: str) -> None:
    if not valid_coords(lat, lng):
        raise invalid("bad_coords", "Koordinatalar noto'g'ri")
    at = (at.astimezone(timezone.utc).replace(tzinfo=None) if at and at.tzinfo else at) or utcnow()
    row = await db.get(VehiclePosition, vehicle_id)
    if row is None:
        db.add(VehiclePosition(vehicle_id=vehicle_id, lat=lat, lng=lng, at=at, source=source))
    elif at >= row.at:
        row.lat, row.lng, row.at, row.source = lat, lng, at, source


async def vehicle_options(db: AsyncSession, user: User, request_id: int) -> dict:
    """Qizil kartadagi mashina dropdowni: tuman mashinalari, bugun yuridik bo'lim uchun ishlayotganlar yuqorida,
    ichida korxonagacha masofa bo'yicha (joylashuv yo'q bo'lsa — oxirida)."""
    req = await db.get(Request, request_id)
    if not req:
        raise not_found("request")
    access.check_scope(user, req.district_id)
    cust = await db.get(Customer, req.customer_id)
    vehicles = list((await db.execute(select(Vehicle).where(Vehicle.district_id == req.district_id, Vehicle.is_active)
                                      .order_by(Vehicle.plate))).scalars())
    sched = {r.vehicle_id: r for r in await day_rows(db, req.district_id, today())}
    pos = {p.vehicle_id: p for p in (await db.execute(select(VehiclePosition).where(
        VehiclePosition.vehicle_id.in_([v.id for v in vehicles] or [-1])))).scalars()}
    has_loc = cust is not None and cust.lat is not None and cust.lng is not None
    out = []
    for v in vehicles:
        s, p = sched.get(v.id), pos.get(v.id)
        dist = distance_m(cust.lat, cust.lng, p.lat, p.lng) if has_loc and p else None
        out.append({"vehicle_id": v.id, "plate": v.plate, "model": v.model, "service": s.service if s else None,
                    "driver_id": s.driver_id if s else None, "driver_name": s.driver.full_name if s and s.driver else None,
                    "distance_m": dist, "position_at": p.at if p else None, "position_source": p.source if p else None,
                    "available": bool(s and s.driver_id)})
    rank = {"legal": 0, "individual": 1, None: 2}
    out.sort(key=lambda x: (rank[x["service"]], x["distance_m"] is None, x["distance_m"] or 0, x["plate"]))
    return {"request_id": req.id, "customer_has_location": has_loc, "items": out}
