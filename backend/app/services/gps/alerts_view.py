"""GPS ogohlantirishlari (PR-G1) — o'qish va «Ko'rdim». Yozadi gps-worker (app/gps/alerts.py).
Tartib: ko'rilmaganlar yuqorida; turi bo'yicha (kirmagan / o'zgarmagan → tashqarida → GPS yo'q); yangisi oldin."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.db.base import utcnow
from app.models import GpsAlert, Mahalla, User, Vehicle
from app.services import access, schedule

TZ = timezone(timedelta(hours=5))
ORDER = {"no_entry": 1, "cov_same": 1, "out_long": 2, "no_gps": 3, "gps_missing": 3, "sv_missing": 4, "sv_letters": 5}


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


async def _items(db: AsyncSession, alerts: list[GpsAlert]) -> list[dict]:
    vids = {a.vehicle_id for a in alerts if a.vehicle_id} or {-1}
    mids = {a.mahalla_id for a in alerts if a.mahalla_id} or {-1}
    uids = {a.acked_by for a in alerts if a.acked_by} or {-1}
    plates = dict((await db.execute(select(Vehicle.id, Vehicle.plate).where(Vehicle.id.in_(vids)))).all())
    names = dict((await db.execute(select(Mahalla.id, Mahalla.name).where(Mahalla.id.in_(mids)))).all())
    users = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(uids)))).all())
    now = utcnow()
    return [item(a, plates, names, users, now) for a in alerts]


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
        a.acked_by, a.acked_at, a.ack_note = user.id, utcnow(), (note or "").strip()[:300] or None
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
