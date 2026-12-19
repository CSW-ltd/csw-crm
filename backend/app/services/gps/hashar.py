"""Hashar — bir kunlik yordam (qaror 2026-12-19, `hashar`).

- Qabul qiluvchi tuman (to) dispetcheri viloyat ichidagi boshqa tuman (from — mashina egasi) texnikasini bugun / ertaga uchun so'raydi,
  mahalla va МСП / konteynerlarni biriktiradi. Egasi tuman dispetcheri «Beraman» / «Rad etish» (izoh ≥10). GPS rol rahbari kiritsa —
  darhol beriladi; o'tgan kun (15 kungacha) — faqat rol rahbari, izoh ≥10, qabul qiluvchida qamrov qayta hisoblanadi.
- Berilganda o'sha kun uchun `work_schedule` qatori qabul qiluvchi tumanda (`hashar_id` bilan): MFY qamrovi va tashriflar u yerda.
  Egasining o'sha kungi qatori / «Chiqmaydi» olinadi (bugun yoki o'tgan kun bo'lsa — izoh ≥10, G1). Texnika (km, motosoat, yillik
  hisob) va yo'l varaqasi — egasi tumanida («Hashar: X tuman»). Haydovchi — mashinaning doimiy haydovchisi.
- Javobsiz so'rov ish kuni boshida bekor (`expired`); kun boshlangandan keyin so'ralgani — ish kuni oxirida.
- Xabar: ikkala tuman manageri, GPS rol rahbari, admin (Vaziyat `hashar`), qarshi tomon dispetcherlari."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, forbidden, invalid, not_found
from app.db.base import utcnow
from app.models import (District, DriverProfile, GpsObject, Hashar, Mahalla, User, UserDistrict, Vehicle, VehicleDayOff, WorkSchedule,
                        WorkScheduleMahalla, WorkScheduleObject)
from app.models.enums import Role, SituationLevel
from app.services import access, notifications, situation

REASON_MIN = 10
OPEN = ("requested", "approved")
TASHKENT = timezone(timedelta(hours=5))


class HasharIn(BaseModel):
    day: date
    to_district_id: int
    vehicle_id: int
    mahalla_ids: list[int] = Field(default_factory=list, max_length=300)
    object_ids: list[int] = Field(default_factory=list, max_length=300)
    note: str | None = Field(None, max_length=500)
    reason: str | None = Field(None, max_length=1000)  # rahbar: o'tgan kun / egasining saqlangan rejasi


class DecideIn(BaseModel):
    note: str | None = Field(None, max_length=1000)


def _today() -> date:
    from app.services import schedule
    return schedule.today()


def _local(now: datetime | None = None) -> datetime:
    return (now or utcnow()).replace(tzinfo=timezone.utc).astimezone(TASHKENT).replace(tzinfo=None)


def _head(user: User) -> bool:
    return user.role == Role.gps and access.is_head(user)


def _actor_ok(user: User) -> None:
    if user.role != Role.gps:
        raise forbidden("Hasharni GPS xodimi kiritadi")


async def _deadline(db: AsyncSession, h: Hashar) -> datetime:
    """Javob muddati (mahalliy vaqt): kun ish boshlanishi; kun boshlangandan keyin so'ralgan bo'lsa — ish kuni oxiri."""
    from app.services.gps import cov_settings
    (h0, m0), (h1, m1) = cov_settings.window((await cov_settings.get(db))["workday"])
    start = datetime(h.day.year, h.day.month, h.day.day, h0, m0)
    return start if _local(h.created_at) < start else datetime(h.day.year, h.day.month, h.day.day, h1, m1)


async def _names(db: AsyncSession, ids) -> dict[int, str]:
    return dict((await db.execute(select(District.id, District.name).where(District.id.in_(list(ids) or [-1])))).all())


async def _dispatchers(db: AsyncSession, district_id: int) -> list[User]:
    sub = select(UserDistrict.user_id).where(UserDistrict.district_id == district_id)
    return list((await db.execute(select(User).where(User.role == Role.gps, User.is_active.is_(True), User.is_head.is_(False),
                                                     or_(User.district_id == district_id, User.id.in_(sub))))).scalars())


async def _notify(db: AsyncSession, actor: User | None, h: Hashar, what: str, level: SituationLevel = SituationLevel.info,
                  extra: str = "") -> None:
    from app.services import schedule
    v = await db.get(Vehicle, h.vehicle_id)
    n = await _names(db, [h.from_district_id, h.to_district_id])
    params = {"what": what, "plate": v.plate if v else "", "from": n.get(h.from_district_id, ""), "to": n.get(h.to_district_id, ""),
              "day": h.day.strftime("%d.%m.%Y"), "by": actor.full_name if actor else "tizim", "note": extra}
    label = {"requested": "so'raldi", "approved": "berildi", "rejected": "rad etildi", "expired": "muddati o'tdi (javobsiz)",
             "cancelled": "bekor qilindi"}[what]
    msg = (f"Hashar {label}: {params['plate']} ({params['from']} → {params['to']}), {params['day']} — {params['by']}"
           + (f". Izoh: {extra}" if extra else ""))
    situation.add(db, level, "hashar", msg, params=params, district_id=h.to_district_id, actor_id=actor.id if actor else None,
                  ref=("hashar", h.id))
    users = {u.id: u for u in [*await schedule.change_recipients(db, h.to_district_id), *await schedule.change_recipients(db, h.from_district_id)]}
    side = h.from_district_id if what == "requested" else h.to_district_id  # qarshi tomon dispetcherlari
    users |= {u.id: u for u in await _dispatchers(db, side)}
    for u in users.values():
        if u.role == Role.admin:
            continue  # admin — Vaziyat panelida
        if actor is None or u.id != actor.id:
            notifications.add(db, u.id, "hashar", msg, params=params, actor_id=actor.id if actor else None, ref=("hashar", h.id))


def out(h: Hashar, names: dict[int, str], plates: dict[int, str], users: dict[int, str], mnames: dict[int, str],
        onames: dict[int, str]) -> dict:
    mids, oids = json.loads(h.mahalla_ids or "[]"), json.loads(h.object_ids or "[]")
    return {"id": h.id, "day": h.day, "status": h.status, "vehicle_id": h.vehicle_id, "plate": plates.get(h.vehicle_id, ""),
            "from_district_id": h.from_district_id, "from": names.get(h.from_district_id, ""),
            "to_district_id": h.to_district_id, "to": names.get(h.to_district_id, ""), "service": h.service,
            "mahalla_ids": mids, "mahallas": [mnames[i] for i in mids if i in mnames],
            "object_ids": oids, "objects": [onames[i] for i in oids if i in onames], "note": h.note,
            "requested_by": users.get(h.requested_by_id), "decided_by": users.get(h.decided_by_id) if h.decided_by_id else None,
            "decided_at": h.decided_at.isoformat(timespec="minutes") if h.decided_at else None, "decision_note": h.decision_note,
            "created_at": h.created_at.isoformat(timespec="minutes")}


async def _out_many(db: AsyncSession, rows: list[Hashar]) -> list[dict]:
    names = await _names(db, {d for h in rows for d in (h.from_district_id, h.to_district_id)})
    plates = dict((await db.execute(select(Vehicle.id, Vehicle.plate).where(Vehicle.id.in_([h.vehicle_id for h in rows] or [-1])))).all())
    uids = {u for h in rows for u in (h.requested_by_id, h.decided_by_id) if u}
    users = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(list(uids) or [-1])))).all())
    mids = {i for h in rows for i in json.loads(h.mahalla_ids or "[]")}
    oids = {i for h in rows for i in json.loads(h.object_ids or "[]")}
    mnames = dict((await db.execute(select(Mahalla.id, Mahalla.name).where(Mahalla.id.in_(list(mids) or [-1])))).all())
    onames = dict((await db.execute(select(GpsObject.id, GpsObject.name).where(GpsObject.id.in_(list(oids) or [-1])))).all())
    return [out(h, names, plates, users, mnames, onames) for h in rows]


async def _get(db: AsyncSession, hid: int, lock: bool = False) -> Hashar:
    q = select(Hashar).where(Hashar.id == hid)
    h = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if h is None:
        raise not_found("hashar")
    return h


async def busy(db: AsyncSession, vehicle_id: int, day: date, skip: int | None = None) -> Hashar | None:
    q = select(Hashar).where(Hashar.vehicle_id == vehicle_id, Hashar.day == day, Hashar.status.in_(OPEN))
    if skip:
        q = q.where(Hashar.id != skip)
    return (await db.execute(q.limit(1))).scalar_one_or_none()


async def lent(db: AsyncSession, district_id: int, d0: date, d1: date | None = None) -> list[Hashar]:
    """Tuman texnikasi boshqa tumanga berilgan (approved) hasharlar [d0, d1]."""
    return list((await db.execute(select(Hashar).where(Hashar.from_district_id == district_id, Hashar.status == "approved",
                                                       Hashar.day >= d0, Hashar.day <= (d1 or d0)))).scalars())


async def options(db: AsyncSession, user: User, to_district: int, day: date) -> dict:
    """So'rash oynasi: viloyatdagi boshqa tumanlar texnikasi (bandligi bilan), qabul qiluvchi tuman mahallalari va obyektlari."""
    from app.services import schedule
    from app.services.gps import repairs
    access.check_scope(user, to_district)
    to = await db.get(District, to_district)
    if to is None:
        raise not_found("district")
    dists = {d.id: d.name for d in (await db.execute(select(District).where(District.region_id == to.region_id, District.id != to_district,
                                                                             District.is_active.is_(True)))).scalars()}
    vs = list((await db.execute(select(Vehicle).where(Vehicle.district_id.in_(list(dists) or [-1]), Vehicle.is_active.is_(True))
                                .order_by(Vehicle.plate))).scalars())
    broken: set[int] = set()
    for did in dists:
        broken |= set(await repairs.active(db, did, day))
    taken = {h.vehicle_id: h for h in (await db.execute(select(Hashar).where(Hashar.day == day, Hashar.status.in_(OPEN)))).scalars()}
    planned = set((await db.execute(select(WorkSchedule.vehicle_id).where(WorkSchedule.day == day))).scalars())
    names = await schedule.mahalla_map(db, to_district)
    return {"day": day, "to_district_id": to_district, "districts": [{"id": i, "name": n} for i, n in sorted(dists.items(), key=lambda x: x[1])],
            "vehicles": [{"id": v.id, "plate": v.plate, "model": v.model, "gps_name": v.gps_name, "district_id": v.district_id,
                          "repair": v.id in broken, "hashar": taken[v.id].status if v.id in taken else None, "planned": v.id in planned}
                         for v in vs],
            "mahallas": [{"id": i, "name": n} for i, n in names.items()],
            "objects": [{"id": o.id, "kind": o.kind, "name": o.name} for o in await schedule.object_list(db, to_district)]}


