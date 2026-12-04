"""Statistika — «Ishchilar» mavzusi (S4, wireframe v3; qarorlar 2026-12-04).

- Xodimlar (faol): tasdiqlangan faol xodimlar (admin'dan tashqari), tumanga `district_id` yoki `user_districts` orqali bog'langan.
- Tizimga kirgan %: davrda kamida bir kun tizimda bo'lgan xodimlar (`user_logins` — login, 2FA, sessiya yangilanishi; 0037 dan).
- Haydovchi smenalari: davrda boshlangan smenalar; kech — ish kuni boshi (GPS sozlamasi `workday`) + 30 daqiqadan keyin boshlangan.
- Amallar: shartnoma tarixi, murojaat holatlari va Vaziyat paneli hodisalari (kim bajargani bo'yicha; Vaziyat — 90 kun saqlanadi).
- Davomat (HR) — HR roli ochilganda.
Pog'onalar: Viloyat → Tuman → Xodim → amallar."""
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.models import Contract, ContractEvent, Customer, Request, RequestEvent, Shift, SituationEvent, User, UserDistrict, UserLogin
from app.models.enums import Role
from app.services.gps import cov_settings

ROLES = ("manager", "legal", "accountant", "gps", "operator", "driver")
LATE_MIN = 30


async def _members(db: AsyncSession, scope: set[int] | None) -> dict[int, set[int]]:
    """{tuman: {xodim}} — faol, tasdiqlangan, admin emas."""
    users = {u.id: u for u in (await db.execute(select(User).where(User.is_active.is_(True), User.approval_status == "approved",
                                                                   User.role != Role.admin))).scalars()}
    out: dict[int, set[int]] = defaultdict(set)
    for u in users.values():
        if u.district_id is not None:
            out[u.district_id].add(u.id)
    for ud in (await db.execute(select(UserDistrict).where(UserDistrict.user_id.in_(users or {-1})))).scalars():
        out[ud.district_id].add(ud.user_id)
    return {d: ids for d, ids in out.items() if scope is None or d in scope}


async def _logins(db: AsyncSession, uids: set[int], w) -> list[UserLogin]:
    return list((await db.execute(select(UserLogin).where(UserLogin.user_id.in_(uids or {-1}), UserLogin.day >= w.d0,
                                                          UserLogin.day < w.d1))).scalars())


async def _late_limit(db: AsyncSession) -> tuple[int, int]:
    (h, m), _ = cov_settings.window((await cov_settings.get(db))["workday"])
    t = h * 60 + m + LATE_MIN
    return t // 60, t % 60


async def _shifts(db: AsyncSession, scope, since: datetime, until: datetime, h) -> list[tuple[Shift, bool]]:
    q = select(Shift).where(Shift.started_at >= since, Shift.started_at < until)
    if scope is not None:
        q = q.where(Shift.district_id.in_(scope))
    lh, lm = await _late_limit(db)
    out = []
    for s in (await db.execute(q)).scalars():
        loc = h.local(s.started_at)
        out.append((s, (loc.hour, loc.minute) > (lh, lm)))
    return out


async def _actions(db: AsyncSession, scope, since: datetime, until: datetime, actor: int | None = None) -> list[dict]:
    """[{district_id, actor_id, at, src, action, ref, ref_id}] — shartnoma, murojaat, Vaziyat hodisalari."""
    out = []
    q = (select(ContractEvent, Contract.number, Contract.customer_id, Customer.district_id).join(Contract, Contract.id == ContractEvent.contract_id)
         .join(Customer, Customer.id == Contract.customer_id)
         .where(ContractEvent.actor_id.is_not(None), ContractEvent.created_at >= since, ContractEvent.created_at < until))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    if actor is not None:
        q = q.where(ContractEvent.actor_id == actor)
    for e, num, cid, did in (await db.execute(q)).all():
        out.append({"district_id": did, "actor_id": e.actor_id, "at": e.created_at, "src": "contract", "action": e.action,
                    "ref": num or f"#{e.contract_id}", "ref_id": cid})
    q = (select(RequestEvent, Request.number, Request.customer_id, Request.district_id).join(Request, Request.id == RequestEvent.request_id)
         .where(RequestEvent.actor_id.is_not(None), RequestEvent.created_at >= since, RequestEvent.created_at < until))
    if scope is not None:
        q = q.where(Request.district_id.in_(scope))
    if actor is not None:
        q = q.where(RequestEvent.actor_id == actor)
    for e, num, cid, did in (await db.execute(q)).all():
        out.append({"district_id": did, "actor_id": e.actor_id, "at": e.created_at, "src": "request", "action": e.status.value,
                    "ref": num or f"#{e.request_id}", "ref_id": cid})
    q = select(SituationEvent).where(SituationEvent.actor_id.is_not(None), SituationEvent.district_id.is_not(None),
                                     SituationEvent.created_at >= since, SituationEvent.created_at < until)
    if scope is not None:
        q = q.where(SituationEvent.district_id.in_(scope))
    if actor is not None:
        q = q.where(SituationEvent.actor_id == actor)
    for e in (await db.execute(q)).scalars():
        out.append({"district_id": e.district_id, "actor_id": e.actor_id, "at": e.created_at, "src": "situation", "action": e.kind,
                    "ref": e.message[:160], "ref_id": e.ref_id if e.ref_type == "customer" else None})
    return out


async def _raw(db: AsyncSession, scope, w, h) -> dict:
    mem = await _members(db, scope)
    uids = set().union(*mem.values()) if mem else set()
    logs = await _logins(db, uids, w)
    sh = await _shifts(db, scope, w.since, w.until, h)
    acts = await _actions(db, scope, w.since, w.until)
    return {"mem": mem, "logs": logs, "shifts": sh, "acts": acts}


