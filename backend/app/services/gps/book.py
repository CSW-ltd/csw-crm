"""W1: GPS «kitob» — Respublika / viloyat matritsasi (wireframe 1-ekran). Admin › Statistika › Qamrov va dispatch'da bitta ko'rinish.

Faqat agent Excel'laridagi ko'rsatkichlar (stats_cov / stats_tex bilan bitta manba — o'ylab topilgan ko'rsatkich yo'q):
- MFY: Қамров даражаси % (haftalik «Жами»), Кунлик қамров % («Соатлик» «Жами (туман)»), Ўтилмаган тайоқча;
- МСП / konteyner: Бажарилиш % (kun varag'i infografikasi);
- Texnika: Ишлаган / Ишламаган техника (kuniga o'rtacha) — «chiqdi / jami», turib qolgan mashinalar.
Doira: admin — hammasi, manager — o'z tumanlari, GPS xodimi — district_id + user_districts."""
import json
import sys
from datetime import date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid
from app.db.base import utcnow
from app.models import User
from app.models.enums import Role

# (kalit, birlik, ko'payishi yaxshimi) — matritsa ustunlari tartibida; fleet = went_avg + idle_avg («jami» texnika)
COLS = (("c_pct", "pct", True), ("c_day", "pct", True), ("c_left", "cnt", False), ("msp_pct", "pct", True), ("kon_pct", "pct", True),
        ("went_avg", "n1", True), ("fleet", "n1", True), ("stuck", "cnt", False))
COV_KEYS = ("c_pct", "c_day", "c_left", "msp_pct", "kon_pct")
TEX_KEYS = ("went_avg", "stuck", "km", "poligon", "nogps")  # km / poligon / nogps — Texnika paneli tumanlar ro'yxati uchun (KPI ustuni emas)
ROLES = (Role.admin, Role.manager, Role.gps)
PREF = "matrix"


def check(user: User) -> None:
    if user.role not in ROLES:
        raise forbidden("Qamrov matritsasi sizga ochiq emas")


def _pick(cov: dict | None, tex: dict | None) -> dict:
    cov, tex = cov or {}, tex or {}
    out = {k: cov.get(k) for k in COV_KEYS} | {k: tex.get(k) for k in TEX_KEYS}
    w, i = tex.get("went_avg"), tex.get("idle_avg")
    out["fleet"] = None if w is None and i is None else round((w or 0) + (i or 0), 1)
    return out


def pinned(user: User) -> list[str]:
    from app.services.stats_topics import COV_KPIS, _prefs
    v = _prefs(user).get(COV_KPIS)
    keys = v.get(PREF) if isinstance(v, dict) else None
    allowed = {k for k, _, _ in COLS}
    return [k for k in keys if k in allowed] if isinstance(keys, list) else []


async def matrix(db: AsyncSession, user: User, period: str, d_from: date | None = None, d_to: date | None = None,
                 district_id: int | None = None, now: datetime | None = None) -> dict:
    from app.services import stats_cov, stats_tex
    from app.services import stats_topics as st
    check(user)
    now = now or utcnow()
    w = st.window(period, d_from, d_to, now)
    scope = st._scope(user, district_id)
    h = sys.modules[st.__name__]
    cov = await stats_cov.topic(db, scope, w, now, h)
    tex = await stats_tex.topic(db, scope, w, now, h)
    td = {r["district_id"]: r for r in tex["districts"]}
    tr = {r["region_id"]: r for r in tex["regions"]}

    def row(c: dict, t: dict | None, head: dict) -> dict:
        return head | {"values": _pick(c["values"], (t or {}).get("values")), "prev": _pick(c.get("prev"), (t or {}).get("prev")),
                       "trend": c["trend"]}
    districts = [row(c, td.get(c["district_id"]), {"district_id": c["district_id"], "region_id": c.get("region_id"), "name": c["name"]})
                 for c in cov["districts"]]
    regions = [row(c, tr.get(c["region_id"]), {"region_id": c["region_id"], "name": c["name"], "districts": c["districts"]})
               for c in cov["regions"]]
    ck = {k["key"]: k for k in cov["kpis"]}
    tk = {k["key"]: k for k in tex["kpis"]}
    cur = _pick({k: v["value"] for k, v in ck.items()}, {k: v["value"] for k, v in tk.items()})
    prv = _pick({k: v["prev"] for k, v in ck.items()}, {k: v["prev"] for k, v in tk.items()})
    kpis = [{"key": k, "value": cur[k], "prev": prv[k], "unit": u, "good_up": up} for k, u, up in COLS]
    return {"period": period, "from": w.d0.isoformat(), "to": (w.d1 - timedelta(days=1)).isoformat(),
            "prev_from": w.prev().d0.isoformat(), "prev_to": (w.prev().d1 - timedelta(days=1)).isoformat(),
            "cols": [{"key": k, "unit": u, "good_up": up} for k, u, up in COLS], "kpis": kpis, "pinned": pinned(user),
            "series": cov["series"], "charts": {"obj": cov["charts"]["obj"]}, "districts": districts, "regions": regions}


