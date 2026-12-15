"""Statistika › Shartnomalar v4 (qaror 2026-12-12, wireframe admin_stats_ctr_v4): ① kiritilganlar (kun / hafta / oy / yil) va
Viloyat → Tuman → Xodim → shartnomalar, ② korxona turlari qamrovi (reestr ↔ shartnomalar), ③ summa (davr + top-10 oy), ④ voronka va muddatlar.

Doira — stats_topics bilan bir xil: admin hammasi, manager / legal o'z tumanlari. «Kiritilgan» — shartnoma yaratilgan vaqt (import ham, arxivdagilar emas).
Summa — `contracts.totals(...)["total"]` (QQS bilan).
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.db.base import utcnow
from app.models import AppSetting, Contract, Customer, District, RegistryEntity, User
from app.services import business_types as bt
from app.services.registry_sync import REGISTRY
from app.services import registry_compare as rc
from app.services import stats_topics as st
from app.services.contracts import STATUS_ORDER, totals
from app.services.normalize import key as text_key

STATUS_COLS = ("draft", "review", "sent", "signed", "approved", "returned")  # review — tekshiruv + ruxsat (ready)
PAGE = 10


def _sum(c: Contract) -> float:
    return float(totals(c.type, c.price, c.annual_volume, c.annual_trips, c.valid_from, c.valid_to)["total"])


def _order(rows: list[dict], cols: tuple[str, ...], sort: str | None, desc: bool, rank: dict[str, dict] | None = None) -> list[dict]:
    """Ustun bo'yicha tartib (bo'sh qiymat doim oxirida); sort yo'q — kelgan tartib."""
    if not sort:
        return rows
    if sort not in cols:
        raise invalid("bad_sort", "Tartib: " + ", ".join(cols))
    val = lambda r: (rank or {}).get(sort, {}).get(r[sort], r[sort])  # noqa: E731
    norm = lambda v: text_key(v) if isinstance(v, str) else v  # noqa: E731
    full = [r for r in rows if r[sort] not in (None, "")]
    return sorted(full, key=lambda r: norm(val(r)), reverse=desc) + [r for r in rows if r[sort] in (None, "")]


def _find(rows: list[dict], cols: tuple[str, ...], q: str | None) -> list[dict]:
    """Qidiruv: har so'z biror ustunda (kirill / lotin farqsiz)."""
    words = text_key(q).split()
    return [r for r in rows if all(w in " ".join(text_key(str(r[c] or "")) for c in cols) for w in words)] if words else rows


def _col(status: str) -> str | None:
    return "review" if status == "ready" else status if status in STATUS_COLS else None


async def _scope(db: AsyncSession, user: User, district_id: int | None, region_id: int | None) -> set[int] | None:
    st._check(user, "ctr")
    scope = st._scope(user, district_id)
    if region_id is not None and district_id is None:
        scope = {d.id for d in await st._districts(db, scope) if d.region_id == region_id} or {-1}
    return scope


# =====================================================================
# ① Kiritilganlar
# =====================================================================
def _period(kind: str, value: str | None, today: date) -> tuple[date, date]:
    try:
        if kind == "day":
            d0 = date.fromisoformat(value) if value else today
            return d0, d0 + timedelta(days=1)
        if kind == "week":
            d = date.fromisoformat(value) if value else today
            d0 = d - timedelta(days=d.weekday())
            return d0, d0 + timedelta(days=7)
        if kind == "month":
            d0 = date.fromisoformat(f"{value}-01") if value else today.replace(day=1)
            return d0, (d0 + timedelta(days=32)).replace(day=1)
        if kind == "year":
            y = int(value) if value else today.year
            return date(y, 1, 1), date(y + 1, 1, 1)
    except ValueError as e:
        raise invalid("bad_date", "Sana noto'g'ri") from e
    raise invalid("bad_kind", "kind: day, week, month, year")