async def request(db: AsyncSession, actor: User, body: HasharIn) -> dict:
    from app.services import schedule
    from app.services.gps import repairs
    _actor_ok(actor)
    access.check_scope(actor, body.to_district_id)
    today, head = _today(), _head(actor)
    if body.day > today + timedelta(days=1):
        raise invalid("hashar_day", "Hashar faqat bugun yoki ertaga uchun")
    if body.day < today:
        if not head:
            raise forbidden("O'tgan kun uchun hasharni faqat GPS rol rahbari kiritadi")
        if repairs.too_old(body.day, today):
            raise invalid("schedule_too_old", f"{repairs.WINDOW_DAYS} kundan eski kun")
    v = await db.get(Vehicle, body.vehicle_id)
    to = await db.get(District, body.to_district_id)
    if v is None or not v.is_active or to is None:
        raise invalid("bad_vehicle", "Mashina topilmadi yoki faol emas")
    if v.district_id == body.to_district_id:
        raise invalid("hashar_same_district", "Bu mashina shu tumanniki — grafikka odatdagidek qo'ying")
    frm = await db.get(District, v.district_id)
    if frm is None or frm.region_id != to.region_id:
        raise invalid("hashar_region", "Hashar faqat viloyat ichidagi tumanlar orasida")
    if v.id in await repairs.active(db, v.district_id, body.day):
        raise conflict("vehicle_in_repair", f"{v.plate}: nosoz")
    if await busy(db, v.id, body.day):
        raise conflict("hashar_busy", f"{v.plate}: shu kuni boshqa hasharda")
    names = await schedule.mahalla_map(db, body.to_district_id)
    mids = list(dict.fromkeys(body.mahalla_ids))
    if any(i not in names for i in mids):
        raise invalid("bad_mahalla", "Mahalla shu tumanga tegishli emas yoki faol emas")
    objs = {o.id for o in await schedule.object_list(db, body.to_district_id)}
    oids = list(dict.fromkeys(body.object_ids))
    if any(i not in objs for i in oids):
        raise invalid("bad_object", "МСП / konteyner shu tumanga tegishli emas yoki faol emas")
    if not mids and not oids:
        raise invalid("hashar_empty", "Mahalla yoki МСП / konteyner tanlang")
    h = Hashar(day=body.day, vehicle_id=v.id, from_district_id=v.district_id, to_district_id=body.to_district_id, status="requested",
               service="individual" if mids else "legal", mahalla_ids=json.dumps(mids), object_ids=json.dumps(oids),
               note=(body.note or "").strip()[:500] or None, requested_by_id=actor.id)
    db.add(h)
    await db.flush()
    if head:  # rol rahbari — tasdiqsiz
        await _give(db, actor, h, body.reason)
    else:
        await _notify(db, actor, h, "requested")
    await situation.commit(db)
    await notifications.publish(db)
    return (await _out_many(db, [h]))[0]


