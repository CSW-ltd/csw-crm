"""Statistika S5 — «Xodimlar bo'yicha ko'rish» (wireframe v2, qaror 2026-12-07): har rol ko'rsatkichlari o'sha rol yuritadigan ma'lumotdan.

Har rol — «faktlar» ro'yxati: {district_id, user_id, m (ko'rsatkich), at, ref, customer_id, customer, v (son/summa)}; Tuman → Xodim → Yozuv
shu faktlardan quriladi. Ko'rsatkich faktga uni bajargan xodim roli bo'yicha yoziladi.
- r_gps (Dispatch): murojaat biriktirdi, varaqa chop etdi, biriktirganlaridan 72 soatda yopilgani, ogohlantirishga «Ko'rdim», ish jadvali
  to'ldirilgan kunlar, joylashuv tasdiqladi.
- r_legal: shartnoma tuzdi (yaratdi / mavjudini kiritdi), tuzganlaridan tasdiqlandi / qaytarildi, tasdiqqacha o'rtacha kun, izoh bilan o'chirdi.
- r_operator (Call-center): qabul qildi, takroriy, 72 soatdan oshgan, bajarildi, yangi korxona murojaati.
- r_accountant: to'lov kiritdi (qo'lda / ko'chirma importi), summa, shartnoma tasdiqladi, Platforma ID bilan, qaytardi.
  («Bog'lanmagan to'lovlar» — bazada yo'q: har to'lov korxonaga bog'langan.)
- r_all (Umumiy): har rolning asosiy ko'rsatkichi va tizimga kirganlar (Ishchilar mavzusidan).
- r_billing, r_hr — rollar ochilganda («tez orada»)."""
from collections import defaultdict
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.models import (Appeal, Contract, ContractEvent, Customer, GpsAlert, OrderForm, Payment, Request, RequestEvent, User,
                        WorkSchedule)
from app.models.enums import DONE_STATUSES, RequestStatus, Role

VIEWS = ("r_all", "r_gps", "r_legal", "r_operator", "r_accountant", "r_billing", "r_hr")
READY = frozenset({"r_all", "r_gps", "r_legal", "r_operator", "r_accountant"})
ROLE = {"r_gps": Role.gps, "r_legal": Role.legal, "r_operator": Role.operator, "r_accountant": Role.accountant}
# ustunlar: (kalit, birlik, ko'payishi yaxshimi); birinchisi — asosiy (seriya va trend)
COLS: dict[str, list[tuple[str, str, bool]]] = {
    "r_gps": [("g_assigned", "cnt", True), ("g_printed", "cnt", True), ("g_closed72", "pct", True), ("g_acked", "cnt", True),
              ("g_sched_days", "cnt", True), ("g_loc", "cnt", True)],
    "r_legal": [("l_created", "cnt", True), ("l_review", "cnt", True), ("l_sent", "cnt", True), ("l_approved", "cnt", True),
                ("l_returned", "cnt", False), ("l_paper", "cnt", False), ("l_days", "day", False), ("l_deleted", "cnt", False)],
    "r_operator": [("o_received", "cnt", True), ("o_repeat", "cnt", False), ("o_overdue", "cnt", False), ("o_done", "cnt", True),
                   ("o_new_company", "cnt", True)],
    "r_accountant": [("a_payments", "cnt", True), ("a_imported", "cnt", True), ("a_sum", "som", True), ("a_review_ok", "cnt", True),
                     ("a_review_ret", "cnt", False), ("a_review_hours", "h", False), ("a_approved", "cnt", True), ("a_pid", "cnt", True),
                     ("a_returned", "cnt", False)],
    "r_all": [("staff", "cnt", True), ("logged", "pct", True), ("g_assigned", "cnt", True), ("l_created", "cnt", True),
              ("o_received", "cnt", True), ("a_payments", "cnt", True)],
}


AVG = ("l_days", "a_review_hours")


def _f(did, uid, m, at, ref=None, cust=None, v=1) -> dict:
    return {"district_id": did, "user_id": uid, "m": m, "at": at, "ref": ref, "customer_id": cust[0] if cust else None,
            "customer": cust[1] if cust else None, "v": v}


