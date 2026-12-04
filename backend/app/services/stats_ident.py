"""Statistika — «Abonentlar identifikatsiyasi» mavzusi (S4, wireframe v3; qarorlar 2026-12-04).

Abonent — imzolangan yoki tasdiqlangan shartnomasi bor korxona.
- Joylashuv (faqat GPS tasdiqlaydi): tasdiqlangan % (hozirgi holat), kutilmoqda (nuqta bor, tasdiqlanmagan), joylashuvsiz;
  davrda tasdiqlangan (`location_confirmed_at`) va o'zgartirilgan (Vaziyat `location_changed`).
- Platforma ID (hozircha faqat kiritilgan / kiritilmagan — tasdiqlash jarayoni aniqlanganda qo'shiladi): imzolangan / tasdiqlangan
  shartnomalarda kiritilgani %, ID'siz shartnomalar.
- Billing identifikatsiyasi — jarayon aniqlanganda.
Pog'onalar: Viloyat → Tuman → Xodim (tasdiqladi, o'zgartirdi, Platforma ID bilan tuzdi) → korxonalar."""
from collections import defaultdict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.models import Contract, Customer, SituationEvent, User
from app.models.enums import LocationStatus

LIVE = ("signed", "approved")


async def _base(db: AsyncSession, scope) -> tuple[dict[int, Customer], list[Contract]]:
    q = select(Contract, Customer).join(Customer, Customer.id == Contract.customer_id).where(Contract.status.in_(LIVE))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    custs, ctrs = {}, []
    for ct, c in (await db.execute(q)).all():
        custs[c.id] = c
        ctrs.append(ct)
    return custs, ctrs


async def _changed(db: AsyncSession, scope, since, until) -> list[SituationEvent]:
    q = select(SituationEvent).where(SituationEvent.kind == "location_changed", SituationEvent.created_at >= since,
                                     SituationEvent.created_at < until)
    if scope is not None:
        q = q.where(SituationEvent.district_id.in_(scope))
    return list((await db.execute(q)).scalars())


def _in(dt, w) -> bool:
    return dt is not None and w.since <= dt < w.until


def _vals(custs: dict, ctrs: list, changed: list, ids, w, h) -> dict:
    cs = [c for c in custs.values() if c.district_id in ids]
    cid = {c.id for c in cs}
    ct = [x for x in ctrs if x.customer_id in cid]
    conf = sum(1 for c in cs if c.location_status == LocationStatus.confirmed)
    pid = sum(1 for x in ct if (x.platform_id or "").strip())
    return {"abon": len(cs), "loc_pct": h._pct(conf, len(cs)),
            "loc_pending": sum(1 for c in cs if c.location_status == LocationStatus.pending),
            "loc_none": sum(1 for c in cs if c.location_status == LocationStatus.none),
            "loc_confirmed": sum(1 for c in cs if _in(c.location_confirmed_at, w)),
            "loc_changed": sum(1 for e in changed if e.district_id in ids),
            "contracts": len(ct), "pid_pct": h._pct(pid, len(ct)), "pid_missing": len(ct) - pid}


async def topic(db: AsyncSession, scope, w, now, h) -> dict:
    p = w.prev()
    custs, ctrs = await _base(db, scope)
    ch, chp = await _changed(db, scope, w.since, w.until), await _changed(db, scope, p.since, p.until)
    dist, regs = await h._units(db, scope)
    all_ids = {u.id for u in dist}
    a, b = _vals(custs, ctrs, ch, all_ids, w, h), _vals(custs, ctrs, chp, all_ids, p, h)
    snap = {"abon", "contracts", "loc_pct", "loc_pending", "loc_none", "pid_pct", "pid_missing"}  # hozirgi holat — oldingi davr yo'q
    keys = [("loc_pct", "pct", True), ("loc_pending", "cnt", False), ("loc_none", "cnt", False), ("loc_confirmed", "cnt", True),
            ("loc_changed", "cnt", False), ("pid_pct", "pct", True), ("pid_missing", "cnt", False), ("abon", "cnt", True)]
    kpis = [h._kpi(k, a[k], None if k in snap else b[k], u, up) for k, u, up in keys]

    def per_key(win):
        acc: dict = defaultdict(int)
        for c in custs.values():
            if c.district_id in all_ids and _in(c.location_confirmed_at, win):
                acc[h._key(win, c.location_confirmed_at)] += 1
        return acc
    series = h._series(w, per_key(w), per_key(p))
    trend: dict[int, list[int]] = defaultdict(lambda: [0] * 8)
    for c in custs.values():
        if c.location_confirmed_at and (i := h._week_idx(w.d1, h.local(c.location_confirmed_at).date())) is not None:
            trend[c.district_id][i] += 1

    def row(u, region=False):
        return h._urow(u, {"values": _vals(custs, ctrs, ch, u.ids, w, h), "trend": h._tsum(trend, u.ids)}, region)
    rows = [row(u) for u in dist]
    return {"kpis": kpis, "series": series,
            "charts": {"loc": [{"name": r["name"], "parts": [r["values"]["abon"] - r["values"]["loc_pending"] - r["values"]["loc_none"],
                                                             r["values"]["loc_pending"], r["values"]["loc_none"]]} for r in rows],
                       "pid": [{"name": r["name"], "parts": [r["values"]["contracts"] - r["values"]["pid_missing"], r["values"]["pid_missing"]]}
                               for r in rows]},
            "districts": rows, "regions": [row(u, True) for u in regs]}


