"""G2: gps-worker — «15 kunni qayta hisoblash» navbatini bajaradi (MFY qamrovi va tashriflar majburan, texnika — yo'q bo'lsa).
Worker qayta ishga tushsa «running» qolgan navbat qaytadan bajariladi. Tugagach so'ragan xodimga bildirishnoma."""
import json
import logging
from datetime import date

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.base import utcnow
from app.gps import backfill
from app.models import District, GpsRecalcJob
from app.services import notifications

log = logging.getLogger("gps_recalc")


async def reset_running(sessionmaker: async_sessionmaker) -> None:
    async with sessionmaker() as db:
        await db.execute(update(GpsRecalcJob).where(GpsRecalcJob.status == "running").values(status="queued"))
        await db.commit()


async def tick(sessionmaker: async_sessionmaker, runners: dict | None = None) -> int:
    """Navbatdagi bitta ishni bajaradi. Qaytaradi: hisoblangan kunlar soni (ish bo'lmasa — 0)."""
    async with sessionmaker() as db:
        job = (await db.execute(select(GpsRecalcJob).where(GpsRecalcJob.status == "queued").order_by(GpsRecalcJob.id)
                                .limit(1))).scalar_one_or_none()
        if job is None:
            return 0
        job.status, job.started_at = "running", utcnow()
        jid, did, days = job.id, job.district_id, [date.fromisoformat(x) for x in json.loads(job.days)]
        await db.commit()
    status, result = "done", {}
    try:
        rep = await backfill.run_jobs(sessionmaker, {did: days}, forced=("coverage", "visits"), runners=runners)
        bad = [r for r in rep if any(str(r.get(p, "")).startswith("xato") for p in backfill.PARTS)]
        result = {"days": len(rep), "errors": len(bad), "error_days": [r["day"] for r in bad][:31]}
    except Exception as e:  # noqa: BLE001
        log.exception("qayta hisoblash %s", jid)
        status, result = "error", {"days": 0, "errors": 1, "error": str(e)[:300]}
    async with sessionmaker() as db:
        job = await db.get(GpsRecalcJob, jid)
        job.status, job.finished_at, job.result = status, utcnow(), json.dumps(result)
        if job.requested_by_id:
            d = await db.get(District, did)
            params = {"district": d.name if d else str(did), "n": result.get("days", 0), "errors": result.get("errors", 0)}
            notifications.add(db, job.requested_by_id, "recalc_done",
                              f"Qayta hisoblash tugadi: {params['district']} — {params['n']} kun, xatoli: {params['errors']}", params=params)
        await db.commit()
        await notifications.publish(db)
    return len(days)
