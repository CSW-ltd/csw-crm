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
from app.models import (Customer, GpsObject, Mahalla, Request, User, Vehicle, ScheduleChange, VehicleDayOff, VehiclePosition, WorkSchedule, WorkScheduleMahalla,
                        WorkScheduleObject)
from app.models.enums import Role, SituationLevel
from app.services import access, notifications, situation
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
           "service": r.service, "mahalla_ids": r.mahalla_ids, "mahallas": r.mahallas, "object_ids": r.object_ids,
           "driver_text": r.driver_text if r.driver_id is None else None, "task": r.task, "hashar_id": r.hashar_id}
    if names is not None:
        out["mahalla_names"] = [names[i] for i in r.mahalla_ids if i in names]
    return out


CHANGE_REASON_MIN = 10
SERVICE_UZ = {"individual": "jismoniy", "legal": "yuridik"}


async def _change_summary(db: AsyncSession, district_id: int, vehicles: dict, drivers: dict, old_rows: list, old_off: list,
                          final: list, off_rows: list) -> str:
    """G1: eski va yangi grafik farqi — mashinalar bo'yicha qisqa matn (bo'sh — o'zgarish yo'q)."""
    def state(rows, offs, new: bool) -> dict:
        out = {}
        for r in rows:
            if new:
                rr, ids, _note, oids = r
                out[rr["vehicle_id"]] = ("w", rr.get("service", "legal"), rr.get("driver_id"), frozenset(ids), frozenset(oids))
            else:
                out[r.vehicle_id] = ("w", r.service, r.driver_id, frozenset(r.mahalla_ids), frozenset(r.object_ids))
        for o in offs:
            vid, why = (o if new else (o.vehicle_id, o.reason))
            out[vid] = ("off", why)
        return out
    a, b = state(old_rows, old_off, False), state(final, off_rows, True)
    if a == b:
        return ""
    names = await mahalla_map(db, district_id, active_only=False)
    dn = lambda d: drivers[d].full_name if d in drivers else "—"  # noqa: E731
    mn = lambda ids: ", ".join(sorted(names.get(i, f"#{i}") for i in ids))  # noqa: E731
    plate = lambda v: vehicles[v].plate if v in vehicles else f"#{v}"  # noqa: E731
    lines = []
    for vid in sorted(set(a) | set(b), key=plate):
        o, n = a.get(vid), b.get(vid)
        if o == n:
            continue
        parts = []
        if n is None:
            parts.append("jadvaldan olindi")
        elif n[0] == "off":
            parts.append(f"chiqmaydi ({n[1]})" if not o or o[0] != "off" else f"sabab: {n[1]}")
        elif not o or o[0] == "off":
            parts.append(f"ishga qo'yildi ({SERVICE_UZ.get(n[1], n[1])})")
            if n[3]:
                parts.append(f"+{mn(n[3])}")
        else:
            if o[1] != n[1]:
                parts.append(f"xizmat: {SERVICE_UZ.get(o[1], o[1])} → {SERVICE_UZ.get(n[1], n[1])}")
            if o[2] != n[2]:
                parts.append(f"haydovchi: {dn(o[2])} → {dn(n[2])}")
            if n[3] - o[3]:
                parts.append(f"+{mn(n[3] - o[3])}")
            if o[3] - n[3]:
                parts.append(f"−{mn(o[3] - n[3])}")
            if n[4] != o[4]:
                parts.append(f"obyektlar: +{len(n[4] - o[4])} / −{len(o[4] - n[4])}")
        lines.append(f"{plate(vid)}: " + ", ".join(parts))
    return "; ".join(lines)[:4000]


async def change_recipients(db: AsyncSession, district_id: int) -> list[User]:
    """G1: tuman managerlari, GPS rol rahbari(lar)i va adminlar (faol)."""
    users = (await db.execute(select(User).where(User.is_active.is_(True), (User.role == Role.admin) | (User.role == Role.manager)
                                                 | ((User.role == Role.gps) & User.is_head.is_(True))))).scalars()
    return [u for u in users if u.role != Role.manager or district_id in u.district_ids]


