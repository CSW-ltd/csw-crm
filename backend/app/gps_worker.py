"""gps-worker: SmartGPS/Wialon bilan ishlaydigan YAGONA jarayon (alohida konteyner, o'sha api rasmi).

    python -m app.gps_worker

Har 30 soniyada: heartbeat (admin panelida «Worker ishlayapti») → token tekshiruvi (har soatda, yangi token — darhol; o'lsa
zaxiraga o'tish va adminlarga ogohlantirish — app/gps/tokens.py) → sinxronlash kerak bo'lgan manbalar (yangi token, «Hozir
sinxronlash», kunlik GPS_SYNC_TIME). API jarayoni SmartGPS'ga chiqmaydi — faqat bazaga belgi qo'yadi, worker bajaradi.
Jonli joylashuv (PR-C, alohida aylanish): har 60 soniyada har bir ulangan manbadan mashinalarning oxirgi pozitsiyasi →
vehicle_positions + vehicle_tracks (app/gps/live.py); kuniga bir marta 6 oydan eski izlar o'chiriladi. Sinxronlash uzoq
davom etsa ham jonli joylashuv to'xtamaydi.
MFY qamrovi (PR-E, alohida aylanish, o'z sessiyasi bilan): har 5 daqiqada jadvaldagi mashinalar
xabarlari → coverage_days / coverage_vehicles (app/gps/coverage.py), keyin ogohlantirishlar (app/gps/alerts.py;
«GPS signali yo'q» — jonli aylanishdan keyin har daqiqada).
Texnika hisoboti (PR-F, alohida aylanish): soatda bir marta smena va SmartGPS shablonlari → vehicle_days (app/gps/texnika.py).
МСП/konteyner tashriflari (H3, alohida aylanish): har 30 daqiqada SmartGPS tashrif shablonlari → gps_visits (app/gps/visits.py).
GPS arxivi (A bosqich, alohida aylanish): kechasi yakunlangan kunning xom xabarlari → S3 (app/gps/archive.py); standart — o'chiq.
Shartnoma geozonalari → SmartGPS (2026-12-21, alohida aylanish, har 30 s): yozish tokeni tekshiruvi, admin sinov yozuvi, navbat,
soatda bir marta drift (app/gps/writer.py — o'qish klientidan alohida, o'z ruxsat ro'yxati bilan)."""
import asyncio
import logging
import signal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import secretbox
from app.core.config import get_settings
from app.db.base import utcnow
from app.gps import alerts, archive, coverage, live, reports, texnika, tokens, trails, visits, zone_writer
from app.gps.sync import due, sync_source
from app.models import AppSetting, GpsSource

log = logging.getLogger("gps_worker")
HEARTBEAT = "gps_worker_seen"
TICK_S = 30


async def heartbeat(db) -> None:
    row = await db.get(AppSetting, HEARTBEAT)
    stamp = utcnow().isoformat(timespec="seconds")
    if row:
        row.value = stamp
    else:
        db.add(AppSetting(key=HEARTBEAT, value=stamp))
    await db.commit()


async def tick(sessionmaker: async_sessionmaker, *, transport=None) -> int:
    """Bir aylanish. Qaytaradi: nechta manba sinxronlandi."""
    s = get_settings()
    async with sessionmaker() as db:
        await heartbeat(db)
        now = utcnow()
        rows = list((await db.execute(select(GpsSource).order_by(GpsSource.id))).scalars())
        ids = [src.id for src in rows if due(src, now, s.gps_sync_time)]  # tekshiruvdan oldin: yangi (pending) token ham sinxronlanadi
        checks = [src.id for src in rows if tokens.need_check(src, now)]
    for sid in checks:  # har soatlik token tekshiruvi (yangi token — darhol); o'lsa zaxiraga o'tish va ogohlantirish
        async with sessionmaker() as db:
            try:
                await tokens.check_source(db, await db.get(GpsSource, sid), transport=transport)
            except Exception:
                log.exception("token tekshiruvi %s: kutilmagan xato", sid)
                await db.rollback()
    n = 0
    for sid in ids:
        async with zone_writer.source_lock(sid), sessionmaker() as db:  # geozona yozilayotganda sinxron eski holatni o'qimasin
            src = await db.get(GpsSource, sid)
            try:
                lg = await sync_source(db, src, transport=transport)
                log.info("sinxron %s: %s", src.server, "ok" if lg.ok else lg.error)
            except Exception:  # kutilmagan xato — keyingi manbalar to'xtamasin
                log.exception("sinxron %s: kutilmagan xato", sid)
                await db.rollback()
                src = await db.get(GpsSource, sid)
                src.sync_requested_at, src.last_error = None, "Kutilmagan xato (worker jurnalini ko'ring)"
                await db.commit()
        n += 1
    return n


