"""Statistika — «Texnika» mavzusi (S2): faqat Windows agenti Texnika Excel'idagi ko'rsatkichlar (texnika_view.export_month, A–AD va «Жами»).

Manba — vehicle_days (gps-worker): qiymatlar faqat chiqqan va GPS'i bor kunlardan (Excel'dagidek). Vaqtlar — soniya.
Darajalar: tumanlar → tuman mashinalari («Жами» ustunlari) → mashina kunlari (kunlik varaq ustunlari).
"""
import json
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.models import Mahalla, User, Vehicle, VehicleDay, WorkSchedule
from app.services.gps.texnika_view import _clock, _idle_since

SUM_KEYS = ("probeg", "poligon", "gaz", "yoqilgi", "umumiy", "turish", "motor", "harakat", "xolostoy", "toxtash_soni", "toxtash_vaqt", "tezlik_soni")
# KPI: (kalit, birlik, ko'payishi yaxshimi)
KPIS = (("went_avg", "n1", True), ("idle_avg", "n1", False), ("days", "cnt", True), ("km", "km", True), ("poligon", "cnt", True),
        ("gaz", "cnt", True), ("fuel", "l", False), ("t_total", "dur", True), ("t_stop", "dur", False), ("t_motor", "dur", True),
        ("t_move", "dur", True), ("t_idle", "dur", False), ("trip_time", "dur", False), ("trip_km", "km", False), ("trip_fuel", "l", False),
        ("stop_n", "cnt", False), ("stop_t", "dur", False), ("speed_n", "cnt", False), ("sp1", "cnt", False), ("sp2", "cnt", False),
        ("sp3", "cnt", False), ("stuck", "cnt", False),
        ("stuck_max", "day", False), ("nogps", "cnt", False))
# «Жами» varag'i ustunlari (tuman → mashinalar)
JAMI = ("days", "km", "poligon", "gaz", "t_total", "t_motor", "t_move", "t_idle", "fuel", "trip_time", "trip_km", "trip_fuel",
        "stop_n", "stop_t", "speed_n", "sp1", "sp2", "sp3", "stuck")


def _vals(r: VehicleDay) -> dict:
    try:
        return json.loads(r.report or "{}")
    except ValueError:
        return {}


def raw_sums(rows: list[VehicleDay]) -> dict:
    """Chiqqan va GPS'i bor kunlarning xom yig'indisi (qo'shsa bo'ladigan qiymatlar; vehicle_months ham shuni saqlaydi)."""
    s = {"n": 0, **dict.fromkeys(SUM_KEYS, 0), "band": [0, 0, 0]}
    for r in rows:
        if not (r.went and r.has_gps):
            continue
        s["n"] += 1
        v = _vals(r)
        for k in SUM_KEYS:
            s[k] += v.get(k) or 0
        for i, x in enumerate((v.get("tezlik_oraliq") or [])[:3]):
            s["band"][i] += x
    return s


def merge(parts: list[dict]) -> dict:
    return {k: sum(p.get(k) or 0 for p in parts) for k in ("n", *SUM_KEYS)} | {"band": [sum(p["band"][i] for p in parts) for i in range(3)]}


def derive(s: dict) -> dict:
    """Xom yig'indi → «Жами» ustunlari + «Битта қатнов» (poligonga bo'lib)."""
    o, band = s["poligon"], s["band"]
    return {"days": s["n"], "km": round(s["probeg"], 1), "poligon": int(round(o)), "gaz": int(round(s["gaz"])), "fuel": round(s["yoqilgi"], 1),
            "t_total": int(s["umumiy"]), "t_stop": int(s["turish"]), "t_motor": int(s["motor"]), "t_move": int(s["harakat"]),
            "t_idle": int(s["xolostoy"]), "trip_time": int(s["umumiy"] / o) if o else None, "trip_km": round(s["probeg"] / o, 1) if o else None,
            "trip_fuel": round(s["yoqilgi"] / o, 1) if o else None, "stop_n": int(round(s["toxtash_soni"])), "stop_t": int(s["toxtash_vaqt"]),
            "speed_n": int(round(s["tezlik_soni"])), "sp1": band[0], "sp2": band[1], "sp3": band[2]}


def _sums(rows: list[VehicleDay]) -> dict:
    return derive(raw_sums(rows))


async def _fleet(db: AsyncSession, scope) -> list[Vehicle]:
    q = select(Vehicle).where(Vehicle.is_active.is_(True)).order_by(Vehicle.plate)
    if scope is not None:
        q = q.where(Vehicle.district_id.in_(scope))
    return list((await db.execute(q)).scalars())


async def _rows(db: AsyncSession, scope, d0: date, d1: date) -> list[VehicleDay]:
    q = select(VehicleDay).where(VehicleDay.day >= d0, VehicleDay.day < d1)
    if scope is not None:
        q = q.where(VehicleDay.district_id.in_(scope))
    return list((await db.execute(q)).scalars())


