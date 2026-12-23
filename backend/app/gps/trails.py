"""Treklar uchun to'liq kunlik iz (G2, 2026-12-23): SmartGPS xabarlari → `vehicle_trail_days`. FAQAT O'QISH.

- bugun: har EVERY da faqat yangi bo'lak (oxirgi xabardan OVERLAP orqaga). Jonli kuzatuvda (`vehicle_positions`) yangi xabari
  ko'rinmagan mashina uchun so'rov yuborilmaydi — turgan mashinalar SmartGPS'ga yuk bermaydi;
- o'tgan kun: to'liq qayta olinadi (trekerda qolib kechikkan xabarlar uchun) va yakunlanadi (`final`). Kecha — soat FINAL_HOUR dan;
  undan eskisi (DAYS_BACK kungacha) — faqat tunda (WINDOW), bo'laklab va tanaffus bilan;
- SmartGPS tarixida xabar yo'q kun — `empty`; xato — MAX_TRIES marta, ketma-ket HALT_AFTER xatodan keyin orqaga to'ldirish HALT ga to'xtaydi.
Alohida aylanish va sessiya: to'xtasa ham qamrov, texnika, jonli xarita ishlayveradi. Faqat admin yoqqan tumanlar (`trails_cfg`)."""
import asyncio
import logging
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.gps import feeds, texnika
from app.models import GpsSource, Vehicle, VehiclePosition, VehicleTrailDay, VehicleTransfer
from app.services.gps import trails_cfg
from app.services.gps.archive_cfg import in_window

log = logging.getLogger("gps_worker.trails")
EVERY, OVERLAP = timedelta(minutes=5), 900
BEAT = 240  # turgan mashinaning nuqtasi ham shu oraliqda saqlanadi — signal uzilishi izning o'zidan bilinadi
DAYS_BACK, WINDOW, FINAL_HOUR = 45, "20:00-05:00", 2
BATCH, PAUSE_S = 20, 0.5
RETRY, MAX_TRIES = timedelta(minutes=30), 5
HALT_AFTER, HALT = 5, timedelta(hours=1)


def _ts(at: datetime) -> int:
    return int(at.replace(tzinfo=timezone.utc).timestamp())


def merge(old: bytes | None, msgs: list[tuple], t0: int, t1: int) -> tuple[int, bytes | None, int | None]:
    """Saqlangan iz + yangi xabarlar → (nuqtalar, siqilgan iz, oxirgi xabar vaqti). Bir xil vaqtdagi xabar takrorlanmaydi."""
    by = {t: (t, lng, lat, v) for t, lat, lng, v in texnika.unpack_track(old)} if old else {}
    by |= {m[0]: m for m in msgs if t0 <= m[0] <= t1}
    if not by:
        return 0, None, None
    n, data = texnika.pack_track([by[t] for t in sorted(by)], t0, t1, beat=BEAT)
    return n, data, max(by)


async def district_on(db: AsyncSession, v: Vehicle, day: date) -> int:
    """Mashina o'sha kuni qaysi tumanda edi (ko'chirilgan bo'lsa — eski tumani)."""
    d = (await db.execute(select(VehicleTransfer.from_district_id).where(VehicleTransfer.vehicle_id == v.id, VehicleTransfer.day > day)
                          .order_by(VehicleTransfer.day, VehicleTransfer.id).limit(1))).scalar_one_or_none()
    return d or v.district_id


