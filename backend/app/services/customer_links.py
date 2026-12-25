"""Mavjud shartnomalar uchun filial va bozor (2026-12-21): shartnoma o'zgarmaydi — faqat korxonaning `site_id` / `parent_id`.

- Bozorga biriktirish / chiqarish (shartnoma har qanday holatda, tasdiqlangani ham): shartnoma kartasidan yoki bozor kartasidan.
  Biriktirilganda joylashuv va chegara bozor nuqtasidan («tasdiqlangan», manba — site); chiqarilganda nuqta qoladi, chegara
  o'chadi va «kutilmoqda» — GPS qayta tasdiqlaydi. SmartGPS'da geozonasi bo'lsa — yangilanadi.
- Bosh tashkilotga bog'lash (filial qilish): faqat o'z STIRi / JSHSHIRi yo'q, o'zi filiallarga ega bo'lmagan korxona; bosh
  tashkilot — STIR / JSHSHIR bo'yicha, o'zi filial emas. Uzish — filial yana mustaqil (STIRsiz) korxona.
- Har amalda izoh ≥10, faoliyat jurnali (act_customer_link)."""
from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid, not_found
from app.models import Customer, Site, User
from app.services import access, notifications, situation, sites

NOTE_MIN = 10


def _note(note: str | None) -> str:
    text = (note or "").strip()
    if len(text) < NOTE_MIN:
        raise invalid("link_note_required", f"Izoh kamida {NOTE_MIN} belgi")
    return text[:500]


async def _customer(db: AsyncSession, actor: User, customer_id: int) -> Customer:
    c = await db.get(Customer, customer_id, with_for_update=True)
    if not c:
        raise not_found("customer")
    access.check_scope(actor, c.district_id)
    return c


def _log(db: AsyncSession, actor: User, c: Customer, what: str, text: str, note: str, extra: dict | None = None) -> None:
    situation.activity(db, "act_customer_link", f"{text} — {note}", params={"what": what, "customer": c.name, "note": note, **(extra or {})},
                       district_id=c.district_id, actor_id=actor.id, ref=("customer", c.id))


async def _zone(db: AsyncSession, actor: User, c: Customer) -> None:
    from app.services.gps import crm_zones
    await crm_zones.on_location_saved(db, actor, c, False)  # faqat SmartGPS'da geozonasi bor korxonada yangilaydi


class SiteLinkIn(BaseModel):
    site_id: int | None = None  # None — bozordan chiqarish
    note: str = Field(max_length=500)


async def set_site(db: AsyncSession, actor: User, customer_id: int, site_id: int | None, note: str) -> dict:
    text = _note(note)
    site = await db.get(Site, site_id, with_for_update=True) if site_id is not None else None  # qulf tartibi GPS tasdig'i bilan bir xil
    c = await _customer(db, actor, customer_id)
    if await sites.owned(db, c.id):
        raise conflict("site_owner", "Bu korxona — bozorning o'zi (boshqaruvi)")
    if site_id is None:
        if c.site_id is None:
            raise conflict("not_in_site", "Korxona bozorga biriktirilmagan")
        old = await db.get(Site, c.site_id)
        sites.detach(c)
        _log(db, actor, c, "site_out", f"Bozordan chiqarildi: «{c.name}» ← «{old.name if old else '—'}»", text,
             {"site": old.name if old else None})
    else:
        if not site or site.district_id != c.district_id:
            raise invalid("site_district", "Bozor korxona tumanida bo'lishi kerak")
        if c.site_id == site.id:
            raise conflict("already_in_site", "Korxona shu bozorga biriktirilgan")
        if c.location_source == "site":  # boshqa bozordan o'tyapti — eskisining joylashuvi qolmasin
            sites.detach(c)
        sites.apply_to(c, site, actor.id)
        _log(db, actor, c, "site_in", f"Bozorga biriktirildi: «{c.name}» → «{site.name}»", text, {"site": site.name})
        if site.status == "confirmed":
            await sites.tell_gps(db, actor, site, "site_member", f"«{site.name}» bozoriga «{c.name}» biriktirildi — joylashuvi avtomat tasdiqlandi",
                                 {"site": site.name, "customer": c.name})
    await _zone(db, actor, c)
    await situation.commit(db)
    await notifications.publish(db)
    return {"id": c.id, "site_id": c.site_id, "location_status": c.location_status.value}