async def _roles(db: AsyncSession, ids: set[int]) -> dict[int, Role]:
    return {u.id: u.role for u in (await db.execute(select(User).where(User.id.in_(ids or {-1})))).scalars()}


async def _gps(db: AsyncSession, scope, w, now) -> list[dict]:
    out = []
    q = (select(RequestEvent, Request, Customer.name).join(Request, Request.id == RequestEvent.request_id).join(Customer, Customer.id == Request.customer_id)
         .where(RequestEvent.status.in_((RequestStatus.assigned, RequestStatus.printing)), RequestEvent.actor_id.is_not(None),
                RequestEvent.created_at >= w.since - timedelta(days=30), RequestEvent.created_at < w.until))
    if scope is not None:
        q = q.where(Request.district_id.in_(scope))
    rows = (await db.execute(q)).all()
    who: dict[int, int] = {}  # murojaat → oxirgi biriktirgan
    for e, r, cname in sorted(rows, key=lambda x: x[0].created_at):
        who[r.id] = e.actor_id
        if e.created_at >= w.since:
            out.append(_f(r.district_id, e.actor_id, "g_assigned", e.created_at, r.number, (r.customer_id, cname)))
    reqs = {r.id: (r, c) for _, r, c in rows}
    for rid, (r, cname) in reqs.items():
        if r.status.value in DONE_STATUSES and r.finished_at and w.since <= r.finished_at < w.until and rid in who:
            ok = (r.finished_at - r.created_at) <= timedelta(hours=72)
            out.append(_f(r.district_id, who[rid], "g_closed", r.finished_at, r.number, (r.customer_id, cname)))
            if ok:
                out.append(_f(r.district_id, who[rid], "g_closed72", r.finished_at, r.number, (r.customer_id, cname)))
    q = (select(OrderForm, Request, Customer.name).join(Request, Request.id == OrderForm.request_id).join(Customer, Customer.id == Request.customer_id)
         .where(OrderForm.printed_by_id.is_not(None), OrderForm.printed_at >= w.since, OrderForm.printed_at < w.until))
    if scope is not None:
        q = q.where(Request.district_id.in_(scope))
    for o, r, cname in (await db.execute(q)).all():
        out.append(_f(r.district_id, o.printed_by_id, "g_printed", o.printed_at, o.number or r.number, (r.customer_id, cname)))
    q = select(GpsAlert).where(GpsAlert.acked_by.is_not(None), GpsAlert.acked_at >= w.since, GpsAlert.acked_at < w.until)
    if scope is not None:
        q = q.where(GpsAlert.district_id.in_(scope))
    for a in (await db.execute(q)).scalars():
        out.append(_f(a.district_id, a.acked_by, "g_acked", a.acked_at, a.kind))
    q = select(WorkSchedule.district_id, WorkSchedule.created_by_id, WorkSchedule.day).where(
        WorkSchedule.created_by_id.is_not(None), WorkSchedule.day >= w.d0, WorkSchedule.day < w.d1).distinct()
    if scope is not None:
        q = q.where(WorkSchedule.district_id.in_(scope))
    for did, uid, day in (await db.execute(q)).all():
        out.append(_f(did, uid, "g_sched_days", datetime.combine(day, time(7)) - timedelta(hours=5), day.strftime("%d.%m.%Y")))
    q = select(Customer).where(Customer.location_confirmed_by_id.is_not(None), Customer.location_confirmed_at >= w.since,
                               Customer.location_confirmed_at < w.until)
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    for c in (await db.execute(q)).scalars():
        out.append(_f(c.district_id, c.location_confirmed_by_id, "g_loc", c.location_confirmed_at, None, (c.id, c.name)))
    return out


async def _contract_events(db: AsyncSession, scope, w, actions) -> list[tuple]:
    q = (select(ContractEvent, Contract, Customer).join(Contract, Contract.id == ContractEvent.contract_id)
         .join(Customer, Customer.id == Contract.customer_id)
         .where(ContractEvent.action.in_(actions), ContractEvent.created_at >= w.since, ContractEvent.created_at < w.until))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    return list((await db.execute(q)).all())