async def _record_change(db: AsyncSession, actor: User | None, district_id: int, day: date, reason: str, summary: str) -> None:
    from app.models import District
    d = await db.get(District, district_id)
    who = actor.full_name if actor else "tashqi integratsiya"
    params = {"district": d.name if d else str(district_id), "day": day.strftime("%d.%m.%Y"), "by": who, "reason": reason, "summary": summary}
    db.add(ScheduleChange(day=day, district_id=district_id, actor_id=actor.id if actor else None, reason=reason[:1000], summary=summary))
    msg = f"Grafik o'zgartirildi: {params['district']}, {params['day']} — {who}. Sabab: {reason}. {summary}"
    situation.add(db, SituationLevel.warning, "schedule_changed", msg, params=params, district_id=district_id,
                  actor_id=actor.id if actor else None)
    for u in await change_recipients(db, district_id):
        if actor is None or u.id != actor.id:
            notifications.add(db, u.id, "schedule_changed", msg, params=params, actor_id=actor.id if actor else None)


async def changes(db: AsyncSession, district_id: int, day: date) -> list[dict]:
    rows = (await db.execute(select(ScheduleChange, User.full_name).outerjoin(User, User.id == ScheduleChange.actor_id)
                             .where(ScheduleChange.district_id == district_id, ScheduleChange.day == day)
                             .order_by(ScheduleChange.id.desc()))).all()
    return [{"at": c.created_at.isoformat(timespec="seconds"), "by": n or "—", "reason": c.reason, "summary": c.summary} for c, n in rows]


