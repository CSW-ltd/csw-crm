"""Shartnoma kontragenti ↔ reestr (C, qaror 2026-12-15): Statistika › Kiritilgan shartnomalar'da «Reestr» ustuni va solishtirma jadval.

Holat: match — mos, diff — farq bor, none — reestrda yo'q (STIR topilmadi, STIR'siz yoki yozuv shartnomadan avtomatik qo'shilgan —
`origin=contract`: uni solishtirish shartnomani o'zi bilan solishtirish bo'lardi).
Holatga nomi, OKED, rahbar, tuman va reestrdagi faolligi ta'sir qiladi (KEY); manzil va telefon yozilishi manbalarda doim har xil — ular
faqat jadvalda belgilanadi. Bir tomonda bo'sh maydon farq emas.
"""
import re
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.models import Contract, Customer, District, RegistryEntity, User
from app.services import access
from app.services.contract_oked import digits
from app.services.normalize import key
from app.services.registry_sync import REGISTRY

KEY = ("name", "oked", "director", "district", "status")
# Tashkiliy-huquqiy shakl — nom solishtirishda hisobga olinmaydi («X» MChJ = X mas'uliyati cheklangan jamiyati)
_FORM = re.compile(r"\b(mas'?uliyati cheklangan jamiyati?|xususiy korxona(si)?|oilaviy korxona(si)?|aksiyadorlik jamiyati?|fermer xo'?jaligi|"
                   r"mchj|mchzh|ooo|xk|ok|aj|fx|chp|qk)\b")


def _name(v: str | None) -> str:
    return " ".join(sorted(_FORM.sub(" ", key(v)).replace("'", "").replace("-", " ").split())) or key(v)


def _phone(v: str | None) -> str:
    return re.sub(r"\D", "", v or "")[-9:]


def _same_oked(a: str | None, b: str | None) -> bool:
    x, y = digits(a) or "", digits(b) or ""
    return x.startswith(y) or y.startswith(x)


def fields(c: Customer, e: RegistryEntity | None, districts: dict[int, str]) -> list[dict]:
    h = c.parent or c  # D3a: filial — rekvizitlar bosh tashkilotdan
    addr = h.legal_address or c.address
    pairs = [("name", h.name, e and e.name, lambda a, b: _name(a) == _name(b)),
             ("stir", h.stir, e and e.stir, lambda a, b: a == b),
             ("oked", h.oked, e and e.oked, _same_oked),
             ("district", districts.get(c.district_id), e and districts.get(e.district_id), lambda a, b: a == b),
             ("address", addr, e and e.address, lambda a, b: key(a) == key(b)),
             ("phone", h.phone or c.phone, e and e.phone, lambda a, b: _phone(a) == _phone(b)),
             ("director", h.director, e and e.director, lambda a, b: sorted(key(a).split()) == sorted(key(b).split()))]
    out = [{"key": k, "contract": a or None, "registry": b or None, "diff": bool(a and b and not same(a, b)), "main": k in KEY} for k, a, b, same in pairs]
    out.append({"key": "status", "contract": "active", "registry": e.status if e else None, "diff": bool(e and e.status != "active"), "main": True})
    return out


def state(c: Customer, e: RegistryEntity | None, districts: dict[int, str]) -> str:
    return "none" if e is None else "diff" if any(f["diff"] and f["main"] for f in fields(c, e, districts)) else "match"


async def find(db: AsyncSession, custs: list[Customer]) -> dict[int, RegistryEntity]:
    """Korxona id → reestr yozuvi (STIR bo'yicha; bir nechta tumanda bo'lsa — o'z tumanidagisi)."""
    stir = {c.id: (c.parent or c).stir for c in custs}
    by: dict[str, list[RegistryEntity]] = defaultdict(list)
    want = sorted({s for s in stir.values() if s})
    for i in range(0, len(want), 1000):
        for e in (await db.execute(select(RegistryEntity).where(RegistryEntity.origin == REGISTRY, RegistryEntity.stir.in_(want[i:i + 1000]))
                                   .order_by(RegistryEntity.id))).scalars():
            by[e.stir].append(e)
    return {c.id: min(es, key=lambda e: e.district_id != c.district_id) for c in custs if (es := by.get(stir[c.id] or ""))}


async def names(db: AsyncSession) -> dict[int, str]:
    return dict((await db.execute(select(District.id, District.name))).all())


async def states(db: AsyncSession, custs: list[Customer]) -> dict[int, str]:
    found, dn = await find(db, custs), await names(db)
    return {c.id: state(c, found.get(c.id), dn) for c in custs}


async def detail(db: AsyncSession, user: User, contract_id: int) -> dict:
    ct = await db.get(Contract, contract_id)
    c = await db.get(Customer, ct.customer_id) if ct and ct.status != "deleted" else None
    if c is None:
        raise not_found("contract")
    access.check_scope(user, c.district_id)
    e, dn = (await find(db, [c])).get(c.id), await names(db)
    return {"contract_id": ct.id, "number": ct.display_number, "customer_id": c.id, "state": state(c, e, dn), "fields": fields(c, e, dn)}
