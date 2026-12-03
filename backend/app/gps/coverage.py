"""MFY qamrovi (GPS PR-E) — gps-worker, har 5 daqiqada (МСП/konteyner tashriflari — app/gps/visits.py, H3). FAQAT O'QISH (SmartGPS).

Biriktirish manbai — CRM ish jadvali (`work_schedule_mahallas`). Har aylanishda faqat jadvaldagi
mashinalar uchun SmartGPS xabarlari olinadi (`messages/load_interval`, agentdagi bilan bir xil), faqat oxirgi olingan
nuqtadan keyingi yangi bo'lak; kun izi worker xotirasida saqlanadi va natija butun kun bo'yicha qayta hisoblanadi
(app/gps/geometry.py — agent bilan aynan bir xil). Kecha kuni sozlamadagi vaqtgacha (standart 10:05) hisoblanadi va
oxirgi hisobda `final=True` bilan qotiriladi."""
import json
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.gps import alerts, geometry, tokens
from app.gps.client import GpsError
from app.models import CoverageDay, CoverageVehicle, Geozone, GpsSource, Mahalla, MahallaGeozone, VehicleLink, WorkSchedule
from app.services.gps import cov_settings

log = logging.getLogger("gps_worker.coverage")
TZ = timezone(timedelta(hours=5))
EVERY = timedelta(minutes=5)


def local_now(now: datetime | None = None) -> datetime:
    return (now or utcnow()).replace(tzinfo=timezone.utc).astimezone(TZ)


def at(day: date, h: int, m: int) -> int:
    return int(datetime(day.year, day.month, day.day, h, m, tzinfo=TZ).timestamp())


def bounds(day: date) -> tuple[int, int]:
    s = at(day, 0, 0)
    return s, s + 86399


async def structure(db: AsyncSession, district_id: int) -> dict[int, dict]:
    """Tuman mahallalari: {mahalla_id: {"lines": [tayoqcha], "chegara": pb | None}} — faqat faol geozonalar."""
    q = (select(MahallaGeozone.mahalla_id, MahallaGeozone.role, Geozone)
         .join(Geozone, Geozone.id == MahallaGeozone.geozone_id)
         .join(Mahalla, Mahalla.id == MahallaGeozone.mahalla_id)
         .where(Geozone.is_active.is_(True), Mahalla.district_id == district_id, Mahalla.is_active.is_(True)))
    out: dict[int, dict] = {}
    for mid, role, z in (await db.execute(q)).all():
        m = out.setdefault(mid, {"lines": [], "chegara": None})
        c = json.loads(z.coords)
        if role == "stick" and z.kind == "line":
            m["lines"].append({"id": z.id, "p": [{"x": p[0], "y": p[1]} for p in c], "w": z.width_m, "n": z.name})
        elif role == "boundary" and z.kind == "polygon" and len(c) >= 3:
            m["chegara"] = geometry.boundary(c)
    for m in out.values():
        m["lines"].sort(key=lambda z: z["id"])
    return out


async def poligon_areas(db: AsyncSession, district_id: int) -> list[tuple]:
    """Tuman poligon(lar)i (PR-G2): tumanning faol ulanishlarida admin tanlagan geozonalar."""
    from app.services.gps.connections import poligon_of
    ids = [i for s in (await db.execute(select(GpsSource).where(GpsSource.district_id == district_id,
                                                                 GpsSource.is_active.is_(True)))).scalars() for i in poligon_of(s)]
    if not ids:
        return []
    return [alerts.area(z) for z in (await db.execute(select(Geozone).where(Geozone.id.in_(ids),
                                                                             Geozone.is_active.is_(True)))).scalars()]


