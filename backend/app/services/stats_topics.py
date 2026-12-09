"""Admin Statistika — mavzular bo'yicha (wireframe v3, 2026-12-03).

Mavzular: cov (Qamrov), pay (Tushum), ctr (Shartnomalar), tex (Texnika), wrk (Ishchilar), ident (Abonentlar identifikatsiyasi),
req (Murojaatlar). S1 — req va pay, S1b — ctr, S2 — tex (services/stats_tex), S3 — cov (services/stats_cov), S4 — wrk, ident (services/stats_wrk, stats_ident) — hammasi tayyor. Har mavzu: KPI'lar (oldingi teng davrga solishtirish bilan),
grafik ma'lumotlari, viloyatlar va tumanlar jadvali (8 haftalik trend bilan) va drill-down: Viloyat → Tuman → Xodim → Yozuv.
Viloyat qatori — o'z tumanlari ma'lumotidan qayta hisoblanadi (foiz va o'rtachalar qo'shilmaydi, to'g'ri hisoblanadi).

Doira: admin — hammasi; manager — o'z tumanlari (stats.view); legal — ctr, req (identifikatsiya — billing'niki); buxgalter — pay, ident (o'z tumanlari).
Davr: today | week (dushanbadan) | month | year | range (from..to, ikkalasi ham kiradi) — Toshkent vaqti bo'yicha.
"""
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid, not_found
from app.db.base import utcnow
from app.models import Contract, ContractEvent, Customer, District, Invoice, Payment, Region, RegistryEntity, Request, User
from app.models.enums import DONE_STATUSES, ContractType, RequestStatus, Role
from app.services import access
from app.services.gps import cov_settings
from app.services import oked as okd

TASHKENT = timezone(timedelta(hours=5))
TOPICS = ("cov", "pay", "ctr", "tex", "wrk", "ident", "req")
READY = frozenset({"cov", "req", "pay", "ctr", "tex", "wrk", "ident"})
ROLE_TOPICS: dict[Role, tuple[str, ...]] = {Role.legal: ("ctr", "req"), Role.accountant: ("pay", "ident")}
# S5 «Xodimlar bo'yicha ko'rish» (services/stats_roles): admin/manager — hammasi, legal va buxgalter — o'z roli
ROLE_VIEW_OWN: dict[Role, tuple[str, ...]] = {Role.legal: ("r_legal",), Role.accountant: ("r_accountant",)}
PERIODS = ("today", "week", "month", "year", "range")
MAX_RANGE_DAYS = 400
RECORDS_LIMIT = 500


# ---------- kirish huquqi ----------
def topics_for(user: User) -> list[str]:
    if user.role == Role.admin:
        return list(TOPICS)
    if user.role == Role.manager:
        return list(TOPICS) if user.can("stats.view") else []
    return list(ROLE_TOPICS.get(user.role, ()))


def views_for(user: User) -> list[str]:
    from app.services.stats_roles import VIEWS
    if user.role == Role.admin or (user.role == Role.manager and user.can("stats.view")):
        return list(VIEWS)
    return list(ROLE_VIEW_OWN.get(user.role, ()))


def _check(user: User, topic: str) -> None:
    if topic.startswith("r_"):
        from app.services.stats_roles import READY as RV, VIEWS
        if topic not in VIEWS:
            raise invalid("bad_topic", "Ko'rinish: " + ", ".join(VIEWS))
        if topic not in views_for(user):
            raise forbidden("Bu statistika ko'rinishi sizga ochiq emas")
        if topic not in RV:
            raise invalid("topic_not_ready", "Bu ko'rinish tez orada")
        return
    if topic not in TOPICS:
        raise invalid("bad_topic", "Mavzu: " + ", ".join(TOPICS))
    if topic not in topics_for(user):
        raise forbidden("Bu statistika mavzusi sizga ochiq emas")
    if topic not in READY:
        raise invalid("topic_not_ready", "Bu mavzu tez orada")


def _scope(user: User, district_id: int | None) -> set[int] | None:
    """Tanlangan tuman yoki foydalanuvchi doirasi; None — hammasi (admin, tuman tanlanmagan)."""
    if district_id is not None:
        access.check_scope(user, district_id)
        return {district_id}
    s = access.scope(user)
    return None if s is None else (s or {-1})


# ---------- davr ----------
def _utc(d: date) -> datetime:
    return datetime.combine(d, time.min, TASHKENT).astimezone(timezone.utc).replace(tzinfo=None)


def local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(TASHKENT)


@dataclass(frozen=True)
class Window:
    d0: date  # boshlanish (kiradi)
    d1: date  # tugash (kirmaydi)

    @property
    def days(self) -> int:
        return (self.d1 - self.d0).days

    @property
    def since(self) -> datetime:
        return _utc(self.d0)

    @property
    def until(self) -> datetime:
        return _utc(self.d1)

    def prev(self) -> "Window":
        return Window(self.d0 - timedelta(days=self.days), self.d0)


def window(period: str, d_from: date | None = None, d_to: date | None = None, now: datetime | None = None) -> Window:
    today = local(now or utcnow()).date()
    if period == "today":
        return Window(today, today + timedelta(days=1))
    if period == "week":
        return Window(today - timedelta(days=today.weekday()), today + timedelta(days=1))
    if period in ("month", "year"):
        # from — tanlangan oy / yil (ixtiyoriy, S6-filtr): oyning / yilning boshidan oxirigacha, joriysida bugungacha
        anchor = d_from or today
        d0 = anchor.replace(day=1) if period == "month" else anchor.replace(month=1, day=1)
        if d0 > today:
            raise invalid("bad_month", "Kelajak davr")
        nxt = (d0 + timedelta(days=32)).replace(day=1) if period == "month" else d0.replace(year=d0.year + 1)
        return Window(d0, min(nxt, today + timedelta(days=1)))
    if period == "range":
        if not d_from or not d_to or d_to < d_from or (d_to - d_from).days > MAX_RANGE_DAYS:
            raise invalid("bad_range", f"Oraliq: from ≤ to, ko'pi bilan {MAX_RANGE_DAYS} kun")
        return Window(d_from, d_to + timedelta(days=1))
    raise invalid("bad_period", "Davr: " + ", ".join(PERIODS))


def _grain(w: Window) -> str:
    return "hour" if w.days == 1 else "day" if w.days <= 62 else "month"


def _keys(w: Window) -> list:
    g = _grain(w)
    if g == "hour":
        return list(range(24))
    if g == "day":
        return [w.d0 + timedelta(days=i) for i in range(w.days)]
    out, d = [], w.d0.replace(day=1)
    while d < w.d1:
        out.append(d)
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _key(w: Window, dt_or_d) -> object:
    g = _grain(w)
    if isinstance(dt_or_d, datetime):
        loc = local(dt_or_d)
        return loc.hour if g == "hour" else loc.date() if g == "day" else loc.date().replace(day=1)
    return 0 if g == "hour" else dt_or_d if g == "day" else dt_or_d.replace(day=1)


def _series(w: Window, cur: dict, prev: dict) -> dict:
    """Joriy va oldingi davr qatorlari — indeks bo'yicha tekislangan (oldingi davr ham shuncha bo'lakdan)."""
    ck, pk = _keys(w), _keys(w.prev())
    g = _grain(w)
    lab = (lambda k: f"{k:02d}:00") if g == "hour" else (lambda k: k.strftime("%d.%m")) if g == "day" else (lambda k: k.strftime("%m.%Y"))
    return {"grain": g, "labels": [lab(k) for k in ck], "cur": [round(cur.get(k, 0), 2) for k in ck],
            "prev": [round(prev.get(pk[i], 0), 2) if i < len(pk) else None for i in range(len(ck))]}