async def staff(db: AsyncSession, district_id: int, w, h) -> list[dict]:
    """Tuman → xodimlar: joylashuvni tasdiqladi / o'zgartirdi (GPS), Platforma ID bilan shartnoma tuzdi (davrda)."""
    custs, ctrs = await _base(db, {district_id})
    st: dict[int, dict] = defaultdict(lambda: {"confirmed": 0, "changed": 0, "pid": 0})
    for c in custs.values():
        if c.location_confirmed_by_id and _in(c.location_confirmed_at, w):
            st[c.location_confirmed_by_id]["confirmed"] += 1
    for e in await _changed(db, {district_id}, w.since, w.until):
        if e.actor_id:
            st[e.actor_id]["changed"] += 1
    for x in ctrs:
        if x.created_by_id and (x.platform_id or "").strip() and _in(x.created_at, w):
            st[x.created_by_id]["pid"] += 1
    gps = {u.id for u in (await db.execute(select(User).where(User.district_id == district_id, User.role == "gps",
                                                              User.is_active.is_(True)))).scalars()}
    for uid in gps:
        st[uid]  # noqa: B018 — tuman GPS xodimi nol bilan ham ko'rinadi
    users = await h._users(db, set(st))
    out = [{"user_id": uid, "name": users[uid].full_name if uid in users else f"#{uid}", "role": users[uid].role.value if uid in users else None,
            "values": v} for uid, v in st.items()]
    return sorted(out, key=lambda x: (-sum(x["values"].values()), x["name"]))


async def records(db: AsyncSession, district_id: int, staff_id: int, w, h, limit: int) -> list[dict]:
    """Xodim → korxonalar: tasdiqlagani, o'zgartirgani, Platforma ID bilan tuzgani — shartnoma, joylashuv holati, Platforma ID."""
    if await db.get(User, staff_id) is None:
        raise not_found("user")
    custs, ctrs = await _base(db, {district_id})
    last: dict[int, Contract] = {}
    for x in sorted(ctrs, key=lambda x: x.id):
        last[x.customer_id] = x
    out = []

    def rec(c: Customer, ct: Contract | None, act: str, at):
        out.append({"id": f"{act}-{c.id}-{ct.id if ct else 0}", "customer_id": c.id, "customer": c.name, "number": ct.number if ct else None,
                    "loc": c.location_status.value, "platform_id": (ct.platform_id or None) if ct else None, "as": act,
                    "at": at.isoformat(timespec="seconds") if at else None})
    for c in custs.values():
        if c.location_confirmed_by_id == staff_id and _in(c.location_confirmed_at, w):
            rec(c, last.get(c.id), "confirmed", c.location_confirmed_at)
    for e in await _changed(db, {district_id}, w.since, w.until):
        if e.actor_id == staff_id and e.ref_id in custs:
            rec(custs[e.ref_id], last.get(e.ref_id), "changed", e.created_at)
    for x in ctrs:
        if x.created_by_id == staff_id and (x.platform_id or "").strip() and _in(x.created_at, w):
            rec(custs[x.customer_id], x, "pid", x.created_at)
    out.sort(key=lambda r: r["at"] or "", reverse=True)
    return out[:limit]