def _prev(kind: str, d0: date) -> tuple[date, date]:
    if kind == "day":
        return d0 - timedelta(days=1), d0
    if kind == "week":
        return d0 - timedelta(days=7), d0
    if kind == "year":
        return date(d0.year - 1, 1, 1), d0
    p0 = (d0 - timedelta(days=1)).replace(day=1)
    return p0, d0


def _card(kind: str, value: str | None, created: list[datetime], now: datetime) -> dict:
    loc_now = st.local(now)
    today = loc_now.date()
    d0, d1 = _period(kind, value, today)
    if d0 > today:
        raise invalid("bad_month", "Kelajak davr")
    p0, p1 = _prev(kind, d0)
    current = d0 <= today < d1
    elapsed = loc_now.replace(tzinfo=None) - datetime.combine(d0, datetime.min.time())  # joriy davrda — oldingisi ham shu vaqtgacha
    n = 24 if kind == "day" else 12 if kind == "year" else (d1 - d0).days
    bins = [0] * n
    total = prev = 0
    for at in created:
        loc = st.local(at)
        ld = loc.date()
        if d0 <= ld < d1:
            total += 1
            bins[loc.hour if kind == "day" else ld.month - 1 if kind == "year" else (ld - d0).days] += 1
        elif p0 <= ld < p1 and (not current or loc.replace(tzinfo=None) - datetime.combine(p0, datetime.min.time()) <= elapsed):
            prev += 1
    now_idx = (loc_now.hour if kind == "day" else today.month - 1 if kind == "year" else (today - d0).days) if current else None
    labels = ([f"{h:02d}:00" for h in range(24)] if kind == "day" else [f"{m:02d}.{d0.year}" for m in range(1, 13)] if kind == "year"
              else [(d0 + timedelta(days=i)).strftime("%d.%m") for i in range(n)])
    return {"kind": kind, "from": d0.isoformat(), "to": (d1 - timedelta(days=1)).isoformat(), "prev_from": p0.isoformat(),
            "prev_to": (p1 - timedelta(days=1)).isoformat(), "current": current, "total": total, "prev": prev, "bins": bins,
            "labels": labels, "now_idx": now_idx}


async def entered(db: AsyncSession, user: User, day: str | None = None, week: str | None = None, month: str | None = None,
                  district_id: int | None = None, region_id: int | None = None, now: datetime | None = None, year: str | None = None) -> dict:
    now = now or utcnow()
    scope = await _scope(db, user, district_id, region_id)
    created = [c.created_at for c, _ in await st._contracts(db, scope)]
    return {"day": _card("day", day, created, now), "week": _card("week", week, created, now), "month": _card("month", month, created, now),
            "year": _card("year", year, created, now)}


async def _custs(db: AsyncSession, contracts: list[Contract]) -> dict[int, Customer]:
    ids = sorted({c.customer_id for c in contracts})
    out: dict[int, Customer] = {}
    for i in range(0, len(ids), 1000):
        out |= {x.id: x for x in (await db.execute(select(Customer).where(Customer.id.in_(ids[i:i + 1000])))).scalars()}
    return out