async def _history(db: AsyncSession, ids: set[int]) -> dict[int, list[ContractEvent]]:
    """Shartnomalarning to'liq tarixi (vaqt tartibida) — muddatlar va qaytarish bosqichi uchun."""
    out: dict[int, list[ContractEvent]] = defaultdict(list)
    if ids:
        for e in (await db.execute(select(ContractEvent).where(ContractEvent.contract_id.in_(ids)).order_by(ContractEvent.id))).scalars():
            out[e.contract_id].append(e)
    return out


def _before(hist: list[ContractEvent], e: ContractEvent, actions: tuple[str, ...]) -> ContractEvent | None:
    """`e`dan oldingi oxirgi shu turdagi hodisa."""
    prev = None
    for x in hist:
        if x.id >= e.id:
            break
        if x.action in actions:
            prev = x
    return prev


async def _legal(db: AsyncSession, scope, w, now) -> list[dict]:
    """B3: yaratdi, tekshiruvga yubordi, Didox'ga yubordi, tasdiqlandi, qaytarildi (buxgalter / Didox), qog'oz (istisno),
    to'liq muddat (birinchi tekshiruvdan — yoki imzodan — yakuniy tasdiqqacha), o'chirdi."""
    out = []
    rows = await _contract_events(db, scope, w, ("created", "imported", "approved", "returned", "didox_rejected", "deleted", "review", "sent",
                                                 "signed", "resubmitted"))
    hist = await _history(db, {ct.id for e, ct, _c in rows if e.action == "approved"})
    for e, ct, c in rows:
        ref, cust = ct.display_number or ct.number or ct.archived_number or f"#{ct.id}", (c.id, c.name)
        if e.action in ("created", "imported", "deleted", "review", "sent") and e.actor_id:
            m = {"deleted": "l_deleted", "review": "l_review", "sent": "l_sent"}.get(e.action, "l_created")
            out.append(_f(c.district_id, e.actor_id, m, e.created_at, ref, cust))
        elif e.action in ("signed", "resubmitted") and e.actor_id and (e.comment or "").startswith("qog'oz"):
            out.append(_f(c.district_id, e.actor_id, "l_paper", e.created_at, ref, cust))
        elif e.action in ("approved", "returned", "didox_rejected") and ct.created_by_id:
            out.append(_f(c.district_id, ct.created_by_id, "l_approved" if e.action == "approved" else "l_returned", e.created_at, ref, cust))
            if e.action == "approved":
                h = hist.get(ct.id, [])
                start = next((x.created_at for x in h if x.action == "review"), None) \
                    or (x.created_at if (x := _before(h, e, ("signed", "resubmitted", "didox_signed"))) else ct.signed_at)
                if start:
                    out.append(_f(c.district_id, ct.created_by_id, "l_days", e.created_at, ref, cust,
                                  round((e.created_at - start).total_seconds() / 86400, 1)))
    return out


async def _operator(db: AsyncSession, scope, w, now, h) -> list[dict]:
    out = []
    q = (select(Request, Customer.name).join(Customer, Customer.id == Request.customer_id)
         .where(Request.created_by_id.is_not(None), Request.created_at >= w.since, Request.created_at < w.until))
    if scope is not None:
        q = q.where(Request.district_id.in_(scope))
    for r, cname in (await db.execute(q)).all():
        cust = (r.customer_id, cname)
        out.append(_f(r.district_id, r.created_by_id, "o_received", r.created_at, r.number, cust))
        if r.is_repeat:
            out.append(_f(r.district_id, r.created_by_id, "o_repeat", r.created_at, r.number, cust))
        k = h._req_kind(r, now)
        if k in ("overdue", "done"):
            out.append(_f(r.district_id, r.created_by_id, f"o_{k}", r.created_at, r.number, cust))
    q = select(Appeal).where(Appeal.created_by_id.is_not(None), Appeal.created_at >= w.since, Appeal.created_at < w.until)
    if scope is not None:
        q = q.where(Appeal.district_id.in_(scope))
    for a in (await db.execute(q)).scalars():
        out.append(_f(a.district_id, a.created_by_id, "o_new_company", a.created_at, a.number or a.org_name))
    return out