class Runner:
    """Kun izlari keshi: {(vehicle_id, kun): [xabar]} va oxirgi olingan vaqt. Faqat gps-worker ichida."""

    def __init__(self, poller):
        self.poller = poller  # app.gps.live.LivePoller — o'sha ochiq sessiyalar
        self.msgs: dict[tuple[int, date], list] = {}
        self.last: dict[tuple[int, date], int] = {}
        self.done: set[tuple[int, date]] = set()  # yakunlangan (final) tuman-kunlar — qayta hisoblanmaydi

    def forget_before(self, day: date) -> None:
        for k in [k for k in self.msgs if k[1] < day]:
            self.msgs.pop(k, None)
            self.last.pop(k, None)
        self.done = {k for k in self.done if k[1] >= day}

    async def _load(self, db: AsyncSession, src: GpsSource, links: dict[int, int], day: date, now_ts: int) -> None:
        d0, d1 = bounds(day)
        t_to = min(d1, now_ts)
        for vid, uid in links.items():
            key = (vid, day)
            t_from = self.last.get(key, d0 - 1) + 1
            if t_from > t_to:
                continue
            for attempt in range(2):
                c = await self.poller._client(db, src)
                try:
                    new = await c.messages(uid, t_from, t_to)
                    break
                except GpsError as e:
                    await self.poller._drop(src.id)
                    if e.code != 1 or attempt:
                        raise
            have = self.msgs.setdefault(key, [])
            seen = {m[0] for m in have[-200:]}
            have += [m for m in new if m[0] not in seen and d0 <= m[0] <= d1]
            have.sort()
            self.last[key] = t_to

    async def run_day(self, db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict:
        """Tuman × kun: xabarlarni to'ldiradi, hisoblaydi, bazaga yozadi (commit). Qaytaradi: qisqa statistika."""
        now = now or utcnow()
        st = await cov_settings.get(db)
        rows = list((await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == district_id,
                                                                 WorkSchedule.day == day))).scalars())
        assign = [(r.vehicle_id, r.mahalla_ids) for r in rows if r.service == "individual" and r.mahalla_ids]
        vids = {v for v, _ in assign}
        sources = list((await db.execute(select(GpsSource).where(GpsSource.district_id == district_id,
                                                                 GpsSource.is_active.is_(True)))).scalars())
        now_ts = int(now.replace(tzinfo=timezone.utc).timestamp())
        msgs: dict[int, list] = {}
        for src in sources:
            if not tokens.candidates(src) or not vids:
                continue
            links = {lk.vehicle_id: lk.ext_unit_id for lk in (await db.execute(select(VehicleLink).where(
                VehicleLink.source_id == src.id, VehicleLink.has_gps.is_(True), VehicleLink.vehicle_id.in_(vids)))).scalars()}
            links = {v: u for v, u in links.items() if v not in msgs}
            await self._load(db, src, links, day, now_ts)
            for v in links:
                msgs[v] = self.msgs.get((v, day), [])
        fin_h, fin_m = cov_settings.hm(st["final_at"])
        final = now_ts >= at(day + timedelta(days=1), fin_h, fin_m)
        r = await write(db, district_id, day, assign, msgs, st, now, final)
        if day == local_now(now).date():  # ogohlantirishlar (PR-G1) — faqat bugun uchun
            r["alerts"] = (await alerts.after_coverage(db, district_id, day, now))["open"]
        return r