async def entered_drill(db: AsyncSession, user: User, kind: str, value: str | None = None, district_id: int | None = None,
                        region_id: int | None = None, staff_id: int | None = None, offset: int = 0, now: datetime | None = None,
                        limit: int = PAGE, q: str | None = None, sort: str | None = None, desc: bool = False) -> dict:
    """Viloyatlar (filtrsiz) → tumanlar (region_id) → xodimlar (district_id) → shartnomalar (district_id + staff_id, 10 tadan)."""
    now = now or utcnow()
    d0, d1 = _period(kind, value, st.local(now).date())
    scope = await _scope(db, user, district_id, region_id)
    rows = [(c, d) for c, d in await st._contracts(db, scope) if d0 <= st.local(c.created_at).date() < d1]
    if staff_id is not None:
        if district_id is None:
            raise invalid("district_required", "Tuman tanlanmagan")
        want = staff_id or None  # 0 — muallifsiz (import / tizim)
        mine = sorted((c for c, _ in rows if c.created_by_id == want), key=lambda c: (c.created_at, c.id), reverse=True)
        custs = await _custs(db, mine)
        regs_ = await rc.states(db, list(custs.values()))
        recs = [{"id": c.id, "number": c.display_number, "customer_id": c.customer_id, "customer": (cu.parent or cu).name, "stir": (cu.parent or cu).stir,
                 "created_at": c.created_at.isoformat(), "type": c.type.value, "status": c.status, "source": c.source, "sum": round(_sum(c), 2),
                 "registry": regs_[c.customer_id]} for c in mine if (cu := custs.get(c.customer_id))]
        recs = _order(_find(recs, ("number", "customer", "stir"), q), ("number", "customer", "created_at", "type", "status", "sum", "registry"), sort, desc,
                      {"status": {x: i for i, x in enumerate(STATUS_ORDER)}, "registry": {"none": 0, "diff": 1, "match": 2}})
        return {"level": "records", "total": len(recs), "offset": offset, "page": limit, "rows": recs[offset:offset + limit]}

    custs = await _custs(db, [c for c, _ in rows])
    states = await rc.states(db, list(custs.values()))

    def agg(items) -> dict:
        v = {"n": 0, "sum": 0.0, **{k: 0 for k in STATUS_COLS}, **{f"reg_{k}": 0 for k in ("match", "diff", "none")}}
        for c in items:
            v["n"] += 1
            v[f"reg_{states.get(c.customer_id, 'none')}"] += 1
            v["sum"] += _sum(c)
            if col := _col(c.status):
                v[col] += 1
        v["sum"] = round(v["sum"], 2)
        return v

    if district_id is not None:
        by: dict[int | None, list] = defaultdict(list)
        for c, _ in rows:
            by[c.created_by_id].append(c)
        users = await st._users(db, {k for k in by if k})
        out = [{"user_id": uid, "name": users[uid].full_name if uid in users else "—", "role": users[uid].role.value if uid in users else None,
                **agg(cs)} for uid, cs in by.items()]
        level = "staff"
    else:
        dist, regs = await st._units(db, scope)
        in_reg = dict((await db.execute(select(RegistryEntity.district_id, func.count()).where(
            RegistryEntity.origin == REGISTRY, RegistryEntity.status == "active").group_by(RegistryEntity.district_id))).all())
        by_d: dict[int, list] = defaultdict(list)
        for c, d in rows:
            by_d[d].append(c)
        if region_id is not None:
            out = [{"district_id": u.id, "name": u.name, **agg(by_d.get(u.id, [])), "registry": in_reg.get(u.id, 0)} for u in dist]
            level = "districts"
        else:
            out = [{"region_id": u.id, "name": u.name, **agg([c for i in u.ids for c in by_d.get(i, [])]),
                    "registry": sum(in_reg.get(i, 0) for i in u.ids)} for u in regs]
            level = "regions"
    out.sort(key=lambda r: (-r["n"], r["name"]))
    return {"level": level, "from": d0.isoformat(), "to": (d1 - timedelta(days=1)).isoformat(), "rows": out,
            "total": {**agg(c for c, _ in rows), **({"registry": sum(r["registry"] for r in out)} if level != "staff" else {})}}


async def registry(db: AsyncSession, user: User, contract_id: int) -> dict:
    st._check(user, "ctr")
    return await rc.detail(db, user, contract_id)


