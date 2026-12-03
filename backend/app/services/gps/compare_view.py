"""«GPS nazorat» — tumanlar solishtiruvi (GPS PR-G3, qaror №34): admin — barcha tumanlar, manager — o'z tumanlari. Faqat o'qish.
Har tuman: bugungi va kechagi qamrov, 7 kunlik yakuniy qamrov («Соатлик» qoidasi — hafta boshidan davom etuvchi), texnika,
ochiq ogohlantirishlar, GPS'siz mashinalar, biriktirilmagan mahallalar, turib qolgan texnika, oxirgi hisob vaqti."""
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models import CoverageDay, District, GpsSource, User
from app.services import access, schedule
from app.services.gps import alerts_view, coverage_view, texnika_view
from app.services.gps.coverage_view import _ok, _sticks, week_start

STALE_S = 900


def _week_pcts(rows: list[CoverageDay], sticks: dict[int, set[int]], days: list[date]) -> dict[date, float | None]:
    """Har kunning yakuniy tuman qamrovi %: shu kun hisoblangan mahallalar, hafta boshidan o'tilgan tayoqchalar bilan."""
    by_day: dict[date, list[CoverageDay]] = {}
    for r in rows:
        by_day.setdefault(r.day, []).append(r)
    out: dict[date, float | None] = {}
    for d in days:
        todays = by_day.get(d) or []
        done = tot = 0
        for r in todays:
            jami = sticks.get(r.mahalla_id, set())
            if not jami:
                continue
            prev: set[int] = set()
            for x in rows:
                if x.mahalla_id == r.mahalla_id and week_start(d) <= x.day < d:
                    prev |= set(_ok(x))
            done += len((prev | set(_ok(r))) & jami)
            tot += len(jami)
        out[d] = round(100 * done / tot, 1) if tot else None
    return out


async def compare(db: AsyncSession, user: User, day: date, now: datetime | None = None) -> dict:
    now = now or utcnow()
    scope = access.scope(user)
    q = (select(District).join(GpsSource, GpsSource.district_id == District.id)
         .where(District.is_active.is_(True), GpsSource.is_active.is_(True)).distinct().order_by(District.name))
    if scope is not None:
        q = q.where(District.id.in_(scope or {-1}))
    districts = list((await db.execute(q)).scalars())
    days = [day - timedelta(days=i) for i in range(6, -1, -1)]
    first = min(week_start(days[0]), days[0])
    out = []
    for d in districts:
        h = await coverage_view.hourly(db, d.id, day, now)
        sticks = await _sticks(db, d.id)
        rows = list((await db.execute(select(CoverageDay).where(CoverageDay.district_id == d.id, CoverageDay.day >= first,
                                                                CoverageDay.day <= day))).scalars())
        week = _week_pcts(rows, sticks, days)
        vehicles = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"]}
        went = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"] if v["first_in"]}
        tex = await texnika_view.report(db, d.id, day)
        al = await alerts_view.list_day(db, d.id, day)
        computed = h["computed_at"]
        stale = day == schedule.today() and bool(h["groups"]) and (
            computed is None or (now - datetime.fromisoformat(computed)).total_seconds() > STALE_S)
        out.append({"district_id": d.id, "name": d.name, "pct": h["kpi"]["pct"], "yesterday": week.get(day - timedelta(days=1)),
                    "week": [{"day": x.isoformat(), "pct": week[x]} for x in days],
                    "vehicles": len(vehicles), "went": len(went), "alerts": al["open"], "no_gps": len(h["kpi"]["no_gps"]),
                    "unassigned": h["kpi"]["unassigned"], "idle": tex["kpi"]["idle"], "computed_at": computed, "stale": stale,
                    "assigned": h["kpi"]["assigned"]})
    out.sort(key=lambda x: (x["pct"] is None, x["pct"] if x["pct"] is not None else 0, x["name"]))
    return {"day": day.isoformat(), "districts": out}
