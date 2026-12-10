"""ТЕХ СВОДКА'dagi bog'lanmagan qatorlar (mashinasi CRM'da topilmagan) — ko'rish va mashinaga bog'lash.

Mashina qo'shilganda (GPS'siz — «GPS'siz mashina sifatida qo'shish» / «Mening mashinalarim», yoki SmartGPS sinxroni yaratganda)
shu tumandagi barcha bog'lanmagan qatorlar (o'tgan kunlar ham) agent `match_unit` qoidasi bilan tekshiriladi va work_schedule'ga
ko'chadi. O'sha kuni mashinaning qatori bo'lsa — birlashtiriladi (mahallalar qo'shiladi, haydovchi / izoh bo'sh bo'lsa olinadi).
Qatorga oid «topilmadi» ogohlantirishlari (sv_missing) yopiladi."""
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.db.base import utcnow
from app.models import GpsAlert, User, Vehicle, WorkSchedule, WorkScheduleMahalla, WorkScheduleUnmatched
from app.models.enums import Role
from app.services import access, schedule
from app.services.gps.names import match_plate, plate_key


async def day_items(db: AsyncSession, district_id: int, day: date, names: dict[int, str] | None = None) -> list[dict]:
    """Grafik / import oynasi uchun: kunning bog'lanmagan qatorlari."""
    names = names if names is not None else await schedule.mahalla_map(db, district_id, active_only=False)
    rows = (await db.execute(select(WorkScheduleUnmatched).where(WorkScheduleUnmatched.district_id == district_id,
                                                                 WorkScheduleUnmatched.day == day)
                             .order_by(WorkScheduleUnmatched.raw_plate))).scalars()
    drivers = {u.id: u.full_name for u in (await db.execute(select(User).where(User.role == Role.driver,
                                                                                User.district_id == district_id))).scalars()}
    return [{"id": u.id, "raw_plate": u.raw_plate, "not_found": True, "service": u.service, "task": u.task,
             "driver_id": u.driver_id, "driver_name": drivers.get(u.driver_id), "driver_text": u.driver_text,
             "mahalla_ids": u.ids, "mahalla_names": [names[i] for i in u.ids if i in names], "mahallas": u.mahallas}
            for u in rows]


async def link(db: AsyncSession, district_id: int, vehicle_ids: list[int] | None = None) -> int:
    """Tumandagi bog'lanmagan qatorlarni faol mashinalarga bog'laydi (vehicle_ids — faqat shu mashinalarga). Commit qilmaydi.
    Qaytaradi: bog'langan qatorlar soni."""
    pending = list((await db.execute(select(WorkScheduleUnmatched).where(
        WorkScheduleUnmatched.district_id == district_id).order_by(WorkScheduleUnmatched.day))).scalars())
    if not pending:
        return 0
    vs = list((await db.execute(select(Vehicle).where(Vehicle.district_id == district_id, Vehicle.is_active))).scalars())
    plates = {v.id: v.plate for v in vs}
    gps_names = {v.id: v.gps_name for v in vs if v.gps_name}
    active = await schedule.mahalla_map(db, district_id)
    n, now = 0, utcnow()
    for u in pending:
        vid = match_plate(plates, u.raw_plate, None, gps_names)
        if vid is None or (vehicle_ids is not None and vid not in vehicle_ids):
            continue
        ids = [i for i in u.ids if i in active]
        w = (await db.execute(select(WorkSchedule).where(WorkSchedule.day == u.day, WorkSchedule.vehicle_id == vid))).scalar_one_or_none()
        busy = set((await db.execute(select(WorkSchedule.driver_id).where(
            WorkSchedule.district_id == district_id, WorkSchedule.day == u.day, WorkSchedule.driver_id.is_not(None)))).scalars())
        drv = u.driver_id if u.driver_id not in busy else None
        dtext = u.driver_text if drv is None else None
        if w is None:
            db.add(WorkSchedule(day=u.day, district_id=district_id, vehicle_id=vid, driver_id=drv, driver_text=dtext,
                                service="individual" if ids else u.service, mahallas=u.mahallas, task=u.task,
                                created_by_id=u.created_by_id, mahalla_rows=[WorkScheduleMahalla(mahalla_id=i) for i in ids]))
        else:
            have = set(w.mahalla_ids)
            for i in ids:
                if i not in have:
                    w.mahalla_rows.append(WorkScheduleMahalla(mahalla_id=i))
            if ids:
                w.service = "individual"
            if w.driver_id is None and drv is not None:
                w.driver_id, w.driver_text = drv, None
            w.driver_text = w.driver_text or (dtext if w.driver_id is None else None)
            w.mahallas = ", ".join(x for x in (w.mahallas, u.mahallas) if x)[:500] or None
            w.task = w.task or u.task
        for a in (await db.execute(select(GpsAlert).where(GpsAlert.district_id == district_id, GpsAlert.day == u.day,
                                                          GpsAlert.key == f"sv_missing:{u.plate_key}"[:60]))).scalars():
            a.ended_at = a.ended_at or now
        await db.execute(delete(WorkScheduleUnmatched).where(WorkScheduleUnmatched.id == u.id))
        n += 1
    await db.flush()
    return n


async def add_and_link(db: AsyncSession, user: User, district_id: int, raw_plate: str, model: str | None) -> dict:
    """«GPS'siz mashina sifatida qo'shish»: raqam svodkadan. Shu raqamli mashina bo'lsa — o'sha olinadi (yangi yaratilmaydi)."""
    from app.services.gps import vehicles_view
    access.check_scope(user, district_id)
    k = plate_key(raw_plate)
    if not k:
        raise invalid("bad_plate", "Davlat raqami noto'g'ri")
    vs = {v.id: v.plate for v in (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id,
                                                                         Vehicle.is_active))).scalars()}
    vid, created = match_plate(vs, raw_plate), False
    if vid is None:
        vid = (await vehicles_view.add_no_gps(db, user, raw_plate, district_id, model, commit=False))["id"]
        created = True
    n = await link(db, district_id, [vid])
    await db.commit()
    v = await db.get(Vehicle, vid)
    return {"vehicle_id": vid, "plate": v.plate, "created": created, "linked": n}
