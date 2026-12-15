"""Shartnomalar jadvalida OKED bo'yicha qidiruv (qaror 2026-12-15): «Bozor» → «Bozorlar» turiga biriktirilgan OKED kodlar → kod tanlansa
jadval shu kod bo'yicha; OKED kodi yozilsa → uning turi va turning hamma kodlari.

Shartnomaning OKED'i: korxonaniki → filialda bosh tashkilotniki → reestrniki (STIR bo'yicha). Tasnif — `business_types` (eng uzun prefiks).
"""
import re
from collections import Counter, defaultdict
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Contract, Customer, RegistryEntity, User
from app.services import access
from app.services import business_types as bt
from app.services.normalize import key


def digits(v: str | None) -> str | None:
    """«56.29.0» → «56290»."""
    return re.sub(r"\D", "", v or "")[:5] or None


async def by_customer(db: AsyncSession) -> dict[int, str]:
    """Shartnomasi bor korxonalar → OKED (raqamlar); hech qayerda bo'lmasa — lug'atda yo'q."""
    head = aliased(Customer)
    rows = (await db.execute(select(Customer.id, Customer.oked, head.oked, func.coalesce(Customer.stir, head.stir))
                             .outerjoin(head, head.id == Customer.parent_id)
                             .where(Customer.id.in_(select(Contract.customer_id).where(Contract.status != "deleted"))))).all()
    out = {cid: o for cid, own, parent, _ in rows if (o := digits(own) or digits(parent))}
    rest = {cid: stir for cid, _, _, stir in rows if cid not in out and stir}
    if rest:
        reg = dict((await db.execute(select(RegistryEntity.stir, RegistryEntity.oked)
                                     .where(RegistryEntity.stir.in_(set(rest.values())), RegistryEntity.oked.is_not(None)))).all())
        out |= {cid: reg[s] for cid, s in rest.items() if s in reg}
    return out


async def customers(db: AsyncSession, oked: str) -> set[int]:
    return {cid for cid, o in (await by_customer(db)).items() if o == oked}


async def suggest(db: AsyncSession, actor: User, q: str, district_id: int | None = None, sign: str | None = None, source: str | None = None,
                  cat: str | None = None, since: datetime | None = None, until: datetime | None = None) -> dict:
    """{by: name|code, types: [{id, nomlar, codes: [{oked, contracts, registry, match}]}]}. Kodlar — amalda uchraydiganlari (shartnoma yoki
    reestrda, doira bo'yicha) va turga biriktirilgan, hali uchramagan prefikslar. contracts — joriy filtrlardagi shartnomalar soni."""
    from app.services import contracts as svc
    code = re.sub(r"[.\s]", "", q)
    is_code = code.isdigit()
    words = key(q)
    if (is_code and not 2 <= len(code) <= 5) or (not is_code and len(words) < 2):
        return {"by": "code" if is_code else "name", "types": []}
    rows = await bt.load(db)
    named = {r.id for r in rows if not is_code and any(words in key(n) for n in (r.name_uz, r.name_ru, r.name_en) if n)}
    if not is_code and not named:
        return {"by": "name", "types": []}
    cls = bt.classifier(rows)

    cq = svc._period(svc._filtered(select(Contract.customer_id, func.count(Contract.id)), actor, None, district_id, sign, source), since, until)
    if cat in svc.CATS:
        cq = cq.where(svc.CATS[cat])
    okeds = await by_customer(db)
    made: Counter = Counter()
    for cid, n in (await db.execute(cq.where(Contract.status != "deleted").group_by(Contract.customer_id))).all():
        if cid in okeds:
            made[okeds[cid]] += n
    rq = select(RegistryEntity.oked, func.count()).where(RegistryEntity.status == "active", RegistryEntity.oked.is_not(None))
    scope = access.scope(actor)
    if district_id:
        rq = rq.where(RegistryEntity.district_id == district_id)
    if scope is not None:
        rq = rq.where(RegistryEntity.district_id.in_(scope or {-1}))
    reg = dict((await db.execute(rq.group_by(RegistryEntity.oked))).all())

    codes: dict[int, set[str]] = defaultdict(set)
    for o in made.keys() | reg.keys():
        codes[cls(o)].add(o)
    for r in rows:
        for p in r.prefixes.split(","):
            if p and not any(o.startswith(p) for o in codes[r.id]):
                codes[r.id].add(p)
    hit = {o for cs in codes.values() for o in cs if o.startswith(code)} if is_code else set()
    if is_code:
        named = {cls(o) for o in hit}
        if not hit and (tid := cls(code)) != cls.other_id:  # kod hali uchramagan, lekin turi ma'lum
            named = {tid}
    return {"by": "code" if is_code else "name",
            "types": [{"id": r.id, "name_uz": r.name_uz, "name_ru": r.name_ru, "name_en": r.name_en,
                       "codes": [{"oked": o, "label": bt.fmt_prefix(o), "contracts": made[o], "registry": reg.get(o, 0), "match": o in hit}
                                 for o in sorted(codes[r.id], key=lambda o: (-made[o], -reg.get(o, 0), o))]}
                      for r in rows if r.id in named]}
