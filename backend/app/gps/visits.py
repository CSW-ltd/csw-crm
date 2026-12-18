"""МСП va konteyner tashriflari (GPS H3) — gps-worker, har 30 daqiqada. FAQAT O'QISH (SmartGPS).

Windows agentidagi `msp_qamrov.py` (e2e3f9b) qoidalari AYNAN ko'chirilgan:
- tumanning ikki tashrif shabloni (admin panelida: «МСП tashrif», «Konteyner tashrif») mashinalar guruhi uchun bajariladi
  (`reportObjectId` = guruh id) — tumandagi barcha mashinalar hisobga olinadi; guruh topilmasa — har GPS mashina alohida;
- kun — sozlamadagi vaqtdan (standart 05:00) ertasi shu vaqtgacha; tashriflar `min(oxir, hozir)` gacha; kun oxiridan 1 soat
  o'tgach — yakuniy;
- «Геозона» ustuni bor jadvallar; mashina — qatorning o'zi yoki ota qatordagi «Группировка»/«Объект» (davlat raqamiga
  o'xshasa); geozona bo'sh yoki «-----», kirish ham davomiylik ham yo'q — tashlanadi; takror (geozona, raqam, kirish) bir marta.
Holatlar (reja — CRM ish jadvali) va Excel — app/services/gps/visits_view.py."""
import logging
import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.gps import feeds, objects, tokens
from app.gps.client import GpsError
from app.gps.texnika import cell_text, col, exec_tables, parse_ts, to_secs
from app.models import GpsObject, GpsSource, GpsVisit, GpsVisitDay, Vehicle, VehicleLink
from app.services.gps import cov_settings
from app.services.gps.names import UZ, plate_key

log = logging.getLogger("gps_worker.visits")
TZ = timezone(timedelta(hours=5))
SLOT_S = 1800  # har 30 daqiqada (qaror 2026-12-04)
KIND_TPL = {"msp": "msp_tashrif", "kon": "kon_tashrif"}


def nkey(s) -> str:
    """МСП / guruh nomi kaliti: katta harf, o'zbekcha harflar oddiy, faqat harf va raqam (agent nkey)."""
    return re.sub(r"[^0-9A-ZА-Я]", "", str(s or "").upper().translate(UZ))


def _is_date(v) -> bool:
    return bool(re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", str(v or "")))


def same_plate(a, b) -> bool:
    ka, kb = plate_key(a), plate_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    short, long_ = sorted((ka, kb), key=len)
    return len(short) >= 5 and long_.endswith(short)


def parse(tables: list[dict], kind: str) -> list[dict]:
    """Tashrif shabloni jadvallari → [{geozona, mashina, kirish, chiqish, davom, tur}] (agent visits())."""
    out = []
    for tb in tables:
        h = tb["header"]
        cz = col(h, "геозона")
        if cz is None:
            continue
        cg = col(h, "группировка", "объект")
        ci, co = col(h, "время входа"), col(h, "время выхода")
        cd = col(h, "общее время", "длительность")

        def rows_with_parent(rows, parent=""):
            for r in rows or []:
                c = r.get("c") or []
                g = cell_text(c[cg]).strip() if cg is not None and cg < len(c) else ""
                me = g if g and not _is_date(g) and plate_key(g) else parent
                yield r, me
                yield from rows_with_parent(r.get("r"), me)

        for r, unit in rows_with_parent(tb["rows"]):
            c = r.get("c") or []
            z = cell_text(c[cz]).strip() if cz < len(c) else ""
            if not z or z == "-----":
                continue
            tin = parse_ts(c[ci]) if ci is not None and ci < len(c) else None
            tout = parse_ts(c[co]) if co is not None and co < len(c) else None
            d = to_secs(c[cd]) if cd is not None and cd < len(c) else None
            if d is None and tin and tout:
                d = tout - tin
            if tin is None and d is None:
                continue  # guruhlash (jami) qatori
            out.append({"geozona": z, "mashina": unit, "kirish": tin, "chiqish": tout, "davom": d or 0, "tur": kind})
    return out


def dedupe(vs: list[dict]) -> list[dict]:
    seen, uniq = set(), []
    for v in vs:
        k = (nkey(v["geozona"]), plate_key(v["mashina"]), v["kirish"])
        if k not in seen:
            seen.add(k)
            uniq.append(v)
    return uniq


def window(day: date, start: str) -> tuple[int, int]:
    h, m = cov_settings.hm(start)
    t0 = int(datetime(day.year, day.month, day.day, h, m, tzinfo=TZ).timestamp())
    return t0, t0 + 86400


def current_day(now: datetime, start: str) -> date:
    """Hozirgi tashrif kuni: 05:00 dan oldin — kechagi kun."""
    h, m = cov_settings.hm(start)
    loc = now.replace(tzinfo=timezone.utc).astimezone(TZ)
    return (loc - timedelta(hours=h, minutes=m)).date()


def _dt(ts: int | None) -> datetime | None:
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None) if ts else None