async def set_pinned(db: AsyncSession, user: User, keys: list[str]) -> list[str]:
    from app.services.stats_topics import COV_KPI_MAX, COV_KPIS, _prefs
    check(user)
    allowed = {k for k, _, _ in COLS}
    if len(keys) > COV_KPI_MAX or len(set(keys)) != len(keys) or any(k not in allowed for k in keys):
        raise invalid("bad_kpi", "Noma'lum, takroriy yoki ko'p KPI")
    p = _prefs(user)
    ck = p.get(COV_KPIS) if isinstance(p.get(COV_KPIS), dict) else {}
    p[COV_KPIS] = ck | {PREF: keys}
    user.prefs = json.dumps(p)
    await db.commit()
    return keys


async def agent_zip(db: AsyncSession, user: User, period: str, d_from: date | None = None, d_to: date | None = None,
                    district_id: int | None = None, now: datetime | None = None) -> tuple[bytes, date]:
    """Agent fayllari zip'i (MFY, МСП, konteyner) — doiradagi tumanlar; GPS xodimiga ham (o'z tumanlari)."""
    from app.services import stats_cov
    from app.services import stats_topics as st
    check(user)
    now = now or utcnow()
    w = st.window(period, d_from, d_to, now)
    dist, regs = await st._units(db, st._scope(user, district_id))
    order = {r.id: i for i, r in enumerate(regs)}
    ds = sorted(dist, key=lambda u: (order.get(u.region_id, 0), u.name))
    day = w.d1 - timedelta(days=1)
    return await stats_cov.agent_zip(db, [(u.id, u.name) for u in ds], day, now), day


# ---------------------------------------------------------------- W2: tuman «kitobi»
def check_district(user: User, district_id: int) -> None:
    from app.services import access
    check(user)
    access.check_scope(user, district_id)


async def agent_mfy(db: AsyncSession, user: User, district_id: int, month: str | None, sheet: str | None) -> dict:
    """MFY qamrovi — agent varaqlari (haftalik / «Соатлик»); Statistika bilan bitta manba (stats_topics.agent_mfy_data)."""
    from app.services import stats_topics as st
    check_district(user, district_id)
    return await st.agent_mfy_data(db, district_id, month, sheet)


async def mahalla(db: AsyncSession, user: User, district_id: int, mahalla_id: int, day: date) -> dict:
    """O'ng panel: mahalla — biriktirilgan mashinalar, tayoqchalar holati, 14 kunlik qamrov %."""
    from app.services.gps import coverage_view as cv
    check_district(user, district_id)
    return await cv.mahalla_detail(db, district_id, mahalla_id, day, hist_days=14)  # chegara va tayoqchalar — «Xaritada» dialogi uchun