class MarketIn(BaseModel):
    site_id: int | None = None  # GPS avval chizgan, boshqaruvi ko'rsatilmagan bozor; None — yangi bozor


async def open_market(db: AsyncSession, actor: User, customer_id: int, body: MarketIn) -> dict:
    """T1c: bozor bilan tuzilgan shartnomadan — «Bu bozor». Yangisi `pending`: GPS chegarasini chizib, tarkibi bilan tasdiqlaydi
    (korxonaning o'z joylashuvi tasdiqlangan bo'lsa ham — bozor sifatida hali ko'rilmagan)."""
    from app.models import Contract
    from app.services.locations import QUEUE_STATUSES
    site = await db.get(Site, body.site_id, with_for_update=True) if body.site_id else None
    c = await _customer(db, actor, customer_id)
    if c.site_id is not None or await sites.owned(db, c.id):
        raise conflict("already_in_site", "Korxona bozorga biriktirilgan")
    if not (await db.execute(select(Contract.id).where(Contract.customer_id == c.id, Contract.status.in_(QUEUE_STATUSES)).limit(1))).first():
        raise conflict("market_contract_required", "Avval bozor bilan shartnoma tuzing")
    if body.site_id:
        if site is None or site.district_id != c.district_id:
            raise invalid("site_district", "Bozor korxona tumanida bo'lishi kerak")
        if site.customer_id is not None:
            raise conflict("market_taken", "Bu bozor boshqa shartnomaga bog'langan")
        site.customer_id = c.id
    else:
        site = Site(district_id=c.district_id, name=(c.brand or c.name)[:200], lat=c.lat, lng=c.lng, geofence=c.geofence or sites.NO_SHAPE, status="pending",
                    customer_id=c.id, created_by_id=actor.id)
        db.add(site)
    await db.flush()
    sites.apply_to(c, site, actor.id)
    _log(db, actor, c, "market_on", f"Bozor deb belgilandi: «{c.name}»", site.name, {"site": site.name})
    if site.status == "pending":
        await sites.tell_gps(db, actor, site, "site_pending", f"Yangi bozor: «{site.name}» — joylashuvini tarkibi bilan tasdiqlang",
                             {"site": site.name, "customer": c.name})
    await _zone(db, actor, c)
    await situation.commit(db)
    await notifications.publish(db)
    return {"id": site.id, "status": site.status}


async def close_market(db: AsyncSession, actor: User, customer_id: int, note: str) -> dict:
    """Xato belgilangan bozorni bekor qilish — faqat ichida tashkilot qolmagan bo'lsa."""
    text = _note(note)
    own = await sites.owned(db, customer_id)
    site = await db.get(Site, own.id, with_for_update=True) if own else None
    c = await _customer(db, actor, customer_id)
    if site is None:
        raise conflict("not_market", "Korxona bozor deb belgilanmagan")
    if (await db.execute(select(Customer.id).where(Customer.site_id == site.id, Customer.id != c.id).limit(1))).first():
        raise conflict("market_has_members", "Avval ichidagi tashkilotlarni bozordan chiqaring")
    c.site_id = None
    if c.location_source == "site":
        c.location_source = "gps"  # GPS aynan shu joyni tasdiqlagan
    site.customer_id = None
    _log(db, actor, c, "market_off", f"Bozor belgisi olib tashlandi: «{c.name}»", text, {"site": site.name})
    await db.flush()
    await db.delete(site)
    await situation.commit(db)
    return {"id": c.id}


class MemberIn(BaseModel):
    site_id: int
    name: str = Field(min_length=2, max_length=200)
    stir: str | None = Field(None, pattern=r"^\d{9}$")
    phone: str | None = Field(None, max_length=30)
    note: str = Field(max_length=500)