async def is_locked(db: AsyncSession, district_id: int, day: date) -> bool:
    """G1: bugungi / o'tgan kun grafigi bir marta saqlangan — keyingi o'zgarish izoh bilan."""
    if day > today():
        return False
    q1 = select(WorkSchedule.id).where(WorkSchedule.district_id == district_id, WorkSchedule.day == day).limit(1)
    q2 = select(VehicleDayOff.id).where(VehicleDayOff.district_id == district_id, VehicleDayOff.day == day).limit(1)
    return bool((await db.execute(q1)).first() or (await db.execute(q2)).first())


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
                   off: list[dict] | None = None, change_reason: str | None = None,
                   repairs: list[dict] | None = None, repair_close: list[dict] | None = None) -> list[WorkSchedule]:
    """Kunning jadvalini to'liq almashtiradi. Har mashina va har haydovchi kuniga bir marta.
    Qator: mahalla_ids (faqat jismoniy xizmatda, shu tumanning faol mahallalari) va mahallas (izoh). Tashqi integratsiya
    faqat matn yuborsa (mahalla_ids yo'q) — matn mahallalarga moslanadi, topilmagani izohda qoladi.
    object_ids — МСП/konteynerlar (har ikki xizmatda); berilmasa (ТЕХ СВОДКА, tashqi integratsiya) — shu mashinaning
    shu kundagi eski biriktirishi saqlanadi.
    off (W3a Grafik) — «Chiqmaydi» mashinalar [{vehicle_id, reason}]; berilsa kunning ro'yxati to'liq almashtiriladi,
    berilmasa (ТЕХ СВОДКА, tashqi integratsiya) — ishga qo'yilgan mashina ro'yxatdan chiqadi, qolgani saqlanadi.
    G1: bugungi / o'tgan kunning saqlangan grafigi o'zgarsa — change_reason majburiy (xodim uchun; tashqi integratsiya — izohsiz),
    o'zgarish schedule_changes'ga yoziladi, Vaziyat paneli (schedule_changed) va manager / GPS rahbari / admin'ga bildirishnoma.
    G2: repairs — kunning «Nosoz» ro'yxati [{vehicle_id, reason}] (berilsa; yangisi — izoh ≥10, chiqqani — repair_close izohi ≥10);
    nosoz mashina ishga / «Chiqmaydi»ga qo'yilmaydi. Berilmasa (ТЕХ СВОДКА, nusxa, tashqi integratsiya) — nosoz mashinalar
    qatorlari tashlanadi. Xodim (actor) 15 kundan eski kunni faqat admin ochgan bo'lsa o'zgartiradi."""
    from app.services.gps import repairs as rp
    if actor is not None and not await rp.editable(db, district_id, day):
        raise invalid("schedule_too_old", f"{rp.WINDOW_DAYS} kundan eski grafik — admin ochishi kerak")
    vehicles = {v.id: v for v in (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id))).scalars()}
    broken = set((await rp.active(db, district_id, day)) if repairs is None else (o["vehicle_id"] for o in repairs))
    if repairs is None:
        rows = [r for r in rows if r["vehicle_id"] not in broken]
        off = None if off is None else [o for o in off if o["vehicle_id"] not in broken]
    else:
        for r in [*rows, *(off or [])]:
            if r["vehicle_id"] in broken:
                v = vehicles.get(r["vehicle_id"])
                raise conflict("vehicle_in_repair", f"{v.plate if v else r['vehicle_id']}: nosoz — avval «Nosozdan chiqarish»")
    drivers = {u.id: u for u in (await db.execute(select(User).where(User.role == Role.driver, User.district_id == district_id))).scalars()}
    seen_v, seen_d = set(), set()
    all_rows = await day_rows(db, district_id, day)
    old_rows = [w for w in all_rows if w.hashar_id is None]  # hashar qatorlari (boshqa tuman texnikasi) — hashar oynasida
    guests = {w.vehicle_id for w in all_rows if w.hashar_id is not None}
    rows = [r for r in rows if r["vehicle_id"] not in guests]
    from app.services.gps import hashar as hs
    away = {h.vehicle_id: h for h in await hs.lent(db, district_id, day)}
    for r in [*rows, *(off or [])]:
        if r["vehicle_id"] in away:
            v = vehicles.get(r["vehicle_id"])
            raise conflict("vehicle_on_hashar", f"{v.plate if v else r['vehicle_id']}: shu kuni hasharda (boshqa tumanda)")
    was = {w.driver_id for w in old_rows}  # o'sha kuni yozilgan haydovchi keyin arxivga o'tgan bo'lsa ham saqlanadi
    for r in rows:
        v = vehicles.get(r["vehicle_id"])
        if not v or not v.is_active:
            raise invalid("bad_vehicle", "Mashina shu tumanga tegishli emas yoki faol emas")
        if r["vehicle_id"] in seen_v:
            raise conflict("vehicle_twice", f"{v.plate} jadvalda ikki marta")
        seen_v.add(r["vehicle_id"])
        d = r.get("driver_id")
        if d is not None:
            if d not in drivers or not (drivers[d].is_active or d in was):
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
    old_objs = {w.vehicle_id: w.object_ids for w in old_rows}
    old_extra = {w.vehicle_id: (w.driver_text, w.task) for w in old_rows}  # UI yubormaydi — svodkadagi matn saqlanadi
    objs = {o.id for o in await object_list(db, district_id)}
    final = []
    for r, ids, note in prepared:
        oids = r.get("object_ids")
        oids = [i for i in old_objs.get(r["vehicle_id"], []) if i in objs] if oids is None else list(dict.fromkeys(oids))
        if any(i not in objs for i in oids):
            raise invalid("bad_object", "МСП / konteyner shu tumanga tegishli emas yoki faol emas")
        final.append((r, ids, note, oids))
    old_off = list((await db.execute(select(VehicleDayOff).where(VehicleDayOff.district_id == district_id,
                                                                  VehicleDayOff.day == day))).scalars())
    if off is None:  # eski ro'yxat saqlanadi, faqat endi ishga qo'yilganlar chiqariladi
        off_rows = [(o.vehicle_id, o.reason) for o in old_off if o.vehicle_id not in seen_v]
    summary = ""
    if day <= today() and (old_rows or old_off):
        summary = await _change_summary(db, district_id, vehicles, drivers, old_rows, old_off, final, off_rows)
        why = (change_reason or "").strip()
        if summary and actor is not None and len(why) < CHANGE_REASON_MIN:
            raise invalid("schedule_change_reason", "Saqlangan grafikni o'zgartirish sababini yozing")
    old = [w.id for w in old_rows]
    if old:  # SQLite'da FK kaskad o'chiq bo'lishi mumkin — bog'lanishlar aniq o'chiriladi
        await db.execute(delete(WorkScheduleMahalla).where(WorkScheduleMahalla.work_schedule_id.in_(old)))
        await db.execute(delete(WorkScheduleObject).where(WorkScheduleObject.work_schedule_id.in_(old)))
        await db.execute(delete(WorkSchedule).where(WorkSchedule.id.in_(old)))
        for w in old_rows:
            db.expunge(w)
    if old_off:
        await db.execute(delete(VehicleDayOff).where(VehicleDayOff.id.in_([o.id for o in old_off])))
        for o in old_off:
            db.expunge(o)
    for vid, why_off in off_rows:
        db.add(VehicleDayOff(day=day, district_id=district_id, vehicle_id=vid, reason=why_off, created_by_id=actor_id))
    for r, ids, note, oids in final:
        dt0, task0 = old_extra.get(r["vehicle_id"], (None, None))
        dtext = (r["driver_text"] if "driver_text" in r else dt0) if r.get("driver_id") is None else None
        task = r["task"] if "task" in r else task0
        db.add(WorkSchedule(day=day, district_id=district_id, vehicle_id=r["vehicle_id"], driver_id=r.get("driver_id"),
                            service=r.get("service", "legal"), mahallas=note, created_by_id=actor_id,
                            driver_text=(dtext or "").strip()[:150] or None, task=(task or "").strip()[:40] or None,
                            mahalla_rows=[WorkScheduleMahalla(mahalla_id=i) for i in ids],
                            object_rows=[WorkScheduleObject(object_id=i) for i in oids]))
    if summary:
        await _record_change(db, actor, district_id, day, (change_reason or "").strip() or "tashqi integratsiya", summary)
    if repairs is not None:
        await rp.notify(db, actor, district_id, day, await rp.apply(db, actor, district_id, day, repairs, repair_close or [], vehicles))
    from app.services.gps import waybills
    await waybills.sync(db, actor, district_id, day)  # W: yo'l varaqalari (o'zgarganlari qayta, eskisi bekor)
    await situation.commit(db)
    await notifications.publish(db)
    return await day_rows(db, district_id, day)


