"""W3a: Grafik (kunlik ish jadvali) — hafta lentasi va «Kecha fakt».

Qiymatlar kitob/agent bilan bitta manbadan: MFY — coverage_view.hourly (agent «Соатлик», kunlik qamrov %),
МСП/konteyner — gps_visits (xizmat ≥ visit_min_s, rejadagi obyektlar), yuridik — kecha yopilgan arizalar."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CoverageDay, GpsVisit, Request, VehicleDayOff, WorkSchedule
from app.models.enums import RequestStatus
from app.services import schedule
from app.services.gps import cov_settings, coverage_view


def _pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


async def week(db: AsyncSession, district_id: int, monday: date, now: datetime | None = None) -> list[dict]:
    """Du–Ya: jadval qatorlari soni, «Chiqmaydi» soni, kunlik MFY qamrovi % (faqat hisoblangan kunlar)."""
    days = [monday + timedelta(days=i) for i in range(7)]
    end = days[-1] + timedelta(days=1)
    rows = dict((await db.execute(select(WorkSchedule.day, func.count()).where(
        WorkSchedule.district_id == district_id, WorkSchedule.day >= monday, WorkSchedule.day < end)
        .group_by(WorkSchedule.day))).all())
    off = dict((await db.execute(select(VehicleDayOff.day, func.count()).where(
        VehicleDayOff.district_id == district_id, VehicleDayOff.day >= monday, VehicleDayOff.day < end)
        .group_by(VehicleDayOff.day))).all())
    computed = {d for (d,) in (await db.execute(select(CoverageDay.day).where(
        CoverageDay.district_id == district_id, CoverageDay.day >= monday, CoverageDay.day < end).distinct())).all()}
    today = schedule.today()
    from app.services.gps import repairs
    broken = await repairs.active_days(db, district_id, monday, end)
    missed = await repairs.missed_days(db, district_id, monday, end, today)
    out = []
    for d in days:
        pct = (await coverage_view.hourly(db, district_id, d, now))["kpi"]["pct"] if d in computed and d <= today else None
        out.append({"day": d, "rows": rows.get(d, 0), "off": off.get(d, 0), "pct": pct, "today": d == today,
                    "repair": len(broken.get(d, ())), "old": repairs.too_old(d, today), "missed": d in missed})
    return out


async def facts(db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict[int, dict]:
    """{mashina: kechagi fakt} — kecha jadvalda bo'lgan mashinalar uchun.
    mfy — biriktirilgan mahallalar kunlik qamrovi % (yig'indidan), obj — [borilgan, rejada], req — yopilgan arizalar,
    gps — GPS ma'lumoti bor-yo'qligi (MFY bo'yicha)."""
    y = day - timedelta(days=1)
    rows = await schedule.day_rows(db, district_id, y)
    if not rows:
        return {}
    out: dict[int, dict] = {r.vehicle_id: {"service": r.service, "mfy": None, "obj": None, "req": None, "gps": None} for r in rows}
    # MFY
    h = await coverage_view.hourly(db, district_id, y, now)
    acc: dict[int, list[int]] = {}
    for g in h["groups"]:
        for v in g["vehicles"]:
            f = out.get(v["vehicle_id"])
            if f is None:
                continue
            f["gps"] = bool(f["gps"]) or v["has_gps"]
            if g["end"] is not None:
                a = acc.setdefault(v["vehicle_id"], [0, 0])
                a[0] += g["end"]
                a[1] += g["total"]
    for vid, (x, t) in acc.items():
        out[vid]["mfy"] = _pct(x, t)
    # МСП / konteyner: rejadagi obyektlardan xizmat ko'rsatilganlari
    plan = {r.vehicle_id: set(r.object_ids) for r in rows if r.object_ids}
    if plan:
        mn = int((await cov_settings.get(db))["visit_min_s"])
        done: dict[int, set[int]] = {}
        for vid, oid in (await db.execute(select(GpsVisit.vehicle_id, GpsVisit.object_id).where(
                GpsVisit.district_id == district_id, GpsVisit.day == y, GpsVisit.dur_s >= mn,
                GpsVisit.vehicle_id.in_(list(plan)), GpsVisit.object_id.is_not(None)))).all():
            done.setdefault(vid, set()).add(oid)
        for vid, objs in plan.items():
            out[vid]["obj"] = [len(done.get(vid, set()) & objs), len(objs)]
    # yuridik: kecha (Toshkent kuni) yopilgan arizalar
    legal = [r.vehicle_id for r in rows if r.service == "legal"]
    if legal:
        t0 = datetime.combine(y, datetime.min.time()) - timedelta(hours=5)
        n = dict((await db.execute(select(Request.vehicle_id, func.count()).where(
            Request.vehicle_id.in_(legal), Request.status.in_([RequestStatus.done, RequestStatus.suspect]),
            Request.finished_at >= t0, Request.finished_at < t0 + timedelta(days=1)).group_by(Request.vehicle_id))).all())
        for vid in legal:
            out[vid]["req"] = n.get(vid, 0)
    return out
