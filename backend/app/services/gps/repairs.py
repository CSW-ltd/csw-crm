"""G2 (2026-12-14): grafikda «Nosoz», 15 kunlik oyna, eski kunni admin ochishi, to'ldirilmagan grafik ogohlantirishi.

- «Nosoz» — davom etadigan holat (`vehicle_repairs`): bir marta qo'yiladi (izoh ≥10), keyingi kunlarda ham «Nosoz»,
  «Nosozdan chiqarish» (izoh ≥10) — o'sha kundan mashina yana ishlaydi. Nosoz mashina grafikda biriktirilmaydi (1a).
- Oyna: GPS xodimi bugundan 15 kun orqagacha grafikni to'ldiradi / o'zgartiradi; eskisi — faqat admin ochsa (`schedule_unlocks`).
- To'ldirilmagan grafik: 15 kundan o'tgan ish kuni (tumanning kamida bitta mashinasi GPS bo'yicha chiqqan) grafigi bo'sh —
  bir marta Vaziyat `schedule_missed` + tuman manageri, GPS rol rahbari, admin'ga bildirishnoma (`schedule_missed` jadvali)."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid
from app.db.base import utcnow
from app.models import (District, ScheduleMissed, ScheduleUnlock, User, UserDistrict, Vehicle, VehicleDay, VehicleDayOff,
                        VehicleRepair, WorkSchedule)
from app.models.enums import Role, SituationLevel
from app.services import notifications, situation

WINDOW_DAYS = 15
REASON_MIN = 10
MISSED_LOOKBACK = 30  # to'ldirilmagan kunlar shu kun orqagacha qidiriladi


def _today() -> date:
    from app.services import schedule
    return schedule.today()


def too_old(day: date, today: date | None = None) -> bool:
    return ((today or _today()) - day).days > WINDOW_DAYS


async def unlocked(db: AsyncSession, district_id: int, day: date) -> bool:
    return (await db.execute(select(ScheduleUnlock.id).where(ScheduleUnlock.district_id == district_id,
                                                             ScheduleUnlock.day == day))).first() is not None


async def editable(db: AsyncSession, district_id: int, day: date) -> bool:
    return not too_old(day) or await unlocked(db, district_id, day)


async def unlock(db: AsyncSession, actor: User, district_id: int, day: date) -> None:
    if not await unlocked(db, district_id, day):
        db.add(ScheduleUnlock(district_id=district_id, day=day, by_id=actor.id))
        await db.commit()


def _covers(day: date):
    return (VehicleRepair.from_day <= day) & or_(VehicleRepair.to_day.is_(None), VehicleRepair.to_day >= day)


async def active(db: AsyncSession, district_id: int, day: date) -> dict[int, VehicleRepair]:
    """{mashina: nosoz yozuvi} — shu kuni nosoz."""
    rows = (await db.execute(select(VehicleRepair).where(VehicleRepair.district_id == district_id, _covers(day))
                             .order_by(VehicleRepair.id))).scalars()
    return {r.vehicle_id: r for r in rows}


async def active_days(db: AsyncSession, district_id: int, d0: date, d1: date) -> dict[date, set[int]]:
    """{kun: nosoz mashinalar} — [d0, d1) oralig'i (hafta lentasi, texnika)."""
    rows = list((await db.execute(select(VehicleRepair).where(
        VehicleRepair.district_id == district_id, VehicleRepair.from_day < d1,
        or_(VehicleRepair.to_day.is_(None), VehicleRepair.to_day >= d0)))).scalars())
    out: dict[date, set[int]] = {}
    d = d0
    while d < d1:
        out[d] = {r.vehicle_id for r in rows if r.from_day <= d and (r.to_day is None or r.to_day >= d)}
        d += timedelta(days=1)
    return out


def out(r: VehicleRepair) -> dict:
    return {"vehicle_id": r.vehicle_id, "from_day": r.from_day, "reason": r.reason}


async def apply(db: AsyncSession, actor: User | None, district_id: int, day: date, want: list[dict], closes: list[dict],
                vehicles: dict[int, Vehicle]) -> list[tuple[str, Vehicle, str]]:
    """Kunning nosoz ro'yxati `want` [{vehicle_id, reason}]: yangisi — shu kundan nosoz; ro'yxatdan chiqqani — shu kundan
    tuzalgan (`closes` dagi izoh bilan). Qaytaradi: [(on|off, mashina, izoh)] — xabar uchun."""
    cur = await active(db, district_id, day)
    want_ids = {}
    for o in want:
        v = vehicles.get(o["vehicle_id"])
        if not v:
            raise invalid("bad_vehicle", "Mashina shu tumanga tegishli emas")
        want_ids[v.id] = (o.get("reason") or "").strip()
    close_why = {o["vehicle_id"]: (o.get("reason") or "").strip() for o in closes}
    events = []
    for vid, why in want_ids.items():
        if vid in cur:
            continue
        v = vehicles[vid]
        if len(why) < REASON_MIN:
            raise invalid("repair_reason", f"{v.plate}: nosoz sababini yozing (kamida {REASON_MIN} belgi)")
        later = (await db.execute(select(VehicleRepair.id).where(VehicleRepair.vehicle_id == vid, VehicleRepair.from_day > day,
                                                                 or_(VehicleRepair.to_day.is_(None),
                                                                     VehicleRepair.to_day >= VehicleRepair.from_day)).limit(1))).first()
        if later:
            raise conflict("repair_later", f"{v.plate}: keyingi kunlarda nosoz belgilangan — avval o'shani o'zgartiring")
        db.add(VehicleRepair(district_id=district_id, vehicle_id=vid, from_day=day, reason=why[:1000],
                             created_by_id=actor.id if actor else None))
        events.append(("on", v, why))
    for vid, r in cur.items():
        if vid in want_ids:
            continue
        v = vehicles.get(vid)
        why = close_why.get(vid, "")
        if len(why) < REASON_MIN:
            raise invalid("repair_close_reason", f"{v.plate if v else vid}: nosozdan chiqarish izohini yozing (kamida {REASON_MIN} belgi)")
        r.to_day, r.close_reason, r.closed_at = day - timedelta(days=1), why[:1000], utcnow()
        r.closed_by_id = actor.id if actor else None
        if v:
            events.append(("off", v, why))
    return events


