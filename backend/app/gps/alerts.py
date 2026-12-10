"""GPS ogohlantirishlari (PR-G1) — gps-worker yozadi, API faqat o'qiydi (app/services/gps/alerts_view.py).

Turlar (chegaralar — admin › Qamrov sozlamalari, `gps_coverage`):
- out_long — jadvaldagi mashina ish vaqtida mahallaga kirgandan keyin o'z mahallalaridan `alert_out_min` daqiqadan ko'p
  tashqarida (qamrov aylanishi, `coverage_vehicles.segments` dan). Mashina qaytsa — yopiladi.
- no_gps — jadvaldagi, GPS ulangan mashinadan ish vaqtida `alert_nogps_min` daqiqadan ko'p signal yo'q (jonli aylanish,
  `vehicle_positions.at`). Signal kelsa — yopiladi.
- no_entry — `alert_entry` vaqtigacha mahallaga biriktirilgan texnikaning birortasi ham kirmagan. «Ko'rdim»gacha ochiq.
- cov_same — nazorat soatida qamrov oldingi soatdagidek (texnika kirgan, qamrov to'liq emas). «Ko'rdim»gacha ochiq.
- gps_missing — bugungi grafikdagi mashina GPS tizimida topilmadi (bog'lanmagan, «GPS o'rnatilmagan» emas). Bog'lansa — yopiladi.
- sv_missing / sv_letters — ТЕХ СВОДКА importi yozadi (services/gps/svodka.py), «Ko'rdim»gacha ochiq.

Vaziyat paneliga faqat ikkitasi (kuniga bir marta, tuman bo'yicha): `gps_no_entry` va ish kuni tugagach `gps_day_summary`."""
import json
import math
from datetime import date, datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.gps import geometry, tokens
from app.models import (CoverageVehicle, GpsAlert, GpsSource, SituationEvent, Vehicle, VehicleLink, VehiclePosition, WorkSchedule)
from app.models.enums import SituationLevel
from app.services import situation
from app.services.gps import cov_settings

KINDS = ("no_entry", "cov_same", "out_long", "no_gps", "gps_missing", "sv_missing", "sv_letters")
SITUATION_REF = "gps_day"


def epoch(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def dt(t: int) -> datetime:
    return datetime.fromtimestamp(t, tz=timezone.utc).replace(tzinfo=None)


def area(z) -> tuple:
    """Poligon geozonasi (PR-G2) tekshiruv uchun: ("poly", pb) yoki ("circle", (lng, lat), radius_m)."""
    c = json.loads(z.coords)
    if z.kind == "circle":
        return ("circle", (float(c[0]), float(c[1])), float(z.radius_m or 0))
    return ("poly", geometry.boundary(c))


def in_area(x: float, y: float, a: tuple) -> bool:
    if a[0] == "poly":
        return geometry.in_poly(x, y, a[1])
    (cx, cy), r = a[1], a[2]
    dx, dy = (x - cx) * 111320.0 * math.cos(math.radians(cy)), (y - cy) * 110540.0
    return math.sqrt(dx * dx + dy * dy) <= r


def segments(msgs: list, polys: list, w0: int, w1: int, gap: int, pol: list | None = None) -> list[list]:
    """Ish kunidagi holat oraliqlari [[t0, t1, "in"|"pol"|"out"|"no"]], [w0, w1] ichida (w1 — hozirgacha qisqartirilgan).
    in — biriktirilgan mahallalardan birining chegarasi ichida; pol — tuman poligonida (admin tanlagan geozona);
    out — tashqarida; no — GPS xabari yo'q.
    GPS uzilishi `gap`dan uzun va holat o'zgargan bo'lsa — «no» (outside_seconds qoidasi bilan bir xil)."""
    out: list[list] = []

    def push(a: int, b: int, s: str) -> None:
        a, b = max(a, w0), min(b, w1)
        if b <= a:
            return
        if out and out[-1][2] == s and out[-1][1] >= a:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b, s])

    pts = [m for m in msgs if m[0] <= w1]
    if not pts or w1 <= w0:
        push(w0, w1, "no")
        return out
    pol = pol or []
    st = ["in" if any(geometry.in_poly(m[1], m[2], pb) for pb in polys)
          else "pol" if any(in_area(m[1], m[2], a) for a in pol) else "out" for m in pts]
    push(w0, pts[0][0], "no")
    for i in range(len(pts) - 1):
        a, b = pts[i][0], pts[i + 1][0]
        push(a, b, st[i] if b - a <= gap or st[i] == st[i + 1] else "no")
    last = pts[-1][0]
    push(last, w1, st[-1] if w1 - last <= gap else "no")
    return out


