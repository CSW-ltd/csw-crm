"""GPS arxivi (A bosqich, qaror 2026-12-16): SmartGPS ma'lumoti S3'ga — keyin SmartGPS'siz qayta hisoblash uchun. FAQAT O'QISH.

- gps/raw/<manba>/<obyekt>/<yil>/<kun>.json.gz — kunning (00:00–24:00, Toshkent) barcha xom xabarlari, datchik parametrlari bilan;
- gps/rep/... — o'sha kunning SmartGPS motochas / tezlik hisoboti (smena oralig'ida; smena noma'lum bo'lsa — butun kun);
- gps/ref/<manba>/<kun>-<xesh>.json.gz — geozonalar, guruhlar, obyektlar (datchik sozlamalari), shablonlar; faqat o'zgarganda.

Alohida aylanish va sessiya: to'xtasa ham jonli xarita, qamrov, texnika ishlayveradi. Admin yoqqan tumanlar uchun, faqat tungi
oraliqda, bittadan va tanaffus bilan. Ketma-ket HALT_AFTER xatodan keyin HALT ga to'xtaydi. Kun oxirgi yakunlangan kundan orqaga
(days_back). Xato kun RETRY dan keyin qayta olinadi (MAX_TRIES marta); trekerda qolib kechikkan xabarlar uchun har kun
SETTLE_DAYS dan keyin yana bir marta olinadi."""
import asyncio
import gzip
import hashlib
import json
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.gps import objects, texnika, tokens
from app.gps.client import GpsError, WialonClient
from app.models import GpsArchiveDay, GpsArchiveRef, GpsSource, VehicleDay, VehicleLink
from app.services.gps import archive_cfg, cov_settings

log = logging.getLogger("gps_worker.archive")
BATCH, PAUSE_S = 20, 1.0
RETRY, MAX_TRIES = timedelta(minutes=30), 5
HALT_AFTER, HALT = 5, timedelta(hours=1)
SETTLE_DAYS = 7
DEPTH_UNITS, DEPTH_MONTHS = 5, 24
# obyekt: asosiy | IMEI, qurilma turi, SIM (token ruxsat bersa) | datchiklar | reys / yoqilg'i sozlamasi. Hisoblagichlar (0x2000) — yo'q: har kuni o'zgaradi
F_UNIT = 0x1 | 0x100 | 0x1000 | 0x20000


def raw_key(source_id: int, unit: int, day: date, kind: str = "raw") -> str:
    return f"gps/{kind}/{source_id}/{unit}/{day.year}/{day.isoformat()}.json.gz"


def pack(data) -> bytes:
    """mtime=0 — bir xil ma'lumot bir xil bayt (xesh solishtiriladi)."""
    return gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(), 9, mtime=0)


def unpack(blob: bytes):
    return json.loads(gzip.decompress(blob))


def last_day(loc: datetime, final_at: str) -> date:
    """Oxirgi yakunlangan kun: kecha — yakun vaqtidan (10:05) keyin, undan oldin — o'tgan kun."""
    return loc.date() - timedelta(days=1 if (loc.hour, loc.minute) >= cov_settings.hm(final_at) else 2)


