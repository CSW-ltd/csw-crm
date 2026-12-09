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
TEX_KEYS = ("went_avg", "stuck")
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
    d = await cv.mahalla_detail(db, district_id, mahalla_id, day, hist_days=14)
    d.pop("boundary", None)
    for s in d["sticks"]:
        s.pop("coords", None)
    return d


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