async def _accountant(db: AsyncSession, scope, w, now) -> list[dict]:
    out = []
    q = (select(Payment, Customer).join(Customer, Customer.id == Payment.customer_id)
         .where(Payment.created_by_id.is_not(None), Payment.cancelled_at.is_(None), Payment.created_at >= w.since, Payment.created_at < w.until))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    for p, c in (await db.execute(q)).all():
        cust = (c.id, c.name)
        out.append(_f(c.district_id, p.created_by_id, "a_payments", p.created_at, p.doc_no, cust))
        out.append(_f(c.district_id, p.created_by_id, "a_sum", p.created_at, p.doc_no, cust, float(p.amount)))
        if p.source == "import":
            out.append(_f(c.district_id, p.created_by_id, "a_imported", p.created_at, p.doc_no, cust))
    rows = [x for x in await _contract_events(db, scope, w, ("approved", "returned", "review_ok")) if x[0].actor_id]
    hist = await _history(db, {ct.id for e, ct, _ in rows if e.action in ("returned", "review_ok")})
    for e, ct, c in rows:
        ref, cust = ct.display_number or ct.number or f"#{ct.id}", (c.id, c.name)
        h = hist.get(ct.id, [])
        if e.action == "review_ok":  # B2: oldindan ruxsat + tekshiruv tezligi (soat)
            out.append(_f(c.district_id, e.actor_id, "a_review_ok", e.created_at, ref, cust))
            if r := _before(h, e, ("review",)):
                out.append(_f(c.district_id, e.actor_id, "a_review_hours", e.created_at, ref, cust,
                              round((e.created_at - r.created_at).total_seconds() / 3600, 1)))
            continue
        pre = e.action == "returned" and (b := _before(h, e, ("review", "review_ok", "sent", "signed", "resubmitted", "didox_signed"))) \
            and b.action == "review"
        out.append(_f(c.district_id, e.actor_id, "a_review_ret" if pre else f"a_{e.action}", e.created_at, ref, cust))
        if e.action == "approved" and (ct.platform_id or "").strip():
            out.append(_f(c.district_id, e.actor_id, "a_pid", e.created_at, ct.platform_id, cust))
    return out


async def facts(db: AsyncSession, view: str, scope, w, now, h) -> list[dict]:
    """Ko'rinish faktlari — faqat shu rol xodimlari bajarganlari (Umumiy — barcha rollar)."""
    parts = {"r_gps": [await _gps(db, scope, w, now)] if view in ("r_gps", "r_all") else [],
             "r_legal": [await _legal(db, scope, w, now)] if view in ("r_legal", "r_all") else [],
             "r_operator": [await _operator(db, scope, w, now, h)] if view in ("r_operator", "r_all") else [],
             "r_accountant": [await _accountant(db, scope, w, now)] if view in ("r_accountant", "r_all") else []}
    out = []
    uids = {f["user_id"] for lst in parts.values() for p in lst for f in p}
    roles = await _roles(db, uids)
    for v, lst in parts.items():
        for p in lst:
            out += [f for f in p if roles.get(f["user_id"]) == ROLE[v]]
    return out


def values(view: str, fs: list[dict], extra: dict | None = None) -> dict:
    cnt: dict[str, float] = defaultdict(float)
    avg: dict[str, list[float]] = defaultdict(list)  # o'rtacha ko'rsatkichlar (kun / soat)
    for f in fs:
        if f["m"] in AVG:
            avg[f["m"]].append(f["v"])
        else:
            cnt[f["m"]] += f["v"]
    out = {}
    for k, unit, _ in COLS[view]:
        if k in ("staff", "logged"):
            out[k] = (extra or {}).get(k)
        elif k == "g_closed72":
            out[k] = round(100 * cnt["g_closed72"] / cnt["g_closed"], 1) if cnt["g_closed"] else None
        elif k in AVG:
            out[k] = round(sum(avg[k]) / len(avg[k]), 1) if avg[k] else None
        elif unit == "som":
            out[k] = round(cnt[k], 2)
        else:
            out[k] = int(cnt[k])
    return out