async def add_member(db: AsyncSession, actor: User, body: MemberIn) -> dict:
    """Bozor ichidagi, CRM'da hali yo'q tashkilot (o'z shartnomasi yo'q — bozor shartnomasi ichida): yaratiladi va biriktiriladi."""
    from app.schemas import CustomerIn
    from app.services import customer_service
    _note(body.note)
    site = await db.get(Site, body.site_id)
    if site is None:
        raise not_found("site")
    access.check_scope(actor, site.district_id)
    c = await customer_service.create(db, CustomerIn(name=body.name, district_id=site.district_id, stir=body.stir, phone=body.phone), actor)
    return await set_site(db, actor, c.id, site.id, body.note)


class ParentLinkIn(BaseModel):
    stir: str | None = Field(None, pattern=r"^(\d{9}|\d{14})$")  # None — filiallikdan uzish
    note: str = Field(max_length=500)


async def find_head(db: AsyncSession, stir: str) -> Customer | None:
    attr = Customer.pinfl if len(stir) == 14 else Customer.stir
    return (await db.execute(select(Customer).where(attr == stir))).scalars().first()


async def set_parent(db: AsyncSession, actor: User, customer_id: int, stir: str | None, note: str) -> dict:
    text = _note(note)
    c = await _customer(db, actor, customer_id)
    if stir is None:
        if c.parent_id is None:
            raise conflict("not_branch", "Korxona filial emas")
        head = await db.get(Customer, c.parent_id)
        c.parent_id = None
        _log(db, actor, c, "parent_out", f"Filiallikdan uzildi: «{c.name}» (bosh tashkilot «{head.name if head else '—'}»)", text,
             {"head": head.name if head else None})
    else:
        if c.stir or c.pinfl:
            raise conflict("branch_has_stir", "Korxonaning o'z STIR / JSHSHIRi bor — u alohida kontragent, filial bo'lmaydi")
        if (await db.execute(select(Customer.id).where(Customer.parent_id == c.id).limit(1))).first():
            raise conflict("branch_has_branches", "Korxonaning o'zi filiallarga ega")
        head = await find_head(db, stir)
        if head is None:
            raise not_found("customer")
        if head.id == c.id or head.parent_id is not None:
            raise invalid("head_is_branch", "Bosh tashkilot filial bo'lmasligi kerak")
        c.parent_id, c.kind = head.id, head.kind
        _log(db, actor, c, "parent_in", f"Filial sifatida bog'landi: «{c.name}» → «{head.name}»", text, {"head": head.name})
    await situation.commit(db)
    return {"id": c.id, "parent_id": c.parent_id}


async def head_preview(db: AsyncSession, actor: User, stir: str) -> dict:
    """«Bosh tashkilotga bog'lash» oynasi: STIR bo'yicha nomi (boshqa tumanda bo'lsa ham — faqat nomi)."""
    head = await find_head(db, stir)
    if head is None:
        raise not_found("customer")
    return {"id": head.id, "name": head.name, "district_id": head.district_id, "is_branch": head.parent_id is not None}


async def site_candidates(db: AsyncSession, actor: User, site_id: int, q: str | None) -> list[dict]:
    """Bozor kartasi: shu tumandagi, hali shu bozorda bo'lmagan korxonalar (nomi / STIR / kod bo'yicha qidiruv, 30 ta)."""
    from app.services.listing import customer_match
    site = await db.get(Site, site_id)
    if not site:
        raise not_found("site")
    access.check_scope(actor, site.district_id)
    qry = select(Customer).where(Customer.district_id == site.district_id, (Customer.site_id.is_(None)) | (Customer.site_id != site.id))
    if q and q.strip():
        qry = qry.where(customer_match(q.strip()))
    rows = list((await db.execute(qry.order_by(Customer.name).limit(30))).scalars())
    names = dict((await db.execute(select(Site.id, Site.name).where(Site.id.in_({c.site_id for c in rows if c.site_id} or {-1})))).all())
    return [{"id": c.id, "name": c.name, "code": c.code, "stir": c.stir, "site": names.get(c.site_id)} for c in rows]