async def owner_rows(db: AsyncSession, district_id: int, d0: date, d1: date | None = None) -> list[WorkSchedule]:
    """Texnika (egasi tumani) uchun: tumanning o'z qatorlari + boshqa tumanga hasharga berilgan o'z texnikasi qatorlari [d0, d1]."""
    d1 = d1 or d0
    own = select(WorkSchedule).where(WorkSchedule.district_id == district_id, WorkSchedule.day >= d0, WorkSchedule.day <= d1,
                                     WorkSchedule.hashar_id.is_(None))
    away = (select(WorkSchedule).join(Vehicle, Vehicle.id == WorkSchedule.vehicle_id)
            .where(WorkSchedule.day >= d0, WorkSchedule.day <= d1, WorkSchedule.hashar_id.is_not(None), Vehicle.district_id == district_id))
    return list((await db.execute(own)).scalars()) + list((await db.execute(away)).scalars())


async def copy_day(db: AsyncSession, actor: User, district_id: int, day: date, from_day: date,
                   change_reason: str | None = None) -> list[WorkSchedule]:
    from app.services.gps import hashar as hs
    away = {h.vehicle_id for h in await hs.lent(db, district_id, day)}
    src = [r for r in await day_rows(db, district_id, from_day) if r.hashar_id is None and r.vehicle_id not in away]
    if not src:
        raise not_found("schedule")
    names = await mahalla_map(db, district_id)  # kechadan beri faolsizlangan mahalla / obyekt ko'chirilmaydi
    objs = {o.id for o in await object_list(db, district_id)}
    off = [{"vehicle_id": o.vehicle_id, "reason": o.reason} for o in await day_off(db, district_id, from_day) if o.vehicle_id not in away]
    return await save_day(db, actor, district_id, day, off=off, change_reason=change_reason, rows=[
        {"vehicle_id": r.vehicle_id, "driver_id": r.driver_id, "service": r.service, "mahallas": r.mahallas, "task": r.task,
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
