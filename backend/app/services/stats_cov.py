"""Statistika — «Qamrov» mavzusi (S3): faqat Windows agenti Excel'laridagi ko'rsatkichlar (qaror 2026-12-04).

MFY (agent «қамрови» fayli):
- haftalik varaq «Жами» qatori — Жами тайоқча, Ўтилган, Ўтилмаган, тез ўтилган, Қамров даражаси %. Davr bir necha haftani
  qamrasa — davrga tushgan har hafta yakuni qo'shiladi (haftalar yig'indisi), % = ΣЎтилган / ΣЖами;
- «Соатлик» varag'i «Жами (туман)» qatori — Кечаги якун %, nazorat soatlari %, Кунлик қамров %, МФЙ ҳудудидан ташқари
  va ҳудудида вақт — davr kunlari bo'yicha og'irlikli (ΣX / ΣЖами), vaqtlar — yig'indi.
МСП / konteyner (agent «МСП қамрови», «Контейнерлар қамрови»): kun varag'i infografikasi — Режада, Борилди, Бошқа техника
борди, Борилмади, Режада йўқ борилган, Бажарилиш % — davr kunlari yig'indisi; obyekt — haftalik varaq (kunlar soni).
Pog'onalar: Viloyat → Tuman → MFY / МСП / konteyner (sub) → kunlar («Соатлик» qatorlari / kun holati va tashriflar)."""
import io
import json
import re
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.models import CoverageDay, Geozone, GpsObject, GpsVisitDay, Mahalla
from app.services.gps import cov_settings, coverage_view, visits_view
from app.services.gps.coverage_view import _ok, _sticks, week_start