def _kpi(key: str, value, prev, unit: str, good_up: bool = True) -> dict:
    return {"key": key, "value": value, "prev": prev, "unit": unit, "good_up": good_up}


def _pct(a: float, b: float) -> float | None:
    return round(100 * a / b, 1) if b else None


async def _districts(db: AsyncSession, scope: set[int] | None) -> list[District]:
    q = select(District).where(District.is_active.is_(True)).order_by(District.name)
    if scope is not None:
        q = q.where(District.id.in_(scope))
    return list((await db.execute(q)).scalars())


@dataclass(frozen=True)
class Unit:
    """Jadval qatori: tuman (ids — o'zi) yoki viloyat (ids — doiradagi tumanlari)."""
    id: int
    name: str
    ids: frozenset[int]
    region_id: int | None = None


async def _units(db: AsyncSession, scope: set[int] | None) -> tuple[list[Unit], list[Unit]]:
    ds = await _districts(db, scope)
    names = {r.id: r.name for r in (await db.execute(select(Region).where(Region.id.in_({d.region_id for d in ds} or {-1})))).scalars()}
    by_r: dict[int, set[int]] = defaultdict(set)
    for d in ds:
        by_r[d.region_id].add(d.id)
    return ([Unit(d.id, d.name, frozenset({d.id}), d.region_id) for d in ds],
            sorted((Unit(rid, names.get(rid, f"#{rid}"), frozenset(ids)) for rid, ids in by_r.items()), key=lambda u: u.name))


def _urow(u: Unit, body: dict, region: bool = False) -> dict:
    head = {"region_id": u.id, "name": u.name, "districts": len(u.ids)} if region else {"district_id": u.id, "region_id": u.region_id, "name": u.name}
    return head | {k: v for k, v in body.items() if not (region and k == "parts")}


def _pick(m: dict, ids) -> list:
    return [x for i in ids for x in m.get(i, ())]


def _add(m: dict, ids) -> float:
    return sum(m.get(i, 0) for i in ids)


def _tsum(m: dict, ids, nd: int | None = None) -> list:
    out = [sum(m[i][k] for i in ids if i in m) for k in range(8)]
    return [round(v, nd) for v in out] if nd is not None else out


def _week_idx(until: date, d: date) -> int | None:
    """8 haftalik trend: har bo'lak — 7 kun, oxirgisi (7) `until` dan oldingi 7 kun."""
    if d >= until:
        return None
    i = 7 - ((until - d).days - 1) // 7
    return i if 0 <= i < 8 else None


async def _users(db: AsyncSession, ids: set[int]) -> dict[int, User]:
    if not ids:
        return {}
    return {u.id: u for u in (await db.execute(select(User).where(User.id.in_(ids)))).scalars()}


# =====================================================================
# Murojaatlar (req)
# =====================================================================
async def _requests(db: AsyncSession, scope: set[int] | None, since: datetime, until: datetime) -> list[Request]:
    q = select(Request).where(Request.created_at >= since, Request.created_at < until, Request.status != RequestStatus.cancelled)
    if scope is not None:
        q = q.where(Request.district_id.in_(scope))
    return list((await db.execute(q)).scalars())


def _req_kind(r: Request, now: datetime) -> str:
    st = r.status.value
    if st in DONE_STATUSES:
        return "done"
    if st == "failed":
        return "failed"
    return "overdue" if r.due_at and now > r.due_at else "progress"


def _req_kpis(rows: list[Request], now: datetime) -> dict:
    n = len(rows)
    kinds = defaultdict(int)
    close: list[float] = []
    for r in rows:
        k = _req_kind(r, now)
        kinds[k] += 1
        if k == "done" and r.finished_at:
            close.append((r.finished_at - r.created_at).total_seconds() / 86400)
    return {"received": n, "repeat": _pct(sum(r.is_repeat for r in rows), n) if n else None,
            "pending": kinds["progress"] + kinds["failed"], "overdue": kinds["overdue"], "done": kinds["done"],
            "close_days": round(sum(close) / len(close), 1) if close else None}


CLOSE_BUCKETS = (("le24", 0, 24), ("h24_48", 24, 48), ("h48_72", 48, 72), ("gt72", 72, None))


async def _req_topic(db: AsyncSession, scope, w: Window, now: datetime) -> dict:
    cur = await _requests(db, scope, w.since, w.until)
    prv = await _requests(db, scope, w.prev().since, w.prev().until)
    a, b = _req_kpis(cur, now), _req_kpis(prv, now)
    kpis = [_kpi("received", a["received"], b["received"], "cnt"), _kpi("repeat", a["repeat"], b["repeat"], "pct", False),
            _kpi("pending", a["pending"], b["pending"], "cnt", False), _kpi("overdue", a["overdue"], b["overdue"], "cnt", False),
            _kpi("done", a["done"], b["done"], "cnt"), _kpi("close_days", a["close_days"], b["close_days"], "day", False)]
    sc, sp = defaultdict(int), defaultdict(int)
    for r in cur:
        sc[_key(w, r.created_at)] += 1
    for r in prv:
        sp[_key(w.prev(), r.created_at)] += 1
    dist, regs = await _units(db, scope)
    by_d: dict[int, list[Request]] = defaultdict(list)
    for r in cur:
        by_d[r.district_id].append(r)
    src, close, fail = defaultdict(int), {b[0]: 0 for b in CLOSE_BUCKETS}, defaultdict(int)
    for r in cur:
        src[r.source.value] += 1
        k = _req_kind(r, now)
        if k == "done" and r.finished_at:
            h = (r.finished_at - r.created_at).total_seconds() / 3600
            close[next(n for n, lo, hi in CLOSE_BUCKETS if h >= lo and (hi is None or h < hi))] += 1
        if k == "failed":
            fail[r.fail_reason.value if r.fail_reason else "other"] += 1
    # 8 haftalik trend
    tr = await _requests(db, scope, _utc(w.d1 - timedelta(days=56)), w.until)
    trend: dict[int, list[int]] = defaultdict(lambda: [0] * 8)
    for r in tr:
        i = _week_idx(w.d1, local(r.created_at).date())
        if i is not None:
            trend[r.district_id][i] += 1
    def vals(u: Unit) -> dict:
        rs = _pick(by_d, u.ids)
        m = _req_kpis(rs, now)
        kinds = defaultdict(int)
        for r in rs:
            kinds[_req_kind(r, now)] += 1
        return {"values": {"received": m["received"], "done": m["done"], "pending": m["pending"], "overdue": m["overdue"], "repeat": m["repeat"]},
                "parts": dict(kinds), "trend": _tsum(trend, u.ids)}
    rows = [_urow(u, vals(u)) for u in dist]
    return {"kpis": kpis, "series": _series(w, sc, sp),
            "charts": {"status": [{"name": r["name"], "parts": [r["parts"].get(k, 0) for k in ("done", "progress", "overdue", "failed")]} for r in rows],
                       "source": [{"key": k, "value": v} for k, v in sorted(src.items(), key=lambda x: -x[1])],
                       "close": [{"key": k, "value": v} for k, v in close.items()],
                       "fail": [{"key": k, "value": v} for k, v in sorted(fail.items(), key=lambda x: -x[1])]},
            "districts": rows, "regions": [_urow(u, vals(u), True) for u in regs]}