async def live_tick(sessionmaker: async_sessionmaker, poller: live.LivePoller) -> int:
    """Jonli aylanish: har bir faol, tokeni ishlaydigan manbadan oxirgi pozitsiyalar. Qaytaradi: yangi nuqtalar soni."""
    async with sessionmaker() as db:
        ids = [src.id for src in (await db.execute(select(GpsSource).where(GpsSource.is_active.is_(True))
                                                   .order_by(GpsSource.id))).scalars() if tokens.candidates(src)]
    n = 0
    for sid in ids:
        async with sessionmaker() as db:
            try:
                n += await poller.poll(db, await db.get(GpsSource, sid))
            except Exception as e:  # noqa: BLE001 — bitta manba xatosi boshqalarini to'xtatmasin
                log.warning("jonli %s: %s", sid, e)
                await db.rollback()
    return n


async def live_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    poller = live.LivePoller()
    purged_on = None
    try:
        while not stop.is_set():
            try:
                await live_tick(sessionmaker, poller)
                try:
                    await alerts.gps_tick(sessionmaker)  # PR-G1: «GPS signali yo'q» ogohlantirishlari
                except Exception:
                    log.exception("ogohlantirishlar (no_gps) xatosi")
                today = utcnow().date()
                if purged_on != today:
                    async with sessionmaker() as db:
                        k = await live.purge_tracks(db)
                    purged_on = today
                    if k:
                        log.info("eski izlar o'chirildi: %s", k)
            except Exception:
                log.exception("jonli aylanish xatosi")
            try:
                await asyncio.wait_for(stop.wait(), live.POLL_EVERY.total_seconds())
            except asyncio.TimeoutError:
                pass
    finally:
        await poller.close()


async def coverage_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    runner = coverage.Runner(live.LivePoller())  # o'z sessiyalari — jonli so'rovlar bilan to'qnashmasin
    try:
        while not stop.is_set():
            try:
                n = await coverage.tick(sessionmaker, runner)
                if n:
                    log.info("qamrov: %s tuman-kun hisoblandi", n)
            except Exception:
                log.exception("qamrov aylanishi xatosi")
            try:
                await asyncio.wait_for(stop.wait(), coverage.EVERY.total_seconds())
            except asyncio.TimeoutError:
                pass
    finally:
        await runner.poller.close()


async def texnika_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    """Texnika hisoboti (PR-F): har 5 daqiqada tekshiradi, hisob esa soatda bir marta (06:05–18:05) va kecha — 10:05 da yakun."""
    runner = texnika.Runner(live.LivePoller())
    try:
        while not stop.is_set():
            try:
                n = await texnika.tick(sessionmaker, runner)
                if n:
                    log.info("texnika: %s tuman-kun hisoblandi", n)
            except Exception:
                log.exception("texnika aylanishi xatosi")
            try:
                await asyncio.wait_for(stop.wait(), coverage.EVERY.total_seconds())
            except asyncio.TimeoutError:
                pass
    finally:
        await runner.poller.close()