# =====================================================================
# ② Korxona turlari qamrovi
# =====================================================================
async def types(db: AsyncSession, user: User, district_id: int | None = None, region_id: int | None = None) -> dict:
    """Respublika (viloyatlar) → viloyat (tumanlar) → tuman (turlar). Har qatorda: reestrda (faol) / shartnoma bor / jarayonda."""
    scope = await _scope(db, user, district_id, region_id)
    rows = await bt.load(db)
    cls = bt.classifier(rows)
    q = select(RegistryEntity.district_id, RegistryEntity.stir, RegistryEntity.oked).where(RegistryEntity.status == "active")
    if scope is not None:
        q = q.where(RegistryEntity.district_id.in_(scope))
    reg = (await db.execute(q)).all()
    # K4: reestri yuklanmagan tuman (faqat shartnomadan qo'shilganlar) — foizi chalg'itadi: jamiga kirmaydi, «reestr yuklanmagan»
    lq = select(RegistryEntity.district_id).where(RegistryEntity.origin == REGISTRY).distinct()
    if scope is not None:
        lq = lq.where(RegistryEntity.district_id.in_(scope))
    loaded = set((await db.execute(lq)).scalars())
    if district_id is None:
        reg = [r for r in reg if r[0] in loaded]
    signed = await st._covered_stirs(db) if reg else set()
    inproc = await st._covered_stirs(db, st.IN_PROCESS) if reg else set()

    def cnt() -> dict:
        return {"total": 0, "signed": 0, "process": 0}

    by_d: dict[int, dict] = defaultdict(cnt)
    by_t: dict[int, dict] = defaultdict(cnt)
    for did, stir, oked in reg:
        s = stir in signed
        p = not s and stir in inproc
        for v in (by_d[did], by_t[cls(oked)] if district_id is not None else None):
            if v is not None:
                v["total"] += 1
                v["signed"] += s
                v["process"] += p
    tot = cnt()
    for v in by_d.values():
        for k in tot:
            tot[k] += v[k]
    if district_id is not None:
        d = await db.get(District, district_id)
        return {"level": "types", "district_id": district_id, "name": d.name if d else "", "region_id": d.region_id if d else None, **tot,
                "loaded": district_id in loaded,
                "rows": [{"type_id": r.id, "name_uz": r.name_uz, "name_ru": r.name_ru, "name_en": r.name_en, "is_other": r.is_other,
                          **by_t.get(r.id, cnt())} for r in rows if r.visible]}
    dist, regs = await st._units(db, scope)
    units = dist if region_id is not None else regs
    out = []
    for u in units:
        v = cnt()
        for i in u.ids:
            for k in v:
                v[k] += by_d.get(i, {}).get(k, 0)
        out.append({("district_id" if region_id is not None else "region_id"): u.id, "name": u.name, **v,
                    "districts": len(u.ids), "loaded": sum(i in loaded for i in u.ids)})
    out.sort(key=lambda r: (r["signed"] / r["total"] if r["total"] else 2, r["name"]))  # eng past qamrov yuqorida, reestrsizlar oxirida
    return {"level": "districts" if region_id is not None else "regions", **tot, "rows": out,
            "districts": sum(r["districts"] for r in out), "loaded": sum(r["loaded"] for r in out)}


async def type_list(db: AsyncSession, user: User, district_id: int, type_id: int, status: str = "none", offset: int = 0,
                    limit: int = PAGE, q: str | None = None, sort: str | None = None, desc: bool = False) -> dict:
    """Tur bo'yicha korxonalar: none — shartnomasiz, process — jarayonda, signed — shartnoma bor (10 tadan)."""
    if status not in ("none", "process", "signed"):
        raise invalid("bad_status", "status: none, process, signed")
    await _scope(db, user, district_id, None)
    rows = await bt.load(db)
    if not any(r.id == type_id for r in rows):
        raise invalid("btype_not_found", "Tur topilmadi")
    cls = bt.classifier(rows)
    ents = [e for e in (await db.execute(select(RegistryEntity).where(RegistryEntity.status == "active",
                                                                       RegistryEntity.district_id == district_id))).scalars()
            if cls(e.oked) == type_id]
    signed = await st._covered_stirs(db)
    inproc = await st._covered_stirs(db, st.IN_PROCESS)
    pick = {"signed": lambda e: e.stir in signed, "process": lambda e: e.stir not in signed and e.stir in inproc,
            "none": lambda e: e.stir not in signed and e.stir not in inproc}[status]
    cols = ("stir", "name", "oked", "address", "phone", "director")
    sel = [{"id": e.id, **{k: getattr(e, k) for k in cols}} for e in sorted((e for e in ents if pick(e)), key=lambda e: e.name)]
    sel = _order(_find(sel, cols, q), cols, sort, desc)
    return {"status": status, "total": len(sel), "offset": offset, "page": limit,
            "counts": {k: sum(1 for e in ents if f(e)) for k, f in (("none", lambda e: e.stir not in signed and e.stir not in inproc),
                                                                     ("process", lambda e: e.stir not in signed and e.stir in inproc),
                                                                     ("signed", lambda e: e.stir in signed))},
            "rows": sel[offset:offset + limit]}


