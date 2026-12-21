"""GPS ogohlantirishlari (PR-G1) — o'qish va «Ko'rdim». Yozadi gps-worker (app/gps/alerts.py).
«Ko'rdim»ni faqat hudud manageri bosadi, izoh majburiy (qaror 2026-12-16; oylik hisobot — alert_report.py); GPS xodimi / admin ko'radi.
Har ogohlantirishda texnika va obyekt: `vehicles` — davlat raqamlari, `places` — mahalla / МСП / konteyner nomlari (o'sha kun grafigidan).
Tartib: ko'rilmaganlar yuqorida; turi bo'yicha (kirmagan / o'zgarmagan → tashqarida → GPS yo'q); yangisi oldin."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import invalid, not_found
from app.db.base import utcnow
from app.models import GpsAlert, GpsObject, Mahalla, User, Vehicle, WorkSchedule, WorkScheduleUnmatched
from app.services import access, schedule

TZ = timezone(timedelta(hours=5))
ORDER = {"no_entry": 1, "cov_same": 1, "out_long": 2, "no_gps": 3, "gps_missing": 3, "sv_missing": 4, "sv_letters": 5,
         "zone_error": 6, "zone_drift": 6}  # zone_* — SmartGPS shartnoma geozonasi (app/gps/writer.py), note — geozona nomi


NOTE_MIN = 10


def _local(d: datetime | None) -> str | None:
    return d.replace(tzinfo=timezone.utc).astimezone(TZ).strftime("%H:%M") if d else None


def item(a: GpsAlert, plates: dict[int, str], names: dict[int, str], users: dict[int, str], now: datetime) -> dict:
    mins = a.value if a.kind in ("out_long", "no_gps") and a.ended_at else None
    if a.kind in ("out_long", "no_gps") and mins is None:
        mins = round(((a.ended_at or now) - a.started_at).total_seconds() / 60)
    return {"id": a.id, "kind": a.kind, "district_id": a.district_id, "day": a.day.isoformat(),
            "vehicle_id": a.vehicle_id, "plate": plates.get(a.vehicle_id) if a.vehicle_id else None, "note": a.note,
            "mahalla_id": a.mahalla_id, "mahalla": names.get(a.mahalla_id) if a.mahalla_id else None,
            "started": _local(a.started_at), "ended": _local(a.ended_at), "active": a.ended_at is None,
            "minutes": mins, "pct": a.value if a.kind == "cov_same" else None,
            "ack": {"by": users.get(a.acked_by, ""), "at": _local(a.acked_at), "note": a.ack_note} if a.acked_at else None}


async def _context(db: AsyncSession, alerts: list[GpsAlert]) -> dict[int, tuple[list[str], list[str]]]:
    """{ogohlantirish id: (texnika raqamlari, obyekt nomlari)} — o'sha kungi grafik va ТЕХ СВОДКАning bog'lanmagan qatorlaridan."""
    if not alerts:
        return {}
    dids, days = {a.district_id for a in alerts}, {a.day for a in alerts}
    rows = list((await db.execute(select(WorkSchedule).where(WorkSchedule.district_id.in_(dids), WorkSchedule.day.in_(days))
                                  .options(selectinload(WorkSchedule.vehicle)))).scalars())
    loose = {(u.district_id, u.day, u.plate_key): u for u in (await db.execute(select(WorkScheduleUnmatched).where(
        WorkScheduleUnmatched.district_id.in_(dids), WorkScheduleUnmatched.day.in_(days)))).scalars()}
    mnames = dict((await db.execute(select(Mahalla.id, Mahalla.name).where(Mahalla.district_id.in_(dids)))).all())
    oids = {o for r in rows for o in r.object_ids} or {-1}
    onames = dict((await db.execute(select(GpsObject.id, GpsObject.name).where(GpsObject.id.in_(oids)))).all())
    by_v = {(r.day, r.vehicle_id): r for r in rows}
    by_m: dict[tuple, list[str]] = {}
    for r in rows:
        for m in r.mahalla_ids:
            by_m.setdefault((r.day, m), []).append(r.vehicle.plate)
    plates = dict((await db.execute(select(Vehicle.id, Vehicle.plate).where(
        Vehicle.id.in_({a.vehicle_id for a in alerts if a.vehicle_id} or {-1})))).all())
    out = {}
    for a in alerts:
        if a.kind.startswith("zone_"):
            out[a.id] = ([], [a.note] if a.note else [])
            continue
        if a.mahalla_id:
            out[a.id] = (sorted(by_m.get((a.day, a.mahalla_id), [])), [mnames[a.mahalla_id]] if a.mahalla_id in mnames else [])
            continue
        r = by_v.get((a.day, a.vehicle_id)) if a.vehicle_id else None
        u = loose.get((a.district_id, a.day, a.key.partition(":")[2])) if r is None and a.kind == "sv_missing" else None
        places = [mnames[m] for m in (r.mahalla_ids if r else u.ids if u else []) if m in mnames]
        places += [onames[o] for o in (r.object_ids if r else []) if o in onames]
        text = (r.task or r.mahallas) if r else (u.task or u.mahallas) if u else None
        out[a.id] = ([plates[a.vehicle_id]] if a.vehicle_id in plates else [a.note] if a.note else [], places or ([text] if text else []))
    return out


async def _items(db: AsyncSession, alerts: list[GpsAlert]) -> list[dict]:
    vids = {a.vehicle_id for a in alerts if a.vehicle_id} or {-1}
    mids = {a.mahalla_id for a in alerts if a.mahalla_id} or {-1}
    uids = {a.acked_by for a in alerts if a.acked_by} or {-1}
    plates = dict((await db.execute(select(Vehicle.id, Vehicle.plate).where(Vehicle.id.in_(vids)))).all())
    names = dict((await db.execute(select(Mahalla.id, Mahalla.name).where(Mahalla.id.in_(mids)))).all())
    users = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(uids)))).all())
    now = utcnow()
    ctx = await _context(db, alerts)
    return [item(a, plates, names, users, now) | {"vehicles": ctx[a.id][0], "places": ctx[a.id][1]} for a in alerts]


async def list_day(db: AsyncSession, district_id: int, day: date) -> dict:
    rows = list((await db.execute(select(GpsAlert).where(GpsAlert.district_id == district_id, GpsAlert.day == day))).scalars())
    rows.sort(key=lambda a: (a.acked_at is not None, a.ended_at is not None, ORDER.get(a.kind, 9), -a.started_at.timestamp()))
    items = await _items(db, rows)
    return {"day": day.isoformat(), "district_id": district_id, "items": items,
            "open": sum(1 for x in items if x["active"] and not x["ack"])}


async def ack(db: AsyncSession, user: User, alert_id: int, note: str | None) -> dict:
    a = await db.get(GpsAlert, alert_id)
    if a is None:
        raise not_found("alert")
    access.check_scope(user, a.district_id)
    if a.acked_at is None:
        text = (note or "").strip()
        if len(text) < NOTE_MIN:
            raise invalid("alert_note_required", f"Izoh kamida {NOTE_MIN} belgi")
        a.acked_by, a.acked_at, a.ack_note = user.id, utcnow(), text[:300]
        await db.commit()
    return (await _items(db, [a]))[0]


class Feed:
    """Bugungi ochiq ogohlantirishlar soni o'zgarsa — tuman xonasiga `gps:alerts` (API'ning 15 soniyalik aylanishi)."""

    def __init__(self) -> None:
        self.seen: dict[int, tuple] | None = None

    async def changes(self, db: AsyncSession) -> dict[int, int]:
        day = schedule.today()
        q = (select(GpsAlert.district_id, func.max(GpsAlert.updated_at), func.count(),
                    func.sum(case((and_(GpsAlert.ended_at.is_(None), GpsAlert.acked_at.is_(None)), 1), else_=0)))
             .where(GpsAlert.day == day).group_by(GpsAlert.district_id))
        first = self.seen is None
        seen = self.seen or {}
        out: dict[int, int] = {}
        cur: dict[int, tuple] = {}
        for did, mx, n, open_ in (await db.execute(q)).all():
            cur[did] = (str(mx), n, int(open_ or 0))
            if not first and seen.get(did) != cur[did]:
                out[did] = int(open_ or 0)
        self.seen = cur
        return out