async def objects(db: AsyncSession, user: User, district_id: int, kind: str, period: str, d_from: date | None = None,
                  d_to: date | None = None, now: datetime | None = None) -> dict:
    """МСП / konteyner: obyekt × kun (agent kun varag'i holatlari: bordi / boshqa / bormadi / qoshimcha / yoq) — stats_cov._objects
    bilan bitta manba (matritsadagi «bajarilish %» shu holatlardan). Katakda — o'sha kungi xizmat tashriflari."""
    from app.services import stats_cov
    from app.services import stats_topics as st
    from app.services.gps.visits_view import hhmm
    check_district(user, district_id)
    if kind not in ("msp", "kon"):
        raise invalid("bad_kind", "Tur: msp | kon")
    now = now or utcnow()
    w = st.window(period, d_from, d_to, now)
    days = [w.d0 + timedelta(days=i) for i in range(w.days)]
    _, _, per_d = await stats_cov._objects(db, district_id, w.d0, w.d1)
    rows: dict[str, dict] = {}
    for i, d in enumerate(days):
        for name, s in (per_d.get(d, {}).get(kind) or {}).items():
            r = rows.setdefault(name, {"id": s["id"], "name": name, "mahalla": s["mahalla"], "plan_units": [], "cells": [None] * len(days),
                                       "plan": 0, "done": 0, "other": 0, "missed": 0, "extra": 0})
            for p in s["reja"]:
                if p not in r["plan_units"]:
                    r["plan_units"].append(p)
            r["cells"][i] = {"s": s["holat"], "v": [{"unit": v["mashina"], "in": hhmm(v["kirish"]), "out": hhmm(v["chiqish"]), "dur_s": v["davom"]}
                                                    for v in sorted(s["xizmat"], key=lambda v: v["kirish"] or 0)],
                             "plan": s["reja"], "other": s["boshqa_texnika"]}
            r["plan"] += bool(s["reja"])
            r["done"] += s["holat"] == "bordi"
            r["other"] += s["holat"] == "boshqa"
            r["missed"] += s["holat"] == "bormadi"
            r["extra"] += s["holat"] == "qoshimcha"
    pct = lambda a, b: round(100 * a / b, 1) if b else None  # noqa: E731
    out_rows = sorted(rows.values(), key=lambda r: r["name"])
    for r in out_rows:
        r["pct"] = pct(r["done"], r["plan"])
    day_tot = []
    for i, d in enumerate(days):
        cs = [r["cells"][i] for r in out_rows if r["cells"][i]]
        pl = sum(1 for c in cs if c["plan"])
        day_tot.append({"plan": pl, "done": sum(1 for c in cs if c["s"] == "bordi"), "pct": pct(sum(1 for c in cs if c["s"] == "bordi"), pl),
                        "computed": d in per_d})
    tot = {k: sum(r[k] for r in out_rows) for k in ("plan", "done", "other", "missed", "extra")}
    tot["pct"] = pct(tot["done"], tot["plan"])
    from app.services.gps.coverage_view import HAFTA
    return {"district_id": district_id, "kind": kind, "from": w.d0.isoformat(), "to": (w.d1 - timedelta(days=1)).isoformat(),
            "days": [{"date": d.isoformat(), "wd": HAFTA[d.weekday()]} for d in days], "rows": out_rows, "day_total": day_tot, "total": tot}


async def _tex_state(db: AsyncSession, user: User, district_id: int, vids: list[int], rows: list, end: date) -> tuple[dict, dict, dict]:
    """«Жами» qatorlari holati: (ko'chirilgan {mashina: {to, day} | None — davrda bu yerda bo'lmagan}, turib qolgan, joyi).
    Turib qolish — davrning oxirgi hisoblangan kuniga nisbatan."""
    from sqlalchemy import select

    from app.models import District, Vehicle, VehicleTransfer
    from app.services.gps import idle_view, transfers
    from app.services.gps.texnika_view import idle_since
    vs = list((await db.execute(select(Vehicle).where(Vehicle.id.in_(vids or [-1])))).scalars())
    where = await transfers.district_on(db, vs, end)
    had = {r.vehicle_id for r in rows}
    gone = [v.id for v in vs if where[v.id] != district_id]
    names = dict((await db.execute(select(District.id, District.name))).all()) if gone else {}
    left = {t.vehicle_id: t.day for t in (await db.execute(select(VehicleTransfer).where(
        VehicleTransfer.vehicle_id.in_(gone or [-1]), VehicleTransfer.from_district_id == district_id, VehicleTransfer.day <= end)
        .order_by(VehicleTransfer.day, VehicleTransfer.id))).scalars()}
    moved = {i: {"to": names.get(where[i]), "day": left[i].isoformat() if i in left else None} if i in had else None for i in gone}
    last = max((r.day for r in rows), default=end)
    went = {r.vehicle_id for r in rows if r.day == last and r.went}
    still = [v for v in vs if v.id not in moved and v.id not in went and (rows or v.no_gps)]  # hisobsiz tumanda — faqat GPS'siz
    idles = {i: {"since": s.isoformat() if s else None, "days": (last - s).days + 1 if s else None, "unknown": u, "manual": m}
             for i, (s, u, m) in (await idle_since(db, [v.id for v in still], last)).items()}
    return moved, idles, await idle_view.places(db, still, last, user)