async def _req_staff(db: AsyncSession, district_id: int, w: Window, now: datetime) -> list[dict]:
    rows = await _requests(db, {district_id}, w.since, w.until)
    st: dict[int, dict] = defaultdict(lambda: {"received": 0, "done": 0, "hours": []})
    for r in rows:
        if r.created_by_id:
            s = st[r.created_by_id]
            s["received"] += 1
            if _req_kind(r, now) == "done" and r.finished_at:
                s["hours"].append((r.finished_at - r.created_at).total_seconds() / 3600)
        if r.driver_id and _req_kind(r, now) == "done":
            st[r.driver_id]["done"] += 1
    users = await _users(db, set(st))
    out = [{"user_id": uid, "name": users[uid].full_name if uid in users else f"#{uid}", "role": users[uid].role.value if uid in users else None,
            "values": {"received": s["received"], "done": s["done"],
                       "avg_hours": round(sum(s["hours"]) / len(s["hours"]), 1) if s["hours"] else None}} for uid, s in st.items()]
    return sorted(out, key=lambda x: -(x["values"]["received"] + x["values"]["done"]))


async def _req_records(db: AsyncSession, district_id: int, staff_id: int, w: Window, now: datetime) -> list[dict]:
    rows = [r for r in await _requests(db, {district_id}, w.since, w.until) if staff_id in (r.created_by_id, r.driver_id)]
    rows.sort(key=lambda r: r.created_at, reverse=True)
    rows = rows[:RECORDS_LIMIT]
    custs = {c.id: c for c in (await db.execute(select(Customer).where(Customer.id.in_({r.customer_id for r in rows} or {-1})))).scalars()}
    return [{"id": r.id, "number": r.number, "customer_id": r.customer_id, "customer": custs[r.customer_id].name if r.customer_id in custs else "",
             "created_at": r.created_at.isoformat(), "kind": _req_kind(r, now), "status": r.status.value,
             "finished_at": r.finished_at.isoformat() if r.finished_at else None,
             "as": "created" if r.created_by_id == staff_id else "driver"} for r in rows]


# =====================================================================
# Tushum (pay)
# =====================================================================
async def _payments(db: AsyncSession, scope, d0: date | None, d1: date, cancelled: bool = False) -> list[tuple[Payment, int]]:
    q = select(Payment, Customer.district_id).join(Customer, Customer.id == Payment.customer_id).where(Payment.paid_on < d1)
    if d0 is not None:
        q = q.where(Payment.paid_on >= d0)
    q = q.where(Payment.cancelled_at.is_not(None) if cancelled else Payment.cancelled_at.is_(None))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    return [(p, d) for p, d in (await db.execute(q)).all()]


async def _invoices(db: AsyncSession, scope, d0: date | None, d1: date) -> list[tuple[Invoice, int]]:
    q = (select(Invoice, Customer.district_id).join(Customer, Customer.id == Invoice.customer_id)
         .where(Invoice.status == "sent", Invoice.period < d1))
    if d0 is not None:
        q = q.where(Invoice.period >= d0)
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    return [(i, d) for i, d in (await db.execute(q)).all()]


AGING = (("le30", 0, 30), ("d31_60", 31, 60), ("d61_90", 61, 90), ("gt90", 91, None))


def _next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def _debts(invoices: list[tuple[Invoice, int]], payments: list[tuple[Payment, int]], at: date) -> dict[int, dict]:
    """Korxona qarzi `at` sanasiga: yuborilgan fakturalar − to'lovlar; to'lovlar eng eski fakturaga (FIFO), qolgani — yoshi bo'yicha."""
    inv: dict[int, list[Invoice]] = defaultdict(list)
    dist: dict[int, int] = {}
    for i, d in invoices:
        inv[i.customer_id].append(i)
        dist[i.customer_id] = d
    paid: dict[int, float] = defaultdict(float)
    for p, _ in payments:
        paid[p.customer_id] += float(p.amount)
    out: dict[int, dict] = {}
    for cid, items in inv.items():
        left = paid.get(cid, 0.0)
        aging = {a[0]: 0.0 for a in AGING}
        for i in sorted(items, key=lambda x: x.period):
            t = float(i.total)
            if left >= t:
                left -= t
                continue
            rest, left = t - left, 0.0
            age = max(0, (at - _next_month(i.period)).days)
            aging[next(n for n, lo, hi in AGING if age >= lo and (hi is None or age <= hi))] += rest
        total = sum(aging.values())
        if total > 0.005:
            out[cid] = {"district_id": dist[cid], "debt": total, "aging": aging}
    return out


def _pay_kpis(pays: list, invoiced: float, cancelled: int, debt: float) -> dict:
    s = sum(float(p.amount) for p, _ in pays)
    return {"paid": round(s, 2), "count": len(pays), "avg": round(s / len(pays), 2) if pays else None,
            "collection": _pct(s, invoiced), "cancelled": cancelled, "debt": round(debt, 2)}


async def _pay_topic(db: AsyncSession, scope, w: Window, now: datetime) -> dict:
    p = w.prev()
    cur, prv = await _payments(db, scope, w.d0, w.d1), await _payments(db, scope, p.d0, p.d1)
    inv_c = await _invoices(db, scope, w.d0.replace(day=1), w.d1)
    inv_p = await _invoices(db, scope, p.d0.replace(day=1), p.d1)
    canc_c, canc_p = await _payments(db, scope, w.d0, w.d1, True), await _payments(db, scope, p.d0, p.d1, True)
    debts = _debts(await _invoices(db, scope, None, w.d1), await _payments(db, scope, None, w.d1), w.d1)
    debts_p = _debts(await _invoices(db, scope, None, p.d1), await _payments(db, scope, None, p.d1), p.d1)
    a = _pay_kpis(cur, sum(float(i.total) for i, _ in inv_c), len(canc_c), sum(x["debt"] for x in debts.values()))
    b = _pay_kpis(prv, sum(float(i.total) for i, _ in inv_p), len(canc_p), sum(x["debt"] for x in debts_p.values()))
    kpis = [_kpi("paid", a["paid"], b["paid"], "som"), _kpi("count", a["count"], b["count"], "cnt"), _kpi("avg", a["avg"], b["avg"], "som"),
            _kpi("collection", a["collection"], b["collection"], "pct"), _kpi("cancelled", a["cancelled"], b["cancelled"], "cnt", False),
            _kpi("debt", a["debt"], b["debt"], "som", False)]
    sc, sp = defaultdict(float), defaultdict(float)
    for x, _ in cur:
        sc[_key(w, x.paid_on)] += float(x.amount)
    for x, _ in prv:
        sp[_key(p, x.paid_on)] += float(x.amount)
    dist, regs = await _units(db, scope)
    paid_d, cnt_d, inv_d = defaultdict(float), defaultdict(int), defaultdict(float)
    for x, d in cur:
        paid_d[d] += float(x.amount)
        cnt_d[d] += 1
    for i, d in inv_c:
        inv_d[d] += float(i.total)
    debt_d: dict[int, float] = defaultdict(float)
    aging_d: dict[int, dict] = defaultdict(lambda: {a[0]: 0.0 for a in AGING})
    for x in debts.values():
        debt_d[x["district_id"]] += x["debt"]
        for k, v in x["aging"].items():
            aging_d[x["district_id"]][k] += v
    tr_rows = await _payments(db, scope, w.d1 - timedelta(days=56), w.d1)
    trend: dict[int, list[float]] = defaultdict(lambda: [0.0] * 8)
    for x, d in tr_rows:
        i = _week_idx(w.d1, x.paid_on)
        if i is not None:
            trend[d][i] += float(x.amount)
    src: dict[str, dict] = defaultdict(lambda: {"count": 0, "sum": 0.0})
    for x, _ in cur:
        src[x.source]["count"] += 1
        src[x.source]["sum"] += float(x.amount)
    top = sorted(debts.items(), key=lambda kv: -kv[1]["debt"])[:5]
    custs = {c.id: c for c in (await db.execute(select(Customer).where(Customer.id.in_({c for c, _ in top} or {-1})))).scalars()}
    def vals(u: Unit) -> dict:
        paid = _add(paid_d, u.ids)
        return {"values": {"paid": round(paid, 2), "count": int(_add(cnt_d, u.ids)), "collection": _pct(paid, _add(inv_d, u.ids)),
                           "debt": round(_add(debt_d, u.ids), 2)}, "trend": _tsum(trend, u.ids, 2)}
    rows = [_urow(u, vals(u)) for u in dist]
    return {"kpis": kpis, "series": _series(w, sc, sp),
            "charts": {"aging": [{"name": d.name, "parts": [round(aging_d[d.id][k], 2) for k, _, _ in AGING]} for d in dist],
                       "source": [{"key": k, "value": round(v["sum"], 2), "count": v["count"]} for k, v in src.items()],
                       "top_debtors": [{"customer_id": cid, "name": custs[cid].name if cid in custs else f"#{cid}", "value": round(x["debt"], 2)} for cid, x in top]},
            "districts": rows, "regions": [_urow(u, vals(u), True) for u in regs]}


