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