KINDS = ("msp", "kon")
OBJ = ("plan", "done", "other", "missed", "extra")
OYLAR = ["", "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]


def _raw(ncp: int) -> dict:
    return {"sticks": 0, "passed": 0, "left": 0, "fast": 0, "end": 0, "tot": 0, "yx": 0, "yt": 0, "cpx": [0] * ncp, "cpt": [0] * ncp,
            "t_out": 0, "t_in": 0, "has_out": False, "has_in": False, **{f"{k}_{o}": 0 for k in KINDS for o in OBJ}}


def _merge(a: dict, b: dict) -> dict:
    for k, v in b.items():
        if isinstance(v, list):
            a[k] = [x + y for x, y in zip(a[k], v)]
        elif isinstance(v, bool):
            a[k] = a[k] or v
        else:
            a[k] += v
    return a


def _pct(a, b):
    return round(100 * a / b, 1) if b else None


def values(r: dict) -> dict:
    """Xom yig'indilar → ustunlar (foizlar yig'indidan qayta hisoblanadi — viloyat qatori ham to'g'ri)."""
    out = {"c_pct": _pct(r["passed"], r["sticks"]), "c_sticks": r["sticks"], "c_passed": r["passed"], "c_left": r["left"],
           "c_fast": r["fast"], "c_y": _pct(r["yx"], r["yt"])}
    for i, (x, t) in enumerate(zip(r["cpx"], r["cpt"]), 1):
        out[f"cp{i}"] = _pct(x, t)
    out |= {"c_day": _pct(r["end"], r["tot"]), "c_out": r["t_out"] if r["has_out"] else None, "c_in": r["t_in"] if r["has_in"] else None}
    for k in KINDS:
        out |= {f"{k}_{o}": r[f"{k}_{o}"] for o in OBJ} | {f"{k}_pct": _pct(r[f"{k}_done"], r[f"{k}_plan"])}
    return out


# ---------------------------------------------------------------- MFY: haftalik varaq
async def _weeks(db: AsyncSession, did: int, d0: date, d1: date) -> dict[tuple[int, date], dict]:
    """{(mahalla, dushanba): {jami, cov, fast, last}} — davrga tushgan har hafta yakuni (d1 dan oldingi kunlargacha)."""
    rows = list((await db.execute(select(CoverageDay).where(CoverageDay.district_id == did, CoverageDay.day >= week_start(d0),
                                                            CoverageDay.day < d1))).scalars())
    sticks = await _sticks(db, did)
    acc: dict[tuple[int, date], dict] = {}
    for r in sorted(rows, key=lambda x: x.day):
        k = (r.mahalla_id, week_start(r.day))
        a = acc.setdefault(k, {"jami": sticks.get(r.mahalla_id, set()), "cov": set(), "fast": set(), "in": False, "last": r.day})
        a["cov"].update(_ok(r))
        a["fast"].update(int(x) for x in (json.loads(r.sticks).get("tez") or {}))
        a["in"] = a["in"] or r.day >= d0
        a["last"] = r.day
    return {k: a for k, a in acc.items() if a["in"]}


def _week_vals(a: dict) -> dict:
    cov = a["cov"] & a["jami"]
    unc = a["jami"] - cov
    return {"sticks": len(a["jami"]), "passed": len(cov), "left": len(unc), "fast": len(unc & a["fast"])}


# ---------------------------------------------------------------- MFY: «Соатлик» (Жами (туман))
async def _hourly(db: AsyncSession, did: int, d0: date, d1: date, ncp: int, now: datetime) -> tuple[dict, dict, dict]:
    """(tuman xom, {mahalla: xom}, {kun: [end, tot]}) — hisoblangan kunlar bo'yicha agentning «Жами (туман)» qatori."""
    days = sorted({d for (d,) in (await db.execute(select(CoverageDay.day).where(
        CoverageDay.district_id == did, CoverageDay.day >= d0, CoverageDay.day < d1).distinct())).all()})
    tot, per_m, per_d = _raw(ncp), defaultdict(lambda: _raw(ncp)), {}
    for d in days:
        h = await coverage_view.hourly(db, did, d, now)
        seen: set[int] = set()
        de = [0, 0]
        for g in h["groups"]:
            m = per_m[g["mahalla_id"]]
            for r in (tot, m):
                if g["end"] is not None:
                    r["end"] += g["end"]
                    r["tot"] += g["total"]
                    for i, cp in enumerate(g["checkpoints"][:ncp]):
                        if cp is not None:
                            r["cpx"][i] += cp["x"]
                            r["cpt"][i] += g["total"]
                if g["yx"] is not None:
                    r["yx"] += g["yx"]
                    r["yt"] += g["total"]
            if g["end"] is not None:
                de[0] += g["end"]
                de[1] += g["total"]
            for v in g["vehicles"]:
                if v["inside_s"] is not None:
                    for r in (tot, m):
                        r["t_in"] += v["inside_s"]
                        r["has_in"] = True
                if v["outside_s"] is not None and v["vehicle_id"] not in seen:
                    seen.add(v["vehicle_id"])
                    tot["t_out"] += v["outside_s"]
                    tot["has_out"] = True
        per_d[d] = de
    return tot, per_m, per_d


# ---------------------------------------------------------------- МСП / konteyner
async def _objects(db: AsyncSession, did: int, d0: date, d1: date) -> tuple[dict, dict, dict]:
    """(tuman xom, {(tur, obyekt nomi): {plan, done, other, missed, extra, id}}, {kun: {tur: holatlar}})."""
    vdays = [d for (d,) in (await db.execute(select(GpsVisitDay.day).where(
        GpsVisitDay.district_id == did, GpsVisitDay.day >= d0, GpsVisitDay.day < d1))).all()]
    out = {f"{k}_{o}": 0 for k in KINDS for o in OBJ}
    per_o: dict[tuple[str, str], dict] = {}
    per_d: dict[date, dict] = {}
    if not vdays:
        return out, per_o, per_d
    st_ = await cov_settings.get(db)
    ctx = await visits_view._ctx(db, did)
    plans = await visits_view._plan(db, did, vdays)
    by_day, _ = await visits_view._days(db, did, vdays)
    for d in sorted(vdays):
        per_d[d] = {}
        for kind in KINDS:
            st = visits_view.day_status(by_day.get(d, []), ctx[kind], plans.get(d, {}), int(st_["visit_min_s"]), kind)
            per_d[d][kind] = st
            k = visits_view.kpi(st)
            for o in OBJ:
                out[f"{kind}_{o}"] += k[o]
            for name, s in st.items():
                p = per_o.setdefault((kind, name), {"id": s["id"], **{o: 0 for o in OBJ}})
                p["plan"] += bool(s["reja"])
                p["done"] += s["holat"] == "bordi"
                p["other"] += s["holat"] == "boshqa"
                p["missed"] += s["holat"] == "bormadi"
                p["extra"] += s["holat"] == "qoshimcha"
    return out, per_o, per_d


async def _district_raw(db: AsyncSession, did: int, d0: date, d1: date, ncp: int, now: datetime) -> tuple[dict, dict]:
    r = _raw(ncp)
    for a in (await _weeks(db, did, d0, d1)).values():
        _merge(r, _week_vals(a))
    h, _, per_d = await _hourly(db, did, d0, d1, ncp, now)
    _merge(r, h)
    o, _, _ = await _objects(db, did, d0, d1)
    _merge(r, o)
    return r, per_d


# KPI: (kalit, birlik, ko'payishi yaxshimi) — agent ustunlari tartibida
def kpis_keys(ncp: int) -> list[tuple[str, str, bool]]:
    return ([("c_pct", "pct", True), ("c_sticks", "cnt", True), ("c_passed", "cnt", True), ("c_left", "cnt", False),
             ("c_fast", "cnt", False), ("c_y", "pct", True)] + [(f"cp{i}", "pct", True) for i in range(1, ncp + 1)] +
            [("c_day", "pct", True), ("c_out", "dur", False), ("c_in", "dur", True)] +
            [(f"{k}_{o}", "pct" if o == "pct" else "cnt", o not in ("other", "missed"))
             for k in KINDS for o in ("plan", "done", "other", "missed", "extra", "pct")])


async def topic(db: AsyncSession, scope, w, now, h) -> dict:
    st = await cov_settings.get(db)
    cps = st["checkpoints"]
    ncp = len(cps)
    p = w.prev()
    dist, regs = await h._units(db, scope)
    raw, raw_p, prv = {}, {}, _raw(ncp)
    series_c, series_p = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    trend: dict[int, list[int]] = {}
    for u in dist:
        raw[u.id], per_d = await _district_raw(db, u.id, w.d0, w.d1, ncp, now)
        for d, (a, b) in per_d.items():
            series_c[d][0] += a
            series_c[d][1] += b
        raw_p[u.id], per_dp = await _district_raw(db, u.id, p.d0, p.d1, ncp, now)
        _merge(prv, raw_p[u.id])
        for d, (a, b) in per_dp.items():
            series_p[d][0] += a
            series_p[d][1] += b
        tr = [0] * 8
        for (_, ws), a in (await _weeks(db, u.id, w.d1 - timedelta(days=56), w.d1)).items():
            if (i := h._week_idx(w.d1, min(ws + timedelta(days=6), w.d1 - timedelta(days=1)))) is not None:
                tr[i] += _week_vals(a)["passed"]
        trend[u.id] = tr
    total = _raw(ncp)
    for r in raw.values():
        _merge(total, r)
    a, b = values(total), values(prv)
    kpis = [h._kpi(k, a.get(k), b.get(k), unit, up) for k, unit, up in kpis_keys(ncp)]
    # kunlik qamrov % (agentning «Кунлик қамров %», «Жами (туман)»); yil — oylar bo'yicha
    grain = "month" if h._grain(w) == "month" else "day"

    def ser(win, src):
        acc: dict = defaultdict(lambda: [0, 0])
        for d, (x, y) in src.items():
            k = d.replace(day=1) if grain == "month" else d
            acc[k][0] += x
            acc[k][1] += y
        keys = [win.d0 + timedelta(days=i) for i in range(win.days)] if grain == "day" else h._keys(win)
        return keys, [(_pct(*acc[k]) or 0) if k in acc else 0 for k in keys]

    ck, cv = ser(w, series_c)
    _, pv = ser(p, series_p)
    lab = (lambda k: k.strftime("%d.%m")) if grain == "day" else (lambda k: k.strftime("%m.%Y"))
    series = {"grain": grain, "labels": [lab(k) for k in ck], "cur": cv, "prev": [pv[i] if i < len(pv) else None for i in range(len(cv))]}

    def unit_vals(u):
        r, q = _raw(ncp), _raw(ncp)
        for i in u.ids:
            if i in raw:
                _merge(r, raw[i])
                _merge(q, raw_p[i])
        # prev — o'tgan davr (KPI kartalaridagi o'zgarish har pog'onada: viloyat / tuman)
        return {"values": values(r), "prev": values(q), "trend": h._tsum(trend, u.ids)}
    rows = [h._urow(u, unit_vals(u)) for u in dist]
    return {"kpis": kpis, "series": series, "checkpoints": cps,
            "charts": {"mfy": [{"name": r["name"], "parts": [r["values"]["c_passed"], r["values"]["c_left"]]} for r in rows],
                       "obj": [{"name": r["name"], "parts": [sum(r["values"][f"{k}_{o}"] for k in KINDS) for o in ("done", "other", "missed")]}
                               for r in rows]},
            "districts": rows, "regions": [h._urow(u, unit_vals(u), True) for u in regs]}


# ---------------------------------------------------------------- drill
async def staff(db: AsyncSession, district_id: int, w, sub: str, now: datetime) -> list[dict]:
    """Tuman → MFY'lar / obyektlar; har qatorda prev — o'tgan davr qiymatlari (KPI kartalari mahalla / obyekt pog'onasida)."""
    rows = await _staff(db, district_id, w.d0, w.d1, sub, now)
    p = w.prev()
    prev = {r["user_id"]: r["values"] for r in await _staff(db, district_id, p.d0, p.d1, sub, now)}
    empty = dict.fromkeys(rows[0]["values"], None) if rows else {}
    for r in rows:
        r["prev"] = prev.get(r["user_id"], empty)
    return rows


async def _staff(db: AsyncSession, district_id: int, d0: date, d1: date, sub: str, now: datetime) -> list[dict]:
    """Tuman → MFY'lar (haftalik varaq + «Соатлик» og'irlikli) yoki obyektlar (МСП / konteyner haftalik varag'i)."""
    if sub in KINDS:
        _, per_o, _ = await _objects(db, district_id, d0, d1)
        return sorted(({"user_id": p["id"], "name": name, "role": None, "model": None,
                        "values": {o: p[o] for o in OBJ} | {"pct": _pct(p["done"], p["plan"])}}
                       for (k, name), p in per_o.items() if k == sub and p["id"] is not None), key=lambda x: x["name"])
    ncp = len((await cov_settings.get(db))["checkpoints"])
    weeks = await _weeks(db, district_id, d0, d1)
    _, per_m, _ = await _hourly(db, district_id, d0, d1, ncp, now)
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    zn = {z.id: z.name for z in (await db.execute(select(Geozone).where(
        Geozone.id.in_([g for a in weeks.values() for g in a["jami"]] or [-1])))).scalars()}
    by_m: dict[int, dict] = {}
    last: dict[int, tuple[date, dict]] = {}
    for (mid, ws), a in weeks.items():
        _merge(by_m.setdefault(mid, _raw(ncp)), _week_vals(a))
        if mid not in last or ws > last[mid][0]:
            last[mid] = (ws, a)
    for mid, r in per_m.items():
        _merge(by_m.setdefault(mid, _raw(ncp)), r)

    def label(ids):
        def key(i):
            m = re.match(r"\d+", zn.get(i) or "")
            return (0, int(m.group(0)), zn.get(i) or "") if m else (1, 0, zn.get(i) or "")
        return ", ".join(zn.get(i) or f"id{i}" for i in sorted(ids, key=key))
    out = []
    for mid, r in by_m.items():
        v = values(r)
        a = last.get(mid, (None, None))[1]
        unc = (a["jami"] - a["cov"]) if a else set()
        out.append({"user_id": mid, "name": names.get(mid, f"#{mid}"), "role": None, "model": None,
                    "values": {k: v[k] for k in ("c_sticks", "c_passed", "c_left", "c_fast", "c_pct", "c_y", "c_day", "c_in")}
                    | {k: v[k] for k in v if k.startswith("cp")},
                    "week": last[mid][0].isoformat() if mid in last else None,
                    "left_ids": label(unc), "fast_ids": label(unc & a["fast"]) if a else ""})
    return sorted(out, key=lambda x: x["name"])


async def records(db: AsyncSession, district_id: int, item_id: int, w, sub: str, now: datetime, limit: int) -> list[dict]:
    """MFY → «Соатлик» qatorlari (kun × texnika) yoki obyekt → kun holati va tashriflari."""
    if sub in KINDS:
        o = await db.get(GpsObject, item_id)
        if o is None or o.district_id != district_id:
            raise not_found("object")
        _, _, per_d = await _objects(db, district_id, w.d0, w.d1)
        out = []
        for d in sorted(per_d, reverse=True)[:limit]:
            s = next((x for x in per_d[d][sub].values() if x["id"] == item_id), None)
            if s is None:
                continue
            out.append({"id": d.isoformat(), "day": d.isoformat(), "status": s["holat"], "plan": ", ".join(s["reja"]),
                        "other": ", ".join(s["boshqa_texnika"]), "served": len(s["xizmat"]),
                        "visits": [{"unit": v["mashina"], "in": visits_view.hhmm(v["kirish"]), "out": visits_view.hhmm(v["chiqish"]),
                                    "dur_s": v["davom"]} for v in sorted(s["xizmat"], key=lambda v: v["kirish"] or 0)]})
        return out
    m = await db.get(Mahalla, item_id)
    if m is None or m.district_id != district_id:
        raise not_found("mahalla")
    days = sorted({r.day for r in (await db.execute(select(CoverageDay).where(
        CoverageDay.mahalla_id == item_id, CoverageDay.day >= w.d0, CoverageDay.day < w.d1))).scalars()}, reverse=True)[:limit]
    out = []
    for d in days:
        h = await coverage_view.hourly(db, district_id, d, now)
        g = next((x for x in h["groups"] if x["mahalla_id"] == item_id), None)
        if g is None:
            continue
        for i, v in enumerate(g["vehicles"] or [None]):
            out.append({"id": f"{d.isoformat()}-{i}", "day": d.isoformat(), "first": i == 0, "n": len(g["vehicles"]) or 1,
                        "vehicle": (v["plate"] + ("" if v["linked"] else "  (SmartGPS'да йўқ)")) if v else None,
                        "first_in": v["first_in"] if v else None, "c_y": g["yesterday"],
                        "cps": [c["pct"] if c else None for c in g["checkpoints"]], "same": [bool(c and c["same"]) for c in g["checkpoints"]],
                        "c_day": g["day"], "c_out": v["outside_s"] if v else None, "c_in": v["inside_s"] if v else None,
                        "total": g["total"], "final": h["final"]})
    return out


# ---------------------------------------------------------------- agent fayllari (zip)
async def agent_zip(db: AsyncSession, districts: list[tuple[int, str]], day: date, now: datetime) -> bytes:
    """Har tuman: «<Ой>-<туман> қамрови.xlsx», «… МСП қамрови.xlsx», konteyner ro'yxati bo'lsa «… Контейнерлар қамрови.xlsx»."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for did, name in districts:
            z.writestr(f"{OYLAR[day.month]}-{name} қамрови.xlsx", await coverage_view.export_month(db, did, name, day, now))
            kinds = {k for (k,) in (await db.execute(select(GpsObject.kind).where(GpsObject.district_id == did,
                                                                                  GpsObject.is_active.is_(True)).distinct())).all()}
            for kind in KINDS:
                if kind in kinds:
                    z.writestr(f"{OYLAR[day.month]}-{name} {visits_view.TITLE[kind][0]}.xlsx",
                               await visits_view.export_month(db, did, day, kind, now))
    return buf.getvalue()

