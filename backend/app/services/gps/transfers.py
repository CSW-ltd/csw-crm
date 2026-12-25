"""Texnikani boshqa tumanga ko'chirish (qaror 2026-12-18, `vehicle_transfers`).

- CRM'da: faqat GPS rol rahbari va admin, sabab ≥10 belgi, kuni — bugun. SmartGPS'da hech narsa o'zgartirilmaydi: tumanni CRM
  belgilaydi, ma'lumot obyektni ko'radigan istalgan ulanish (o'z tumani, boshqa tuman yoki tumansiz umumiy) orqali olinadi.
- SmartGPS'da akkauntdan akkauntga ko'chirilsa — sinxron obyekt ID bo'yicha aniqlaydi va shu yerga `origin=gps` bilan yozadi.
- Bugungacha bo'lgan kunlik ma'lumot (grafik, texnika, qamrov, yo'l varaqasi, ogohlantirish) eski tumanda qoladi — ularning o'z
  `district_id`si bor. Ertangi va keyingi grafik / «Chiqmaydi» qatorlari eski tumandan olinadi (yo'l varaqalari bekor), ochiq
  nosozlik yangi tumanga o'tadi, boshqa tumandagi doimiy haydovchi biriktirishi bo'shaydi. Pasport, fayllar, tarix — mashina bilan."""
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid, not_found
from app.models import (District, DriverEvent, DriverProfile, User, Vehicle, VehicleDay, VehicleDayOff, VehicleEvent, VehicleRepair, VehicleTransfer,
                        WorkSchedule, WorkScheduleMahalla, WorkScheduleObject)
from app.models.enums import Role, SituationLevel
from app.services import access, notifications, situation

MIN_REASON = 10


class TransferIn(BaseModel):
    district_id: int
    reason: str = Field(min_length=1, max_length=1000)


def can(user: User) -> bool:
    return user.role == Role.admin or (user.role == Role.gps and access.is_head(user))


async def district_on(db: AsyncSession, vehicles: list[Vehicle], day: date) -> dict[int, int]:
    """Mashina shu kuni qaysi tumanda bo'lgan: undan keyingi birinchi ko'chirishning eski tumani, bo'lmasa — hozirgisi."""
    out = {v.id: v.district_id for v in vehicles}
    for vid, src in (await db.execute(select(VehicleTransfer.vehicle_id, VehicleTransfer.from_district_id).where(
            VehicleTransfer.vehicle_id.in_(list(out) or [-1]), VehicleTransfer.day > day)
            .order_by(VehicleTransfer.day.desc(), VehicleTransfer.id.desc()))).all():
        out[vid] = src
    return out


async def members(db: AsyncSession, district_id: int, day: date, *, active_only: bool = False) -> list[Vehicle]:
    """Tumanning shu kungi mashinalari (ko'chirilgani — ko'chirilgan kunigacha eski tumanda). Hozir faolsizi — faqat hisoblangan kuni bilan."""
    left = select(VehicleTransfer.vehicle_id).where(VehicleTransfer.from_district_id == district_id, VehicleTransfer.day > day)
    had = select(VehicleDay.vehicle_id).where(VehicleDay.district_id == district_id, VehicleDay.day == day)
    q = select(Vehicle).where(or_(Vehicle.is_active.is_(True) & or_(Vehicle.district_id == district_id, Vehicle.id.in_(left)), Vehicle.id.in_(had)))
    if active_only:
        q = q.where(Vehicle.is_active.is_(True))
    vs = list((await db.execute(q.order_by(Vehicle.plate))).scalars())
    where = await district_on(db, vs, day)
    return [v for v in vs if where[v.id] == district_id]