async def _give(db: AsyncSession, actor: User, h: Hashar, reason: str | None) -> None:
    """Berish: egasining o'sha kungi qatori / «Chiqmaydi» olinadi, qabul qiluvchida hashar qatori; yo'l varaqalari, qayta hisob."""
    from app.services import schedule
    from app.services.gps import recalc, repairs, waybills
    today = _today()
    why = (reason or "").strip()
    if h.day < today and not _head(actor):
        raise forbidden("O'tgan kun uchun hasharni faqat GPS rol rahbari beradi")
    if h.vehicle_id in await repairs.active(db, h.from_district_id, h.day):
        raise conflict("vehicle_in_repair", "Mashina nosoz")
    own = (await db.execute(select(WorkSchedule).where(WorkSchedule.vehicle_id == h.vehicle_id, WorkSchedule.day == h.day))).scalar_one_or_none()
    if own is not None and own.hashar_id is not None:
        raise conflict("hashar_busy", "Shu kuni boshqa hasharda")
    off = (await db.execute(select(VehicleDayOff).where(VehicleDayOff.vehicle_id == h.vehicle_id, VehicleDayOff.day == h.day))).scalars().all()
    v = await db.get(Vehicle, h.vehicle_id)
    n = await _names(db, [h.to_district_id])
    if (own is not None or off) and h.day <= today:
        if len(why) < REASON_MIN:
            raise invalid("hashar_reason", "Egasining saqlangan grafigi o'zgaradi — sababini yozing (kamida 10 belgi)")
        what = f"{v.plate}: {'ishdan' if own is not None else '«Chiqmaydi»dan'} → Hasharda ({n.get(h.to_district_id, '')})"
        await schedule._record_change(db, actor, h.from_district_id, h.day, why, what)
    if own is not None:
        await db.execute(delete(WorkScheduleMahalla).where(WorkScheduleMahalla.work_schedule_id == own.id))
        await db.execute(delete(WorkScheduleObject).where(WorkScheduleObject.work_schedule_id == own.id))
        await db.execute(delete(WorkSchedule).where(WorkSchedule.id == own.id))
        db.expunge(own)
    for o in off:
        await db.delete(o)
    await db.flush()
    drv = (await db.execute(select(DriverProfile.user_id).join(User, User.id == DriverProfile.user_id).where(
        DriverProfile.vehicle_id == h.vehicle_id, User.is_active.is_(True)))).scalar()
    if drv and (await db.execute(select(WorkSchedule.id).where(WorkSchedule.driver_id == drv, WorkSchedule.day == h.day))).first():
        drv = None  # haydovchi o'sha kuni boshqa mashinada
    mids, oids = json.loads(h.mahalla_ids), json.loads(h.object_ids)
    db.add(WorkSchedule(day=h.day, district_id=h.to_district_id, vehicle_id=h.vehicle_id, driver_id=drv, service=h.service,
                        created_by_id=actor.id, hashar_id=h.id, mahalla_rows=[WorkScheduleMahalla(mahalla_id=i) for i in mids],
                        object_rows=[WorkScheduleObject(object_id=i) for i in oids]))
    h.status, h.decided_by_id, h.decided_at = "approved", actor.id, utcnow()
    if why:
        h.decision_note = why[:1000]
    await waybills.sync(db, actor, h.from_district_id, h.day)
    await _notify(db, actor, h, "approved", extra=why)
    if h.day < today:  # o'tgan kun — qabul qiluvchida qamrov qayta hisoblanadi
        await db.flush()
        last = await recalc._last(db, h.to_district_id)
        days = await recalc.candidates(db, h.to_district_id, today)
        if days and (last is None or last.status not in recalc.OPEN):
            from app.models import GpsRecalcJob
            db.add(GpsRecalcJob(district_id=h.to_district_id, days=json.dumps([d.isoformat() for d in days]), requested_by_id=actor.id))