# =====================================================================
# ③ Summa
# =====================================================================
def _in_mode(c: Contract, mode: str) -> tuple[bool, date]:
    """signed — tuzilgan (imzolangan sana), process — tuzilayotgan (loyiha … yuborilgan, kiritilgan sana)."""
    if mode == "signed":
        return c.status in st.SIGNED, st.ctr_day(c)
    return c.status in ("draft", *st.IN_PROCESS), st.local(c.created_at).date()


async def sums(db: AsyncSession, user: User, period: str, d_from: date | None = None, d_to: date | None = None, mode: str = "signed",
               month: str | None = None, district_id: int | None = None, region_id: int | None = None, now: datetime | None = None) -> dict:
    if mode not in ("signed", "process"):
        raise invalid("bad_mode", "mode: signed, process")
    now = now or utcnow()
    w = st.window(period, d_from, d_to, now)
    p = w.prev()
    scope = await _scope(db, user, district_id, region_id)
    today = st.local(now).date()
    m0 = date.fromisoformat(f"{month}-01") if month else today.replace(day=1)
    if m0 > today:
        raise invalid("bad_month", "Kelajak davr")
    m1 = (m0 + timedelta(days=32)).replace(day=1)
    cur, prv = defaultdict(float), defaultdict(float)
    n = s = ps = 0.0
    top: dict[int, list[float]] = defaultdict(lambda: [0.0, 0])
    for c, d in await st._contracts(db, scope):
        ok, day = _in_mode(c, mode)
        if not ok:
            continue
        v = _sum(c)
        if w.d0 <= day < w.d1:
            cur[st._key(w, day)] += v
            s += v
            n += 1
        elif p.d0 <= day < p.d1:
            prv[st._key(p, day)] += v
            ps += v
        if m0 <= day < m1:
            top[d][0] += v
            top[d][1] += 1
    names = {x.id: x.name for x in await st._districts(db, scope)}
    best = sorted(((k, v) for k, v in top.items() if k in names), key=lambda x: -x[1][0])[:10]
    return {"mode": mode, "from": w.d0.isoformat(), "to": (w.d1 - timedelta(days=1)).isoformat(),
            "sum": round(s, 2), "prev": round(ps, 2), "count": int(n), "avg": round(s / n, 2) if n else None,
            "series": st._series(w, cur, prv), "month": m0.strftime("%Y-%m"),
            "top": [{"district_id": k, "name": names[k], "sum": round(v[0], 2), "count": int(v[1])} for k, v in best]}


# =====================================================================
# ④ Voronka va muddatlar
# =====================================================================
FUNNEL = ("created", "review", "review_ok", "sent", "signed", "approved")
REACH = {"created": ("created", "imported"), "review": ("review",), "review_ok": ("review_ok",), "sent": ("sent",),
         "signed": ("didox_signed", "signed", "resubmitted"), "approved": ("approved",)}
# bosqich: (kirish hodisalari, chiqish hodisalari, hozirgi holat — kutayotganlar)
STAGE_DUR = {"s_draft": (("created",), ("review",), "draft"), "s_review": (("review",), ("review_ok", "returned"), "review"),
             "s_ready": (("review_ok",), ("sent",), "ready"), "s_counterparty": (("sent",), ("didox_signed", "signed", "didox_rejected"), "sent"),
             "s_approve": (("didox_signed", "signed", "resubmitted"), ("approved", "returned"), "signed")}