async def tex(db: AsyncSession, user: User, district_id: int, period: str, d_from: date | None = None, d_to: date | None = None,
              now: datetime | None = None) -> dict:
    """Texnika: mashina × kun (katakda — kunlik km, «turib» N kun yoki «GPS yo'q»), qator — agent «Жами» ustunlari (stats_tex.vehicles),
    kartalar — stats_tex._block (W1 matritsasi bilan bitta manba)."""
    from collections import defaultdict
    from app.services import schedule, stats_tex
    from app.services import stats_topics as st
    from app.services.gps.coverage_view import HAFTA
    from app.services.gps.texnika_view import idle_since
    check_district(user, district_id)
    now = now or utcnow()
    w = st.window(period, d_from, d_to, now)
    days = [w.d0 + timedelta(days=i) for i in range(w.days)]
    fleet = await stats_tex._fleet(db, {district_id})
    rows = await stats_tex._rows(db, {district_id}, w.d0, w.d1)
    kpi = await stats_tex._block(db, rows, {district_id: len(fleet)})
    vals = {v["user_id"]: v for v in await stats_tex.vehicles(db, district_id, w)}
    by: dict[tuple[int, date], object] = {(r.vehicle_id, r.day): r for r in rows}
    idle: dict[date, dict] = {}
    for d in days:
        ids = [r.vehicle_id for r in rows if r.day == d and not r.went and r.has_gps]
        if ids:
            idle[d] = await idle_since(db, ids, d)
    out, day_km, day_went = [], [0.0] * len(days), [0] * len(days)
    moved, idles, place = await _tex_state(db, user, district_id, list(vals), rows, min(days[-1], schedule.today()))
    for vid, v in vals.items():
        if moved.get(vid, 0) is None:  # keyinroq kelgan mashina — bu davrda shu tumanda bo'lmagan
            continue
        cells = []
        for i, d in enumerate(days):
            r = by.get((vid, d))
            if r is None:
                cells.append(None)
            elif not r.has_gps:
                cells.append({"s": "nogps"})
            elif r.went:
                km = round(stats_tex._vals(r).get("probeg") or 0, 1)
                day_km[i] += km
                day_went[i] += 1
                cells.append({"s": "go", "km": km})
            else:
                since = (idle.get(d, {}).get(vid) or (None,))[0]
                cells.append({"s": "idle", "days": (d - since).days + 1 if since else None})
        it = idles.get(vid)
        out.append({"vehicle_id": vid, "plate": v["name"], "model": v["model"], "cells": cells, "moved": moved.get(vid), "idle": it, "place": place.get(vid),
                    "values": v["values"] | {"stuck": None if vid in moved or not (rows or it) else it["days"] if it else 0}})
    computed, final = defaultdict(bool), defaultdict(lambda: True)
    for r in rows:
        computed[r.day] = True
        final[r.day] = final[r.day] and bool(r.final)
    return {"district_id": district_id, "from": w.d0.isoformat(), "to": (w.d1 - timedelta(days=1)).isoformat(), "fleet": len(fleet),
            "days": [{"date": d.isoformat(), "wd": HAFTA[d.weekday()]} for d in days], "rows": out, "kpi": kpi,
            "day_total": [{"km": round(day_km[i], 1), "went": day_went[i], "computed": computed[d], "final": computed[d] and final[d]}
                          for i, d in enumerate(days)]}


async def tex_last_day(db: AsyncSession, user: User, district_id: int | None = None) -> dict:
    """Texnika hisoblangan oxirgi kun (dispatch «Texnika» — boshlang'ich oy): tuman yoki xodim doirasidagi barcha tumanlar."""
    from sqlalchemy import func, select

    from app.models import VehicleDay
    from app.services import access
    q = select(func.max(VehicleDay.day))
    if district_id is not None:
        check_district(user, district_id)
        q = q.where(VehicleDay.district_id == district_id)
    else:
        check(user)
        ids = access.scope(user)
        if ids is not None:
            q = q.where(VehicleDay.district_id.in_(ids or [-1]))
    last = (await db.execute(q)).scalar()
    return {"day": last.isoformat() if last else None}