def _sources_with_tpl(srcs: list[GpsSource]) -> list[GpsSource]:
    return [s for s in srcs if tokens.candidates(s) and any(objects.templates_of(s).get(k) for k in KIND_TPL.values())]


async def _group_id(c, name: str | None) -> int | None:
    if not name:
        return None
    want = " ".join(name.lower().split())
    for g in await c.search("avl_unit_group", 0x1):
        if " ".join(str(g.get("nm") or "").lower().split()) == want and g.get("id") is not None:
            return int(g["id"])
    return None


class Runner:
    def __init__(self, poller):
        self.poller = poller
        self.ran: dict[tuple[int, date], int] = {}  # (tuman, kun) → oxirgi 30 daqiqalik bo'lak (-1 — yakunlangan)

    async def fetch(self, db: AsyncSession, district_id: int, day: date, now_ts: int, start: str) -> tuple[list[dict], str | None]:
        t0, t1 = window(day, start)
        srcs = _sources_with_tpl(list((await db.execute(select(GpsSource).where(
            GpsSource.district_id == district_id, GpsSource.is_active.is_(True)))).scalars()))
        out, err = [], None
        for src in srcs:
            tp = objects.templates_of(src)
            try:
                c = await self.poller._client(db, src)
                resources = await c.search("avl_resource", 0x2001)
                gid = await _group_id(c, src.unit_group)
                objs = [gid] if gid else [lk.ext_unit_id for lk in (await db.execute(select(VehicleLink).where(
                    VehicleLink.source_id == src.id, VehicleLink.has_gps.is_(True)))).scalars()]
                for kind, key in KIND_TPL.items():
                    if not tp.get(key):
                        continue
                    ref = objects.find_template(resources, tp[key])
                    if ref is None:
                        err = f"shablon topilmadi: {tp[key]}"
                        continue
                    for oid in objs:
                        out += parse(await exec_tables(c, *ref, oid, t0, min(t1, now_ts)), kind)
            except GpsError as e:
                await self.poller._drop(src.id)
                err = str(e)[:300]
        own = {s.id for s in srcs}  # boshqa ulanish orqali kuzatiladigan (ko'chirilgan / ulashilgan) mashinalar — tuman shablonlari bilan
        extra: dict[int, tuple] = {}
        for vid, (src, uid) in (await feeds.links(db, district_id)).items():
            if src.id not in own and srcs:
                extra.setdefault(src.id, (src, []))[1].append(uid)
        for src, uids in extra.values():
            tp = objects.templates_of(srcs[0])
            try:
                c = await self.poller._client(db, src)
                resources = await c.search("avl_resource", 0x2001)
                for kind, key in KIND_TPL.items():
                    ref = objects.find_template(resources, tp[key]) if tp.get(key) else None
                    if ref is None:
                        continue
                    for oid in uids:
                        out += parse(await exec_tables(c, *ref, oid, t0, min(t1, now_ts)), kind)
            except GpsError as e:
                await self.poller._drop(src.id)
                err = str(e)[:300]
        return dedupe(out), err

    async def run_day(self, db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict:
        now = now or utcnow()
        now_ts = int(now.replace(tzinfo=timezone.utc).timestamp())
        st = await cov_settings.get(db)
        t0, t1 = window(day, st["visit_day"])
        vs, err = await self.fetch(db, district_id, day, now_ts, st["visit_day"])
        final = now_ts >= t1 + 3600 and err is None
        row = (await db.execute(select(GpsVisitDay).where(GpsVisitDay.district_id == district_id,
                                                          GpsVisitDay.day == day))).scalar_one_or_none()
        if row is None:
            row = GpsVisitDay(district_id=district_id, day=day, visits=0)
            db.add(row)
        row.error, row.computed_at = err, now
        if err is None or vs:  # xato bo'lsa va hech narsa kelmasa — oldingi tashriflar saqlanadi
            objs = {(o.kind, nkey(o.name)): o.id for o in (await db.execute(select(GpsObject).where(
                GpsObject.district_id == district_id, GpsObject.is_active.is_(True)))).scalars()}
            cars = list((await db.execute(select(Vehicle).where(Vehicle.district_id == district_id))).scalars())
            await db.execute(delete(GpsVisit).where(GpsVisit.district_id == district_id, GpsVisit.day == day))
            for v in vs:
                hits = [x.id for x in cars if v["mashina"] and same_plate(v["mashina"], x.plate)]
                db.add(GpsVisit(district_id=district_id, day=day, kind=v["tur"], zone_name=v["geozona"][:200],
                                object_id=objs.get((v["tur"], nkey(v["geozona"]))), unit_name=(v["mashina"] or "")[:150],
                                vehicle_id=hits[0] if len(hits) == 1 else None, entered_at=_dt(v["kirish"]),
                                exited_at=_dt(v["chiqish"]), dur_s=int(v["davom"] or 0)))
            row.visits, row.final = len(vs), final
        await db.commit()
        return {"visits": row.visits, "final": row.final, "error": err}


async def tick(sessionmaker: async_sessionmaker, runner: Runner, now: datetime | None = None) -> int:
    """Joriy tashrif kuni — har 30 daqiqada; oldingi kun — yakunlanguncha. Qaytaradi: hisoblangan tuman-kunlar."""
    now = now or utcnow()
    now_ts = int(now.replace(tzinfo=timezone.utc).timestamp())
    async with sessionmaker() as db:
        st = await cov_settings.get(db)
        districts = sorted({s.district_id for s in _sources_with_tpl(list((await db.execute(select(GpsSource).where(
            GpsSource.is_active.is_(True), GpsSource.district_id.is_not(None)))).scalars()))})
    cur = current_day(now, st["visit_day"])
    runner.ran = {k: v for k, v in runner.ran.items() if k[1] >= cur - timedelta(days=1)}
    slot = now_ts // SLOT_S
    n = 0
    for did in districts:
        for day in (cur - timedelta(days=1), cur):
            mark = runner.ran.get((did, day))
            if mark == -1 or mark == slot:
                continue
            async with sessionmaker() as db:
                if day < cur and mark is None:
                    done = (await db.execute(select(GpsVisitDay.final).where(GpsVisitDay.district_id == did,
                                                                             GpsVisitDay.day == day))).scalar_one_or_none()
                    if done is True:
                        runner.ran[(did, day)] = -1
                        continue
                try:
                    r = await runner.run_day(db, did, day, now)
                    runner.ran[(did, day)] = -1 if r["final"] else slot
                    n += 1
                except Exception as e:  # noqa: BLE001 — bitta tuman xatosi boshqalarini to'xtatmasin
                    log.warning("tashrif %s %s: %s", did, day, e)
                    await db.rollback()
    return n
