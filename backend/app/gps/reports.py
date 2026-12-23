"""Hisobotlar (G3, 2026-12-23): xodim navbatga qo'ygan SmartGPS shablonini bajaradi (`gps_reports`). FAQAT O'QISH.

Bittadan, alohida sessiyada (hisobot natijasi sessiyada turadi — jonli kuzatuv va texnika hisobiga xalaqit bermaydi). Shablon turi
SmartGPS'dan: obyekt shabloni — har tanlangan mashina uchun alohida bajariladi va jadvallar birlashtiriladi; obyektlar guruhi
shabloni — guruh uchun bir marta. Boshqa akkauntda kuzatiladigan mashinada — o'sha akkauntdagi bir xil nomli shablon.
Natija: {tables: [{label, header, rows: [{v, c, r?}], totals: [{v, c}]}], stats, errors, truncated}; 30 kun saqlanadi."""
import asyncio
import json
import logging
import zlib
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.base import utcnow
from app.gps import feeds, objects
from app.gps.client import GpsError
from app.gps.texnika import cell_text
from app.models import GpsReport, GpsSource, Vehicle

log = logging.getLogger("gps_worker.reports")
KEEP = timedelta(days=30)
MAX_ROWS, CHUNK = 20_000, 200
JOB_TIMEOUT_S = 1800
MAX_ATTEMPTS = 2  # worker qayta ishga tushsa — shuncha marta


class Stop(Exception):
    """Foydalanuvchi bekor qildi."""


def template_types(resources: list[dict]) -> list[dict]:
    """[{n, g}] — shablon nomi va turi (g — obyektlar guruhi uchun)."""
    out = {str(t["n"]).strip(): t.get("ct") == "avl_unit_group" for r in resources for t in (r.get("rep") or {}).values() if t.get("n")}
    return [{"n": n, "g": out[n]} for n in sorted(out, key=str.casefold)][:objects.MAX_SEEN]


def _ref(resources: list[dict], name: str) -> tuple[int, int, bool] | None:
    want = objects.tnorm(name)
    return next(((int(r["id"]), int(t["id"]), t.get("ct") == "avl_unit_group") for r in resources for t in (r.get("rep") or {}).values()
                 if objects.tnorm(t.get("n")) == want and t.get("id") is not None), None)


def _row(r: dict) -> dict:
    out = {"c": [cell_text(x) for x in r.get("c") or []]}
    if r.get("r"):
        out["r"] = [_row(x) for x in r["r"]]
    return out


def _count(rows: list[dict]) -> int:
    return sum(1 + _count(r.get("r") or []) for r in rows)


async def run_template(c, res_id: int, tpl_id: int, obj_id: int, t0: int, t1: int, left: int) -> tuple[list[dict], list, bool]:
    """Bitta obyekt / guruh: (jadvallar, umumiy ko'rsatkichlar, kesilganmi). Natija sessiyadan darhol tozalanadi."""
    try:
        await c.call("render/set_locale", {"tzOffset": 5 * 3600, "language": "ru"}, retries=1)
    except GpsError:
        pass
    out, cut = [], False
    try:
        ex = await c.call("report/exec_report", {"reportResourceId": res_id, "reportTemplateId": tpl_id, "reportObjectId": obj_id,
                                                 "reportObjectSecId": 0, "interval": {"from": t0, "to": t1, "flags": 0}}, retries=1)
        res = (ex or {}).get("reportResult") or {}
        for i, t in enumerate(res.get("tables") or []):
            rows, n = [], int(t.get("rows") or 0)
            for a in range(0, n, CHUNK):
                if left <= 0:
                    cut = True
                    break
                part = await c.call("report/select_result_rows", {"tableIndex": i, "config": {"type": "range", "data": {
                    "from": a, "to": min(n, a + CHUNK) - 1, "level": max(1, int(t.get("level") or 1))}}}) or []
                part = [_row(r) for r in part]
                left -= _count(part)
                rows += part
            out.append({"label": str(t.get("label") or ""), "header": [cell_text(h) for h in t.get("header") or []], "rows": rows,
                        "total": [cell_text(x) for x in t.get("total") or []]})
        stats = [[cell_text(x) for x in s[:2]] for s in res.get("stats") or [] if isinstance(s, (list, tuple)) and len(s) >= 2]
    finally:
        try:
            await c.call("report/cleanup_result", {}, retries=1)
        except GpsError:
            pass
    return out, stats, cut


def pack(d: dict) -> bytes:
    return zlib.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode(), 6)


def unpack(b: bytes) -> dict:
    return json.loads(zlib.decompress(b))


async def reset_running(sessionmaker: async_sessionmaker) -> None:
    async with sessionmaker() as db:
        await db.execute(update(GpsReport).where(GpsReport.status == "running", GpsReport.attempts < MAX_ATTEMPTS).values(status="queued"))
        await db.execute(update(GpsReport).where(GpsReport.status == "running").values(status="error", error="worker_restart", finished_at=utcnow()))
        await db.commit()