LIMITS_KEY = "ctr_stage_limits"
DEFAULT_LIMITS = {"s_draft": None, "s_review": 2, "s_ready": 1, "s_counterparty": 5, "s_approve": 3}


async def limits(db: AsyncSession) -> dict:
    import json
    row = await db.get(AppSetting, LIMITS_KEY)
    try:
        saved = json.loads(row.value) if row else {}
    except ValueError:
        saved = {}
    return {k: saved.get(k, v) if isinstance(saved, dict) else v for k, v in DEFAULT_LIMITS.items()}


async def funnel(db: AsyncSession, user: User, period: str, d_from: date | None = None, d_to: date | None = None,
                 district_id: int | None = None, region_id: int | None = None, now: datetime | None = None) -> dict:
    """Voronka: davrda yaratilgan shartnomalar qaysi bosqichgacha yetgani (hozirgacha). Muddatlar: davrda yakunlangan bosqichlar
    (o'rtacha / eng uzoq, kun), hozir shu bosqichda kutayotganlar va chegaradan oshganlari."""
    now = now or utcnow()
    w = st.window(period, d_from, d_to, now)
    scope = await _scope(db, user, district_id, region_id)
    cts = await st._contracts(db, scope)
    evs = await st._ctr_events(db, scope)
    lim = await limits(db)
    reach = {k: 0 for k in FUNNEL}
    returned = 0
    durs: dict[str, list[float]] = defaultdict(list)
    total: list[float] = []
    waiting = {k: 0 for k in STAGE_DUR}
    late = {k: 0 for k in STAGE_DUR}
    day = lambda a, b: (b - a).total_seconds() / 86400  # noqa: E731
    for c, _ in cts:
        ev = evs.get(c.id, [])
        acts = {a for a, _ in ev}
        if w.since <= c.created_at < w.until:
            for k in FUNNEL:
                if k == "created" or acts & set(REACH[k]) or (k == "signed" and c.status in st.SIGNED) or (k == "approved" and c.status == "approved"):
                    reach[k] += 1
            returned += bool(acts & {"returned", "didox_rejected"})
        # yakunlangan bosqichlar — chiqish hodisasi davrda
        last_in: dict[str, datetime] = {}
        first = None
        for a, at in ev:
            for k, (ins, outs, _) in STAGE_DUR.items():
                if a in outs and k in last_in and w.since <= at < w.until:
                    durs[k].append(day(last_in.pop(k), at))
                if a in ins:
                    last_in[k] = at
            first = first or (at if a in ("created", "review") else None)
            if a == "approved" and first and w.since <= at < w.until:
                total.append(day(first, at))
        # hozir kutayotganlar
        for k, (ins, _, status) in STAGE_DUR.items():
            if c.status != status or (k == "s_draft" and c.source != "flow"):
                continue
            waiting[k] += 1
            since = max((at for a, at in ev if a in ins), default=c.created_at)
            if lim.get(k) and day(since, now) > lim[k]:
                late[k] += 1
    r = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    stages = [{"key": k, "avg": r(durs[k]), "max": round(max(durs[k]), 1) if durs[k] else None, "waiting": waiting[k],
               "late": late[k] if lim.get(k) else None, "limit": lim.get(k)} for k in STAGE_DUR]
    return {"from": w.d0.isoformat(), "to": (w.d1 - timedelta(days=1)).isoformat(),
            "funnel": [{"key": k, "value": reach[k]} for k in FUNNEL], "returned": returned,
            "stages": stages, "total": {"avg": r(total), "max": round(max(total), 1) if total else None,
                                        "waiting": sum(waiting.values()), "late": sum(v for k, v in late.items() if lim.get(k))}}