async def tex_day(db: AsyncSession, user: User, district_id: int, vehicle_id: int, day: date) -> dict:
    """O'ng panel: mashinaning bir kuni — agentning kunlik varag'i (A–AD, texnika_view.report) va smena chizig'i."""
    from app.core.errors import not_found
    from app.services.gps import texnika_view
    check_district(user, district_id)
    rep = await texnika_view.report(db, district_id, day, user, places=True)
    row = next((r for r in rep["rows"] if r["vehicle_id"] == vehicle_id), None)
    if row is None:
        raise not_found("vehicle")
    row.pop("shift_ts", None)
    segs = next((x["segs"] for x in rep["timeline"] if x["vehicle_id"] == vehicle_id), [])
    return {"day": day.isoformat(), "row": row, "segs": segs, "final": rep["final"]}


async def groups(db: AsyncSession, user: User, district_id: int, kind: str, period: str, d_from: date | None = None,
                 d_to: date | None = None, now: datetime | None = None) -> dict:
    """«Гуруҳлар текшируви» (agent varag'i, visits_view.check_rows) + davr: har guruh obyektlaridan kunlar bo'yicha borilganlar."""
    from app.services import stats_cov
    from app.services import stats_topics as st
    from app.services.gps import visits_view
    from app.services.gps.coverage_view import HAFTA
    check_district(user, district_id)
    if kind not in ("msp", "kon"):
        raise invalid("bad_kind", "Tur: msp | kon")
    now = now or utcnow()
    w = st.window(period, d_from, d_to, now)
    days = [w.d0 + timedelta(days=i) for i in range(w.days)]
    ctx = await visits_view._ctx(db, district_id)
    _, _, per_d = await stats_cov._objects(db, district_id, w.d0, w.d1)
    ok = ("bordi", "qoshimcha")

    def row(name: str, source: str, mem: list[str]) -> dict:
        cells = []
        for d in days:
            sd = (per_d.get(d) or {}).get(kind)
            cells.append(None if sd is None else sum(1 for n in mem if (sd.get(n) or {}).get("holat") in ok))
        seen = {n for d in days for n in mem if ((per_d.get(d) or {}).get(kind) or {}).get(n, {}).get("holat") in ok}
        return {"group": name, "source": source, "total": len(mem), "members": sorted(mem), "cells": cells, "visited": len(seen),
                "missed": sorted(set(mem) - seen)}
    out = [row(g, "SmartGPS", mem) for g, mem in sorted(ctx["groups"][kind].items())]
    lone = sorted(n for n, z in ctx[kind].items() if not z["guruh"])
    if lone:
        out.append(row("Гуруҳсиз", "Рўйхат шаблони", lone))
    return {"district_id": district_id, "kind": kind, "gps_ok": ctx["gps_ok"], "from": w.d0.isoformat(),
            "to": (w.d1 - timedelta(days=1)).isoformat(), "days": [{"date": d.isoformat(), "wd": HAFTA[d.weekday()]} for d in days],
            "rows": out}


# ---------------------------------------------------------------- Qamrov KPI (joriy hafta, davrdan mustaqil)
async def week_kpi(db: AsyncSession, user: User, district_id: int | None = None, region_id: int | None = None) -> dict:
    """Doiradagi tumanlar: har tuman qiymatlari va jami (services/gps/week_kpi)."""
    from app.services import stats_topics as st
    from app.services.gps import week_kpi as wk
    check(user)
    scope = st._scope(user, district_id)
    ds = [d for d in await st._districts(db, scope) if region_id is None or district_id is not None or d.region_id == region_id]
    d0, d1 = wk.window()
    rows = [{"district_id": d.id, "name": d.name} | await wk.summary(db, d.id, d0, d1) for d in ds]
    return {"from": d0.isoformat(), "to": d1.isoformat(), "total": wk.total(rows), "districts": rows}


async def week_kpi_detail(db: AsyncSession, user: User, kpi: str, district_id: int) -> dict:
    from app.services import stats_topics as st
    from app.services.gps import week_kpi as wk
    check(user)
    st._scope(user, district_id)
    d0, d1 = wk.window()
    return {"kpi": kpi, "from": d0.isoformat(), "to": d1.isoformat(), "rows": await wk.detail(db, district_id, kpi, d0, d1)}