def _vals(r: dict, ids, h) -> dict:
    staff = set().union(*(r["mem"].get(i, set()) for i in ids)) if ids else set()
    seen = {x.user_id for x in r["logs"] if x.user_id in staff}
    sh = [(s, late) for s, late in r["shifts"] if s.district_id in ids]
    return {"staff": len(staff), "logged": h._pct(len(seen), len(staff)), "shifts": len(sh), "late": sum(1 for _, late in sh if late),
            "actions": sum(1 for a in r["acts"] if a["district_id"] in ids)}


async def topic(db: AsyncSession, scope, w, now, h) -> dict:
    p = w.prev()
    cur, prv = await _raw(db, scope, w, h), await _raw(db, scope, p, h)
    dist, regs = await h._units(db, scope)
    all_ids = {u.id for u in dist}
    a, b = _vals(cur, all_ids, h), _vals(prv, all_ids, h)
    kpis = [h._kpi("staff", a["staff"], None, "cnt"), h._kpi("logged", a["logged"], b["logged"], "pct"),
            h._kpi("shifts", a["shifts"], b["shifts"], "cnt"), h._kpi("late", a["late"], b["late"], "cnt", False),
            h._kpi("actions", a["actions"], b["actions"], "cnt")]
    # tizimga kirgan xodimlar — davr bo'laklari bo'yicha (bir bo'lakda xodim bir marta)
    staff = set().union(*(cur["mem"].get(i, set()) for i in all_ids)) if all_ids else set()

    def per_key(win, logs):
        acc: dict = defaultdict(set)
        for x in logs:
            if x.user_id in staff:
                acc[h._key(win, x.day)].add(x.user_id)
        return {k: len(v) for k, v in acc.items()}
    series = h._series(w, per_key(w, cur["logs"]), per_key(p, prv["logs"]))
    # 8 haftalik trend — amallar
    tw = type(w)(w.d1 - timedelta(days=56), w.d1)
    trend: dict[int, list[int]] = defaultdict(lambda: [0] * 8)
    for x in await _actions(db, scope, tw.since, tw.until):
        if (i := h._week_idx(w.d1, h.local(x["at"]).date())) is not None:
            trend[x["district_id"]][i] += 1
    users = await h._users(db, staff)

    def roles(ids):
        cnt = defaultdict(int)
        for uid in set().union(*(cur["mem"].get(i, set()) for i in ids)) if ids else set():
            if uid in users:
                cnt[users[uid].role.value] += 1
        return [cnt[r] for r in ROLES]
    rows = [h._urow(u, {"values": _vals(cur, u.ids, h), "trend": h._tsum(trend, u.ids)}) for u in dist]
    return {"kpis": kpis, "series": series, "roles": list(ROLES),
            "charts": {"roles": [{"name": u.name, "parts": roles(u.ids)} for u in dist]},
            "districts": rows, "regions": [h._urow(u, {"values": _vals(cur, u.ids, h), "trend": h._tsum(trend, u.ids)}, True) for u in regs]}


async def staff(db: AsyncSession, district_id: int, w, h) -> list[dict]:
    """Tuman → xodimlar: rol, kirgan kunlar, amallar, smenalar (kech), oxirgi kirish."""
    r = await _raw(db, {district_id}, w, h)
    ids = r["mem"].get(district_id, set())
    acts = [a for a in r["acts"] if a["actor_id"] is not None]
    ids |= {a["actor_id"] for a in acts}
    users = await h._users(db, ids)
    last = {uid: at for uid, at in (await db.execute(select(UserLogin.user_id, UserLogin.last_at).where(
        UserLogin.user_id.in_(ids or {-1})).order_by(UserLogin.last_at))).all()}
    days = defaultdict(int)
    for x in r["logs"]:
        days[x.user_id] += 1
    out = []
    for uid in ids:
        u = users.get(uid)
        if u is None or u.role == Role.admin:
            continue
        sh = [late for s, late in r["shifts"] if s.driver_id == uid]
        out.append({"user_id": uid, "name": u.full_name, "role": u.role.value,
                    "values": {"days": days.get(uid, 0), "actions": sum(1 for a in acts if a["actor_id"] == uid),
                               "shifts": len(sh), "late": sum(sh)},
                    "last": last[uid].isoformat(timespec="seconds") if uid in last else None})
    return sorted(out, key=lambda x: (-x["values"]["actions"] - x["values"]["days"], x["name"]))


async def records(db: AsyncSession, district_id: int, staff_id: int, w, h, limit: int) -> list[dict]:
    """Xodim → amallar (eng yangisi birinchi) va smenalari."""
    u = await db.get(User, staff_id)
    if u is None:
        raise not_found("user")
    rows = await _actions(db, {district_id}, w.since, w.until, staff_id)
    for s, late in await _shifts(db, {district_id}, w.since, w.until, h):
        if s.driver_id == staff_id:
            rows.append({"district_id": s.district_id, "actor_id": staff_id, "at": s.started_at, "src": "shift",
                         "action": "late" if late else "started", "ref": None, "ref_id": None})
    rows.sort(key=lambda x: x["at"], reverse=True)
    return [{"id": f"{x['src']}-{i}", "at": x["at"].isoformat(timespec="seconds"), "src": x["src"], "action": x["action"],
             "ref": x["ref"], "customer_id": x["ref_id"]} for i, x in enumerate(rows[:limit])]