class Runner:
    def __init__(self, poller):
        self.poller = poller
        self.purged: datetime | None = None

    async def _progress(self, sessionmaker, rid: int, done: int, total: int) -> None:
        async with sessionmaker() as db:
            st = (await db.execute(select(GpsReport.status).where(GpsReport.id == rid))).scalar_one_or_none()
            if st != "running":
                raise Stop
            await db.execute(update(GpsReport).where(GpsReport.id == rid).values(done=done, total=total))
            await db.commit()

    async def _exec(self, db, src: GpsSource, ref, obj: int, t0: int, t1: int, left: int):
        """Sessiya eskirgan bo'lsa — bir marta qayta ulanadi."""
        for i in (0, 1):
            try:
                return await run_template(await self.poller._client(db, src), ref[0], ref[1], obj, t0, t1, left)
            except GpsError as e:
                await self.poller._drop(src.id)
                if i or not (e.auth or e.code == 1):
                    raise

    async def _run(self, sessionmaker, rid: int) -> dict:
        async with sessionmaker() as db:
            j = await db.get(GpsReport, rid)
            tgt, did, t0, t1, name = json.loads(j.target), j.district_id, j.t_from, j.t_to, j.template
            own = await feeds.own_source(db, did)
            if own is None:
                raise GpsError("no_source")
            refs: dict[int, tuple | None] = {}

            async def ref_of(s: GpsSource):
                if s.id not in refs:
                    refs[s.id] = _ref(await (await self.poller._client(db, s)).search("avl_resource", 0x2001), name)
                return refs[s.id]

            ref = await ref_of(own)
            if ref is None:
                raise GpsError("no_template")
            jobs: list[tuple[str | None, GpsSource, int]] = []
            errors: list[dict] = []
            if tgt.get("group"):
                if not ref[2]:
                    raise GpsError("need_vehicles")
                jobs = [(None, own, int(tgt["group"]))]
            else:
                if ref[2]:
                    raise GpsError("need_group")
                ids = [int(x) for x in tgt["vehicles"]]
                plates = dict((await db.execute(select(Vehicle.id, Vehicle.plate).where(Vehicle.id.in_(ids)))).all())
                lk = await feeds.links(db, did, ids)
                for v in sorted(ids, key=lambda x: plates.get(x, "")):
                    if v in lk:
                        jobs.append((plates.get(v), *lk[v]))
                    else:
                        errors.append({"v": plates.get(v, str(v)), "e": "no_link"})
            tables: dict[tuple, dict] = {}
            stats, left, cut = [], MAX_ROWS, False
            await self._progress(sessionmaker, rid, 0, len(jobs))
            for i, (plate, src, obj) in enumerate(jobs, 1):
                try:
                    r = await ref_of(src)
                    if r is None:
                        raise GpsError("no_template")
                    ts, st, c = await self._exec(db, src, r, obj, t0, t1, left)
                except GpsError as e:
                    if len(jobs) == 1 or (len(errors) >= 4 and not tables):  # ulanish javob bermayapti — qolganini kutib o'tirmaymiz
                        raise
                    errors.append({"v": plate, "e": str(e)[:200]})
                    ts, st, c = [], [], False
                cut = cut or c
                for t in ts:
                    x = tables.setdefault((t["label"], tuple(t["header"])), {"label": t["label"], "header": t["header"], "rows": [], "totals": []})
                    x["rows"] += [{"v": plate, **r_} for r_ in t["rows"]]
                    left -= _count(t["rows"])
                    if any(s.strip("- ") for s in t["total"]):
                        x["totals"].append({"v": plate, "c": t["total"]})
                stats += [{"v": plate, "k": k, "x": x_} for k, x_ in st]
                await self._progress(sessionmaker, rid, i, len(jobs))
            return {"tables": list(tables.values()), "stats": stats, "errors": errors, "truncated": cut}

    async def tick(self, sessionmaker: async_sessionmaker, now: datetime | None = None) -> int:
        """Navbatdagi bitta hisobot. Qaytaradi: bajarilgan (1) yoki navbat bo'sh (0)."""
        now = now or utcnow()
        async with sessionmaker() as db:
            if self.purged is None or now - self.purged > timedelta(hours=6):
                self.purged = now
                await db.execute(delete(GpsReport).where(GpsReport.created_at < now - KEEP))
                await db.commit()
            j = (await db.execute(select(GpsReport).where(GpsReport.status == "queued").order_by(GpsReport.id).limit(1))).scalar_one_or_none()
            if j is None:
                return 0
            rid = j.id
            j.status, j.started_at, j.attempts = "running", now, j.attempts + 1
            await db.commit()
        vals: dict = {}
        try:
            async with asyncio.timeout(JOB_TIMEOUT_S):
                d = await self._run(sessionmaker, rid)
            vals = {"status": "done", "data": pack(d), "rows": sum(_count(t["rows"]) for t in d["tables"]), "error": None}
        except Stop:
            return 1
        except TimeoutError:
            vals = {"status": "error", "error": "timeout"}
        except Exception as e:  # noqa: BLE001 — bitta hisobot xatosi navbatni to'xtatmasin
            log.warning("hisobot #%s: %s", rid, e)
            vals = {"status": "error", "error": (str(e) if isinstance(e, GpsError) else f"{type(e).__name__}: {e}")[:300]}
        async with sessionmaker() as db:  # shu orada bekor qilingan bo'lsa — yozilmaydi
            await db.execute(update(GpsReport).where(GpsReport.id == rid, GpsReport.status == "running").values(**vals, finished_at=utcnow()))
            await db.commit()
        return 1