async def _expired_now(db: AsyncSession, h: Hashar, now: datetime | None = None) -> bool:
    return h.status == "requested" and _local(now) >= await _deadline(db, h)


async def approve(db: AsyncSession, actor: User, hid: int, body: DecideIn) -> dict:
    _actor_ok(actor)
    h = await _get(db, hid, lock=True)
    access.check_scope(actor, h.from_district_id)
    if h.status != "requested":
        raise conflict("hashar_state", "So'rov allaqachon ko'rib chiqilgan")
    if not _head(actor) and await _expired_now(db, h):
        raise conflict("hashar_expired", "Javob muddati o'tgan — so'rov bekor bo'ldi")
    await _give(db, actor, h, body.note)
    await situation.commit(db)
    await notifications.publish(db)
    return (await _out_many(db, [h]))[0]


async def reject(db: AsyncSession, actor: User, hid: int, body: DecideIn) -> dict:
    _actor_ok(actor)
    h = await _get(db, hid, lock=True)
    access.check_scope(actor, h.from_district_id)
    if h.status != "requested":
        raise conflict("hashar_state", "So'rov allaqachon ko'rib chiqilgan")
    note = (body.note or "").strip()
    if len(note) < REASON_MIN:
        raise invalid("hashar_reason", "Rad etish sababini yozing (kamida 10 belgi)")
    h.status, h.decided_by_id, h.decided_at, h.decision_note = "rejected", actor.id, utcnow(), note[:1000]
    await _notify(db, actor, h, "rejected", SituationLevel.warning, note)
    await situation.commit(db)
    await notifications.publish(db)
    return (await _out_many(db, [h]))[0]