async def _sync(db: AsyncSession, district_id: int, day: date, kinds: tuple[str, ...], found: dict[str, dict],
                now: datetime, close_missing: bool) -> list[GpsAlert]:
    """Topilgan ogohlantirishlarni bazaga moslaydi (takror yozilmaydi). Qaytaradi: yangi yozuvlar."""
    rows = {r.key: r for r in (await db.execute(select(GpsAlert).where(
        GpsAlert.district_id == district_id, GpsAlert.day == day, GpsAlert.kind.in_(kinds)))).scalars()}
    new = []
    for key, spec in found.items():
        r = rows.pop(key, None)
        if r is None:
            r = GpsAlert(district_id=district_id, day=day, key=key, **spec)
            db.add(r)
            new.append(r)
            continue
        for f in ("ended_at", "value"):
            if getattr(r, f) != spec.get(f):
                setattr(r, f, spec.get(f))
    if close_missing:
        for r in rows.values():
            if r.ended_at is None:
                r.ended_at = now
                r.value = round((epoch(now) - epoch(r.started_at)) / 60)
    return new


async def _said(db: AsyncSession, district_id: int, kind: str, day: date) -> bool:
    return bool((await db.execute(select(SituationEvent.id).where(
        SituationEvent.district_id == district_id, SituationEvent.kind == kind, SituationEvent.ref_type == SITUATION_REF,
        SituationEvent.ref_id == int(day.strftime("%Y%m%d"))).limit(1))).first())


async def after_coverage(db: AsyncSession, district_id: int, day: date, now: datetime) -> dict:
    """Qamrov yozilgandan keyin (bugun uchun): out_long, no_entry, cov_same va Vaziyat paneli xulosalari. Commit qiladi."""
    from app.gps.coverage import at
    from app.services.gps import coverage_view
    st = await cov_settings.get(db)
    now_ts = epoch(now)
    (h0, m0), (h1, m1) = cov_settings.window(st["workday"])
    w0, w_end = at(day, h0, m0), at(day, h1, m1)
    tail = min(now_ts, w_end)

    found: dict[str, dict] = {}
    thr = int(st["alert_out_min"]) * 60
    for cv in (await db.execute(select(CoverageVehicle).where(CoverageVehicle.district_id == district_id,
                                                              CoverageVehicle.day == day))).scalars():
        segs = json.loads(cv.segments or "[]")
        seen_in = False
        for i, (t0, t1, s) in enumerate(segs):
            if s == "in":
                seen_in = True
            elif s == "out" and seen_in and t1 - t0 >= thr:
                live = i == len(segs) - 1 and t1 >= tail and now_ts < w_end
                found[f"out:{cv.vehicle_id}:{t0}"] = {
                    "kind": "out_long", "vehicle_id": cv.vehicle_id, "started_at": dt(t0),
                    "ended_at": None if live else dt(t1), "value": None if live else round((t1 - t0) / 60)}
    await _sync(db, district_id, day, ("out_long",), found, now, close_missing=True)

    h = await coverage_view.hourly(db, district_id, day, now)
    entry = st["alert_entry"]
    entry_ts = at(day, *cov_settings.hm(entry))
    found = {}
    if now_ts >= entry_ts:
        for g in h["groups"]:
            vs = g["vehicles"]
            if g["computed"] and g["total"] and any(v["has_gps"] for v in vs) \
                    and not any(v["first_in"] and v["first_in"] <= entry for v in vs):
                found[f"entry:{g['mahalla_id']}"] = {"kind": "no_entry", "mahalla_id": g["mahalla_id"],
                                                     "started_at": dt(entry_ts), "ended_at": None, "value": None}
    await _sync(db, district_id, day, ("no_entry",), found, now, close_missing=False)
    if found and not await _said(db, district_id, "gps_no_entry", day):
        names = [g["name"] for g in h["groups"] if f"entry:{g['mahalla_id']}" in found]
        shown = ", ".join(names[:10]) + (f" va yana {len(names) - 10} ta" if len(names) > 10 else "")
        situation.add(db, SituationLevel.warning, "gps_no_entry",
                      f"{entry} gacha {len(names)} ta mahallaga texnika kirmagan: {shown}",
                      params={"n": len(names), "time": entry, "names": shown}, district_id=district_id,
                      ref=(SITUATION_REF, int(day.strftime("%Y%m%d"))))

    found = {}
    if st["alert_same"]:
        for g in h["groups"]:
            if g["day"] is None or g["day"] >= 100:
                continue
            for cp_hm, cp in zip(h["checkpoints"], g["checkpoints"]):
                if cp and cp["same"] and any(v["first_in"] and v["first_in"] < cp_hm for v in g["vehicles"]):
                    found[f"same:{g['mahalla_id']}:{cp_hm}"] = {
                        "kind": "cov_same", "mahalla_id": g["mahalla_id"], "started_at": dt(at(day, *cov_settings.hm(cp_hm))),
                        "ended_at": None, "value": cp["pct"]}
    await _sync(db, district_id, day, ("cov_same",), found, now, close_missing=False)

    if now_ts >= w_end + 300 and not await _said(db, district_id, "gps_day_summary", day):
        await db.flush()
        cnt = dict((await db.execute(select(GpsAlert.kind, func.count()).where(
            GpsAlert.district_id == district_id, GpsAlert.day == day).group_by(GpsAlert.kind))).all())
        went = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"] if v["first_in"]}
        assigned = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"]}
        pct = h["kpi"]["pct"]
        p = {"pct": pct if pct is not None else "—", "out": cnt.get("out_long", 0), "nogps": cnt.get("no_gps", 0),
             "entry": cnt.get("no_entry", 0), "same": cnt.get("cov_same", 0), "idle": len(assigned - went),
             "vehicles": len(assigned)}
        situation.add(db, SituationLevel.info, "gps_day_summary",
                      f"GPS kun yakuni: qamrov {p['pct']}%, ogohlantirishlar — tashqarida {p['out']}, GPS yo'q {p['nogps']}, "
                      f"kirmagan {p['entry']}, o'zgarmagan {p['same']}; mahallaga kirmagan mashinalar {p['idle']}/{p['vehicles']}",
                      params=p, district_id=district_id, ref=(SITUATION_REF, int(day.strftime("%Y%m%d"))))
    await db.commit()
    return {"open": await open_count(db, district_id, day)}


