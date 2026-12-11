"""Texnika bo'limi KPI'lari (2026-12-11): tanlangan kun yoki «Жами» davri (oy boshidan) uchun.

Kartalar: chiqqan / chiqmagan (jami texnika), kunlik km, poligonga borishlar, tezlik oshirish (65–75 / 76–90 / 91+, vaqtlari bilan),
uzoq vaqtdan beri turib qolgan (≥ LONG_IDLE kun), GPS o'rnatilmagan. Bosilganda — ro'yxatlar (haydovchi, telefon, mahalla qamrovi,
tuman dispetcheri). Manba — vehicle_days (worker), work_schedule, coverage_days; xarita — vehicle_tracks (jonli iz).
"""
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.gps.texnika import band_of
from app.models import CoverageDay, CoverageVehicle, Mahalla, User, UserDistrict, Vehicle, VehicleDay, VehicleTrack, WorkSchedule
from app.models.enums import Role

LONG_IDLE = 30  # kun — «uzoq vaqtdan beri turib qolgan»
TZ = timezone(timedelta(hours=5))  # Toshkent
TRIP_JOIN_S = 900  # poligon bo'laklari orasida mahallaga kirmagan ≤15 daq — bitta qatnov


def _hm(t: int | float) -> str:
    return datetime.fromtimestamp(t, TZ).strftime("%H:%M")


def _vals(r: VehicleDay) -> dict:
    try:
        return json.loads(r.report or "{}")
    except ValueError:
        return {}


async def dispatchers(db: AsyncSession, district_id: int) -> list[dict]:
    """Tuman dispetcherlari — tumanga biriktirilgan faol GPS xodimlari (rahbarsiz)."""
    sub = select(UserDistrict.user_id).where(UserDistrict.district_id == district_id)
    rows = (await db.execute(select(User).where(User.role == Role.gps, User.is_active.is_(True), User.is_head.is_(False),
                                                or_(User.district_id == district_id, User.id.in_(sub))).order_by(User.full_name))).scalars()
    return [{"name": u.full_name, "phone": u.phone} for u in rows]


async def _drivers(db: AsyncSession, district_id: int, d0: date, d1: date) -> dict[tuple[int, date], dict]:
    """(mashina, kun) → haydovchi {name, phone}; CRM'da topilmagan — svodka matni (telefonsiz)."""
    sched = list((await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == district_id, WorkSchedule.day >= d0,
                                                              WorkSchedule.day < d1))).scalars())
    users = {u.id: u for u in (await db.execute(select(User).where(
        User.id.in_([s.driver_id for s in sched if s.driver_id] or [-1])))).scalars()}
    out = {}
    for s in sched:
        u = users.get(s.driver_id) if s.driver_id else None
        if u:
            out[(s.vehicle_id, s.day)] = {"name": u.full_name, "phone": u.phone}
        elif s.driver_text:
            out[(s.vehicle_id, s.day)] = {"name": s.driver_text, "phone": None}
    return out


def _events(vid: int, plate: str, day: date, v: dict, drv: dict | None, with_day: bool) -> list[dict]:
    return [{"vehicle_id": vid, "plate": plate, "day": day.isoformat(), "t": (day.strftime("%d.%m ") if with_day else "") + _hm(t),
             "v": sp, "band": band_of(sp), "driver": drv} for t, sp in (v.get("tezlik_list") or [])]


def _no_times(v: dict) -> bool:
    """Buzilish bor, lekin vaqtlari saqlanmagan (eski hisob — backfill --force --only texnika)."""
    return bool(sum(v.get("tezlik_oraliq") or [])) and "tezlik_list" not in v