class Runner:
    def __init__(self, poller, *, pause: float = PAUSE_S):
        self.poller, self.pause = poller, pause
        self.last_today: datetime | None = None
        self.fails = 0
        self.requests = self.messages = 0

    async def fetch(self, db: AsyncSession, src: GpsSource, unit: int, v: Vehicle, day: date, now_ts: int, final: bool) -> VehicleTrailDay:
        t0 = texnika.day_start(day)
        end = t0 + 86399
        row = await db.get(VehicleTrailDay, (v.id, day))
        since = t0 if final or row is None or row.last_ts is None else max(t0, row.last_ts - OVERLAP)
        c = await self.poller._client(db, src)
        self.requests += 2  # xabarlar + sessiyadan tushirish
        msgs = await c.messages(unit, since, min(end, now_ts))
        self.messages += len(msgs)
        if row is None:
            row = VehicleTrailDay(vehicle_id=v.id, day=day, tries=0, status="empty", district_id=v.district_id)
            db.add(row)
        row.district_id = await district_on(db, v, day)
        row.n, row.data, row.last_ts = merge(row.data, msgs, t0, end)
        row.status, row.final, row.tries, row.error, row.updated_at = "ok" if row.n else "empty", final, 0, None, utcnow()
        return row

    async def today(self, sessionmaker: async_sessionmaker, ids: list[int], now: datetime) -> int:
        """Yoqilgan tumanlar mashinalarining bugungi yangi xabarlari. Qaytaradi: so'rov yuborilgan mashinalar."""
        now_ts, done = _ts(now), 0
        day = datetime.fromtimestamp(now_ts, texnika.TZ).date()
        for did in ids:
            began, req0, msg0, asked, errors, row_err = time.monotonic(), self.requests, self.messages, 0, 0, 0
            async with sessionmaker() as db:
                vids = list(await feeds.links(db, did))
                pos = {p.vehicle_id: _ts(p.at) for p in (await db.execute(select(VehiclePosition).where(
                    VehiclePosition.vehicle_id.in_(vids or [-1]), VehiclePosition.source == "gps"))).scalars()}
                have = dict((await db.execute(select(VehicleTrailDay.vehicle_id, VehicleTrailDay.last_ts).where(
                    VehicleTrailDay.vehicle_id.in_(vids or [-1]), VehicleTrailDay.day == day))).all())
            last_err = None
            for vid in vids:
                if vid in have and vid in pos and pos[vid] <= (have[vid] or texnika.day_start(day)):
                    continue  # yangi xabar yo'q
                err = await self._one(sessionmaker, did, vid, day, now_ts, final=False)
                asked += 1
                if err is None:
                    row_err = 0
                    continue
                errors, row_err, last_err = errors + 1, row_err + 1, err
                if row_err >= 3:  # ulanish javob bermayapti — keyingi aylanishda
                    break
            done += asked
            async with sessionmaker() as db:
                st = (await trails_cfg.state(db)).get("load") or {}
                cur = st.get(str(did)) or {}
                same = cur.get("day") == day.isoformat()
                st[str(did)] = {"at": now.isoformat(), "units": len(vids), "asked": asked, "errors": errors, "seconds": round(time.monotonic() - began, 1),
                                "day": day.isoformat(), "requests": (cur.get("requests", 0) if same else 0) + self.requests - req0,
                                "messages": (cur.get("messages", 0) if same else 0) + self.messages - msg0, "error": last_err}
                await trails_cfg.put_state(db, load=st)
                await db.commit()
        return done

    async def _one(self, sessionmaker, did: int, vid: int, day: date, now_ts: int, *, final: bool) -> str | None:
        """Bitta mashina-kun (o'z tranzaksiyasida). Qaytaradi: xato matni yoki None."""
        sid = None
        async with sessionmaker() as db:
            try:
                v = await db.get(Vehicle, vid)
                lk = (await feeds.links(db, did, [vid])).get(vid)
                if v is None or lk is None:
                    return None
                sid = lk[0].id
                await self.fetch(db, lk[0], lk[1], v, day, now_ts, final)
                await db.commit()
                return None
            except Exception as e:  # noqa: BLE001 — bitta mashina xatosi boshqalarini to'xtatmasin
                await db.rollback()
                err = f"{type(e).__name__}: {e}"[:300]
                log.warning("iz: mashina #%s, %s: %s", vid, day, err)
                if sid is not None:
                    await self.poller._drop(sid)
                if final:
                    v = await db.get(Vehicle, vid)
                    row = await db.get(VehicleTrailDay, (vid, day))
                    if row is None:
                        row = VehicleTrailDay(vehicle_id=vid, day=day, district_id=await district_on(db, v, day), status="error", n=0, tries=0)
                        db.add(row)
                    row.tries, row.error, row.updated_at = row.tries + 1, err, utcnow()
                    if not row.n:
                        row.status = "error"
                    await db.commit()
                return err

    async def jobs(self, db: AsyncSession, ids: list[int], now: datetime) -> list[tuple[int, int, date]]:
        """Yakunlanmagan o'tgan kunlar: (tuman, mashina, kun) — yangisidan orqaga."""
        loc = now.replace(tzinfo=timezone.utc).astimezone(texnika.TZ)
        night = in_window(WINDOW, (loc.hour, loc.minute))
        first = 1 if loc.hour >= FINAL_HOUR else 2
        days = [loc.date() - timedelta(days=i) for i in range(first, (DAYS_BACK if night else 1) + 1)]
        if not days:
            return []
        out = []
        for did in ids:
            vids = sorted(await feeds.links(db, did))
            rows = {(r.vehicle_id, r.day): r for r in (await db.execute(select(
                VehicleTrailDay.vehicle_id, VehicleTrailDay.day, VehicleTrailDay.final, VehicleTrailDay.tries, VehicleTrailDay.updated_at).where(
                VehicleTrailDay.vehicle_id.in_(vids or [-1]), VehicleTrailDay.day >= days[-1]))).all()}
            for d in days:
                for vid in vids:
                    r = rows.get((vid, d))
                    if r is None or (not r.final and r.tries < MAX_TRIES and (r.tries == 0 or r.updated_at < now - RETRY)):
                        out.append((did, vid, d))
        out.sort(key=lambda x: x[2], reverse=True)
        return out

    async def back(self, sessionmaker: async_sessionmaker, ids: list[int], now: datetime, stop: asyncio.Event | None) -> int:
        async with sessionmaker() as db:
            halted = (await trails_cfg.state(db)).get("halted_until")
            if halted and halted > now.isoformat():
                return 0
            jobs = (await self.jobs(db, ids, now))[:BATCH]
        n = 0
        for did, vid, day in jobs:
            if stop is not None and stop.is_set():
                break
            err = await self._one(sessionmaker, did, vid, day, _ts(now), final=True)
            if err is None:
                self.fails, n = 0, n + 1
            else:
                self.fails += 1
                if self.fails >= HALT_AFTER:
                    self.fails = 0
                    async with sessionmaker() as db:
                        await trails_cfg.put_state(db, halted_until=(now + HALT).isoformat(), halt_error=err)
                        await db.commit()
                    log.error("iz: ketma-ket %s xato — orqaga to'ldirish 1 soatga to'xtatildi", HALT_AFTER)
                    break
            await asyncio.sleep(self.pause)
        return n

    async def tick(self, sessionmaker: async_sessionmaker, now: datetime | None = None, stop: asyncio.Event | None = None) -> int:
        """Qaytaradi: orqaga to'ldirilgan mashina-kunlar (0 — navbat bo'sh, uzoqroq kutiladi)."""
        now = now or utcnow()
        async with sessionmaker() as db:
            ids = await trails_cfg.districts(db)
        if not ids:
            return 0
        if self.last_today is None or now - self.last_today >= EVERY:
            self.last_today = now
            await self.today(sessionmaker, ids, now)
        return await self.back(sessionmaker, ids, now, stop)