async def topic(db: AsyncSession, view: str, scope, w, now, h) -> dict:
    from app.services import stats_wrk
    p = w.prev()
    cur, prv = await facts(db, view, scope, w, now, h), await facts(db, view, scope, p, now, h)
    dist, regs = await h._units(db, scope)
    ext_c, ext_p, ext_all = {}, {}, None
    if view == "r_all":  # xodimlar va tizimga kirganlar — Ishchilar mavzusidan
        rc, rp = await stats_wrk._raw(db, scope, w, h), await stats_wrk._raw(db, scope, p, h)
        ext_c = {u.id: stats_wrk._vals(rc, u.ids, h) for u in dist + regs}
        ext_p = stats_wrk._vals(rp, {u.id for u in dist}, h)
        ext_all = stats_wrk._vals(rc, {u.id for u in dist}, h)
    ids = {u.id for u in dist}
    a = values(view, [f for f in cur if f["district_id"] in ids], ext_all)
    b = values(view, [f for f in prv if f["district_id"] in ids], ext_p)
    kpis = [h._kpi(k, a[k], None if k == "staff" else b[k], unit, up) for k, unit, up in COLS[view]]
    lead = COLS[view][2 if view == "r_all" else 0][0]

    def per_key(win, fs):
        acc: dict = defaultdict(float)
        for f in fs:
            if f["m"] == lead and f["district_id"] in ids:
                acc[h._key(win, f["at"])] += f["v"]
        return acc
    series = h._series(w, per_key(w, cur), per_key(p, prv))
    trend: dict[int, list[float]] = defaultdict(lambda: [0] * 8)
    for f in await facts(db, view, scope, type(w)(w.d1 - timedelta(days=56), w.d1), now, h):
        if f["m"] == lead and (i := h._week_idx(w.d1, h.local(f["at"]).date())) is not None:
            trend[f["district_id"]][i] += f["v"]

    def row(u, region=False):
        return h._urow(u, {"values": values(view, [f for f in cur if f["district_id"] in u.ids], ext_c.get(u.id)),
                           "trend": h._tsum(trend, u.ids)}, region)
    rows = [row(u) for u in dist]
    cnt_cols = [k for k, unit, _ in COLS[view] if unit == "cnt" and k != "staff"]
    return {"kpis": kpis, "series": series, "cols": cnt_cols,
            "charts": {"parts": [{"name": r["name"], "parts": [r["values"][k] or 0 for k in cnt_cols]} for r in rows]},
            "districts": rows, "regions": [row(u, True) for u in regs]}


async def staff(db: AsyncSession, view: str, district_id: int, w, now, h) -> list[dict]:
    """Tuman → xodimlar: shu roldagi tuman xodimlari (nol bilan ham) va fakt yozgan boshqa tuman xodimlari."""
    from app.services import stats_wrk
    fs = await facts(db, view, {district_id}, w, now, h)
    mem = (await stats_wrk._members(db, {district_id})).get(district_id, set())
    users = await h._users(db, mem | {f["user_id"] for f in fs})
    want = {ROLE[view]} if view in ROLE else set(ROLE.values())
    logs = {x.user_id for x in await stats_wrk._logins(db, set(users), w)}
    cols = [k for k, _, _ in COLS[view] if k not in ("staff", "logged")]
    out = []
    for uid, u in users.items():
        if u.role not in want:
            continue
        v = values(view if view != "r_all" else _view_of(u.role), [f for f in fs if f["user_id"] == uid])
        vals = {k: v.get(k) for k in cols} if view != "r_all" else {k: v.get(k, 0) for k in cols} | {"logged": 100.0 if uid in logs else 0.0}
        out.append({"user_id": uid, "name": u.full_name, "role": u.role.value, "values": vals})
    return sorted(out, key=lambda x: (-sum(v or 0 for k, v in x["values"].items() if k != "logged"), x["name"]))


def _view_of(role: Role) -> str:
    return next(v for v, r in ROLE.items() if r == role)


async def records(db: AsyncSession, view: str, district_id: int, staff_id: int, w, now, h, limit: int) -> list[dict]:
    if await db.get(User, staff_id) is None:
        raise not_found("user")
    fs = [f for f in await facts(db, view, {district_id}, w, now, h)
          if f["user_id"] == staff_id and f["m"] not in ("a_sum", "g_closed", "l_days", "a_review_hours")]
    fs.sort(key=lambda f: f["at"], reverse=True)
    return [{"id": f"{f['m']}-{i}", "at": f["at"].isoformat(timespec="seconds"), "m": f["m"], "ref": f["ref"],
             "customer_id": f["customer_id"], "customer": f["customer"]} for i, f in enumerate(fs[:limit])]