async def day_kpi(db: AsyncSession, district_id: int, day: date) -> dict:
    from app.services.gps import texnika_view
    rep = await texnika_view.report(db, district_id, day)
    sched = {s.vehicle_id: s for s in (await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == district_id,
                                                                                   WorkSchedule.day == day))).scalars()}
    drivers = await _drivers(db, district_id, day, day + timedelta(days=1))
    cov = {c.mahalla_id: c for c in (await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id,
                                                                               CoverageDay.day == day))).scalars()}
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    went, not_went, km, pol, events = [], [], [], [], []
    bands, no_times = [0, 0, 0], False
    for x in rep["rows"]:
        vid, v, gps = x["vehicle_id"], x["v"], x["has_gps"] is not False
        base = {"vehicle_id": vid, "plate": x["plate"], "model": x["model"]}
        drv = drivers.get((vid, day))
        if x["went"]:
            s = sched.get(vid)
            mh = []
            for i in (s.mahalla_ids if s else []):
                c = cov.get(i)
                mh.append({"name": names.get(i, f"#{i}"), "pct": round(100 * c.n_ok / c.total, 1) if c and c.total else None})
            went.append(base | {"driver": drv, "has_gps": gps, "km": round(v.get("probeg") or 0, 1) if gps else None,
                                "mahallas": mh, "task": x.get("task"), "service": x["service"]})
            if gps:
                km.append(base | {"km": round(v.get("probeg") or 0, 1)})
                n = int(round(v.get("poligon") or 0))
                if n:
                    pol.append(base | {"n": n})
                for i, b in enumerate((v.get("tezlik_oraliq") or [0, 0, 0])[:3]):
                    bands[i] += b
                events += _events(vid, x["plate"], day, v, drv, False)
                no_times = no_times or _no_times(v)
        else:
            it = x["idle"] or {}
            not_went.append(base | {"has_gps": gps, "computed": x["computed"], "since": it["since"].isoformat() if it.get("since") else None,
                                    "days": it.get("days"), "unknown": bool(it.get("unknown"))})
    return {"mode": "day", "from": day.isoformat(), "to": day.isoformat(), "fleet": len(rep["rows"]), "final": rep["final"],
            "went": went, "not_went": not_went, "went_avg": None,
            "km": sorted(km, key=lambda r: -r["km"]), "km_total": round(sum(r["km"] for r in km), 1),
            "poligon": sorted(pol, key=lambda r: -r["n"]), "poligon_total": sum(r["n"] for r in pol),
            "speed": {"bands": bands, "events": sorted(events, key=lambda e: e["t"]), "no_times": no_times},
            "long_idle": sorted([r for r in not_went if (r["days"] or 0) >= LONG_IDLE], key=lambda r: -(r["days"] or 0)),
            "long_idle_days": LONG_IDLE, "nogps": sum(1 for r in rep["rows"] if r["has_gps"] is False),
            "dispatchers": await dispatchers(db, district_id)}


async def period_kpi(db: AsyncSession, district_id: int, d0: date, d1: date) -> dict:
    """«Жами»: [d0, d1) — mashinalar bo'yicha yig'indi; turib qolganlar — davrning oxirgi kuni holati."""
    from app.services import stats_tex
    fleet = await stats_tex._fleet(db, {district_id})
    rows = await stats_tex._rows(db, {district_id}, d0, d1)
    plates = {v.id: (v.plate, v.model) for v in fleet}
    missing = {r.vehicle_id for r in rows} - set(plates)
    if missing:
        plates |= {v.id: (v.plate, v.model) for v in (await db.execute(select(Vehicle).where(Vehicle.id.in_(missing)))).scalars()}
    drivers = await _drivers(db, district_id, d0, d1)
    acc: dict[int, dict] = defaultdict(lambda: {"days": 0, "km": 0.0, "n": 0})
    events, bands, no_times, computed = [], [0, 0, 0], False, set()
    for r in rows:
        computed.add(r.day)
        if not r.went:
            continue
        a = acc[r.vehicle_id]
        a["days"] += 1
        if not r.has_gps:
            continue
        v = _vals(r)
        a["km"] += v.get("probeg") or 0
        a["n"] += int(round(v.get("poligon") or 0))
        for i, b in enumerate((v.get("tezlik_oraliq") or [0, 0, 0])[:3]):
            bands[i] += b
        events += _events(r.vehicle_id, plates.get(r.vehicle_id, ("#", None))[0], r.day, v, drivers.get((r.vehicle_id, r.day)), True)
        no_times = no_times or _no_times(v)
    base = lambda vid: {"vehicle_id": vid, "plate": plates[vid][0], "model": plates[vid][1]}  # noqa: E731
    went = sorted([base(vid) | {"days": a["days"], "km": round(a["km"], 1), "driver": None, "mahallas": []} for vid, a in acc.items()],
                  key=lambda r: -r["days"])
    not_went = [base(v.id) | {"has_gps": not v.no_gps, "computed": True, "since": None, "days": None, "unknown": False}
                for v in fleet if v.id not in acc]
    km = sorted([base(vid) | {"km": round(a["km"], 1)} for vid, a in acc.items() if a["km"]], key=lambda r: -r["km"])
    pol = sorted([base(vid) | {"n": a["n"]} for vid, a in acc.items() if a["n"]], key=lambda r: -r["n"])
    last = max(computed) if computed else d1 - timedelta(days=1)
    day = await day_kpi(db, district_id, last)
    return {"mode": "period", "from": d0.isoformat(), "to": (d1 - timedelta(days=1)).isoformat(), "fleet": len(fleet), "final": None,
            "went": went, "not_went": not_went,
            "went_avg": round(sum(a["days"] for a in acc.values()) / len(computed), 1) if computed else None,
            "km": km, "km_total": round(sum(r["km"] for r in km), 1), "poligon": pol, "poligon_total": sum(r["n"] for r in pol),
            "speed": {"bands": bands, "events": sorted(events, key=lambda e: (e["day"], e["t"])), "no_times": no_times},
            "long_idle": day["long_idle"], "long_idle_on": last.isoformat(), "long_idle_days": LONG_IDLE,
            "nogps": sum(1 for v in fleet if v.no_gps), "dispatchers": day["dispatchers"]}


