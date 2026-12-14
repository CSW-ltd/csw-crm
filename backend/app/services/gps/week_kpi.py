"""Qamrov KPI (foydalanuvchi ro'yxati, 2026-12-09) — doim JORIY HAFTA (dushanba → bugun), davr tanlovi ta'sir qilmaydi.

1. mfy  — joriy hafta MFY qamrovi %: hafta boshidan o'tilgan tayoqchalar / tumanning barcha faol mahallalari tayoqchalari → mahallalar.
2. time — grafikda mahalla biriktirilgan (jismoniy) kunlari mashinalarning biriktirilgan mahalla ichida / tashqarida vaqti
          (agent «Соатлик» «Ичида / Ташқарида», coverage_vehicles) → mashinalar.
3. kon / msp — hafta davomida grafikda rejaga qo'yilgan, lekin birorta ham xizmat (≥ visit_min_s) bo'lmagan obyektlar → joylashuv bilan."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.models import CoverageVehicle, Geozone, GpsObject, GpsVisit, Mahalla, Vehicle, WorkSchedule, WorkScheduleObject
from app.services import schedule
from app.services.gps import cov_settings
from app.services.gps.coverage_view import week_start

KPIS = ("mfy", "time", "kon", "msp")


def window() -> tuple[date, date]:
    t = schedule.today()
    return week_start(t), t


async def _mfy(db: AsyncSession, did: int, d0: date, d1: date) -> list[dict]:
    """Tumanning BARCHA faol mahallalari (tayoqchasi bor): hafta boshidan bugungacha o'tilgan tayoqchalar (2026-12-14 — maxraj
    faqat grafikdagi mahallalar emas, butun tuman). Grafikka biriktirilmagan / borilmagan mahalla — 0, visited=False."""
    from app.services.gps.coverage_view import _sticks
    from app.services.stats_cov import _week_vals, _weeks
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == did,
                                                                         Mahalla.is_active.is_(True)))).scalars()}
    sticks = {mid: g for mid, g in (await _sticks(db, did)).items() if mid in names and g}
    week = {mid: a for (mid, ws), a in (await _weeks(db, did, d0, d1 + timedelta(days=1))).items() if ws == d0}
    out = []
    for mid, g in sticks.items():
        a = week.get(mid)
        v = _week_vals(a | {"jami": g}) if a else {"sticks": len(g), "passed": 0, "left": len(g)}
        out.append({"id": mid, "name": names[mid], "sticks": v["sticks"], "passed": v["passed"], "left": v["left"],
                    "visited": bool(a), "pct": round(100 * v["passed"] / v["sticks"], 1) if v["sticks"] else None})
    return sorted(out, key=lambda r: (r["pct"] is None, r["pct"] or 0, r["name"]))


async def _time(db: AsyncSession, did: int, d0: date, d1: date) -> list[dict]:
    plan: dict[tuple[int, date], list[int]] = {}
    for w in (await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == did, WorkSchedule.day >= d0,
                                                          WorkSchedule.day <= d1))).scalars():
        if w.service == "individual" and w.mahalla_ids:
            plan[(w.vehicle_id, w.day)] = w.mahalla_ids
    if not plan:
        return []
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == did))).scalars()}
    plates = {v.id: v.plate for v in (await db.execute(select(Vehicle).where(Vehicle.id.in_({v for v, _ in plan})))).scalars()}
    acc: dict[int, dict] = {}
    for cv in (await db.execute(select(CoverageVehicle).where(CoverageVehicle.district_id == did, CoverageVehicle.day >= d0,
                                                              CoverageVehicle.day <= d1))).scalars():
        mids = plan.get((cv.vehicle_id, cv.day))
        if not mids:
            continue
        a = acc.setdefault(cv.vehicle_id, {"inside": 0, "outside": 0, "days": 0, "mahallas": set(), "gps": False})
        ins = json.loads(cv.inside_s or "{}")
        a["inside"] += sum(int(ins.get(str(m)) or 0) for m in mids)
        a["outside"] += int(cv.outside_s or 0)
        a["days"] += 1
        a["gps"] = a["gps"] or bool(cv.has_gps)
        a["mahallas"].update(mids)
    out = []
    for vid, a in acc.items():
        tot = a["inside"] + a["outside"]
        out.append({"id": vid, "name": plates.get(vid, f"#{vid}"), "inside": a["inside"], "outside": a["outside"], "days": a["days"],
                    "out_pct": round(100 * a["outside"] / tot, 1) if tot else None,
                    "mahallas": ", ".join(sorted(names.get(m, f"#{m}") for m in a["mahallas"]))})
    return sorted(out, key=lambda r: (-(r["outside"]), r["name"]))


async def _missed(db: AsyncSession, did: int, d0: date, d1: date, kind: str) -> tuple[list[dict], int]:
    planned = {oid for (oid,) in (await db.execute(
        select(WorkScheduleObject.object_id).join(WorkSchedule, WorkSchedule.id == WorkScheduleObject.work_schedule_id)
        .join(GpsObject, GpsObject.id == WorkScheduleObject.object_id)
        .where(WorkSchedule.district_id == did, WorkSchedule.day >= d0, WorkSchedule.day <= d1, GpsObject.kind == kind))).all()}
    if not planned:
        return [], 0
    mn = int((await cov_settings.get(db))["visit_min_s"])
    seen = {oid for (oid,) in (await db.execute(select(GpsVisit.object_id).where(
        GpsVisit.district_id == did, GpsVisit.day >= d0, GpsVisit.day <= d1, GpsVisit.dur_s >= mn,
        GpsVisit.object_id.in_(planned)))).all()}
    miss = planned - seen
    if not miss:
        return [], len(planned)
    rows = (await db.execute(select(GpsObject, Geozone, Mahalla.name).join(Geozone, Geozone.id == GpsObject.geozone_id)
                             .outerjoin(Mahalla, Mahalla.id == GpsObject.mahalla_id).where(GpsObject.id.in_(miss)))).all()
    out = [{"id": o.id, "name": o.name, "group": o.group_name, "mahalla": mn_ or "—",
            "lat": round((g.min_lat + g.max_lat) / 2, 6), "lng": round((g.min_lng + g.max_lng) / 2, 6)} for o, g, mn_ in rows]
    return sorted(out, key=lambda r: (r["group"], r["name"])), len(planned)


async def summary(db: AsyncSession, did: int, d0: date, d1: date) -> dict:
    m = await _mfy(db, did, d0, d1)
    sticks, passed = sum(r["sticks"] for r in m), sum(r["passed"] for r in m)
    t = await _time(db, did, d0, d1)
    kon, kon_plan = await _missed(db, did, d0, d1, "kon")
    msp, msp_plan = await _missed(db, did, d0, d1, "msp")
    return {"mfy_sticks": sticks, "mfy_passed": passed, "mfy_pct": round(100 * passed / sticks, 1) if sticks else None,
            "mfy_mahallas": len(m), "mfy_visited": sum(1 for r in m if r["passed"]),
            "t_in": sum(r["inside"] for r in t), "t_out": sum(r["outside"] for r in t),
            "kon_missed": len(kon), "kon_plan": kon_plan, "msp_missed": len(msp), "msp_plan": msp_plan}


def total(rows: list[dict]) -> dict:
    s = defaultdict(int)
    for r in rows:
        for k in ("mfy_sticks", "mfy_passed", "mfy_mahallas", "mfy_visited", "t_in", "t_out", "kon_missed", "kon_plan", "msp_missed", "msp_plan"):
            s[k] += r[k] or 0
    return dict(s) | {"mfy_pct": round(100 * s["mfy_passed"] / s["mfy_sticks"], 1) if s["mfy_sticks"] else None}


async def detail(db: AsyncSession, did: int, kpi: str, d0: date, d1: date) -> list[dict]:
    if kpi not in KPIS:
        raise invalid("bad_kpi", "KPI: mfy, time, kon, msp")
    if kpi == "mfy":
        return await _mfy(db, did, d0, d1)
    if kpi == "time":
        return await _time(db, did, d0, d1)
    return (await _missed(db, did, d0, d1, kpi))[0]
