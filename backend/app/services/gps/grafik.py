"""W3a: Grafik (kunlik ish jadvali) — hafta lentasi. MFY qamrovi kitob / agent bilan bitta manbadan (coverage_view.hourly)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CoverageDay, VehicleDayOff, WorkSchedule
from app.services import schedule
from app.services.gps import coverage_view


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