def trips_of(segs: list) -> list[list[int]]:
    """Qamrov holati oraliqlari ([t0, t1, in|pol|out|no]) → poligon qatnovlari [mahalladan chiqqan, poligondan chiqqan].
    Mahallaga kirmay turib keyingi poligon bo'lagi ≤ TRIP_JOIN_S — o'sha qatnov (GPS uzilishi)."""
    trips: list[list[int]] = []
    start, inside_since_trip = None, True
    for a, b, s in segs:
        if s == "in":
            start, inside_since_trip = b, True
        elif s == "pol":
            if trips and not inside_since_trip and a - trips[-1][1] <= TRIP_JOIN_S:
                trips[-1][1] = b
            else:
                trips.append([start if start is not None else a, b])
            start, inside_since_trip = b, False
    return trips


async def poligon_trips(db: AsyncSession, district_id: int, vehicle_id: int, day: date) -> dict:
    v = await db.get(Vehicle, vehicle_id)
    if not v or v.district_id != district_id:
        raise not_found("vehicle")
    cv = (await db.execute(select(CoverageVehicle).where(CoverageVehicle.district_id == district_id, CoverageVehicle.day == day,
                                                         CoverageVehicle.vehicle_id == vehicle_id))).scalar_one_or_none()
    vd = (await db.execute(select(VehicleDay).where(VehicleDay.vehicle_id == vehicle_id, VehicleDay.day == day))).scalar_one_or_none()
    trips = trips_of(json.loads(cv.segments or "[]") if cv else [])
    pts = []
    if trips:
        t0 = datetime.fromtimestamp(trips[0][0], timezone.utc).replace(tzinfo=None)
        t1 = datetime.fromtimestamp(trips[-1][1], timezone.utc).replace(tzinfo=None)
        pts = (await db.execute(select(VehicleTrack.at, VehicleTrack.lat, VehicleTrack.lng).where(
            VehicleTrack.vehicle_id == vehicle_id, VehicleTrack.at >= t0, VehicleTrack.at <= t1).order_by(VehicleTrack.at))).all()
    ep = lambda at: at.replace(tzinfo=timezone.utc).timestamp()  # noqa: E731
    out = [{"n": i, "from": _hm(a), "to": _hm(b), "points": [[p.lat, p.lng] for p in pts if a <= ep(p.at) <= b]}
           for i, (a, b) in enumerate(trips, 1)]
    return {"vehicle_id": v.id, "plate": v.plate, "day": day.isoformat(),
            "report_n": int(round(_vals(vd).get("poligon") or 0)) if vd else 0, "trips": out}