async def _pay_staff(db: AsyncSession, district_id: int, w: Window) -> list[dict]:
    st: dict[int, dict] = defaultdict(lambda: {"count": 0, "sum": 0.0, "imported": 0, "cancelled": 0})
    for x, _ in await _payments(db, {district_id}, w.d0, w.d1):
        if x.created_by_id:
            s = st[x.created_by_id]
            s["count"] += 1
            s["sum"] += float(x.amount)
            s["imported"] += x.source == "import"
    for x, _ in await _payments(db, {district_id}, w.d0, w.d1, True):
        if x.created_by_id:
            st[x.created_by_id]["cancelled"] += 1
    users = await _users(db, set(st))
    out = [{"user_id": uid, "name": users[uid].full_name if uid in users else f"#{uid}", "role": users[uid].role.value if uid in users else None,
            "values": {**s, "sum": round(s["sum"], 2)}} for uid, s in st.items()]
    return sorted(out, key=lambda x: -x["values"]["sum"])


async def _pay_records(db: AsyncSession, district_id: int, staff_id: int, w: Window) -> list[dict]:
    rows = [x for x, _ in await _payments(db, {district_id}, w.d0, w.d1) + await _payments(db, {district_id}, w.d0, w.d1, True)
            if x.created_by_id == staff_id]
    rows.sort(key=lambda x: (x.paid_on, x.id), reverse=True)
    rows = rows[:RECORDS_LIMIT]
    custs = {c.id: c for c in (await db.execute(select(Customer).where(Customer.id.in_({x.customer_id for x in rows} or {-1})))).scalars()}
    return [{"id": x.id, "doc_no": x.doc_no, "customer_id": x.customer_id, "customer": custs[x.customer_id].name if x.customer_id in custs else "",
             "paid_on": x.paid_on.isoformat(), "amount": round(float(x.amount), 2), "source": x.source,
             "cancelled": x.cancelled_at is not None} for x in rows]


# =====================================================================
# Shartnomalar (ctr) — legal'ning mavzusi
# =====================================================================
EXPIRING_DAYS = 30
PLAN = ("normal", "over", "behind")  # fakt / kutilgan (muddatning o'tgan qismi): 90–110% — me'yorda, >110% — oshgan, <90% — orqada
CT_STATUSES = ("approved", "signed", "sent", "ready", "review", "returned", "draft")
# B3: har bosqichga o'tish (davrda, shartnoma bo'yicha bir marta) — shartnoma tarixi (ContractEvent) bo'yicha
STAGES = ("created", "review", "review_ok", "sent", "signed", "approved", "returned")
EV_STAGE = {"created": "created", "imported": "created", "review": "review", "review_ok": "review_ok", "sent": "sent",
            "returned": "returned", "didox_rejected": "returned"}  # tuzilgan — imzolangan sana, tasdiqlangan — approved_at bo'yicha
IN_PROCESS = ("review", "ready", "sent")
SIGNED = ("signed", "approved")  # kontragent imzolagan; qamrov ham shu
PAPER = ("no_eri", "no_didox", "gov", "other", "none")
DURS = ("d_review", "d_counterparty", "d_approve", "d_total")


def ctr_day(c: Contract) -> date:
    """Shartnoma sanasi: imzolangan sana, bo'lmasa kiritilgan kun (billing.new_contracts bilan bir xil)."""
    return c.signed_on or local(c.created_at).date()


async def _contracts(db: AsyncSession, scope) -> list[tuple[Contract, int]]:
    q = (select(Contract, Customer.district_id).join(Customer, Customer.id == Contract.customer_id)
         .where(Contract.status != "deleted"))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    return [(c, d) for c, d in (await db.execute(q)).all()]


def _made(c: Contract, d0: date, d1: date) -> bool:
    """Tuzilgan (kontragent imzolagan) — imzolangan kuni davrda."""
    return c.status in SIGNED and d0 <= ctr_day(c) < d1


async def _ctr_events(db: AsyncSession, scope) -> dict[int, list[tuple[str, datetime]]]:
    """Shartnoma → [(amal, vaqt)] (vaqt tartibida) — bosqichlar va muddatlar uchun."""
    q = (select(ContractEvent.contract_id, ContractEvent.action, ContractEvent.created_at).join(Contract, Contract.id == ContractEvent.contract_id)
         .join(Customer, Customer.id == Contract.customer_id).where(Contract.status != "deleted").order_by(ContractEvent.id))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    out: dict[int, list] = defaultdict(list)
    for cid, a, at in (await db.execute(q)).all():
        out[cid].append((a, at))
    return out


def _stage_set(c: Contract, evs: dict, w: Window) -> set[str]:
    """Davrda shu shartnoma o'tgan bosqichlar (`returned_acc` — buxgalter, `returned_dx` — Didox rad etdi)."""
    st = {"signed"} if _made(c, w.d0, w.d1) else set()
    if _approved_in(c, w.d0, w.d1):
        st.add("approved")
    for a, at in evs.get(c.id, ()):
        if w.since <= at < w.until and (x := EV_STAGE.get(a)):
            st.add(x)
            if x == "returned":
                st.add("returned_dx" if a == "didox_rejected" else "returned_acc")
    return st


def _durations(c: Contract, evs: dict, w: Window) -> dict[str, float]:
    """Davrda yakunlangan bosqichlar muddati (kun): tekshiruv, kontragent imzosi, yakuniy tasdiq, to'liq (tekshiruvdan tasdiqqacha)."""
    out: dict[str, float] = {}
    last: dict[str, datetime] = {}
    first_review = None
    day = lambda a, b: round((b - a).total_seconds() / 86400, 2)  # noqa: E731
    for a, at in evs.get(c.id, ()):
        inside = w.since <= at < w.until
        if a == "review":
            first_review = first_review or at
        if a == "review_ok" and "review" in last and inside:
            out["d_review"] = day(last["review"], at)
        if a == "didox_signed" and "sent" in last and inside:
            out["d_counterparty"] = day(last["sent"], at)
        if a == "approved" and inside:
            sig = last.get("didox_signed") or last.get("signed") or last.get("resubmitted")
            if sig:
                out["d_approve"] = day(sig, at)
            start = first_review or sig
            if start:
                out["d_total"] = day(start, at)
        last[a] = at
    return out