async def recalc_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    """G2: «15 kunni qayta hisoblash» navbati (har 30 s tekshiradi), hashar so'rovlari muddati va soatda bir marta — to'ldirilmagan
    grafik ogohlantirishi."""
    from app.gps import recalc
    from app.services.gps import repairs
    runners = {"coverage": coverage.Runner(live.LivePoller()), "texnika": texnika.Runner(live.LivePoller()),
               "visits": visits.Runner(live.LivePoller())}
    last_missed = 0.0
    try:
        await recalc.reset_running(sessionmaker)
        while not stop.is_set():
            try:
                n = await recalc.tick(sessionmaker, runners)
                if n:
                    log.info("qayta hisoblash: %s kun", n)
            except Exception:
                log.exception("qayta hisoblash xatosi")
            try:  # hashar: javob muddati o'tgan so'rovlar
                from app.services.gps import hashar
                async with sessionmaker() as db:
                    if h := await hashar.expire(db):
                        log.info("hashar: %s so'rov muddati o'tdi", h)
            except Exception:
                log.exception("hashar muddati tekshiruvi xatosi")
            if asyncio.get_running_loop().time() - last_missed >= 3600:
                last_missed = asyncio.get_running_loop().time()
                try:
                    async with sessionmaker() as db:
                        if m := await repairs.check_missed(db):
                            log.info("to'ldirilmagan grafik: %s kun", m)
                except Exception:
                    log.exception("to'ldirilmagan grafik tekshiruvi xatosi")
            try:
                await asyncio.wait_for(stop.wait(), 30)
            except asyncio.TimeoutError:
                pass
    finally:
        for r in runners.values():
            await r.poller.close()


async def archive_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    """GPS arxivi: faqat admin yoqqanda va tungi oraliqda. Xatosi boshqa aylanishlarga ta'sir qilmaydi."""
    from app.services.storage import MinioStorage
    runner = None
    try:
        while not stop.is_set():
            n = 0
            try:
                if runner is None:
                    runner = archive.Runner(live.LivePoller(), MinioStorage(get_settings()))
                n = await runner.tick(sessionmaker, stop=stop)
                if n:
                    log.info("arxiv: %s mashina-kun olindi", n)
            except Exception:
                log.exception("arxiv aylanishi xatosi")
            try:
                await asyncio.wait_for(stop.wait(), 1 if n else 60)
            except asyncio.TimeoutError:
                pass
    finally:
        if runner is not None:
            await runner.poller.close()


async def trails_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    """Treklar (G2): admin yoqqan tumanlarda to'liq kunlik iz. Xatosi boshqa aylanishlarga ta'sir qilmaydi."""
    runner = trails.Runner(live.LivePoller())
    try:
        while not stop.is_set():
            n = 0
            try:
                n = await trails_tick(sessionmaker, runner, stop)
            except Exception:
                log.exception("iz aylanishi xatosi")
            try:
                await asyncio.wait_for(stop.wait(), 1 if n else 30)
            except asyncio.TimeoutError:
                pass
    finally:
        await runner.poller.close()


async def trails_tick(sessionmaker: async_sessionmaker, runner: trails.Runner, stop: asyncio.Event) -> int:
    n = await runner.tick(sessionmaker, stop=stop)
    if n:
        log.info("izlar: %s mashina-kun to'ldirildi", n)
    return n


async def reports_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    """Hisobotlar (G3): xodimlar navbatga qo'ygan SmartGPS shablonlari — bittadan, alohida sessiyada."""
    runner = reports.Runner(live.LivePoller())
    try:
        await reports.reset_running(sessionmaker)
        while not stop.is_set():
            n = 0
            try:
                n = await runner.tick(sessionmaker)
            except Exception:
                log.exception("hisobot aylanishi xatosi")
            try:
                await asyncio.wait_for(stop.wait(), 0.5 if n else 3)
            except asyncio.TimeoutError:
                pass
    finally:
        await runner.poller.close()