async def _stuck(db: AsyncSession, rows: list[VehicleDay]) -> dict[int, int | None]:
    """Davrning oxirgi hisoblangan kunida yurmagan mashinalar → turib qolgan kunlar soni (Y–AA ustunlari)."""
    by_d: dict[int, date] = {}
    for r in rows:
        by_d[r.district_id] = max(by_d.get(r.district_id, r.day), r.day)
    out: dict[int, int | None] = {}
    for did, day in by_d.items():
        ids = [r.vehicle_id for r in rows if r.district_id == did and r.day == day and not r.went]
        if ids:
            for vid, (since, _, _) in (await _idle_since(db, ids, day)).items():
                out[vid] = (day - since).days + 1 if since else None
    return out


def _counts(rows: list[VehicleDay], fleet_n: dict[int, int]) -> tuple[float | None, float | None]:
    """«Ишлаган / Ишламаган техника — N та» — hisoblangan kunlar bo'yicha kuniga o'rtacha."""
    went: dict[tuple[int, date], int] = defaultdict(int)
    for r in rows:
        went[(r.district_id, r.day)] += r.went
    days = {d for _, d in went}
    if not days:
        return None, None
    w = sum(went.values())
    idle = sum(max(0, fleet_n.get(did, 0) - n) for (did, _), n in went.items())
    return round(w / len(days), 1), round(idle / len(days), 1)


async def _block(db: AsyncSession, rows: list[VehicleDay], fleet_n: dict[int, int]) -> dict:
    went_avg, idle_avg = _counts(rows, fleet_n)
    stuck = await _stuck(db, rows)
    last: dict[int, VehicleDay] = {}
    for r in rows:
        if r.vehicle_id not in last or r.day > last[r.vehicle_id].day:
            last[r.vehicle_id] = r
    return {"went_avg": went_avg, "idle_avg": idle_avg, **_sums(rows), "stuck": len(stuck),
            "stuck_max": max((v or 0 for v in stuck.values()), default=0) or None,
            "nogps": sum(1 for r in last.values() if r.has_gps is False)}


async def topic(db: AsyncSession, scope, w, now, h) -> dict:
    """h — stats_topics moduli (umumiy yordamchilar: _kpi, _districts, _week_idx, _utc …)."""
    p = w.prev()
    fleet = await _fleet(db, scope)
    fleet_n: dict[int, int] = defaultdict(int)
    for v in fleet:
        fleet_n[v.district_id] += 1
    cur, prv = await _rows(db, scope, w.d0, w.d1), await _rows(db, scope, p.d0, p.d1)
    a, b = await _block(db, cur, fleet_n), await _block(db, prv, fleet_n)
    kpis = [h._kpi(k, a[k], b[k], u, up) for k, u, up in KPIS]
    # kunlik ishlagan texnika (oy bo'lagi — kuniga o'rtacha)
    grain = "month" if h._grain(w) == "month" else "day"

    def series(win, rows):
        per: dict[date, int] = defaultdict(int)
        for r in rows:
            per[r.day] += r.went
        acc: dict[date, list[int]] = defaultdict(list)
        for d, n in per.items():
            acc[d.replace(day=1) if grain == "month" else d].append(n)
        return {k: sum(v) / len(v) for k, v in acc.items()}

    def keys(win):
        if grain == "day":
            return [win.d0 + timedelta(days=i) for i in range(win.days)]
        return h._keys(win)

    ck, pk = keys(w), keys(p)
    sc, sp = series(w, cur), series(p, prv)
    lab = (lambda k: k.strftime("%d.%m")) if grain == "day" else (lambda k: k.strftime("%m.%Y"))
    ser = {"grain": grain, "labels": [lab(k) for k in ck], "cur": [round(sc.get(k, 0), 1) for k in ck],
           "prev": [round(sp.get(pk[i], 0), 1) if i < len(pk) else None for i in range(len(ck))]}
    dist, regs = await h._units(db, scope)
    by_d: dict[int, list] = defaultdict(list)
    for r in cur:
        by_d[r.district_id].append(r)
    by_dp: dict[int, list] = defaultdict(list)  # o'tgan davr — KPI o'zgarishi har pog'onada (viloyat / tuman)
    for r in prv:
        by_dp[r.district_id].append(r)
    tr = await _rows(db, scope, w.d1 - timedelta(days=56), w.d1)
    trend: dict[int, list[int]] = defaultdict(lambda: [0] * 8)
    for r in tr:
        if r.went and (i := h._week_idx(w.d1, r.day)) is not None:
            trend[r.district_id][i] += 1
    async def vals(u) -> dict:
        return {"values": await _block(db, h._pick(by_d, u.ids), fleet_n), "prev": await _block(db, h._pick(by_dp, u.ids), fleet_n),
                "trend": h._tsum(trend, u.ids)}
    rows = [h._urow(u, await vals(u)) for u in dist]
    per_v: dict[int, list] = defaultdict(list)
    for r in cur:
        per_v[r.vehicle_id].append(r)
    plates = {v.id: v.plate for v in fleet}
    top = sorted(((plates.get(vid, f"#{vid}"), _sums(rs)) for vid, rs in per_v.items()), key=lambda x: -x[1]["poligon"])[:6]
    return {"kpis": kpis, "series": ser,
            "charts": {"fleet": [{"name": r["name"], "parts": [r["values"]["went_avg"] or 0, r["values"]["idle_avg"] or 0]} for r in rows],
                       "top": [{"key": n, "value": s["poligon"], "km": s["km"]} for n, s in top if s["poligon"]]},
            "districts": rows, "regions": [h._urow(u, await vals(u), True) for u in regs]}