async def open_count(db: AsyncSession, district_id: int, day: date) -> int:
    return (await db.execute(select(func.count()).select_from(GpsAlert).where(
        GpsAlert.district_id == district_id, GpsAlert.day == day, GpsAlert.ended_at.is_(None),
        GpsAlert.acked_at.is_(None)))).scalar_one()


async def gps_tick(sessionmaker: async_sessionmaker, now: datetime | None = None) -> int:
    """Jonli aylanishdan keyin (har daqiqa): no_gps. Qaytaradi: yangi ogohlantirishlar soni."""
    from app.gps.coverage import at, local_now
    now = now or utcnow()
    day = local_now(now).date()
    now_ts = epoch(now)
    n = 0
    async with sessionmaker() as db:
        st = await cov_settings.get(db)
        (h0, m0), (h1, m1) = cov_settings.window(st["workday"])
        w0, w1 = at(day, h0, m0), at(day, h1, m1)
        if now_ts < w0:
            return 0
        by_d: dict[int, set[int]] = {}
        for did, vid in (await db.execute(select(WorkSchedule.district_id, WorkSchedule.vehicle_id)
                                          .where(WorkSchedule.day == day))).all():
            by_d.setdefault(did, set()).add(vid)
        if not by_d:
            return 0
        srcs = [s.id for s in (await db.execute(select(GpsSource).where(GpsSource.is_active.is_(True)))).scalars()
                if tokens.candidates(s)]
        vids = set().union(*by_d.values())
        equipped = {v for (v,) in (await db.execute(select(VehicleLink.vehicle_id).where(
            VehicleLink.source_id.in_(srcs or [-1]), VehicleLink.has_gps.is_(True), VehicleLink.vehicle_id.in_(vids)))).all()}
        no_gps = set((await db.execute(select(Vehicle.id).where(Vehicle.id.in_(vids), Vehicle.no_gps.is_(True)))).scalars())
        last = {p.vehicle_id: epoch(p.at) for p in (await db.execute(select(VehiclePosition).where(
            VehiclePosition.vehicle_id.in_(equipped or {-1})))).scalars()}
        thr = int(st["alert_nogps_min"]) * 60
        end = min(now_ts, w1)
        for did, vs in by_d.items():
            found = {}
            for v in sorted(vs & equipped):
                start = max(last.get(v, w0), w0)
                if end - start >= thr:
                    found[f"nogps:{v}:{start}"] = {"kind": "no_gps", "vehicle_id": v, "started_at": dt(start),
                                                   "ended_at": None if now_ts < w1 else dt(w1),
                                                   "value": None if now_ts < w1 else round((w1 - start) / 60)}
            n += len(await _sync(db, did, day, ("no_gps",), found, now, close_missing=True))
            # grafikdagi mashina GPS tizimida topilmadi (bog'lanmagan va «GPS o'rnatilmagan» belgisi yo'q) — bog'lansa yopiladi
            miss = {f"missing:{v}": {"kind": "gps_missing", "vehicle_id": v, "started_at": dt(w0), "ended_at": None, "value": None}
                    for v in sorted(vs - equipped - no_gps)}
            n += len(await _sync(db, did, day, ("gps_missing",), miss, now, close_missing=True))
        await db.commit()
    return n