async def visits_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    """МСП/konteyner tashriflari (H3): har 5 daqiqada tekshiradi, SmartGPS'dan esa har 30 daqiqada (agent msp_qamrov.py)."""
    runner = visits.Runner(live.LivePoller())
    try:
        while not stop.is_set():
            try:
                n = await visits.tick(sessionmaker, runner)
                if n:
                    log.info("tashriflar: %s tuman-kun hisoblandi", n)
            except Exception:
                log.exception("tashrif aylanishi xatosi")
            try:
                await asyncio.wait_for(stop.wait(), coverage.EVERY.total_seconds())
            except asyncio.TimeoutError:
                pass
    finally:
        await runner.poller.close()


async def zone_write_loop(sessionmaker: async_sessionmaker, stop: asyncio.Event) -> None:
    """Shartnoma geozonalari (2026-12-21): navbat har 30 s, drift — soatda bir marta. Xatosi boshqa aylanishlarga ta'sir qilmaydi."""
    from app.gps import writer
    last_drift = 0.0
    while not stop.is_set():
        try:
            now = asyncio.get_running_loop().time()
            check = now - last_drift >= writer.DRIFT_EVERY.total_seconds()
            if check:
                last_drift = now
            r = await writer.tick(sessionmaker, check_drift=check)
            r["zones"] = await zone_writer.process(sessionmaker)  # G1b-4: «Geozonalar» o'zgarishlari
            if r.get("written") or r.get("drift") or r["zones"]:
                log.info("SmartGPS geozonalari: %s", r)
        except Exception:
            log.exception("geozona yozish aylanishi xatosi")
        try:
            await asyncio.wait_for(stop.wait(), TICK_S)
        except asyncio.TimeoutError:
            pass


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # har daqiqalik jonli so'rovlar jurnalni to'ldirmasin
    s = get_settings()
    if not s.gps_worker_enabled:
        log.warning("GPS_WORKER_ENABLED=false — worker hech narsa qilmaydi (konteyner to'xtamasligi uchun kutib turadi)")
        await asyncio.Event().wait()
    if s.app_env == "production":
        from app.core.secretbox import KeyError_, check_key
        try:
            check_key(s.gps_enc_key)
        except KeyError_ as e:  # qayta-qayta ishga tushib jurnalni to'ldirmasin — kutib turadi (api'ga ta'sir qilmaydi)
            log.error("%s — worker ishlamaydi. .env'ga kalit qo'shib: ../dc up -d gps-worker", e)
            await asyncio.Event().wait()
    if not secretbox.available():
        log.error("GPS_ENC_KEY noto'g'ri — worker ishlamaydi")
        await asyncio.Event().wait()
    from app.db.session import SessionLocal
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    log.info("gps-worker ishga tushdi (kunlik sinxron %s, jonli joylashuv har %ss)", s.gps_sync_time,
             int(live.POLL_EVERY.total_seconds()))
    live_task = asyncio.create_task(live_loop(SessionLocal, stop))
    cov_task = asyncio.create_task(coverage_loop(SessionLocal, stop))
    tex_task = asyncio.create_task(texnika_loop(SessionLocal, stop))
    vis_task = asyncio.create_task(visits_loop(SessionLocal, stop))
    rec_task = asyncio.create_task(recalc_loop(SessionLocal, stop))
    arc_task = asyncio.create_task(archive_loop(SessionLocal, stop))
    zw_task = asyncio.create_task(zone_write_loop(SessionLocal, stop))
    rep_task = asyncio.create_task(reports_loop(SessionLocal, stop))
    trl_task = asyncio.create_task(trails_loop(SessionLocal, stop))
    while not stop.is_set():
        try:
            await tick(SessionLocal)
        except Exception:
            log.exception("aylanish xatosi")
        try:
            await asyncio.wait_for(stop.wait(), TICK_S)
        except asyncio.TimeoutError:
            pass
    await asyncio.gather(live_task, cov_task, tex_task, vis_task, rec_task, arc_task, zw_task, trl_task, rep_task, return_exceptions=True)
    # Baza ulanishlari sikl yopilishidan OLDIN yopiladi — aks holda to'xtashda «Event loop is closed» traceback chiqadi
    from app.db.session import engine
    await engine.dispose()
    log.info("gps-worker to'xtadi")


if __name__ == "__main__":
    asyncio.run(main())