async def write(db: AsyncSession, district_id: int, day: date, assign, msgs, st: dict, now: datetime,
                final: bool) -> dict:
    """Hisob va yozuv (tarmoqsiz — testlar va solishtirish buyrug'i ham ishlatadi)."""
    now_ts = int(now.replace(tzinfo=timezone.utc).timestamp())
    mahallas = await structure(db, district_id)
    (h0, m0), (h1, m1) = cov_settings.window(st["workday"])
    win = (at(day, h0, m0), min(at(day, h1, m1), now_ts))
    with_gps = {v: m for v, m in msgs.items() if m}
    res = geometry.compute(mahallas, assign, with_gps, win, float(st["vmax"]), int(st["gap_s"]))
    old = {r.mahalla_id: r for r in (await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id,
                                                                                CoverageDay.day == day))).scalars()}
    for mid, r in res["mahallalar"].items():
        # h — agentning «hisoblandi»: biriktirilgan mashinalardan kamida bittasi GPS'da topilgan (xabari bo'lmasa ham)
        sticks = json.dumps({"ok": r["vaqt"], "tez": {k: round(v, 1) for k, v in r["tez_v"].items()}, "near": r["masofa"],
                             "h": any(v in msgs for v in r["texnika"])}, separators=(",", ":"))
        row = old.pop(mid, None) or CoverageDay(district_id=district_id, day=day, mahalla_id=mid)
        row.total, row.n_ok, row.sticks = len(r["jami"]), len(r["otilgan"]), sticks
        row.vehicle_ids, row.has_gps, row.computed_at, row.final = json.dumps(r["texnika"]), r["gps"], now, final
        db.add(row)
    for row in old.values():  # jadvaldan chiqarilgan mahalla
        await db.delete(row)
    segs: dict[int, list] = {}
    pol = await poligon_areas(db, district_id)
    oldv = {r.vehicle_id: r for r in (await db.execute(select(CoverageVehicle).where(CoverageVehicle.district_id == district_id,
                                                                                     CoverageVehicle.day == day))).scalars()}
    for vid, keys in assign:  # holat oraliqlari (PR-G1) — mashinaning barcha biriktirilgan mahallalari bo'yicha
        polys = [mahallas[k]["chegara"] for k in keys if k in mahallas and mahallas[k].get("chegara")]
        if polys:
            segs.setdefault(vid, []).extend(polys)
    for vid in dict.fromkeys(v for v, _ in assign):
        row = oldv.pop(vid, None) or CoverageVehicle(district_id=district_id, day=day, vehicle_id=vid)
        row.segments = json.dumps(alerts.segments(with_gps.get(vid) or [], segs[vid], win[0], win[1], int(st["gap_s"]), pol)
                                  if vid in segs and vid in with_gps else [], separators=(",", ":"))
        row.has_gps, row.points = vid in with_gps, len(msgs.get(vid) or [])
        row.outside_s = res["tashqari"].get(vid)
        row.first_in = json.dumps(res["kirgan"].get(vid, {}))
        row.inside_s = json.dumps(res["ichida"].get(vid, {}))
        row.computed_at = now
        db.add(row)
    for row in oldv.values():
        await db.delete(row)
    await db.commit()
    return {"mahallas": len(res["mahallalar"]), "vehicles": len(with_gps), "final": final}


async def tick(sessionmaker: async_sessionmaker, runner: Runner, now: datetime | None = None) -> int:
    """Bir aylanish: har bir GPS ulangan tuman — bugun, va kecha (yakunlanmagan bo'lsa). Qaytaradi: hisoblangan tuman-kunlar."""
    now = now or utcnow()
    loc = local_now(now)
    today = loc.date()
    runner.forget_before(today - timedelta(days=1))
    async with sessionmaker() as db:
        districts = sorted({s.district_id for s in (await db.execute(select(GpsSource).where(
            GpsSource.is_active.is_(True), GpsSource.district_id.is_not(None)))).scalars() if tokens.candidates(s)})
    n = 0
    for did in districts:
        for day in (today - timedelta(days=1), today):  # kecha — yakunlanguncha (kechikkan GPS xabarlari)
            if (did, day) in runner.done:
                continue
            async with sessionmaker() as db:
                if day < today and await _finalized(db, did, day):
                    runner.done.add((did, day))
                    continue
                try:
                    r = await runner.run_day(db, did, day, now)
                    n += 1
                    if r["final"]:
                        runner.done.add((did, day))
                except Exception as e:  # noqa: BLE001 — bitta tuman xatosi boshqalarini to'xtatmasin
                    log.warning("qamrov %s %s: %s", did, day, e)
                    await db.rollback()
    return n


async def _finalized(db: AsyncSession, district_id: int, day: date) -> bool:
    """Kecha yakunlanganmi: jadvalda hisoblanadigan narsa yo'q yoki barcha natijalar final."""
    has_rows = (await db.execute(select(WorkSchedule.id).where(WorkSchedule.district_id == district_id,
                                                               WorkSchedule.day == day).limit(1))).first()
    if not has_rows:
        return True
    open_ = (await db.execute(select(CoverageDay.id).where(CoverageDay.district_id == district_id, CoverageDay.day == day,
                                                           CoverageDay.final.is_(False)).limit(1))).first()
    any_ = (await db.execute(select(CoverageDay.id).where(CoverageDay.district_id == district_id,
                                                          CoverageDay.day == day).limit(1))).first()
    return bool(any_) and not open_