async def vehicles(db: AsyncSession, district_id: int, w) -> list[dict]:
    """Tuman → mashinalar: agentning «Жами» varag'i ustunlari."""
    fleet = await _fleet(db, {district_id})
    rows = await _rows(db, {district_id}, w.d0, w.d1)
    per: dict[int, list] = defaultdict(list)
    for r in rows:
        per[r.vehicle_id].append(r)
    stuck = await _stuck(db, rows)
    ids = [v.id for v in fleet] + [vid for vid in per if vid not in {v.id for v in fleet}]
    known = {v.id: v for v in fleet}
    if len(ids) > len(fleet):
        known |= {v.id: v for v in (await db.execute(select(Vehicle).where(Vehicle.id.in_(ids)))).scalars()}
    out = []
    for vid in ids:
        s = _sums(per.get(vid, []))
        v = known.get(vid)
        out.append({"user_id": vid, "name": v.plate if v else f"#{vid}", "role": None, "model": v.model if v else None,
                    "values": {k: s.get(k) for k in JAMI if k != "stuck"} | {"stuck": stuck.get(vid)}})
    return sorted(out, key=lambda x: x["name"])


async def days(db: AsyncSession, district_id: int, vehicle_id: int, w, limit: int) -> list[dict]:
    """Mashina → kunlar: agentning kunlik varag'i ustunlari (B–AB)."""
    v = await db.get(Vehicle, vehicle_id)
    if v is None or v.district_id != district_id:
        raise not_found("vehicle")
    rows = sorted((r for r in await _rows(db, {district_id}, w.d0, w.d1) if r.vehicle_id == vehicle_id), key=lambda r: r.day, reverse=True)[:limit]
    sched = {s.day: s for s in (await db.execute(select(WorkSchedule).where(
        WorkSchedule.vehicle_id == vehicle_id, WorkSchedule.day >= w.d0, WorkSchedule.day < w.d1))).scalars()}
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    drivers = {u.id: u.full_name for u in (await db.execute(select(User).where(
        User.id.in_([s.driver_id for s in sched.values() if s.driver_id] or [-1])))).scalars()}
    out = []
    for r in rows:
        s = sched.get(r.day)
        val = _vals(r)
        ok = r.went and r.has_gps
        o = int(round(val.get("poligon") or 0)) if ok else 0
        stuck = None
        if not r.went:
            since, _, _ = (await _idle_since(db, [vehicle_id], r.day))[vehicle_id]
            stuck = {"since": since.isoformat() if since else None, "days": (r.day - since).days + 1 if since else None}
        g = lambda k: (val.get(k) if ok else None)  # noqa: E731
        out.append({"id": r.id, "day": r.day.isoformat(), "went": r.went, "has_gps": r.has_gps,
                    "driver": drivers.get(s.driver_id) if s and s.driver_id else None,
                    "mfy": ", ".join(names[i] for i in s.mahalla_ids if i in names) or ("legal" if s.service == "legal" else "") if s else "",
                    "start": _clock(r.shift_start, r.day) if ok else None,
                    "end": (None if r.shift_open else _clock(r.shift_end, r.day)) if ok else None,
                    "t_total": g("umumiy"), "t_stop": g("turish"), "t_motor": g("motor"), "t_move": g("harakat"), "t_idle": g("xolostoy"),
                    "gaz": int(round(g("gaz") or 0)) if ok else None, "poligon": o if ok else None,
                    "km": round(g("probeg") or 0, 1) if ok else None, "fuel": round(g("yoqilgi") or 0, 1) if ok else None,
                    "trip_time": int((val.get("umumiy") or 0) / o) if o else None, "trip_km": round((val.get("probeg") or 0) / o, 1) if o else None,
                    "trip_fuel": round((val.get("yoqilgi") or 0) / o, 1) if o else None,
                    "stop_n": int(round(g("toxtash_soni") or 0)) if ok else None, "stop_t": g("toxtash_vaqt"),
                    "speed_n": int(round(g("tezlik_soni") or 0)) if ok else None,
                    **{f"sp{i + 1}": ((val.get("tezlik_oraliq") or [0, 0, 0])[i] if ok else None) for i in range(3)},
                    "stuck": stuck, "final": r.final})
    return out