async def cancel(db: AsyncSession, actor: User, hid: int, body: DecideIn) -> dict:
    """So'rovni qabul qiluvchi (yoki rahbar) bekor qiladi; berilgani — qabul qiluvchi, egasi yoki rahbar (bugun / o'tgan kun — izoh ≥10,
    o'tgan kun — faqat rahbar). Hashar qatori olinadi, egasining yo'l varag'i bekor."""
    from app.services import schedule
    from app.services.gps import waybills
    _actor_ok(actor)
    h = await _get(db, hid, lock=True)
    if not (access.in_scope(actor, h.to_district_id) or (h.status == "approved" and access.in_scope(actor, h.from_district_id))):
        raise forbidden("Bu hashar sizning doirangizda emas")
    if h.status not in OPEN:
        raise conflict("hashar_state", "Hashar allaqachon yakunlangan")
    today, note = _today(), (body.note or "").strip()
    if h.status == "approved":
        if h.day < today and not _head(actor):
            raise forbidden("O'tgan kun hasharini faqat GPS rol rahbari bekor qiladi")
        if h.day <= today and len(note) < REASON_MIN:
            raise invalid("hashar_reason", "Bekor qilish sababini yozing (kamida 10 belgi)")
        row = (await db.execute(select(WorkSchedule).where(WorkSchedule.hashar_id == h.id))).scalar_one_or_none()
        if row is not None:
            await db.execute(delete(WorkScheduleMahalla).where(WorkScheduleMahalla.work_schedule_id == row.id))
            await db.execute(delete(WorkScheduleObject).where(WorkScheduleObject.work_schedule_id == row.id))
            await db.execute(delete(WorkSchedule).where(WorkSchedule.id == row.id))
            db.expunge(row)
        if h.day <= today:
            v = await db.get(Vehicle, h.vehicle_id)
            await schedule._record_change(db, actor, h.to_district_id, h.day, note, f"Hashar bekor: {v.plate if v else h.vehicle_id}")
    h.status, h.decided_by_id, h.decided_at = "cancelled", actor.id, utcnow()
    if note:
        h.decision_note = note[:1000]
    await db.flush()
    await waybills.sync(db, actor, h.from_district_id, h.day)
    await _notify(db, actor, h, "cancelled", SituationLevel.warning, note)
    await situation.commit(db)
    await notifications.publish(db)
    return (await _out_many(db, [h]))[0]