def _avg(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 1) if xs else None


def _approved_in(c: Contract, d0: date, d1: date) -> bool:
    return c.approved_at is not None and d0 <= local(c.approved_at).date() < d1


def _plan(led, ct: Contract, today: date) -> tuple[float, float] | None:
    """Yillik reja vs fakt: (fakt, kutilgan) — kutilgan = yillik reja × muddatning o'tgan qismi (kun / 365)."""
    if ct.status != "approved" or not ct.is_active or not (ct.valid_from <= today <= ct.valid_to):
        return None
    part = ((today - ct.valid_from).days + 1) / 365
    if ct.type == ContractType.per_trip and ct.annual_trips:
        fact = sum(1 for g in led.greens[ct.customer_id] if g.contract is not None and g.contract.id == ct.id)
        return float(fact), ct.annual_trips * part
    if ct.annual_volume:
        return float(led.usage[ct.id]), float(ct.annual_volume) * part
    return None


def _plan_level(fact: float, expected: float) -> str:
    pct = 100 * fact / expected if expected else 0
    return "behind" if pct < 90 else "normal" if pct <= 110 else "over"


async def _ledger(db: AsyncSession, scope):
    from app.services import billing
    q = select(Customer).where(Customer.id.in_(select(Contract.customer_id).where(Contract.status.notin_(("draft", "deleted")))))
    if scope is not None:
        q = q.where(Customer.district_id.in_(scope))
    return await billing.load(db, list((await db.execute(q)).scalars()))


def _balances(led, at: date) -> dict[int, tuple[float, float]]:
    """Korxona → (debit, kredit) `at` kuniga."""
    out = {}
    for cid in led.customers:
        b = float(led.balance(cid, at))
        out[cid] = (max(b, 0.0), max(-b, 0.0))
    return out


def _ctr_kpis(cts: list[tuple[Contract, int]], w: Window, today: date, bal: dict, plans: list[tuple[float, float]], evs: dict) -> dict:
    fact, exp = sum(p[0] for p in plans), sum(p[1] for p in plans)
    stage: dict[str, int] = defaultdict(int)
    durs: dict[str, list[float]] = defaultdict(list)
    for c, _ in cts:
        for x in _stage_set(c, evs, w):
            stage[x] += 1
        for k, v in _durations(c, evs, w).items():
            durs[k].append(v)
    return {**{k: stage[k] for k in STAGES}, "returned_acc": stage["returned_acc"], "returned_dx": stage["returned_dx"],
            "in_process": sum(c.status in IN_PROCESS for c, _ in cts), "awaiting": sum(c.status == "signed" for c, _ in cts),
            **{k: _avg(durs[k]) for k in DURS},
            "expiring": sum(c.status == "approved" and c.is_active and today <= c.valid_to < today + timedelta(days=EXPIRING_DAYS) for c, _ in cts),
            "debit": round(sum(v[0] for v in bal.values()), 2), "credit": round(sum(v[1] for v in bal.values()), 2),
            "plan_pct": _pct(fact, exp)}


async def _ctr_topic(db: AsyncSession, scope, w: Window, now: datetime) -> dict:
    p = w.prev()
    today = local(now).date()
    cts = await _contracts(db, scope)
    evs = await _ctr_events(db, scope)
    led = await _ledger(db, scope)
    at_c, at_p = min(w.d1 - timedelta(days=1), today), min(p.d1 - timedelta(days=1), today)
    bal_c, bal_p = _balances(led, at_c), _balances(led, at_p)
    plans = {c.id: x for c, _ in cts if (x := _plan(led, c, today)) is not None and x[1] > 0}
    a = _ctr_kpis(cts, w, today, bal_c, list(plans.values()), evs)
    b = _ctr_kpis(cts, p, today, bal_p, [], evs)
    kpis = [_kpi("signed", a["signed"], b["signed"], "cnt"), _kpi("created", a["created"], b["created"], "cnt"),
            _kpi("review", a["review"], b["review"], "cnt"), _kpi("review_ok", a["review_ok"], b["review_ok"], "cnt"),
            _kpi("sent", a["sent"], b["sent"], "cnt"), _kpi("approved", a["approved"], b["approved"], "cnt"),
            _kpi("returned", a["returned"], b["returned"], "cnt", False), _kpi("in_process", a["in_process"], None, "cnt"),
            _kpi("awaiting", a["awaiting"], None, "cnt", False), _kpi("d_total", a["d_total"], b["d_total"], "day", False),
            _kpi("expiring", a["expiring"], None, "cnt", False), _kpi("debit", a["debit"], b["debit"], "som", False),
            _kpi("credit", a["credit"], b["credit"], "som"), _kpi("plan_pct", a["plan_pct"], None, "pct")]
    reg = await _registry(db, scope)
    covered = await _covered_stirs(db) if reg else set()
    inproc = await _covered_stirs(db, IN_PROCESS) if reg else set()
    oked_card = _coverage(reg, covered, inproc)
    kpis.append(_kpi("coverage", oked_card["pct"] if oked_card else None, None, "pct"))
    reg_d: dict[int, list] = defaultdict(list)
    for x in reg:
        reg_d[x[0]].append(x)
    sc, sp = defaultdict(int), defaultdict(int)
    types = defaultdict(int)
    sign = defaultdict(int)
    for c, _ in cts:
        if _made(c, w.d0, w.d1):
            sc[_key(w, ctr_day(c))] += 1
            types[c.type.value] += 1
            sign["electronic" if c.sign_method == "electronic" else (c.paper_reason or "none")] += 1
        if _made(c, p.d0, p.d1):
            sp[_key(p, ctr_day(c))] += 1
    dist, regs = await _units(db, scope)
    by_d: dict[int, list] = defaultdict(list)
    for x in cts:
        by_d[x[1]].append(x)
    cust_d = {cid: c.district_id for cid, c in led.customers.items()}
    bal_d: dict[int, dict] = defaultdict(dict)
    for cid, v in bal_c.items():
        bal_d[cust_d[cid]][cid] = v
    plan_d: dict[int, dict] = defaultdict(lambda: {k: 0 for k in PLAN})
    plan_v: dict[int, list] = defaultdict(list)
    for c, d in cts:
        if c.id in plans:
            plan_d[d][_plan_level(*plans[c.id])] += 1
            plan_v[d].append(plans[c.id])
    trend: dict[int, list[int]] = defaultdict(lambda: [0] * 8)
    for c, d in cts:
        if c.status in SIGNED and (i := _week_idx(w.d1, ctr_day(c))) is not None:
            trend[d][i] += 1
    def vals(u: Unit) -> dict:
        cs = _pick(by_d, u.ids)
        m = _ctr_kpis(cs, w, today, {k: v for i in u.ids for k, v in bal_d.get(i, {}).items()}, _pick(plan_v, u.ids), evs)
        cv = _coverage(_pick(reg_d, u.ids), covered, inproc)
        m["coverage"], m["uncovered"] = (cv["pct"], cv["total"] - cv["contracted"]) if cv else (None, None)
        return {"values": m, "trend": _tsum(trend, u.ids), "parts": [sum(c.status == s for c, _ in cs) for s in CT_STATUSES]}
    rows = [_urow(u, vals(u)) for u in dist]
    return {"kpis": kpis, "series": _series(w, sc, sp),
            "charts": {"status": [{"name": r["name"], "parts": r.pop("parts")} for r in rows],
                       "funnel": [{"name": r["name"], "parts": [r["values"][k] for k in ("review", "review_ok", "sent", "signed", "approved")]}
                                  for r in rows],
                       "durations": [{"key": k, "value": a[k]} for k in DURS if a[k] is not None],
                       "sign": [{"key": k, "value": v} for k, v in sorted(sign.items(), key=lambda x: -x[1])],
                       "type": [{"key": k, "value": v} for k, v in sorted(types.items(), key=lambda x: -x[1])],
                       "balance": [{"name": r["name"], "parts": [r["values"]["debit"], r["values"]["credit"]]} for r in rows],
                       "plan": [{"name": d.name, "parts": [plan_d[d.id][k] for k in PLAN]} for d in dist],
                       "oked": oked_card},  # reestr yuklanmagan bo'lsa — None
            "oked_table": _oked_table(dist, regs, reg_d, covered, inproc) if reg else None,
            "districts": rows, "regions": [_urow(u, vals(u), True) for u in regs]}