async def fetch_refs(c: WialonClient) -> tuple[dict, dict]:
    """(to'liq nusxa, faqat umumiy sonlar)."""
    resources = await c.search("avl_resource", 0x1 | 0x1000 | 0x100000 | objects.F_REPORTS)
    zones, templates = {}, {}
    for r in resources:
        rid = int(r["id"])
        ids = sorted(int(k) for k in (r.get("zl") or {}))
        zones[str(rid)] = await c.zone_data(rid, ids) if ids else []
        tids = sorted(int(k) for k in (r.get("rep") or {}))
        out = []
        for i in range(0, len(tids), 50):
            part = await c.call("report/get_report_data", {"itemId": rid, "col": tids[i:i + 50], "flags": 0})
            out += part if isinstance(part, list) else [part]
        templates[str(rid)] = out
    units = await c.search("avl_unit", F_UNIT)
    hw: dict[str, int] = {}
    for u in units:
        if u.get("hw"):
            hw[str(u["hw"])] = hw.get(str(u["hw"]), 0) + 1
    if hw:
        try:
            names = await c.call("core/get_hw_types", {"filterType": "id", "filterValue": [int(k) for k in hw], "includeType": False}, retries=1)
            by = {str(x.get("id")): str(x.get("name")) for x in names if isinstance(x, dict)} if isinstance(names, list) else {}
            hw = {by.get(k, k): n for k, n in hw.items()}
        except (GpsError, ValueError):
            pass
    stats = {"units": len(units), "imei": sum(bool(u.get("uid")) for u in units), "sim": sum(bool(u.get("ph")) for u in units),
             "sensors": sum(bool(u.get("sens")) for u in units), "hw": hw, "zones": sum(len(z) for z in zones.values()),
             "templates": sum(len(x) for x in templates.values())}
    groups = await c.search("avl_unit_group", 0x1)
    return {"resources": resources, "zones": zones, "templates": templates, "units": units, "unit_groups": groups}, stats


