"""G2: «15 kunni qayta hisoblash» — GPS xodimi kech to'ldirgan / o'zgartirgan grafik kunlari uchun MFY qamrovi va tashriflarni
navbatga qo'yadi (`gps_recalc_jobs`), gps-worker bajaradi (`app/gps/recalc.py`, API SmartGPS'ga chiqmaydi).

Qayta hisoblanadigan kun: oxirgi 15 kun (yoki admin ochgan kun) ichida grafigi bor va qamrovi hisoblanmagan / yakunlanmagan /
grafik qamrovdan keyin saqlangan — va shu haftaning keyingi grafikli kunlari (qamrov hafta boshidan davom etadi)."""
from __future__ import annotations

import json
from datetime import date, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid
from app.models import CoverageDay, GpsRecalcJob, ScheduleUnlock, User, WorkSchedule
from app.services.gps.repairs import WINDOW_DAYS

OPEN = ("queued", "running")


async def candidates(db: AsyncSession, district_id: int, today: date | None = None) -> list[date]:
    from app.services import schedule
    today = today or schedule.today()
    lo = today - timedelta(days=WINDOW_DAYS)
    unl = list((await db.execute(select(ScheduleUnlock.day).where(ScheduleUnlock.district_id == district_id))).scalars())
    sched = dict((await db.execute(select(WorkSchedule.day, func.max(WorkSchedule.created_at)).where(
        WorkSchedule.district_id == district_id, WorkSchedule.day < today,
        or_(WorkSchedule.day >= lo, WorkSchedule.day.in_(unl or [date(1970, 1, 1)]))).group_by(WorkSchedule.day))).all())
    if not sched:
        return []
    cov = {d: (int(f or 0), c) for d, f, c in (await db.execute(select(
        CoverageDay.day, func.min(CoverageDay.final), func.max(CoverageDay.computed_at)).where(
        CoverageDay.district_id == district_id, CoverageDay.day.in_(list(sched))).group_by(CoverageDay.day))).all()}
    stale = {d for d, saved in sched.items() if d not in cov or not cov[d][0] or (saved and cov[d][1] and saved > cov[d][1])}
    out = set(stale)
    for d in stale:  # shu haftaning keyingi kunlari
        mon = d - timedelta(days=d.weekday())
        out |= {x for x in sched if d < x < mon + timedelta(days=7)}
    return sorted(out)


def job_out(j: GpsRecalcJob | None) -> dict | None:
    if j is None:
        return None
    return {"id": j.id, "status": j.status, "days": json.loads(j.days), "created_at": j.created_at.isoformat(timespec="seconds"),
            "finished_at": j.finished_at.isoformat(timespec="seconds") if j.finished_at else None,
            "result": json.loads(j.result) if j.result else None}


async def _last(db: AsyncSession, district_id: int) -> GpsRecalcJob | None:
    return (await db.execute(select(GpsRecalcJob).where(GpsRecalcJob.district_id == district_id)
                             .order_by(GpsRecalcJob.id.desc()).limit(1))).scalar_one_or_none()


async def state(db: AsyncSession, district_id: int) -> dict:
    return {"candidates": await candidates(db, district_id), "job": job_out(await _last(db, district_id)), "window_days": WINDOW_DAYS}


async def enqueue(db: AsyncSession, actor: User, district_id: int) -> dict:
    last = await _last(db, district_id)
    if last is not None and last.status in OPEN:
        raise conflict("recalc_running", "Qayta hisoblash allaqachon navbatda")
    days = await candidates(db, district_id)
    if not days:
        raise invalid("recalc_nothing", "Qayta hisoblanadigan kun yo'q")
    db.add(GpsRecalcJob(district_id=district_id, days=json.dumps([d.isoformat() for d in days]), requested_by_id=actor.id))
    await db.commit()
    return await state(db, district_id)