def _oked_cells(reg: list[tuple], covered: set[str], inproc: set[str]) -> dict:
    """OKED bo'limi → [reestrda (faol), imzolangan, jarayonda]; «total» — jami."""
    m: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for _, stir, oked, _, status in reg:
        if status != "active":
            continue
        c = stir in covered
        for k in (okd.section(oked) or "?", "total"):
            v = m[k]
            v[0] += 1
            v[1] += c
            v[2] += (not c) and stir in inproc
    return dict(m)


def _oked_table(dist: list[Unit], regs: list[Unit], reg_d: dict, covered: set[str], inproc: set[str]) -> dict:
    """B4: Tuman × OKED bo'limi (A–U, «?» — OKEDsiz) — har katak [reestrda, imzolangan, jarayonda]; viloyat va jami qatorlari.
    Reestr yuklanmagan tuman — `has_reg: false`."""
    cols = [x[0] for x in okd.SECTIONS] + ["?"]
    def row(u: Unit, kind: str) -> dict:
        r = _pick(reg_d, u.ids)
        return {"kind": kind, "id": u.id, "region_id": u.region_id if kind == "district" else u.id, "name": u.name,
                "has_reg": bool(r), "cells": _oked_cells(r, covered, inproc)}
    allr = [x for lst in reg_d.values() for x in lst]
    return {"cols": cols, "districts": [row(u, "district") for u in dist], "regions": [row(u, "region") for u in regs],
            "total": {"kind": "total", "name": "", "has_reg": bool(allr), "cells": _oked_cells(allr, covered, inproc)}}


# ---------- reestr bo'yicha qamrov (S1c-3): faol subyektlar (faoliyatsizlar maxrajga kirmaydi) vs shartnoma tuzilganlar (STIR) ----------
async def _registry(db: AsyncSession, scope) -> list[tuple[int, str, str | None, int | None, str]]:
    q = select(RegistryEntity.district_id, RegistryEntity.stir, RegistryEntity.oked, RegistryEntity.sector, RegistryEntity.status)
    if scope is not None:
        q = q.where(RegistryEntity.district_id.in_(scope))
    return [tuple(r) for r in (await db.execute(q)).all()]


async def _covered_stirs(db: AsyncSession, statuses=SIGNED) -> set[str]:
    """Shartnomasi bor korxonalar STIR'i (B3: faqat kontragent imzolagan — imzolangan / tasdiqlangan) — tumanidan qat'i nazar.
    `statuses=IN_PROCESS` — jarayondagilar (tekshiruv / tayyor / yuborilgan)."""
    from sqlalchemy.orm import aliased
    head = aliased(Customer)  # D3a: filial — bosh tashkilot STIR'i bo'yicha qamralgan
    stir = func.coalesce(Customer.stir, head.stir)
    q = (select(stir).join(Contract, Contract.customer_id == Customer.id).outerjoin(head, head.id == Customer.parent_id)
         .where(Contract.status.in_(statuses), stir.is_not(None)))
    return {s for (s,) in (await db.execute(q)).all()}


def _coverage(reg: list[tuple], covered: set[str], inproc: set[str] = frozenset()) -> dict | None:
    """Qamrov: faqat imzolangan shartnomalar; `in_process` — shartnomasi hali jarayonda (tekshiruv / tayyor / yuborilgan)."""
    if not reg:
        return None
    act = [x for x in reg if x[4] == "active"]
    sec: dict[int, list[int]] = {k: [0, 0, 0] for k in (*okd.SECTORS, 0)}
    part: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for _, stir, oked, sector, _ in act:
        c = stir in covered
        ip = not c and stir in inproc
        for v in (sec[sector or 0], part[okd.section(oked) or "?"]):
            v[0] += 1
            v[1] += c
            v[2] += ip
    n, cn = len(act), sum(1 for x in act if x[1] in covered)
    ipn = sum(1 for x in act if x[1] not in covered and x[1] in inproc)
    return {"total": n, "contracted": cn, "in_process": ipn, "idle": len(reg) - n, "pct": _pct(cn, n),
            "sectors": [{"key": k, "total": v[0], "contracted": v[1], "in_process": v[2]} for k, v in sec.items() if v[0]],
            "sections": [{"key": k, "total": v[0], "contracted": v[1], "in_process": v[2]} for k, v in sorted(part.items())]}


async def uncovered(db: AsyncSession, user: User, district_id: int | None = None, sector: int | None = None,
                    section: str | None = None, region_id: int | None = None) -> dict:
    """Shartnomasiz faol subyektlar — legal'ning ish ro'yxati (soha / OKED bo'limi bo'yicha; B4: viloyat bo'yicha ham)."""
    _check(user, "ctr")
    scope = _scope(user, district_id)
    if region_id is not None:
        ids = {d.id for d in await _districts(db, scope) if d.region_id == region_id}
        scope = ids or {-1}
    q = select(RegistryEntity).where(RegistryEntity.status == "active")
    if scope is not None:
        q = q.where(RegistryEntity.district_id.in_(scope))
    if sector is not None:
        q = q.where(RegistryEntity.sector.is_(None) if sector == 0 else RegistryEntity.sector == sector)
    covered = await _covered_stirs(db)
    inproc = await _covered_stirs(db, IN_PROCESS)
    rows = [e for e in (await db.execute(q)).scalars() if e.stir not in covered
            and (section is None or (okd.section(e.oked) or "?") == section)]
    rows.sort(key=lambda e: (e.district_id, e.name))
    names = {d.id: d.name for d in await _districts(db, scope)}
    return {"total": len(rows), "limit": RECORDS_LIMIT,
            "rows": [{"id": e.id, "district": names.get(e.district_id, ""), "stir": e.stir, "name": e.name, "oked": e.oked, "sector": e.sector,
                      "address": e.address, "phone": e.phone, "director": e.director, "employees": e.employees,
                      "in_process": e.stir in inproc}
                     for e in rows[:RECORDS_LIMIT]]}