class Runner:
    def __init__(self, poller, storage, *, pause: float = PAUSE_S):
        self.poller, self.storage, self.pause = poller, storage, pause
        self.refs_done: dict[int, date] = {}
        self.fails = 0

    async def _put(self, key: str, blob: bytes) -> None:
        await asyncio.to_thread(self.storage.put, key, blob, "application/gzip")  # minio klienti sinxron — aylanishni to'smasin

    async def refs(self, db: AsyncSession, src: GpsSource, day: date) -> bool:
        """Ma'lumotnomalar nusxasi: oxirgisidan farq qilsagina yoziladi."""
        data, stats = await fetch_refs(await self.poller._client(db, src))
        blob = pack(data)
        sha = hashlib.sha256(blob).hexdigest()
        last = (await db.execute(select(GpsArchiveRef).where(GpsArchiveRef.source_id == src.id).order_by(GpsArchiveRef.id.desc()).limit(1))).scalar()
        if last is not None and last.sha256 == sha:
            return False
        key = f"gps/ref/{src.id}/{day.isoformat()}-{sha[:8]}.json.gz"
        await self._put(key, blob)
        db.add(GpsArchiveRef(source_id=src.id, day=day, key=key, sha256=sha, bytes=len(blob), stats=json.dumps(stats, ensure_ascii=False)))
        return True

    async def depth(self, db: AsyncSession, src: GpsSource, units: list[int], now_ts: int) -> str | None:
        """SmartGPS tarixidagi eng eski xabar kuni — bir nechta obyektdan, 30 kunlik oynalarda bittadan xabar so'rab."""
        c, oldest = await self.poller._client(db, src), None
        for uid in units[:DEPTH_UNITS]:
            for m in range(DEPTH_MONTHS, -1, -1):
                hi = now_ts - m * 30 * 86400
                first = await c.first_message(uid, hi - 30 * 86400, hi)
                if first:
                    oldest = min(oldest or first, first)
                    break
                await asyncio.sleep(self.pause)
        return datetime.fromtimestamp(oldest, texnika.TZ).date().isoformat() if oldest else None

    async def unit_day(self, db: AsyncSession, src: GpsSource, lk: VehicleLink, day: date, row: GpsArchiveDay) -> None:
        c = await self.poller._client(db, src)
        t0 = texnika.day_start(day)
        msgs = await c.raw_messages(lk.ext_unit_id, t0, t0 + 86399)
        if len(msgs) < row.messages:  # tarixdan o'chgan yoki kamroq keldi — arxivdagi to'liqroq nusxa qoladi
            row.status = "ok"
            return
        if not msgs:
            row.status = "empty"
            return
        blob = pack({"v": 1, "source": src.id, "unit": lk.ext_unit_id, "day": day.isoformat(), "messages": msgs})
        sha = hashlib.sha256(blob).hexdigest()
        if sha != row.sha256:
            await self._put(raw_key(src.id, lk.ext_unit_id, day), blob)
            row.messages, row.bytes, row.sha256 = len(msgs), len(blob), sha
            row.has_report = False
        if not row.has_report:
            vd = (await db.execute(select(VehicleDay).where(VehicleDay.vehicle_id == lk.vehicle_id, VehicleDay.day == day))).scalar()
            a, b = t0, t0 + 86399
            if vd is not None and vd.shift_start and vd.shift_end:  # texnika hisobidagi aynan o'sha oraliq (run_day)
                a, b = (int(x.replace(tzinfo=timezone.utc).timestamp()) + k for x, k in ((vd.shift_start, -60), (vd.shift_end, 60)))
            moto, speed = texnika._templates(await c.search("avl_resource", 0x2001), src)
            rep = {k: await texnika.exec_tables(c, *ref, lk.ext_unit_id, a, b, deep=k == "speed")
                   for k, ref in (("moto", moto), ("speed", speed)) if ref}
            if rep:
                await self._put(raw_key(src.id, lk.ext_unit_id, day, "rep"), pack({"v": 1, "from": a, "to": b, "tables": rep}))
                row.has_report = True
        row.status = "ok"

    async def jobs(self, db: AsyncSession, cfg: dict, last: date, now: datetime) -> list[tuple[int, int, date]]:
        """Navbat: (manba, vehicle_links.id, kun) — yangi kundan orqaga."""
        srcs = [s for s in (await db.execute(select(GpsSource).where(GpsSource.district_id.in_(cfg["districts"] or [-1]),
                                                                     GpsSource.is_active.is_(True)).order_by(GpsSource.id))).scalars()
                if tokens.candidates(s)]
        links = list((await db.execute(select(VehicleLink).where(VehicleLink.source_id.in_([s.id for s in srcs] or [-1]),
                                                                 VehicleLink.has_gps.is_(True)).order_by(VehicleLink.id))).scalars())
        lo = last - timedelta(days=int(cfg["days_back"]) - 1)
        rows = {(r.source_id, r.ext_unit_id, r.day): r for r in (await db.execute(select(GpsArchiveDay).where(
            GpsArchiveDay.source_id.in_([s.id for s in srcs] or [-1]),
            GpsArchiveDay.day >= min(lo, last - timedelta(days=SETTLE_DAYS * 2)), GpsArchiveDay.day <= last))).scalars()}
        by = {(lk.source_id, lk.ext_unit_id): lk.id for lk in links}
        out = []
        for i in range((last - lo).days + 1):
            d = last - timedelta(days=i)
            out += [(lk.source_id, lk.id, d) for lk in links if (lk.source_id, lk.ext_unit_id, d) not in rows]
        for (sid, uid, d), r in rows.items():
            lid = by.get((sid, uid))
            if lid is None:
                continue
            if r.status == "error":
                if r.tries == 0 or (r.tries < MAX_TRIES and r.updated_at < now - RETRY):  # 0 — admin «qayta urinish» bosgan
                    out.append((sid, lid, d))
            elif not r.settled and d <= last - timedelta(days=SETTLE_DAYS):
                out.append((sid, lid, d))
        return out

    async def tick(self, sessionmaker: async_sessionmaker, now: datetime | None = None, stop: asyncio.Event | None = None) -> int:
        """Bir bo'lak (ko'pi BATCH ta obyekt-kun). Qaytaradi: olinganlar soni (0 — ish yo'q yoki oraliqdan tashqarida)."""
        fixed, n = now, 0
        now = now or utcnow()
        loc = now.replace(tzinfo=timezone.utc).astimezone(texnika.TZ)
        async with sessionmaker() as db:
            cfg, state = await archive_cfg.get(db), await archive_cfg.state(db)
            if not cfg["enabled"] or not cfg["districts"] or not archive_cfg.in_window(cfg["window"], (loc.hour, loc.minute)):
                return 0
            if state.get("halted_until") and state["halted_until"] > now.isoformat():
                return 0
            last = last_day(loc, (await cov_settings.get(db))["final_at"])
            jobs = await self.jobs(db, cfg, last, now)
            units: dict[int, list[int]] = {}
            for sid, uid in (await db.execute(select(VehicleLink.source_id, VehicleLink.ext_unit_id).join(
                    GpsSource, GpsSource.id == VehicleLink.source_id).where(GpsSource.district_id.in_(cfg["districts"]), GpsSource.is_active.is_(True),
                                                                            VehicleLink.has_gps.is_(True)).order_by(VehicleLink.id))).all():
                units.setdefault(sid, []).append(uid)
        for sid, uids in units.items():  # har manba: kuniga bir marta ma'lumotnoma nusxasi, bir marta — tarix chuqurligi
            if self.refs_done.get(sid) == last:
                continue
            async with sessionmaker() as db:
                src = await db.get(GpsSource, sid)
                if not tokens.candidates(src):
                    continue
                self.refs_done[sid] = last  # xato bo'lsa ham shu kuni qayta urinilmaydi — ertasi kechasi olinadi
                try:
                    await self.refs(db, src, loc.date())
                    depth = (await archive_cfg.state(db)).get("oldest") or {}
                    if str(sid) not in depth:
                        depth[str(sid)] = await self.depth(db, src, uids, int(now.replace(tzinfo=timezone.utc).timestamp()))
                        await archive_cfg.put_state(db, oldest=depth)
                    await db.commit()
                except Exception as e:  # noqa: BLE001
                    await db.rollback()
                    await self._fail(sessionmaker, sid, "ma'lumotnoma", e, now)
        for sid, lid, day in jobs[:BATCH]:
            if stop is not None and stop.is_set():
                break
            async with sessionmaker() as db:
                cur = await archive_cfg.get(db)  # admin to'xtatgan bo'lsa — darhol
                if not cur["enabled"] or cur["districts"] != cfg["districts"]:
                    break
                src, lk = await db.get(GpsSource, sid), await db.get(VehicleLink, lid)
                if src is None or lk is None:
                    continue
                row = (await db.execute(select(GpsArchiveDay).where(GpsArchiveDay.source_id == sid, GpsArchiveDay.ext_unit_id == lk.ext_unit_id,
                                                                    GpsArchiveDay.day == day))).scalar()
                err = None
                if row is None:
                    row = GpsArchiveDay(source_id=sid, ext_unit_id=lk.ext_unit_id, day=day, district_id=src.district_id, status="error",
                                        messages=0, bytes=0, has_report=False, settled=False, tries=0)
                row.vehicle_id = lk.vehicle_id
                try:
                    await self.unit_day(db, src, lk, day, row)
                    row.error, row.tries = None, 0
                    row.settled = day <= last - timedelta(days=SETTLE_DAYS)
                    self.fails = 0
                    n += 1
                except Exception as e:  # noqa: BLE001 — GPS, S3 yoki kutilmagan: kun «xato», keyin qayta olinadi
                    err = e
                    row.status, row.error, row.tries = "error", f"{type(e).__name__}: {e}"[:300], row.tries + 1
                row.updated_at = fixed or utcnow()
                db.add(row)
                await db.commit()
            if err is not None and await self._fail(sessionmaker, sid, f"{day} #{lid}", err, now):
                break
            await asyncio.sleep(self.pause)
        return n

    async def _fail(self, sessionmaker, sid: int, what: str, e: Exception, now: datetime) -> bool:
        """Xatoni yozadi; ketma-ket HALT_AFTER tadan keyin arxivni vaqtincha to'xtatadi (True)."""
        log.warning("arxiv: manba %s, %s: %s: %s", sid, what, type(e).__name__, e)
        await self.poller._drop(sid)
        self.fails += 1
        if self.fails < HALT_AFTER:
            return False
        self.fails = 0
        async with sessionmaker() as db:
            await archive_cfg.put_state(db, halted_until=(now + HALT).isoformat(), halt_error=f"{type(e).__name__}: {e}"[:300])
            await db.commit()
        log.error("arxiv: ketma-ket %s xato — 1 soatga to'xtatildi", HALT_AFTER)
        return True