async def notify(db: AsyncSession, actor: User | None, district_id: int, day: date, events: list[tuple[str, Vehicle, str]]) -> None:
    if not events:
        return
    from app.services import schedule
    d = await db.get(District, district_id)
    who = actor.full_name if actor else "tashqi integratsiya"
    recipients = await schedule.change_recipients(db, district_id)
    for kind, v, why in events:
        params = {"district": d.name if d else str(district_id), "day": day.strftime("%d.%m.%Y"), "plate": v.plate, "by": who,
                  "reason": why, "state": kind}
        msg = (f"Nosoz: {v.plate} ({params['district']}) {params['day']} dan — {who}. Sabab: {why}" if kind == "on" else
               f"Nosozdan chiqdi: {v.plate} ({params['district']}) {params['day']} dan — {who}. Izoh: {why}")
        situation.add(db, SituationLevel.warning if kind == "on" else SituationLevel.info, "vehicle_repair", msg, params=params,
                      district_id=district_id, actor_id=actor.id if actor else None)
        for u in recipients:
            if actor is None or u.id != actor.id:
                notifications.add(db, u.id, "vehicle_repair" if kind == "on" else "vehicle_repair_done", msg, params=params,
                                  actor_id=actor.id if actor else None)


async def staff_names(db: AsyncSession, district_id: int) -> list[str]:
    """Tumanga biriktirilgan GPS xodimlari (rahbar emas)."""
    extra = select(UserDistrict.user_id).where(UserDistrict.district_id == district_id)
    rows = (await db.execute(select(User.full_name).where(User.role == Role.gps, User.is_active.is_(True), User.is_head.is_(False),
                                                          or_(User.district_id == district_id, User.id.in_(extra)))
                             .order_by(User.full_name))).scalars()
    return list(rows)


async def missed_days(db: AsyncSession, district_id: int, d0: date, d1: date, today: date | None = None) -> set[date]:
    """[d0, d1) ichida: 15 kundan o'tgan, ish kuni (mashina GPS bo'yicha chiqqan), grafik bo'sh kunlar."""
    today = today or _today()
    hi = min(d1, today - timedelta(days=WINDOW_DAYS))  # (today - d) > 15 ⇔ d < today - 15
    if hi <= d0:
        return set()
    work = set((await db.execute(select(VehicleDay.day).where(VehicleDay.district_id == district_id, VehicleDay.went.is_(True),
                                                              VehicleDay.day >= d0, VehicleDay.day < hi).distinct())).scalars())
    if not work:
        return set()
    filled = set((await db.execute(select(WorkSchedule.day).where(WorkSchedule.district_id == district_id, WorkSchedule.day >= d0,
                                                                  WorkSchedule.day < hi).distinct())).scalars())
    filled |= set((await db.execute(select(VehicleDayOff.day).where(VehicleDayOff.district_id == district_id, VehicleDayOff.day >= d0,
                                                                    VehicleDayOff.day < hi).distinct())).scalars())
    from app.models import Hashar  # texnikasi hasharga berilgan kun ham to'ldirilgan
    filled |= set((await db.execute(select(Hashar.day).where(Hashar.from_district_id == district_id, Hashar.status == "approved",
                                                             Hashar.day >= d0, Hashar.day < hi).distinct())).scalars())
    return work - filled


async def check_missed(db: AsyncSession, today: date | None = None) -> int:
    """Worker (soatda bir marta): yangi to'ldirilmagan kunlar — tuman bo'yicha bitta xabar. Qaytaradi: yangi kunlar soni."""
    today = today or _today()
    d0, d1 = today - timedelta(days=MISSED_LOOKBACK), today - timedelta(days=WINDOW_DAYS)
    dids = list((await db.execute(select(VehicleDay.district_id).where(VehicleDay.day >= d0, VehicleDay.day < d1).distinct())).scalars())
    n = 0
    for did in dids:
        done = set((await db.execute(select(ScheduleMissed.day).where(ScheduleMissed.district_id == did,
                                                                      ScheduleMissed.day >= d0))).scalars())
        new = sorted(await missed_days(db, did, d0, d1, today) - done)
        if not new:
            continue
        staff = ", ".join(await staff_names(db, did)) or "—"
        for day in new:
            db.add(ScheduleMissed(district_id=did, day=day, staff=staff[:500]))
        d = await db.get(District, did)
        params = {"district": d.name if d else str(did), "days": ", ".join(x.strftime("%d.%m.%Y") for x in new), "staff": staff,
                  "n": len(new)}
        msg = f"Grafik to'ldirilmadi: {params['district']} — {params['days']}. Mas'ul GPS xodimi: {staff}"
        situation.add(db, SituationLevel.warning, "schedule_missed", msg, params=params, district_id=did)
        from app.services import schedule
        for u in await schedule.change_recipients(db, did):
            notifications.add(db, u.id, "schedule_missed", msg, params=params)
        n += len(new)
    await situation.commit(db)
    await notifications.publish(db)
    return n