async def _ctr_staff(db: AsyncSession, district_id: int, w: Window) -> list[dict]:
    """Xodim (shartnomani tuzgan legal) — davrdagi bosqichlar, hozir jarayonda, o'rtacha to'liq muddat (tekshiruvdan tasdiqqacha)."""
    evs = await _ctr_events(db, {district_id})
    st: dict[int, dict] = defaultdict(lambda: {**{k: 0 for k in STAGES}, "in_process": 0, "days": []})
    for c, _ in await _contracts(db, {district_id}):
        if not c.created_by_id:
            continue
        stages = _stage_set(c, evs, w)
        if not stages and c.status not in IN_PROCESS:
            continue
        s = st[c.created_by_id]
        for k in STAGES:
            s[k] += k in stages
        s["in_process"] += c.status in IN_PROCESS
        if (d := _durations(c, evs, w).get("d_total")) is not None:
            s["days"].append(d)
    users = await _users(db, set(st))
    out = [{"user_id": uid, "name": users[uid].full_name if uid in users else f"#{uid}", "role": users[uid].role.value if uid in users else None,
            "values": {k: v for k, v in s.items() if k != "days"} | {"approve_days": _avg(s["days"])}}
           for uid, s in st.items()]
    return sorted(out, key=lambda x: (-x["values"]["signed"], -x["values"]["created"]))


async def _ctr_records(db: AsyncSession, district_id: int, staff_id: int, w: Window) -> list[dict]:
    evs = await _ctr_events(db, {district_id})
    rows = [(c, st) for c, _ in await _contracts(db, {district_id}) if c.created_by_id == staff_id
            and ((st := _stage_set(c, evs, w)) or c.status in IN_PROCESS)]
    rows.sort(key=lambda x: (max((at for _, at in evs.get(x[0].id, ())), default=x[0].created_at), x[0].id), reverse=True)
    rows = rows[:RECORDS_LIMIT]
    custs = {c.id: c for c in (await db.execute(select(Customer).where(Customer.id.in_({c.customer_id for c, _ in rows} or {-1})))).scalars()}
    return [{"id": c.id, "number": c.display_number, "customer_id": c.customer_id, "customer": custs[c.customer_id].name if c.customer_id in custs else "",
             "day": ctr_day(c).isoformat(), "type": c.type.value, "status": c.status, "source": c.source,
             "valid_to": c.valid_to.isoformat(), "stages": [k for k in STAGES if k in st], "platform_id": c.platform_id,
             "paper_reason": c.paper_reason, "days": _durations(c, evs, w).get("d_total")} for c, st in rows]


# =====================================================================
# Umumiy kirish nuqtalari
# =====================================================================
ORDER_PREFS = {"topics": "stats_topics", "roles": "stats_roles"}