async def apply(db: AsyncSession, v: Vehicle, to_district: int, day: date, *, origin: str, reason: str, actor: User | None) -> VehicleTransfer:
    """Ko'chirish (commit chaqiruvchida). Bildirishnoma va Vaziyat yozuvi ham shu yerda."""
    from app.services.gps import waybills
    src = v.district_id
    tr = VehicleTransfer(vehicle_id=v.id, from_district_id=src, to_district_id=to_district, day=day, origin=origin, reason=reason[:1000],
                         actor_id=actor.id if actor else None)
    db.add(tr)
    v.district_id = to_district
    old = list((await db.execute(select(WorkSchedule.id, WorkSchedule.day).where(
        WorkSchedule.vehicle_id == v.id, WorkSchedule.district_id == src, WorkSchedule.day > day))).all())
    if old:
        ids = [i for i, _ in old]
        await db.execute(delete(WorkScheduleMahalla).where(WorkScheduleMahalla.work_schedule_id.in_(ids)))
        await db.execute(delete(WorkScheduleObject).where(WorkScheduleObject.work_schedule_id.in_(ids)))
        await db.execute(delete(WorkSchedule).where(WorkSchedule.id.in_(ids)))
        for d in sorted({d for _, d in old}):
            await waybills.sync(db, actor, src, d)
    await db.execute(delete(VehicleDayOff).where(VehicleDayOff.vehicle_id == v.id, VehicleDayOff.district_id == src, VehicleDayOff.day > day))
    for r in (await db.execute(select(VehicleRepair).where(VehicleRepair.vehicle_id == v.id, VehicleRepair.to_day.is_(None)))).scalars():
        r.district_id = to_district  # davom etayotgan nosozlik mashina bilan
    names = dict((await db.execute(select(District.id, District.name).where(District.id.in_([src, to_district])))).all())
    for dp, u in (await db.execute(select(DriverProfile, User).join(User, User.id == DriverProfile.user_id).where(
            DriverProfile.vehicle_id == v.id))).all():
        if u.district_id != to_district:  # haydovchi eski tumanda qoladi — doimiy texnikasi bo'shaydi
            dp.vehicle_id = None
            db.add(DriverEvent(user_id=u.id, actor_id=actor.id if actor else None, action="vehicle",
                               summary=f"Doimiy texnika {v.plate} boshqa tumanga ko'chirildi ({names.get(to_district)}) — biriktirish bo'shadi"))
    who = actor.full_name if actor else "SmartGPS sinxroni"
    db.add(VehicleEvent(vehicle_id=v.id, actor_id=actor.id if actor else None, action="transfer",
                        summary=f"Boshqa tumanga ko'chirildi: {names.get(src)} → {names.get(to_district)} ({day:%d.%m.%Y}). Sabab: {reason}"))
    params = {"plate": v.plate, "from": names.get(src) or str(src), "to": names.get(to_district) or str(to_district),
              "day": day.strftime("%d.%m.%Y"), "by": who, "reason": reason, "origin": origin}
    msg = (f"Texnika ko'chirildi: {v.plate} — {params['from']} → {params['to']} ({params['day']}), {who}. Sabab: {reason}")
    situation.add(db, SituationLevel.warning if origin == "gps" else SituationLevel.info, "vehicle_transfer", msg, params=params,
                  district_id=to_district, actor_id=actor.id if actor else None)
    from app.services import schedule
    sent: set[int] = set()
    for did in (src, to_district):
        for u in await schedule.change_recipients(db, did):
            if u.id not in sent and (actor is None or u.id != actor.id):
                sent.add(u.id)
                notifications.add(db, u.id, "vehicle_transfer", msg, params=params, actor_id=actor.id if actor else None)
    return tr


async def transfer(db: AsyncSession, user: User, vehicle_id: int, body: TransferIn) -> dict:
    """CRM'dan ko'chirish (GPS rol rahbari / admin)."""
    from app.services import schedule
    if not can(user):
        raise forbidden("Texnikani faqat GPS rol rahbari yoki admin ko'chiradi")
    v = (await db.execute(select(Vehicle).where(Vehicle.id == vehicle_id).with_for_update())).scalar_one_or_none()
    if v is None:
        raise not_found("vehicle")
    reason = body.reason.strip()
    if len(reason) < MIN_REASON:
        raise invalid("transfer_reason", "Sabab kamida 10 belgi")
    d = await db.get(District, body.district_id)
    if d is None or not d.is_active:
        raise invalid("district_inactive", "Tuman topilmadi yoki faol emas")
    if body.district_id == v.district_id:
        raise invalid("same_district", "Mashina shu tumanda")
    if not v.is_active:
        raise invalid("vehicle_inactive", "Mashina faol emas")
    tr = await apply(db, v, body.district_id, schedule.today(), origin="crm", reason=reason, actor=user)
    await db.commit()
    return {"id": tr.id, "vehicle_id": v.id, "district_id": v.district_id}


async def history(db: AsyncSession, vehicle_id: int) -> list[dict]:
    names = dict((await db.execute(select(District.id, District.name))).all())
    rows = (await db.execute(select(VehicleTransfer, User.full_name).outerjoin(User, User.id == VehicleTransfer.actor_id).where(
        VehicleTransfer.vehicle_id == vehicle_id).order_by(VehicleTransfer.id.desc()))).all()
    return [{"day": t.day, "from": names.get(t.from_district_id), "to": names.get(t.to_district_id), "origin": t.origin, "reason": t.reason,
             "by": by, "at": t.at} for t, by in rows]


async def last_origin(db: AsyncSession, vehicle_id: int) -> str | None:
    """Oxirgi ko'chirish qayerdan: crm — CRM'da qo'lda (tumanni CRM ushlab turadi), gps, yoki None."""
    return (await db.execute(select(VehicleTransfer.origin).where(VehicleTransfer.vehicle_id == vehicle_id)
                             .order_by(VehicleTransfer.id.desc()).limit(1))).scalar()