async def expire(db: AsyncSession, now: datetime | None = None) -> int:
    """Worker: javob muddati o'tgan so'rovlar — `expired`. Qaytaradi: soni."""
    rows = list((await db.execute(select(Hashar).where(Hashar.status == "requested", Hashar.day <= _local(now).date()))).scalars())
    n = 0
    for h in rows:
        if await _expired_now(db, h, now):
            h.status, h.decided_at = "expired", utcnow()
            await _notify(db, None, h, "expired", SituationLevel.warning)
            n += 1
    if n:
        await situation.commit(db)
        await notifications.publish(db)
    return n


async def listing(db: AsyncSession, user: User, district_id: int | None, d0: date, d1: date) -> dict:
    """Tuman (yoki doiradagi barcha tumanlar) bo'yicha: so'ralgan (to) va berilgan (from) hasharlar, [d0, d1]."""
    if district_id is not None:
        access.check_scope(user, district_id)
    sc = {district_id} if district_id is not None else access.scope(user)
    q = select(Hashar).where(Hashar.day >= d0, Hashar.day <= d1).order_by(Hashar.day.desc(), Hashar.id.desc())
    rows = list((await db.execute(q)).scalars())
    inc = [h for h in rows if sc is None or h.from_district_id in sc]
    outg = [h for h in rows if sc is None or h.to_district_id in sc]
    if sc is None:  # rahbar / admin — bitta ro'yxat
        inc, outg = [], rows
    return {"incoming": await _out_many(db, inc), "outgoing": await _out_many(db, outg),
            "pending": sum(1 for h in inc if h.status == "requested"), "can_head": _head(user)}


async def day_lent(db: AsyncSession, district_id: int, day: date) -> list[dict]:
    """Grafik (egasi): shu kuni boshqa tumanga berilgan mashinalar — «Hasharda»."""
    rows = await lent(db, district_id, day)
    n = await _names(db, [h.to_district_id for h in rows])
    return [{"vehicle_id": h.vehicle_id, "hashar_id": h.id, "to": n.get(h.to_district_id, ""), "to_district_id": h.to_district_id} for h in rows]