def _prefs(user: User) -> dict:
    try:
        v = json.loads(user.prefs or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _ordered(keys: list[str], order: object) -> list[str]:
    """Foydalanuvchi tartibi: saqlangan kalitlar o'z joyida, noma'lumlari tashlanadi, yangi mavzular oxirida."""
    saved = [k for k in order if k in keys] if isinstance(order, list) else []
    return saved + [k for k in keys if k not in saved]


async def overview(user: User) -> dict:
    from app.services.stats_roles import READY as RV
    p = _prefs(user)
    ck = p.get(COV_KPIS)
    return {"topics": [{"key": t, "ready": t in READY} for t in _ordered(topics_for(user), p.get("stats_topics"))], "periods": list(PERIODS),
            "roles": [{"key": v, "ready": v in RV} for v in _ordered(views_for(user), p.get("stats_roles"))],
            "cov_kpis": {k: v for k, v in ck.items() if k in COV_SUBS and isinstance(v, list)} if isinstance(ck, dict) else {}}


COV_KPIS, COV_SUBS, COV_KPI_MAX = "stats_cov_kpis", ("mfy", "msp", "kon"), 8


async def set_cov_kpis(db: AsyncSession, user: User, sub: str, keys: list[str]) -> dict:
    """Qamrov: jadval ustunlaridan tepaga chiqarilgan KPI kartalari — har foydalanuvchiga, har tabga (mfy / msp / kon) alohida."""
    from app.services import stats_cov
    _check(user, "cov")
    if sub not in COV_SUBS:
        raise invalid("bad_sub", "sub: mfy, msp, kon")
    ncp = len((await cov_settings.get(db))["checkpoints"])
    allowed = [k for k, _, _ in stats_cov.kpis_keys(ncp) if (k.startswith(f"{sub}_") if sub != "mfy" else not k.startswith(stats_cov.KINDS))]
    if len(keys) > COV_KPI_MAX or len(set(keys)) != len(keys) or any(k not in allowed for k in keys):
        raise invalid("bad_kpi", "Noma'lum, takroriy yoki ko'p KPI")
    p = _prefs(user)
    ck = p.get(COV_KPIS) if isinstance(p.get(COV_KPIS), dict) else {}
    p[COV_KPIS] = ck | {sub: keys}
    user.prefs = json.dumps(p)
    await db.commit()
    return await overview(user)


async def set_order(db: AsyncSession, user: User, kind: str, keys: list[str]) -> dict:
    """Orolchadagi tugmalar tartibi — faqat o'zi uchun (S7). kind: topics | roles; kalitlar — foydalanuvchiga ochiq mavzular."""
    if kind not in ORDER_PREFS:
        raise invalid("bad_kind", "kind: topics | roles")
    allowed = topics_for(user) if kind == "topics" else views_for(user)
    if len(set(keys)) != len(keys) or any(k not in allowed for k in keys):
        raise invalid("bad_topic", "Noma'lum yoki takroriy mavzu")
    p = _prefs(user)
    p[ORDER_PREFS[kind]] = keys
    user.prefs = json.dumps(p)
    await db.commit()
    return await overview(user)


async def topic(db: AsyncSession, user: User, key: str, period: str, d_from: date | None = None, d_to: date | None = None,
                district_id: int | None = None, now: datetime | None = None) -> dict:
    _check(user, key)
    now = now or utcnow()
    w = window(period, d_from, d_to, now)
    scope = _scope(user, district_id)
    if key == "tex":
        from app.services import stats_tex
        body = await stats_tex.topic(db, scope, w, now, sys.modules[__name__])
    elif key.startswith("r_"):
        from app.services import stats_roles
        body = await stats_roles.topic(db, key, scope, w, now, sys.modules[__name__])
    elif key in ("cov", "wrk", "ident"):
        mod = _mod(key)
        body = await mod.topic(db, scope, w, now, sys.modules[__name__])
    else:
        body = await {"req": _req_topic, "pay": _pay_topic, "ctr": _ctr_topic}[key](db, scope, w, now)
    return {"topic": key, "period": period, "from": w.d0.isoformat(), "to": (w.d1 - timedelta(days=1)).isoformat(),
            "prev_from": w.prev().d0.isoformat(), "prev_to": (w.prev().d1 - timedelta(days=1)).isoformat(), **body}


async def tex_agent_file(db: AsyncSession, user: User, period: str, d_from: date | None = None, d_to: date | None = None,
                         district_id: int | None = None, now: datetime | None = None) -> tuple[bytes, date]:
    """Texnika — agent formatidagi oylik fayl (davr oxiri kunining oyi): doiradagi barcha tumanlar bloklari, viloyat tartibida."""
    from app.services.gps import texnika_view
    _check(user, "tex")
    w = window(period, d_from, d_to, now or utcnow())
    dist, regs = await _units(db, _scope(user, district_id))
    order = {r.id: i for i, r in enumerate(regs)}
    ds = sorted(dist, key=lambda u: (order.get(u.region_id, 0), u.name))
    day = w.d1 - timedelta(days=1)
    return await texnika_view.export_month(db, [(u.id, u.name) for u in ds], day), day


def _mod(key: str):
    from app.services import stats_cov, stats_ident, stats_wrk
    return {"cov": stats_cov, "wrk": stats_wrk, "ident": stats_ident}[key]


async def cov_agent_file(db: AsyncSession, user: User, period: str, d_from: date | None = None, d_to: date | None = None,
                         district_id: int | None = None, now: datetime | None = None) -> tuple[bytes, date]:
    """Qamrov — agent formatidagi oylik fayllar (davr oxiri kunining oyi) zip'da: har tuman MFY, МСП, konteyner."""
    from app.services import stats_cov
    _check(user, "cov")
    now = now or utcnow()
    w = window(period, d_from, d_to, now)
    dist, regs = await _units(db, _scope(user, district_id))
    order = {r.id: i for i, r in enumerate(regs)}
    ds = sorted(dist, key=lambda u: (order.get(u.region_id, 0), u.name))
    day = w.d1 - timedelta(days=1)
    return await stats_cov.agent_zip(db, [(u.id, u.name) for u in ds], day, now), day


def _month_day(month: str | None, now: datetime) -> date:
    """«YYYY-MM» → oyning hisob kuni: joriy oy — bugun (Toshkent), o'tgan oy — oxirgi kuni."""
    today = (now + timedelta(hours=5)).date()
    if not month:
        return today
    m = re.fullmatch(r"(\d{4})-(\d{2})", month)
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise invalid("bad_month", "Oy: YYYY-MM")
    first = date(int(m.group(1)), int(m.group(2)), 1)
    if first > today:
        raise invalid("bad_month", "Kelajak oy")
    nxt = (first + timedelta(days=32)).replace(day=1)
    return min(today, nxt - timedelta(days=1))


async def agent_mfy(db: AsyncSession, user: User, district_id: int, month: str | None = None, sheet: str | None = None,
                    now: datetime | None = None) -> dict:
    """S6a: MFY qamrovi — agent Excel'idagi varaqlar brauzer uchun: «Соатлик» (kun bloklari, eng yangisi tepada) yoki haftalik varaq.
    Ma'lumot Excel bilan bir xil manbadan (coverage_view.hourly_table / weeks_data)."""
    _check(user, "cov")
    access.check_scope(user, district_id)
    return await agent_mfy_data(db, district_id, month, sheet, now)


async def agent_mfy_data(db: AsyncSession, district_id: int, month: str | None = None, sheet: str | None = None,
                         now: datetime | None = None) -> dict:
    """agent_mfy ma'lumoti (huquq tekshiruvisiz) — Statistika va GPS «kitob» (W2) uchun bitta manba."""
    from app.services.gps import coverage_view as cv
    now = now or utcnow()
    day = _month_day(month, now)
    wk = await cv.weeks_data(db, district_id, day)
    st = await cov_settings.get(db)
    sheets = [{"key": "hourly", "label": "Соатлик"}] + [{"key": w["key"], "label": w["label"]} for w in wk["weeks"]]
    sheet = sheet or "hourly"
    out = {"district_id": district_id, "month": f"{day:%Y-%m}", "day": day, "sheets": sheets, "sheet": sheet,
           "vmax": wk["vmax"], "checkpoints": st["checkpoints"], "workday": st["workday"]}
    if sheet == "weeks":  # faqat varaqlar ro'yxati (GPS kitobi: Oy rejimida hafta tugmalari)
        return out
    if sheet == "month":  # K1: oyning barcha haftalik varaqlari (GPS kitobi — mahalla × hafta jadvali)
        out["weeks_all"] = wk["weeks"]
        return out
    if sheet == "hourly":
        blocks = []
        for d in reversed(await cv.month_days(db, district_id, day)):
            h = await cv.hourly(db, district_id, d, now)
            tb = cv.hourly_table(h)
            for r in tb["rows"]:
                r.pop("first_in_ts", None)
            blocks.append({"day": d, "wd": cv.HAFTA[d.weekday()], "computed_at": h["computed_at"], "final": h["final"],
                           "workday": h["workday"], "mahallas": len(h["groups"]), **tb})
        out["hourly"] = blocks
    else:
        w = next((w for w in wk["weeks"] if w["key"] == sheet), None)
        if w is None:
            raise not_found("sheet")
        out["week"] = w
    return out


async def drill(db: AsyncSession, user: User, key: str, period: str, district_id: int, staff_id: int | None = None,
                d_from: date | None = None, d_to: date | None = None, now: datetime | None = None, sub: str = "mfy") -> dict:
    """Tuman → xodimlar (staff_id yo'q) yoki xodim → yozuvlar. Qamrov'da sub: mfy | msp | kon (staff_id — mahalla / obyekt)."""
    _check(user, key)
    now = now or utcnow()
    w = window(period, d_from, d_to, now)
    access.check_scope(user, district_id)
    if key == "cov":
        from app.services import stats_cov
        if sub not in ("mfy", "msp", "kon"):
            raise invalid("bad_sub", "sub: mfy, msp, kon")
        if staff_id is None:
            return {"level": "staff", "sub": sub, "rows": await stats_cov.staff(db, district_id, w, sub, now)}
        return {"level": "records", "sub": sub, "rows": await stats_cov.records(db, district_id, staff_id, w, sub, now, RECORDS_LIMIT),
                "limit": RECORDS_LIMIT}
    if key.startswith("r_"):  # S5: Tuman → xodimlar (shu rol) → yozuvlar
        from app.services import stats_roles
        h = sys.modules[__name__]
        if staff_id is None:
            return {"level": "staff", "rows": await stats_roles.staff(db, key, district_id, w, now, h)}
        return {"level": "records", "rows": await stats_roles.records(db, key, district_id, staff_id, w, now, h, RECORDS_LIMIT),
                "limit": RECORDS_LIMIT}
    if key in ("wrk", "ident"):  # Tuman → xodimlar → amallar / korxonalar
        mod, h = _mod(key), sys.modules[__name__]
        if staff_id is None:
            return {"level": "staff", "rows": await mod.staff(db, district_id, w, h)}
        return {"level": "records", "rows": await mod.records(db, district_id, staff_id, w, h, RECORDS_LIMIT), "limit": RECORDS_LIMIT}
    if key == "tex":  # Tuman → mashinalar («Жами») → mashina kunlari (kunlik varaq); staff_id — mashina
        from app.services import stats_tex
        if staff_id is None:
            return {"level": "staff", "rows": await stats_tex.vehicles(db, district_id, w)}
        return {"level": "records", "rows": await stats_tex.days(db, district_id, staff_id, w, RECORDS_LIMIT), "limit": RECORDS_LIMIT}
    if staff_id is None:
        staff = await (_req_staff(db, district_id, w, now) if key == "req" else _ctr_staff(db, district_id, w) if key == "ctr"
                       else _pay_staff(db, district_id, w))
        return {"level": "staff", "rows": staff}
    recs = await (_req_records(db, district_id, staff_id, w, now) if key == "req" else _ctr_records(db, district_id, staff_id, w) if key == "ctr"
                  else _pay_records(db, district_id, staff_id, w))
    return {"level": "records", "rows": recs, "limit": RECORDS_LIMIT}
