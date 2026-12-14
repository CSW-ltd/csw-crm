"""O'tgan kunlarni qayta hisoblash (backfill): ТЕХ СВОДКА importi bilan grafigi kiritilgan kunlar uchun MFY qamrovi, texnika va
МСП/konteyner tashriflari — worker ishlatadigan aynan o'sha `run_day` funksiyalari bilan (SmartGPS'dan faqat o'qish).

Faqat gps-worker konteynerida ishga tushiriladi (API SmartGPS'ga chiqmaydi):
    python -m app.gps.backfill                         # barcha GPS ulangan tumanlar, grafigi bor barcha o'tgan kunlar
    python -m app.gps.backfill --district 7 --from 2026-10-25 --to 2026-12-10
    python -m app.gps.backfill --force                 # yakunlangan kunlar ham qayta hisoblanadi
    python -m app.gps.backfill --only coverage,texnika

Kunlar eskidan yangiga ketma-ket (MFY qamrovi haftada oldingi kun yakunidan davom etadi), bittadan — SmartGPS'ga yuk oz.
Bugungi kun hisoblanmaydi (uni worker o'zi hisoblaydi). Ogohlantirishlar o'tgan kunlar uchun yaratilmaydi.
Bitta kun / bo'lim xatosi boshqalarini to'xtatmaydi."""
import argparse
import asyncio
import logging
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.base import utcnow
from app.gps import coverage, live, texnika, tokens, visits
from app.models import CoverageDay, GpsSource, GpsVisitDay, VehicleDay, WorkSchedule

log = logging.getLogger("gps_backfill")
PARTS = ("coverage", "texnika", "visits")


async def _done(db, part: str, did: int, day: date) -> bool:
    if part == "coverage":
        return await coverage._finalized(db, did, day)
    if part == "texnika":
        rows = list((await db.execute(select(VehicleDay.final).where(VehicleDay.district_id == did, VehicleDay.day == day))).scalars())
        return bool(rows) and all(rows)
    return bool((await db.execute(select(GpsVisitDay.final).where(GpsVisitDay.district_id == did,
                                                                  GpsVisitDay.day == day))).scalar_one_or_none())


async def plan(sessionmaker: async_sessionmaker, district: int | None, d_from: date | None, d_to: date | None,
               today: date) -> dict[int, list[date]]:
    """{tuman: [kun]} — GPS ulangan tumanlar, grafigi bor o'tgan kunlar."""
    async with sessionmaker() as db:
        srcs = (await db.execute(select(GpsSource).where(GpsSource.is_active.is_(True), GpsSource.district_id.is_not(None)))).scalars()
        dids = sorted({s.district_id for s in srcs if tokens.candidates(s)})
        if district is not None:
            dids = [d for d in dids if d == district]
        out = {}
        for did in dids:
            q = select(WorkSchedule.day).where(WorkSchedule.district_id == did, WorkSchedule.day < today).distinct()
            if d_from:
                q = q.where(WorkSchedule.day >= d_from)
            if d_to:
                q = q.where(WorkSchedule.day <= d_to)
            out[did] = sorted((await db.execute(q)).scalars())
        return out


async def run(sessionmaker: async_sessionmaker, district: int | None = None, d_from: date | None = None, d_to: date | None = None,
              force: bool = False, only: tuple[str, ...] = PARTS, runners: dict | None = None) -> list[dict]:
    """Qaytaradi: [{district_id, day, coverage, texnika, visits}] — har bo'lim: "ok" / "skip" (yakunlangan) / "xato: ..."."""
    today = coverage.local_now(utcnow()).date()
    jobs = await plan(sessionmaker, district, d_from, d_to, today)
    return await run_jobs(sessionmaker, jobs, PARTS if force else (), only, runners)


async def run_jobs(sessionmaker: async_sessionmaker, jobs: dict[int, list[date]], forced: tuple[str, ...] = (),
                   only: tuple[str, ...] = PARTS, runners: dict | None = None) -> list[dict]:
    """{tuman: [kun]} — eskidan yangiga; `forced` bo'limlari yakunlangan bo'lsa ham qayta hisoblanadi (G2 navbati ham shu)."""
    own = runners is None
    runners = runners or {"coverage": coverage.Runner(live.LivePoller()), "texnika": texnika.Runner(live.LivePoller()),
                          "visits": visits.Runner(live.LivePoller())}
    report = []
    try:
        for did, days in jobs.items():
            log.info("tuman %s: %s kun", did, len(days))
            for day in sorted(days):
                res = {"district_id": did, "day": day.isoformat()}
                for part in PARTS:
                    if part not in only:
                        continue
                    async with sessionmaker() as db:
                        try:
                            if part not in forced and await _done(db, part, did, day):
                                res[part] = "skip"
                                continue
                            r = await runners[part].run_day(db, did, day, utcnow())
                            res[part] = "ok" if r.get("final", True) else "ok (yakunlanmagan)"
                            if r.get("error"):
                                res[part] = f"xato: {r['error']}"
                        except Exception as e:  # noqa: BLE001 — bitta kun xatosi boshqalarini to'xtatmasin
                            await db.rollback()
                            res[part] = f"xato: {e}"[:200]
                if "coverage" in runners and hasattr(runners["coverage"], "forget_before"):
                    runners["coverage"].forget_before(day + timedelta(days=1))  # izlar keshi xotirada to'planmasin
                log.info("%s %s — %s", did, day, ", ".join(f"{p}: {res[p]}" for p in PARTS if p in res))
                report.append(res)
    finally:
        if own:
            for r in runners.values():
                await r.poller.close()
    return report


async def _main() -> None:
    ap = argparse.ArgumentParser(description="O'tgan kunlar: MFY qamrovi, texnika, МСП/konteyner tashriflarini qayta hisoblash")
    ap.add_argument("--district", type=int)
    ap.add_argument("--from", dest="d_from", type=date.fromisoformat)
    ap.add_argument("--to", dest="d_to", type=date.fromisoformat)
    ap.add_argument("--force", action="store_true", help="yakunlangan kunlar ham qayta hisoblanadi")
    ap.add_argument("--only", default=",".join(PARTS), help="coverage,texnika,visits")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    only = tuple(x.strip() for x in a.only.split(",") if x.strip() in PARTS)
    from app.db.session import SessionLocal, engine
    try:
        rep = await run(SessionLocal, a.district, a.d_from, a.d_to, a.force, only)
    finally:
        await engine.dispose()
    bad = [r for r in rep if any(str(r.get(p, "")).startswith("xato") for p in PARTS)]
    print(f"Tayyor: {len(rep)} tuman-kun, xatoli: {len(bad)}")
    for r in bad:
        print("  ", r)


if __name__ == "__main__":
    asyncio.run(_main())
