"""«MFY qamrovi» paneli (GPS PR-G2, wireframe v3) — o'qish. Natijani gps-worker yozadi (coverage_days, coverage_vehicles);
bu yerda faqat bazadan yig'iladi:
- 5 KPI: tuman qamrovi (kechagidan farq), ishdagi texnika, hududdan tashqari (poligon bilan), MFY hududida, tez o'tilgan tayoqchalar;
- kun grafigi: har 15 daqiqada tuman qamrovi % (hafta boshidan davom etuvchi, «Соатлик» qoidasi), kechagi chiziq bilan;
- vaqt chizig'i: mashina holati oraliqlari (in / pol / out / no);
- tayoqchalar ro'yxati: har mahalla — o'tilgan / faqat tez / o'tilmagan (SmartGPS nomlari);
- worker holati: 5 daqiqadan ko'p jim bo'lsa sahifada qizil banner."""
import json
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models import AppSetting, CoverageDay, CoverageVehicle, Geozone, Vehicle
from app.services.gps import cov_settings, coverage_view
from app.services.gps.coverage_view import _epoch, _ok, _sticks, _ts, _week

STEP = 900
STALE_S = 300


async def _curve(db: AsyncSession, district_id: int, day: date, times: list[int], sticks: dict[int, set[int]]) -> list[float | None]:
    """Berilgan vaqtlarda tuman qamrovi % (shu kun hisoblangan mahallalar bo'yicha, hafta boshidan davom etuvchi)."""
    rows = list((await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id,
                                                            CoverageDay.day == day))).scalars())
    if not rows:
        return [None] * len(times)
    week = await _week(db, district_id, day)
    data = []
    for r in rows:
        jami = sticks.get(r.mahalla_id, set())
        if jami:
            data.append((jami, week.get(r.mahalla_id, set()) & jami, _ok(r)))
    tot = sum(len(j) for j, _, _ in data)
    if not tot:
        return [None] * len(times)
    calc = max(_epoch(r.computed_at) for r in rows)
    out: list[float | None] = []
    for t in times:
        if t > calc:
            out.append(None)
            continue
        n = sum(len((prev | {k for k, x in ok.items() if x <= t}) & jami) for jami, prev, ok in data)
        out.append(round(100 * n / tot, 1))
    return out


async def panel(db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict:
    now = now or utcnow()
    now_ts = _epoch(now)
    st = await cov_settings.get(db)
    h = await coverage_view.hourly(db, district_id, day, now)
    sticks = await _sticks(db, district_id)
    w0s, w1s = (x.strip() for x in st["workday"].split("-"))
    w0, w1 = _ts(day, w0s), _ts(day, w1s)

    # KPI
    groups = [g for g in h["groups"] if g["day"] is not None]
    tot = sum(g["total"] for g in groups)
    yest = round(sum(g["yesterday"] * g["total"] for g in groups) / tot, 1) if tot else None
    assigned = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"]}
    went = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"] if v["first_in"]}
    plates = {v.id: v.plate for v in (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id))).scalars()}
    timeline, out_s, pol_s, in_s = [], 0, 0, 0
    for cv in (await db.execute(select(CoverageVehicle).where(CoverageVehicle.district_id == district_id,
                                                              CoverageVehicle.day == day))).scalars():
        segs = json.loads(cv.segments or "[]")
        for t0, t1, s in segs:
            d = t1 - t0
            if s == "in":
                in_s += d
            elif s in ("out", "pol"):
                out_s += d
                pol_s += d if s == "pol" else 0
        timeline.append({"vehicle_id": cv.vehicle_id, "plate": plates.get(cv.vehicle_id, f"#{cv.vehicle_id}"),
                         "has_gps": cv.has_gps, "segs": segs})
    timeline.sort(key=lambda x: x["plate"])

    # tayoqchalar ro'yxati va tez o'tilganlar
    cov = {r.mahalla_id: r for r in (await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id,
                                                                                CoverageDay.day == day))).scalars()}
    week = await _week(db, district_id, day)
    ids = set().union(*(sticks.get(g["mahalla_id"], set()) for g in h["groups"])) if h["groups"] else set()
    names = dict((await db.execute(select(Geozone.id, Geozone.name).where(Geozone.id.in_(ids or {-1})))).all())
    stick_list, fast = [], 0
    for g in h["groups"]:
        mid, jami = g["mahalla_id"], sticks.get(g["mahalla_id"], set())
        row = cov.get(mid)
        done = (week.get(mid, set()) | set(_ok(row))) & jami
        tez = ({int(k) for k in (json.loads(row.sticks).get("tez") or {})} & (jami - done)) if row else set()
        fast += len(tez)
        key = lambda i: (len(names.get(i) or ""), names.get(i) or "", i)  # noqa: E731 — raqamli nomlar tartibi («2» < «10»)
        stick_list.append({"mahalla_id": mid, "name": g["name"], "total": len(jami),
                           "ok": [names.get(i) or f"#{i}" for i in sorted(done, key=key)],
                           "tez": [names.get(i) or f"#{i}" for i in sorted(tez, key=key)],
                           "yoq": [names.get(i) or f"#{i}" for i in sorted(jami - done - tez, key=key)]})

    # kun grafigi
    times = list(range(w0, w1 + 1, STEP))
    today_c = await _curve(db, district_id, day, [t for t in times], sticks)
    today_c = [p if t <= now_ts else None for p, t in zip(today_c, times)]
    y_c = await _curve(db, district_id, day - timedelta(days=1), [t - 86400 for t in times], sticks)

    row = await db.get(AppSetting, "gps_worker_seen")
    seen = datetime.fromisoformat(row.value) if row else None
    return {
        "day": day.isoformat(), "district_id": district_id, "workday": st["workday"], "computed_at": h["computed_at"],
        "final": h["final"],
        "worker": {"seen_at": seen.isoformat(timespec="seconds") if seen else None,
                   "stale": seen is None or (now - seen).total_seconds() > STALE_S},
        "kpi": {"pct": h["kpi"]["pct"], "yesterday": yest, "vehicles": len(assigned), "went": len(went),
                "out_s": out_s, "pol_s": pol_s, "in_s": in_s, "fast": fast},
        "mahallas": {str(g["mahalla_id"]): g["day"] for g in h["groups"]},
        "chart": {"step_s": STEP, "start": w0s, "today": today_c, "yesterday": y_c},
        "timeline": {"start": w0, "end": w1, "rows": timeline},
        "sticks": stick_list,
    }
