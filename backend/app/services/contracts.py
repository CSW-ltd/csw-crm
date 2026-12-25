"""«Yangi shartnoma» jarayoni (legal → buxgalter).

draft (forma saqlandi, ichki raqam berildi; hujjat PDF/DOCX)
  → signed   (legal «Imzolandi»: elektron — platforma + ID; qog'oz — skan ixtiyoriy). Shu paytdan FAOL: murojaat ochiladi, GPS ko'radi.
  → approved (buxgalter tasdiqladi — faktura va debitorga kiradi)
signed → returned (buxgalter izoh bilan qaytardi; faol qoladi, hisobga kirmaydi) → legal tuzatadi → signed (qayta yuborildi)
"""
import json
import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, PrivateAttr
from sqlalchemy import and_, case, extract, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.core.config import get_settings
from app.core.errors import AppError, conflict, invalid, not_found
from app.db.base import utcnow
from app.models import Appeal, Contract, ContractEvent, ContractRequest, Customer, District, Provider, Site, User
from app.models.enums import AppealStatus, CLOSED_CONTRACT_TYPES, ContractType, LocationStatus
from app.services import access, billing, contract_oked, contract_tpl, sites, tariffs
from app.services.geo import coords_error
from app.services.billing import local_day
from app.services.customer_service import _check_stir
from app.services.invoice_pdf import words_uz
from app.services.normalize import format_phone, key as name_key, phone_digits
from app.services.storage import Storage

VAT = Decimal("12")
LIVE = ("signed", "returned", "approved")  # faol shartnoma holatlari
# B2: elektron jarayon — loyiha → «Buxgalter tekshiruvida» (review) → «Didox'ga yuborishga tayyor» (ready) → «Kontragentga yuborildi»
# (sent, Didox ID) → Didox'da imzolandi → «Tasdiq kutilmoqda» (signed) → buxgalter tasdig'i / qaytarish. Qog'oz — istisno: sabab + skan.
FLOW = ("review", "ready", "sent")
OPEN = LIVE + FLOW  # ustma-ust shartnoma tekshiruvi
PAPER_REASONS = ("no_eri", "no_didox", "gov", "other")
PLATFORMS = ("didox", "hujjat", "soliq", "other")
SCAN_TYPES = {"application/pdf": "pdf"}  # imzolangan nusxa / asl hujjat — faqat PDF
NEW_BADGE_DAYS = 30
MAX_ANNUAL_VOLUME = 100_000  # m³/yil — bitta obyekt uchun yuqori chegara (xato kiritishni ushlaydi)
MAX_ANNUAL_TRIPS = 10_000  # GPS kartasida «Yangi shartnoma» belgisi


SELF_EMPLOYED = "self_employed"
# D2b: o'zini o'zi band qilgan buyurtmachi — shartnomada karta orqali to'lov bandi (akseptsiz undirish qo'llanilmaydi)
PAYMENT_CLAUSE_SE = ("Buyurtmachi o‘zini o‘zi band qilgan shaxs hisoblanadi: to‘lovlar bank plastik kartasi orqali Ijrochining hisob raqamiga "
                     "amalga oshiriladi; shartnomaning to‘lov talabnomasi orqali akseptsiz undirish haqidagi qoidalari qo‘llanilmaydi.")


class Requisites(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    brand: str | None = Field(None, max_length=150)  # D1: brend nomi, ixtiyoriy
    kind: str = Field("legal", pattern="^(legal|self_employed)$")  # D2b
    stir: str | None = Field(None, max_length=9)
    pinfl: str | None = Field(None, max_length=14)  # D2b: JSHSHIR — o'zini o'zi band qilgan uchun majburiy
    director: str | None = Field(None, max_length=150)
    phone: str | None = Field(None, max_length=30)
    legal_address: str | None = Field(None, max_length=255)
    address: str | None = Field(None, max_length=255)
    bank: str | None = Field(None, max_length=150)
    mfo: str | None = Field(None, max_length=5)
    account: str | None = Field(None, max_length=20)
    oked: str | None = Field(None, max_length=10)
    cadastre: str | None = Field(None, max_length=40)
    is_rented: bool = False  # obyekt ijarada (shartnoma 10.3-bandi)
    # Obyekt koordinatasi (ixtiyoriy — joylashuvni GPS oynasi to'ldiradi): yurist kiritsa — «kutilmoqda», tashrif yoki manager tasdiqlaydi
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    geofence: dict | None = None  # L (2026-12-10): legal faqat nuqta beradi — chegarani GPS chizadi; eski mijozlar uchun qabul qilinadi, e'tiborsiz
    site_id: int | None = None  # D3b: bozor ichida — joylashuv nuqtadan (o'sha tumandagi nuqta)


class ExistingMeta(BaseModel):
    """Mavjud (tizimdan oldin imzolangan) shartnoma: qo'shimcha maydonlar."""
    number: str | None = Field(None, max_length=40)
    signed_on: date | None = None
    platform: str | None = Field(None, pattern="^(didox|hujjat|soliq|other)$")
    platform_id: str | None = Field(None, max_length=40)


class ContractDraftIn(BaseModel):
    customer_id: int
    requisites: Requisites
    type: ContractType = ContractType.by_volume
    price: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    annual_volume: Decimal | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    annual_trips: int | None = Field(None, ge=0, le=100000)
    valid_from: date | None = None
    valid_to: date | None = None
    place: str | None = Field(None, max_length=100)
    sign_method: str = Field("electronic", pattern="^(electronic|paper)$")
    existing: ExistingMeta | None = None  # bo'lsa — «Mavjud shartnomani kiritish»
    price_reason: str | None = Field(None, max_length=255)  # mavjud shartnoma: narx ta'rifdan farq qilsa — sababi (majburiy)
    _tariff: Decimal | None = PrivateAttr(None)  # validate() to'ldiradi: boshlanish sanasidagi ta'rif


async def load_parent(db: AsyncSession, cust: Customer) -> Customer:
    """D3a: filialning bosh tashkilotini yuklaydi (async — lazy yuklash taqiqlangan)."""
    if cust.parent_id:
        await db.refresh(cust, ["parent"])
    return cust


def manual_price_allowed(actor: User, existing_src: bool) -> bool:
    """Mavjud shartnomada (qo'lda/Excel) kub narxini legal o'zi kiritadi — «customers.existing_price» ruxsati bilan."""
    return existing_src and actor.can("customers.existing_price")


def price_differs(price, tariff) -> bool:
    return tariff is None or price is None or Decimal(str(price)) != Decimal(str(tariff))


# --- hisob ---
def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def months_between(a: date, b: date) -> int:
    """01.03 — 31.12 → 10 oy (boshlanish va tugash oylari ham hisoblanadi)."""
    return max(1, (b.year - a.year) * 12 + b.month - a.month + 1)


def totals(ctype: ContractType, price: Decimal | None, volume: Decimal | None, trips: int | None, vf: date | None, vt: date | None) -> dict:
    """Jadval qatori: miqdor, birlik, narx (QQSsiz), qiymat (QQSsiz), QQS 12% (ichida), jami (QQS bilan). Narx — QQS bilan kiritiladi."""
    price = Decimal(str(price or 0))
    if ctype == ContractType.per_trip:
        qty, unit = Decimal(trips or 0), "reys"
    elif ctype == ContractType.monthly:
        qty, unit = Decimal(months_between(vf, vt) if vf and vt and vt >= vf else 0), "oy"
    elif ctype == ContractType.one_off:
        qty, unit = Decimal(1), "xizmat"
    else:
        qty, unit = Decimal(str(volume or 0)), "kub. metr"
    total = _q(qty * price)
    vat = _q(total * VAT / (100 + VAT))
    return {"qty": qty, "unit": unit, "unit_net": _q(price * 100 / (100 + VAT)), "net": total - vat, "vat": vat, "total": total, "price": price}


def money_words(v: Decimal) -> str:
    w = words_uz(int(v))
    return f"{w[:1].upper()}{w[1:]} so‘m {int((v % 1) * 100):02d} tiyin"


def _fmt(v: Decimal, dec=2) -> str:
    return f"{v:,.{dec}f}".replace(",", " ")


# --- tekshirish ---
def _err(field: str, code: str) -> dict:
    return {"field": field, "code": code}


async def _overlap(db: AsyncSession, customer_id: int, vf: date, vt: date, own_id: int | None) -> Contract | None:
    # Buxgalter tasdig'ini kutayotgani ham (hali faol emas) — ustma-ust shartnoma bo'lmasin
    q = select(Contract).where(Contract.customer_id == customer_id, Contract.status.in_(OPEN),
                               Contract.valid_from <= vt, Contract.valid_to >= vf)
    if own_id:
        q = q.where(Contract.id != own_id)
    return (await db.execute(q.limit(1))).scalar_one_or_none()


async def _pinfl_owner(db: AsyncSession, pinfl: str, own_id: int | None) -> Customer | None:
    return (await db.execute(select(Customer).where(Customer.pinfl == pinfl, Customer.id != (own_id or -1)))).scalars().first()


async def validate(db: AsyncSession, actor: User, body: ContractDraftIn, own_id: int | None = None,
                   existing_src: bool = False, fresh: bool = False) -> tuple[Customer, list[dict]]:
    """fresh — yangi shartnoma raqam olmoqda: boshlanish sanasi = bugun (qo'lda o'zgartirilmaydi)."""
    if fresh and not body.existing:
        body.valid_from = local_day(utcnow())
    cust = await db.get(Customer, body.customer_id)
    if not cust:
        raise not_found("customer")
    await load_parent(db, cust)
    access.check_scope(actor, cust.district_id)
    r, errs = body.requisites, []
    head = cust.parent or cust  # D3a: filial — kontragent rekvizitlari bosh tashkilotniki
    se = r.kind == SELF_EMPLOYED
    # D2b: o'zini o'zi band qilgan — JSHSHIR majburiy, STIR va bank rekvizitlari ixtiyoriy (karta orqali to'laydi)
    if se:
        if not r.pinfl or not re.fullmatch(r"\d{14}", r.pinfl):
            errs.append(_err("pinfl", "pinfl"))
        elif await _pinfl_owner(db, r.pinfl, head.id):
            errs.append(_err("pinfl", "pinfl_taken"))
    if (r.stir or not se) and (not r.stir or not re.fullmatch(r"\d{9}", r.stir)):
        errs.append(_err("stir", "stir"))
    elif r.stir:
        try:
            await _check_stir(db, r.stir, head.id)
        except AppError:
            errs.append(_err("stir", "stir_taken"))
    for f in ("legal_address",) if se else ("director", "legal_address", "bank"):
        if not (getattr(r, f) or "").strip():
            errs.append(_err(f, "required"))
    if len(phone_digits(r.phone or "")) != 9:
        errs.append(_err("phone", "phone"))
    if r.site_id is not None:
        site = await db.get(Site, r.site_id)
        if not site or site.district_id != cust.district_id:
            errs.append(_err("site_id", "site_district"))
    if (r.account or not se) and (not r.account or not re.fullmatch(r"\d{20}", r.account)):
        errs.append(_err("account", "account"))
    if (r.mfo or not se) and (not r.mfo or not re.fullmatch(r"\d{5}", r.mfo)):
        errs.append(_err("mfo", "mfo"))
    if r.oked and not re.fullmatch(r"\d{4,5}", r.oked):
        errs.append(_err("oked", "oked"))
    ex = body.existing
    existing_src = existing_src or ex is not None
    # Narx — davlat ta'rifi, shartnoma turi bo'yicha (D2a; boshlanish sanasidagi, tuman → viloyat). Yangi shartnomada legal narxni
    # o'zgartirmaydi. Mavjud shartnomada (ruxsat bilan) legal eski narxni o'zi kiritadi; ta'rifdan farq qilsa — sababi majburiy
    # (kubda ta'rif yo'q bo'lsa ham). Kubdan boshqa turdagi mavjud shartnoma, turiga ta'rif hali yo'q bo'lsa — narx avvalgidek qo'lda.
    tariff = await tariffs.price_for(db, cust.district_id, body.valid_from or local_day(utcnow()), body.type)
    body._tariff = tariff
    vol = body.type == ContractType.by_volume
    if manual_price_allowed(actor, existing_src) or (existing_src and not vol and tariff is None):
        if not body.price or body.price <= 0:
            errs.append(_err("price", "required"))
        elif (vol or tariff is not None) and price_differs(body.price, tariff) and len((body.price_reason or "").strip()) < 3:
            errs.append(_err("price_reason", "required"))
    else:
        body.price = tariff
        if not body.price:
            errs.append(_err("price", "no_tariff"))
    if ex:
        num, pid = (ex.number or "").strip(), (ex.platform_id or "").strip() or None
        if not num:
            errs.append(_err("number", "required"))
        elif (await db.execute(select(Contract.id).where(Contract.number == num, Contract.id != (own_id or -1)))).first():
            errs.append(_err("number", "number_taken"))
        if not ex.signed_on:
            errs.append(_err("signed_on", "required"))
        elif ex.signed_on > local_day(utcnow()):
            errs.append(_err("signed_on", "future"))
        if body.sign_method == "electronic" and not pid:
            errs.append(_err("platform_id", "required"))
        if pid and (await db.execute(select(Contract.id).where(Contract.platform_id == pid, Contract.id != (own_id or -1)))).first():
            errs.append(_err("platform_id", "platform_id_taken"))
    if body.type in CLOSED_CONTRACT_TYPES and (not own_id or (await db.execute(
            select(Contract.type).where(Contract.id == own_id))).scalar_one_or_none() != body.type):
        errs.append(_err("type", "type_closed"))  # oylik — faqat mavjud oylik shartnoma o'z turida tahrirlanadi
    if body.type == ContractType.by_volume and not (body.annual_volume and body.annual_volume > 0):
        errs.append(_err("annual_volume", "required"))
    elif body.annual_volume and body.annual_volume > MAX_ANNUAL_VOLUME:
        errs.append(_err("annual_volume", "too_big"))
    if body.type == ContractType.per_trip and not body.annual_trips:
        errs.append(_err("annual_trips", "required"))
    elif body.annual_trips and body.annual_trips > MAX_ANNUAL_TRIPS:
        errs.append(_err("annual_trips", "too_big"))
    if not body.valid_from:
        errs.append(_err("valid_from", "required"))
    if not body.valid_to:
        errs.append(_err("valid_to", "required"))
    if body.valid_from and body.valid_to:
        if body.valid_to < body.valid_from:
            errs.append(_err("valid_to", "bad_dates"))
        elif (body.valid_to - body.valid_from).days > 5 * 366:
            errs.append(_err("valid_to", "too_long"))
        elif await _overlap(db, cust.id, body.valid_from, body.valid_to, own_id):
            errs.append(_err("valid_from", "overlap"))
    if not (body.place or "").strip():
        errs.append(_err("place", "required"))
    if (r.lat is not None or r.lng is not None) and (code := coords_error(r.lat, r.lng)):
        errs.append(_err("coords", code))  # ixtiyoriy, lekin kiritilsa — to'g'ri bo'lsin
    return cust, errs


async def check(db: AsyncSession, actor: User, body: ContractDraftIn, own_id: int | None = None) -> dict:
    existing_src, fresh = False, True
    if own_id:
        own = await db.get(Contract, own_id)
        existing_src = bool(own and own.source in ("manual", "import"))
        fresh = bool(own and not own.number and not existing_src)
    _, errs = await validate(db, actor, body, own_id, existing_src, fresh=fresh)
    t = totals(body.type, body.price, body.annual_volume, body.annual_trips, body.valid_from, body.valid_to)
    return {"ok": not errs, "errors": errs, "totals": {"qty": float(t["qty"]), "unit": t["unit"], "net": float(t["net"]), "vat": float(t["vat"]),
                                                      "total": float(t["total"]), "words": money_words(t["total"]),
                                                      "price": float(body.price) if body.price else None,
                                                      "tariff": float(body._tariff) if body._tariff else None}}


def _raise(errs: list[dict]) -> None:
    if errs:
        raise AppError(422, "contract_invalid", "Shartnoma ma'lumotlarida xato bor", {"errors": errs})


# --- raqam ---
async def _provider(db: AsyncSession, district_id: int) -> Provider | None:
    d = await db.get(District, district_id)
    return (await db.execute(select(Provider).where(Provider.region_id == d.region_id))).scalar_one_or_none() if d else None


async def next_number(db: AsyncSession, prefix_code: str, year: int) -> str:
    prefix = f"{prefix_code}-{year}/"
    rows = (await db.execute(select(Contract.number).where(Contract.number.like(f"{prefix}%")))).scalars().all()
    # o'chirilgan (arxiv) loyihalarning raqamlari ham qayta berilmaydi
    rows += [x.split(" / ")[0] for x in (await db.execute(select(Contract.archived_number)
                                                           .where(Contract.archived_number.like(f"{prefix}%")))).scalars().all()]
    n = max([int(x[len(prefix):]) for x in rows if x[len(prefix):].isdigit()] or [0]) + 1
    return f"{prefix}{n:05d}"


# --- saqlash ---
def _apply_location(cust: Customer, lat: float | None, lng: float | None) -> None:
    """L (2026-12-10): yurist faqat nuqta kiritadi. Nuqta o'zgargan bo'lsa — «kutilmoqda» (manba legal), eski chegara (boshqa nuqtaniki)
    o'chiriladi — uni GPS chizadi va tasdiqlaydi; o'zgarmagan bo'lsa maqom va chegara saqlanadi."""
    if lat is None or lng is None:
        return
    if cust.lat is not None and cust.lng is not None and abs(cust.lat - lat) < 1e-6 and abs(cust.lng - lng) < 1e-6:
        return
    cust.lat, cust.lng, cust.geofence = lat, lng, None
    cust.location_status, cust.location_source = LocationStatus.pending, "legal"


def _apply(cust: Customer, ct: Contract, body: ContractDraftIn, site: Site | None = None) -> None:
    """Kontragent rekvizitlari (nom, STIR/JSHSHIR, rahbar, yuridik manzil, bank) — kontragentga: filialda (D3a) bosh tashkilotga;
    obyekt (manzil, brend, kadastr, joylashuv, telefon) — xizmat ko'rsatiladigan joyga (filialning o'ziga)."""
    r = body.requisites
    head = cust.parent or cust
    head.name = r.name.strip()
    head.stir = r.stir or None
    head.kind = r.kind
    head.pinfl = (r.pinfl or None) if r.kind == SELF_EMPLOYED else None
    if head is not cust:
        cust.kind = head.kind
    cust.phone = format_phone(r.phone)
    for f in ("director", "legal_address", "bank", "mfo", "account", "oked"):
        setattr(head, f, (getattr(r, f) or "").strip() or None)
    for f in ("brand", "address", "cadastre"):
        setattr(cust, f, (getattr(r, f) or "").strip() or None)
    cust.is_rented = r.is_rented
    if site is not None:  # D3b: bozor ichida — joylashuv nuqtadan, tasdiqlangan
        if site.customer_id == cust.id and site.status == "pending":  # bozorning o'zi: legal nuqtasi GPS tasdig'igacha bozorniki ham
            _apply_location(cust, r.lat, r.lng)
            site.lat, site.lng, site.geofence = cust.lat, cust.lng, cust.geofence or sites.NO_SHAPE
        sites.apply_to(cust, site)
    else:
        cust.site_id = None
        _apply_location(cust, r.lat, r.lng)
    ct.draft_data = None
    ct.type, ct.price, ct.annual_volume, ct.annual_trips = body.type, body.price, body.annual_volume, body.annual_trips
    ct.valid_from, ct.valid_to, ct.place, ct.sign_method = body.valid_from, body.valid_to, (body.place or "").strip(), body.sign_method
    if ct.source in ("manual", "import") and (body.type == ContractType.by_volume or body._tariff is not None):
        ct.tariff_price = body._tariff
        ct.price_reason = ((body.price_reason or "").strip() or None) if price_differs(body.price, body._tariff) else None
    else:
        ct.tariff_price = ct.price_reason = None


def _event(ct: Contract, actor: User | None, action: str, comment: str | None = None) -> None:
    ct.events.append(ContractEvent(actor_id=actor.id if actor else None, action=action, comment=comment))


async def create(db: AsyncSession, actor: User, body: ContractDraftIn) -> Contract:
    cust, errs = await validate(db, actor, body, fresh=True)
    _raise(errs)
    prov = await _provider(db, cust.district_id)
    number = await next_number(db, prov.code if prov else "SH", body.valid_from.year)
    ct = Contract(customer_id=cust.id, number=number, status="draft", is_active=False, created_by_id=actor.id, events=[],
                  type=body.type, valid_from=body.valid_from, valid_to=body.valid_to)
    _apply(cust, ct, body, await sites.for_contract(db, cust, body.requisites.site_id))
    _event(ct, actor, "created")
    db.add(ct)
    await db.flush()
    await _close_appeals(db, ct, actor)
    await db.commit()
    return await get(db, actor, ct.id)


async def create_existing(db: AsyncSession, storage: Storage, actor: User, body: ContractDraftIn,
                          file: tuple[bytes, str, str] | None = None) -> Contract:
    """Mavjud (tizimdan oldin imzolangan) shartnoma: yangi shartnoma bilan bir xil to'liq ma'lumot (rekvizitlar, shartlar)
    + raqam, imzolangan sana, platforma ID. Asl hujjatning PDF'i majburiy: PDF yuklanmaguncha «Tugallanmagan» (skan kutilmoqda),
    yuklangach buxgalter tasdig'iga («Tasdiq kutilmoqda», faol)."""
    if not body.existing:
        raise invalid("existing_required", "Mavjud shartnoma ma'lumotlari yo'q")
    cust, errs = await validate(db, actor, body)
    _raise(errs)
    ex = body.existing
    pid = (ex.platform_id or "").strip() or None
    ct = Contract(customer_id=cust.id, number=(ex.number or "").strip(), status="draft", is_active=False, created_by_id=actor.id, events=[],
                  type=body.type, valid_from=body.valid_from, valid_to=body.valid_to, source="manual", signed_on=ex.signed_on,
                  platform=(ex.platform or "other") if pid else None, platform_id=pid)
    _apply(cust, ct, body, await sites.for_contract(db, cust, body.requisites.site_id))
    _event(ct, actor, "imported")
    db.add(ct)
    await db.flush()
    log(db, ct, cust, actor, "act_contract_imported", f"Mavjud shartnoma kiritildi: {ct.display_number} «{cust.name}» — PDF kutilmoqda"
        + _price_note(ct))
    if file:
        await _put_scan(storage, ct, file)
        _promote_existing(db, ct, cust, actor)
    await db.commit()
    return await get(db, actor, ct.id)


def _price_note(ct: Contract) -> str:
    if not ct.price_reason:
        return ""
    tariff = _fmt(Decimal(str(ct.tariff_price)), 0) if ct.tariff_price is not None else "yo'q"
    return f"; narx qo'lda: {_fmt(Decimal(str(ct.price)), 0)} (ta'rif {tariff}) — {ct.price_reason}"


def awaiting_scan(ct: Contract) -> bool:
    """Imzolangan nusxa (PDF) kutilmoqda: mavjud shartnoma PDF'siz yoki qog'oz imzoli loyiha (raqam berilgan, tekshirilgan)."""
    return ct.status == "draft" and bool(ct.number) and not ct.draft_data and (ct.source in ("manual", "import") or ct.sign_method == "paper")


def _promote_existing(db: AsyncSession, ct: Contract, cust: Customer, actor: User) -> None:
    """Mavjud shartnomaning PDF'i yuklandi → buxgalter tasdig'iga (faol)."""
    ct.status, ct.is_active, ct.signed_at = "signed", True, utcnow()
    _event(ct, actor, "signed")
    log(db, ct, cust, actor, "act_contract_signed", f"Mavjud shartnoma PDF'i yuklandi, buxgalteriyaga yuborildi: {ct.display_number} «{cust.name}»")


def log(db: AsyncSession, ct: Contract, cust: Customer, actor: User | None, kind: str, text: str, comment: str | None = None) -> None:
    from app.services import situation
    situation.activity(db, kind, text + (f" — {comment}" if comment else ""),
                       params={"contract": ct.display_number, "customer": cust.name, "comment": comment},
                       district_id=cust.district_id, actor_id=actor.id if actor else None, ref=("customer", cust.id))


def _notify(db: AsyncSession, ct: Contract, actor: User | None, kind: str, text: str, comment: str | None = None) -> None:
    """Shartnomani tuzgan legal'ga bildirishnoma (o'zi qilgan amal bo'lmasa)."""
    from app.services import notifications
    if ct.created_by_id and (actor is None or ct.created_by_id != actor.id):
        notifications.add(db, ct.created_by_id, kind, text + (f" — {comment}" if comment else ""),
                          params={"contract": ct.display_number, "customer": ct.customer.name, "comment": comment},
                          actor_id=actor.id if actor else None, ref=("customer", ct.customer_id))


async def _own(db: AsyncSession, actor: User, contract_id: int, lock: bool = False, fresh: bool = False) -> Contract:
    q = select(Contract).where(Contract.id == contract_id).options(selectinload(Contract.customer).selectinload(Customer.parent), selectinload(Contract.events))
    if fresh:  # commit'dan keyin: korxona rekvizitlari va tarix yangidan o'qiladi (actor obyekti tegilmaydi)
        q = q.execution_options(populate_existing=True)
    if lock:
        q = q.with_for_update()
    ct = (await db.execute(q)).scalar_one_or_none()
    if not ct or ct.status == "deleted":
        raise not_found("contract")
    access.check_scope(actor, ct.customer.district_id)
    return ct


async def get(db: AsyncSession, actor: User, contract_id: int) -> Contract:
    return await _own(db, actor, contract_id, fresh=True)


async def update(db: AsyncSession, actor: User, contract_id: int, body: ContractDraftIn) -> Contract:
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status not in ("draft", "returned"):
        raise conflict("contract_locked", "Shartnoma imzolangan — faqat buxgalter qaytarsa o'zgartiriladi")
    body.customer_id = ct.customer_id
    cust, errs = await validate(db, actor, body, own_id=ct.id, existing_src=ct.source in ("manual", "import"),
                                fresh=not ct.number and ct.source not in ("manual", "import"))
    _raise(errs)
    _apply(cust, ct, body, await sites.for_contract(db, cust, body.requisites.site_id))
    if not ct.number:  # tugallanmagan loyiha — raqam tekshiruvdan o'tgach beriladi
        prov = await _provider(db, cust.district_id)
        ct.number = await next_number(db, prov.code if prov else "SH", body.valid_from.year)
        await _close_appeals(db, ct, actor)
    _event(ct, actor, "edited")
    log(db, ct, cust, actor, "act_contract_saved", f"Shartnoma ma'lumotlari saqlandi: {ct.display_number} «{cust.name}»" + _price_note(ct))
    await db.commit()
    return await get(db, actor, ct.id)


async def start(db: AsyncSession, actor: User, customer_id: int, appeal_id: int | None = None) -> Contract:
    """Usta: korxona tanlangan zahoti tugallanmagan loyiha (raqamsiz) — «Tugallanmagan shartnomalar»da qoladi.
    appeal_id — yangi korxona murojaatidan boshlangan shartnoma (raqam olganda murojaat yopiladi)."""
    cust = await db.get(Customer, customer_id)
    if not cust:
        raise not_found("customer")
    access.check_scope(actor, cust.district_id)
    appeal = None
    if appeal_id:
        appeal = await db.get(Appeal, appeal_id, with_for_update=True)
        if not appeal:
            raise not_found("appeal")
        access.check_scope(actor, appeal.district_id)
        if appeal.status != AppealStatus.new:
            raise conflict("appeal_not_new", "Bu murojaat allaqachon ko'rib chiqilgan")
    today = local_day(utcnow())
    ct = Contract(customer_id=cust.id, number=None, status="draft", is_active=False, created_by_id=actor.id, events=[],
                  type=ContractType.by_volume, valid_from=today, valid_to=date(today.year, 12, 31))
    _event(ct, actor, "created")
    db.add(ct)
    await db.flush()
    if appeal:
        appeal.contract_id, appeal.customer_id = ct.id, cust.id
    log(db, ct, cust, actor, "act_contract_started", f"Yangi shartnoma boshlandi: «{cust.name}»")
    await db.commit()
    return await get(db, actor, ct.id)


async def _close_appeals(db: AsyncSession, ct: Contract, actor: User) -> None:
    """Shartnoma raqam oldi — undan boshlangan yangi korxona murojaati yopiladi."""
    rows = (await db.execute(select(Appeal).where(Appeal.contract_id == ct.id, Appeal.status == AppealStatus.new))).scalars()
    for a in rows:
        a.status, a.reviewed_by_id, a.reviewed_at, a.customer_id = AppealStatus.accepted, actor.id, utcnow(), ct.customer_id


async def active_contract(db: AsyncSession, customer_id: int) -> Contract | None:
    """Amaldagi shartnoma: faol holat va muddati tugamagan (eng kech tugaydigani)."""
    q = (select(Contract).where(Contract.customer_id == customer_id, Contract.status.in_(LIVE), Contract.is_active.is_(True),
                                Contract.valid_to >= local_day(utcnow()))
         .order_by(Contract.valid_to.desc()).limit(1))
    return (await db.execute(q)).scalar_one_or_none()


async def lookup(db: AsyncSession, actor: User, stir: str) -> dict:
    """Usta birinchi qadami: STIR (9) yoki JSHSHIR (14, o'zini o'zi band qilgan — D2b) bo'yicha korxona va uning amaldagi shartnomasi
    (bo'lsa — qo'shimcha shartnoma taklifi). Keyinchalik: bazada yo'q bo'lsa — soliq bazasidan rekvizitlar (kechiktirilgan STIR ishi)."""
    from app.repositories import customers as cust_repo
    cust = await (cust_repo.by_pinfl(db, stir) if len(stir) == 14 else cust_repo.by_stir(db, stir))
    if not cust:
        return {"customer": None, "active_contract": None, "last_contract": None, "branches": [], "in_scope": True}
    # D3a: bosh tashkilot boshqa tumanda bo'lishi mumkin — doiradan tashqarida faqat filial ochish taklif qilinadi (shartnoma ma'lumoti yo'q)
    scope = access.scope(actor)
    in_scope = scope is None or cust.district_id in scope
    branches = list((await db.execute(select(Customer).where(Customer.parent_id == cust.id).order_by(Customer.id))).scalars())
    with_ct = set((await db.execute(select(Contract.customer_id).where(Contract.customer_id.in_([b.id for b in branches] or [-1]),
                                                                       Contract.status != "deleted"))).scalars())
    # has_contract — filialda shartnoma (loyiha ham) bor: mavjud shartnoma kiritishda faqat shartnomasizlari tanlanadi
    out_b = [{"id": b.id, "name": b.name, "district_id": b.district_id, "code": b.code, "mine": scope is None or b.district_id in scope,
              "has_contract": b.id in with_ct} for b in branches]
    head = {"id": cust.id, "name": cust.name, "district_id": cust.district_id, "code": cust.code, "kind": cust.kind}
    if not in_scope:
        return {"customer": head, "active_contract": None, "last_contract": None, "branches": out_b, "in_scope": False}
    act = await active_contract(db, cust.id)
    last = await last_contract(db, cust.id)
    brief = lambda c: {"id": c.id, "number": c.display_number, "valid_from": c.valid_from, "valid_to": c.valid_to}  # noqa: E731
    return {"customer": head, "active_contract": brief(act) if act else None, "last_contract": brief(last) if last else None,
            "branches": out_b, "in_scope": True}


class BranchIn(BaseModel):
    """D3a: bosh tashkilot (STIR yoki JSHSHIR bo'yicha) ostida yangi filial — o'z tumanida, o'z manzili bilan."""
    stir: str = Field(pattern=r"^(\d{9}|\d{14})$")
    district_id: int
    name: str = Field(min_length=2, max_length=200)
    address: str | None = Field(None, max_length=255)
    phone: str | None = Field(None, max_length=30)


async def create_branch(db: AsyncSession, actor: User, body: BranchIn) -> Customer:
    from app.repositories import customers as cust_repo
    from app.schemas import CustomerIn
    from app.services import customer_service, situation
    head = await (cust_repo.by_pinfl(db, body.stir) if len(body.stir) == 14 else cust_repo.by_stir(db, body.stir))
    if not head:
        raise not_found("customer")
    access.check_scope(actor, body.district_id)  # filial — xodimning o'z tumanida; bosh tashkilot boshqa tumanda bo'lishi mumkin
    br = await customer_service.create(db, CustomerIn(name=body.name, district_id=body.district_id, address=body.address,
                                                      phone=body.phone), actor)
    b = await db.get(Customer, br.id)
    b.parent_id, b.kind = head.id, head.kind
    situation.activity(db, "act_branch_created", f"Yangi filial: «{head.name}» — «{b.name}»",
                       params={"head": head.name, "branch": b.name}, district_id=b.district_id, actor_id=actor.id, ref=("customer", b.id))
    await db.commit()
    return b


async def last_contract(db: AsyncSession, customer_id: int) -> Contract | None:
    """Oxirgi imzolangan (faol holatdagi) shartnoma — muddati tugagan bo'lsa ham."""
    q = (select(Contract).where(Contract.customer_id == customer_id, Contract.status.in_(LIVE))
         .order_by(Contract.valid_to.desc(), Contract.id.desc()).limit(1))
    return (await db.execute(q)).scalar_one_or_none()


REQUEST_KINDS = {"amendment": "Qo'shimcha shartnoma", "branch": "Yangi filial", "address": "Manzilni o'zgartirish"}


class RequestIn(BaseModel):
    stir: str = Field(pattern=r"^(\d{9}|\d{14})$")  # J: STIR (9) yoki JSHSHIR (14, o'zini o'zi band qilgan)
    kind: str = Field(pattern="^(amendment|address)$")  # D3a: «branch» — endi haqiqiy filial (create_branch)
    note: str | None = Field(None, max_length=500)


async def create_request(db: AsyncSession, actor: User, body: RequestIn) -> ContractRequest:
    """Yangi shartnoma o'rniga — mavjud kontragent bo'yicha so'rov: qo'shimcha shartnoma (buxgalterga) yoki filial/manzil (GPS'ga)."""
    from app.repositories import customers as cust_repo
    cust = await (cust_repo.by_pinfl(db, body.stir) if len(body.stir) == 14 else cust_repo.by_stir(db, body.stir))
    if not cust:
        raise not_found("customer")
    access.check_scope(actor, cust.district_id)
    last = await last_contract(db, cust.id)
    if not last:
        raise invalid("no_contract", "Bu korxonada imzolangan shartnoma yo'q")
    r = ContractRequest(kind=body.kind, customer_id=cust.id, contract_id=last.id, district_id=cust.district_id,
                        note=(body.note or "").strip() or None, created_by_id=actor.id)
    db.add(r)
    await db.flush()
    from app.services import situation
    situation.activity(db, "act_contract_request", f"So'rov: {REQUEST_KINDS[body.kind]} — {last.display_number} «{cust.name}»",
                       params={"kind": body.kind, "contract": last.display_number, "customer": cust.name},
                       district_id=cust.district_id, actor_id=actor.id, ref=("customer", cust.id))
    await db.commit()
    return r


async def list_requests(db: AsyncSession, actor: User, kind: str | None, status: str | None) -> list[dict]:
    q = select(ContractRequest, Customer, Contract).join(Customer, Customer.id == ContractRequest.customer_id) \
        .outerjoin(Contract, Contract.id == ContractRequest.contract_id).order_by(ContractRequest.id.desc()).limit(300)
    s = access.scope(actor)
    if s is not None:
        q = q.where(ContractRequest.district_id.in_(s or {-1}))
    if kind:
        q = q.where(ContractRequest.kind == kind)
    if status:
        q = q.where(ContractRequest.status == status)
    return [{"id": r.id, "kind": r.kind, "status": r.status, "note": r.note, "created_at": r.created_at, "district_id": r.district_id,
             "customer": {"id": c.id, "name": c.name, "stir": c.stir, "pinfl": c.pinfl, "code": c.code, "phone": c.phone},
             "contract": {"id": ct.id, "number": ct.display_number, "valid_to": ct.valid_to, "price": float(ct.price) if ct.price else None} if ct else None}
            for r, c, ct in (await db.execute(q)).all()]


class CounterpartyIn(BaseModel):
    stir: str | None = Field(None, pattern=r"^\d{9}$")
    pinfl: str | None = Field(None, pattern=r"^\d{14}$")  # D2b: o'zini o'zi band qilgan (STIR o'rniga)
    name: str = Field(min_length=2, max_length=200)
    district_id: int
    phone: str | None = Field(None, max_length=30)


async def counterparty(db: AsyncSession, actor: User, body: CounterpartyIn) -> Customer:
    """Korxona = shartnoma kontragenti: STIR bazada bo'lsa — o'sha korxona, aks holda rekvizitlardan yangisi (joylashuv — GPS oynasida)."""
    from app.repositories import customers as cust_repo
    from app.schemas import CustomerIn
    from app.services import customer_service
    if not body.stir and not body.pinfl:
        raise invalid("stir_required", "STIR yoki JSHSHIR kerak")
    cust = await (cust_repo.by_stir(db, body.stir) if body.stir else cust_repo.by_pinfl(db, body.pinfl))
    if cust:
        access.check_scope(actor, cust.district_id)
        return cust
    cust = await customer_service.create(db, CustomerIn(name=body.name, district_id=body.district_id, stir=body.stir, phone=body.phone), actor)
    if body.pinfl and not body.stir:
        c = await db.get(Customer, cust.id)
        c.kind, c.pinfl = SELF_EMPLOYED, body.pinfl
        await db.commit()
        cust = await cust_repo.get(db, cust.id)
    return cust


async def save_draft(db: AsyncSession, actor: User, contract_id: int, body: ContractDraftIn) -> Contract:
    """Usta yopilganda yoki «Orqaga»: forma tekshiruvsiz saqlanadi (korxona kartasiga emas — loyihaga)."""
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status not in ("draft", "returned"):
        raise conflict("contract_locked", "Shartnoma imzolangan")
    ct.draft_data = body.model_dump_json(exclude={"customer_id"})
    if body.valid_from and body.valid_to and body.valid_to >= body.valid_from:
        ct.valid_from, ct.valid_to = body.valid_from, body.valid_to
    if body.annual_volume is not None:
        ct.annual_volume = body.annual_volume
    await db.commit()
    return await get(db, actor, ct.id)


DELETE_REASON_MIN = 5


async def delete_draft(db: AsyncSession, actor: User, contract_id: int, reason: str | None) -> None:
    """Tugallanmagan shartnomani o'chirish — faqat izoh bilan. Yozuv arxivga («deleted»): ro'yxat, sanoq va hisobga kirmaydi;
    raqam va platforma ID bo'shatiladi (xato kiritilgan mavjud shartnomani to'g'ri qayta kiritish uchun), eskisi archived_number'da.
    Vaziyat paneliga ogohlantirish (admin va tuman manageri)."""
    from app.models.enums import SituationLevel
    from app.services import situation
    reason = (reason or "").strip()
    if len(reason) < DELETE_REASON_MIN:
        raise invalid("reason_required", f"O'chirish sababini yozing (kamida {DELETE_REASON_MIN} belgi)")
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status != "draft":
        raise conflict("contract_locked", "Faqat tugallanmagan shartnomani o'chirish mumkin")
    cust = ct.customer
    district = await db.get(District, cust.district_id)
    label = ct.display_number or "raqamsiz loyiha"
    ct.archived_number = " / ".join(x for x in (ct.number, ct.platform_id) if x) or None
    ct.number = ct.platform_id = None
    ct.status, ct.is_active, ct.deleted_at, ct.delete_reason = "deleted", False, utcnow(), reason
    _event(ct, actor, "deleted", reason)
    situation.add(db, SituationLevel.warning, "contract_deleted",
                  f"Shartnoma o'chirildi: {label} «{cust.name}» ({district.name if district else '—'}) — {reason}",
                  params={"contract": label, "customer": cust.name, "district": district.name if district else None, "comment": reason,
                          "contract_id": ct.id},
                  district_id=cust.district_id, actor_id=actor.id, ref=("customer", cust.id))
    # T: shartnoma o'chirilishidan admin doim xabardor — har adminga bildirishnoma
    from app.services.contract_cleanup import notify_admins
    await notify_admins(db, "contract_deleted", f"Shartnoma o'chirildi: {label} «{cust.name}» ({district.name if district else '—'}) — {reason}",
                        {"contract": label, "customer": cust.name, "district": district.name if district else "", "comment": reason,
                         "who": actor.full_name}, actor.id)
    await situation.commit(db)
    from app.services import notifications
    await notifications.publish(db)


async def sign(db: AsyncSession, storage: Storage, actor: User, contract_id: int, signed_on: date | None, method: str,
               platform: str | None, platform_id: str | None, file: tuple[bytes, str, str] | None,
               paper_reason: str | None = None, paper_note: str | None = None) -> Contract:
    """Legal: imzo usulini belgilab buxgalterga yuboradi («Tasdiq kutilmoqda»). Imzolanganini FAQAT buxgalter tasdiqlaydi:
    elektron — Didox'da imzolangach platforma ID bilan; qog'oz — legal yuklagan skan (PDF) bo'yicha. Tasdiqqacha faol emas.
    platform/platform_id legal'dan qabul qilinmaydi (eski mijozlar uchun parametrlar qoldi)."""
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status not in ("draft", "returned"):
        raise conflict("contract_locked", "Shartnoma allaqachon buxgalterga yuborilgan")
    if not ct.number or ct.draft_data:
        raise conflict("contract_incomplete", "Avval ma'lumotlarni tekshirib, saqlang")
    if method not in ("electronic", "paper"):
        raise invalid("bad_sign_method", "Imzo usuli: elektron yoki qog'oz")
    manual = ct.source in ("manual", "import")
    note = (paper_note or "").strip() or None
    if not manual and method == "electronic":  # B2: elektron — buxgalter tekshiruvi → Didox
        raise conflict("use_review", "Elektron shartnoma avval buxgalter tekshiruviga yuboriladi")
    if not manual and method == "paper":
        if paper_reason not in PAPER_REASONS:
            raise invalid("paper_reason_required", "Qog'oz imzo sababini tanlang")
        if paper_reason == "other" and len(note or "") < 5:
            raise invalid("paper_note_required", "Sabab «boshqa» — izoh yozing")
    if signed_on and signed_on > local_day(utcnow()):
        raise invalid("bad_dates", "Imzolangan sana kelajakda bo'lmasin")
    if method == "paper":
        if not signed_on:
            raise invalid("signed_on_required", "Qog'ozda imzolangan sanani kiriting")
        if not file and not ct.scan_key:
            raise invalid("scan_required_paper", "Qog'ozda imzolangan shartnomaning skanini (PDF) yuklang")
    if file:
        await _put_scan(storage, ct, file)
    was_returned = ct.status == "returned"
    ct.status, ct.sign_method = "signed", method
    if not manual:
        ct.paper_reason, ct.paper_note = (paper_reason, note) if method == "paper" else (None, None)
    prov = await _provider(db, ct.customer.district_id)
    await contract_tpl.lock(db, ct, prov.id if prov else None)  # hujjat matni shu versiyada qulflanadi
    ct.is_active = manual  # yangi shartnoma — faqat buxgalter tasdig'idan keyin faol (murojaat, GPS)
    ct.signed_on = signed_on if method == "paper" else None  # elektron — sanani buxgalter kiritadi
    if not manual:
        ct.platform = ct.platform_id = None
    ct.signed_at, ct.return_comment = utcnow(), None
    _event(ct, actor, "resubmitted" if was_returned else "signed", f"qog'oz: {paper_reason}" + (f" — {note}" if note else "")
           if method == "paper" and not manual else None)
    log(db, ct, ct.customer, actor, "act_contract_signed", f"Shartnoma buxgalter tasdig'iga yuborildi: {ct.display_number} «{ct.customer.name}»"
        + (" (qayta)" if was_returned else "") + (" — qog'oz" if method == "paper" and not manual else ""))
    await db.commit()
    return await get(db, actor, ct.id)


async def _put_scan(storage: Storage, ct: Contract, file: tuple[bytes, str, str]) -> None:
    data, ctype, name = file
    ctype = (ctype or "").split(";")[0].strip().lower()
    if ctype not in SCAN_TYPES:
        raise invalid("bad_scan", "Fayl faqat PDF bo'lsin")
    if not data or len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise invalid("file_too_large", f"Fayl bo'sh yoki {get_settings().max_upload_mb} MB dan katta")
    key = f"contracts/{ct.id}/{uuid4().hex}.{SCAN_TYPES[ctype]}"
    await run_in_threadpool(storage.put, key, data, ctype)
    ct.scan_key, ct.scan_type, ct.scan_name = key, ctype, (name or "")[:150] or None


async def attach_scan(db: AsyncSession, storage: Storage, actor: User, contract_id: int, file: tuple[bytes, str, str]) -> Contract:
    ct = await _own(db, actor, contract_id, lock=True)
    await _put_scan(storage, ct, file)
    if ct.status == "draft" and ct.source in ("manual", "import") and ct.number:
        _promote_existing(db, ct, ct.customer, actor)
    await db.commit()
    return await get(db, actor, ct.id)


class ApproveIn(BaseModel):
    """Buxgalter tasdig'i: elektron shartnomada — platforma, hujjat ID va kontragent imzolagan sana."""
    platform: str | None = Field(None, pattern="^(didox|hujjat|soliq|other)$")
    platform_id: str | None = Field(None, max_length=40)
    signed_on: date | None = None


async def approve(db: AsyncSession, actor: User, contract_id: int, body: ApproveIn | None = None) -> Contract:
    """Imzolanganini faqat buxgalter tasdiqlaydi → «Tasdiqlandi», faol (murojaat, GPS) va hisob-kitobga kiradi."""
    body = body or ApproveIn()
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status != "signed":
        raise conflict("contract_not_signed", "Faqat imzolangan (tasdiq kutayotgan) shartnoma tasdiqlanadi")
    prov = await _provider(db, ct.customer.district_id)
    await contract_tpl.lock(db, ct, prov.id if prov else None)
    if body.signed_on and body.signed_on > local_day(utcnow()):
        raise invalid("bad_dates", "Imzolangan sana kelajakda bo'lmasin")
    pid = (body.platform_id or "").strip() or None
    if ct.sign_method == "electronic" and ct.source not in ("manual", "import") and not ct.platform_id:
        if not body.platform or not pid:
            raise invalid("platform_required", "Elektron shartnomada platforma va hujjat ID kiritiladi")
    if pid:
        dup = (await db.execute(select(Contract.id).where(Contract.platform_id == pid, Contract.id != ct.id))).first()
        if dup:
            raise conflict("platform_id_taken", "Bu platforma ID boshqa shartnomada bor")
        ct.platform, ct.platform_id = body.platform or ct.platform or "other", pid
    if body.signed_on or not ct.signed_on:
        ct.signed_on = body.signed_on or local_day(utcnow())
    ct.is_active = True
    ct.status, ct.approved_at, ct.approved_by_id = "approved", utcnow(), actor.id
    _event(ct, actor, "approved")
    log(db, ct, ct.customer, actor, "act_contract_approved", f"Buxgalter tasdiqladi: {ct.display_number} «{ct.customer.name}»")
    _notify(db, ct, actor, "contract_approved", f"Buxgalter tasdiqladi: {ct.display_number} «{ct.customer.name}»")
    await db.commit()
    await _publish(db)
    return await get(db, actor, ct.id)


async def return_(db: AsyncSession, actor: User, contract_id: int, comment: str) -> Contract:
    """Buxgalter qaytaradi: oldindan tekshiruvda (review) yoki kontragent imzolagandan keyin (signed)."""
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status not in ("signed", "review"):
        raise conflict("contract_not_signed", "Faqat tekshiruvdagi yoki tasdiq kutayotgan shartnoma qaytariladi")
    pre = ct.status == "review"
    ct.status, ct.return_comment = "returned", comment.strip()
    if pre:
        ct.template_version_id = None  # loyiha yana faol shablon bilan
    _event(ct, actor, "returned", comment.strip())
    log(db, ct, ct.customer, actor, "act_contract_returned", f"Buxgalter qaytardi: {ct.display_number} «{ct.customer.name}»", comment.strip())
    _notify(db, ct, actor, "contract_returned", f"Buxgalter qaytardi: {ct.display_number} «{ct.customer.name}»", comment.strip())
    await db.commit()
    await _publish(db)
    return await get(db, actor, ct.id)


async def _publish(db: AsyncSession) -> None:
    from app.services import notifications
    await notifications.publish(db)


# --- B2: elektron jarayon ---
async def submit_review(db: AsyncSession, actor: User, contract_id: int) -> Contract:
    """Legal: tayyor loyiha → buxgalter oldindan tekshiruviga. Hujjat matni shu paytdagi faol shablon versiyasida qulflanadi."""
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status not in ("draft", "returned"):
        raise conflict("contract_locked", "Shartnoma allaqachon buxgalterga yuborilgan")
    if ct.source in ("manual", "import"):
        raise conflict("not_flow_contract", "Mavjud shartnoma tekshiruvga yuborilmaydi")
    if not ct.number or ct.draft_data:
        raise conflict("contract_incomplete", "Avval ma'lumotlarni tekshirib, saqlang")
    was_returned = ct.status == "returned"
    ct.status, ct.sign_method, ct.return_comment = "review", "electronic", None
    ct.paper_reason = ct.paper_note = None
    ct.platform = ct.platform_id = ct.didox_state = ct.didox_raw = None
    ct.reviewed_at = ct.reviewed_by_id = ct.sent_at = None
    prov = await _provider(db, ct.customer.district_id)
    await contract_tpl.lock(db, ct, prov.id if prov else None)
    _event(ct, actor, "review")
    log(db, ct, ct.customer, actor, "act_contract_review", f"Buxgalter tekshiruviga yuborildi: {ct.display_number} «{ct.customer.name}»"
        + (" (qayta)" if was_returned else ""))
    await db.commit()
    return await get(db, actor, ct.id)


async def review_ok(db: AsyncSession, actor: User, contract_id: int) -> Contract:
    """Buxgalter: loyihani tekshirdi — legal Didox'ga yuborishi mumkin."""
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status != "review":
        raise conflict("contract_not_review", "Shartnoma tekshiruvda emas")
    ct.status, ct.reviewed_at, ct.reviewed_by_id = "ready", utcnow(), actor.id
    _event(ct, actor, "review_ok")
    log(db, ct, ct.customer, actor, "act_contract_review_ok", f"Buxgalter Didox'ga yuborishga ruxsat berdi: {ct.display_number} «{ct.customer.name}»")
    _notify(db, ct, actor, "contract_ready", f"Didox'ga yuborishga ruxsat berildi: {ct.display_number} «{ct.customer.name}»")
    await db.commit()
    await _publish(db)
    return await get(db, actor, ct.id)


async def send(db: AsyncSession, actor: User, contract_id: int, didox_id: str) -> Contract:
    """Legal: hujjatni Didox'da kontragentga yubordi — Didox ID kiritiladi; holat avtomatik o'qiladi."""
    from app.didox.client import ID_RE
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status != "ready":
        raise conflict("contract_not_ready", "Avval buxgalter tekshiruvi kerak")
    did = (didox_id or "").strip()
    if not ID_RE.match(did):
        raise invalid("bad_didox_id", "Didox ID: 6–40 ta lotin harf, raqam yoki «-»")
    dup = (await db.execute(select(Contract.id).where(Contract.platform_id == did, Contract.id != ct.id))).first()
    if dup:
        raise conflict("platform_id_taken", "Bu platforma ID boshqa shartnomada bor")
    ct.status, ct.platform, ct.platform_id, ct.sent_at = "sent", "didox", did, utcnow()
    ct.didox_state, ct.didox_raw, ct.didox_checked_at = "sent", None, None
    _event(ct, actor, "sent", did)
    log(db, ct, ct.customer, actor, "act_contract_sent", f"Kontragentga Didox orqali yuborildi: {ct.display_number} «{ct.customer.name}» (ID {did})")
    await db.commit()
    return await get(db, actor, ct.id)


async def didox_auto(db: AsyncSession, contract_id: int) -> bool:
    """Shu shartnoma viloyatida faol Didox ulanishi bormi (bo'lsa — «kontragent imzoladi» faqat avtomatik)."""
    from app.models import DidoxAccount
    from app.core.config import get_settings
    if get_settings().didox_effective_mode == "off":
        return False
    ct = await db.get(Contract, contract_id)
    cust = await db.get(Customer, ct.customer_id) if ct else None
    prov = await _provider(db, cust.district_id) if cust else None
    if not prov:
        return False
    return (await db.execute(select(DidoxAccount.id).where(DidoxAccount.provider_id == prov.id, DidoxAccount.is_active.is_(True)))).first() is not None


async def mark_signed(db: AsyncSession, actor: User, contract_id: int, signed_on: date | None) -> Contract:
    """Legal: kontragent imzoladi (qo'lda) — faqat viloyatda Didox ulanishi bo'lmasa."""
    ct = await _own(db, actor, contract_id, lock=True)
    if ct.status != "sent":
        raise conflict("contract_not_sent", "Shartnoma kontragentga yuborilmagan")
    if await didox_auto(db, ct.id):
        raise conflict("didox_auto", "Didox ulangan — imzo holati avtomatik o'qiladi")
    if signed_on and signed_on > local_day(utcnow()):
        raise invalid("bad_dates", "Imzolangan sana kelajakda bo'lmasin")
    apply_didox(db, ct, "signed", None, actor, signed_on)
    await db.commit()
    await _publish(db)
    return await get(db, actor, ct.id)


def apply_didox(db: AsyncSession, ct: Contract, state: str, raw: int | None, actor: User | None = None, signed_on: date | None = None) -> bool:
    """Didox holati (avtomatik yoki qo'lda) → shartnoma. O'zgarsa True. ct.customer va ct.events yuklangan bo'lsin."""
    ct.didox_checked_at, ct.didox_raw = utcnow(), raw if raw is not None else ct.didox_raw
    if ct.status != "sent" or state == ct.didox_state or state not in ("signed", "rejected", "cancelled"):
        return False
    ct.didox_state = state
    name = f"{ct.display_number} «{ct.customer.name}»"
    if state == "signed":
        ct.status, ct.signed_at, ct.is_active = "signed", utcnow(), False
        ct.signed_on = signed_on or local_day(utcnow())
        _event(ct, actor, "didox_signed")
        log(db, ct, ct.customer, actor, "act_contract_didox_signed", f"Kontragent Didox'da imzoladi: {name} — buxgalter tasdig'i kutilmoqda")
        _notify(db, ct, actor, "contract_didox_signed", f"Kontragent Didox'da imzoladi: {name}")
    else:
        why = "Kontragent Didox'da rad etdi" if state == "rejected" else "Didox'da hujjat bekor qilindi"
        ct.status, ct.return_comment, ct.template_version_id = "returned", why, None
        _event(ct, actor, "didox_rejected", why)
        log(db, ct, ct.customer, actor, "act_contract_didox_rejected", f"{why}: {name}")
        _notify(db, ct, actor, "contract_didox_rejected", f"Didox: {name} qaytdi", why)
    return True


async def scan(db: AsyncSession, storage: Storage, actor: User, contract_id: int) -> tuple[bytes, str, str]:
    ct = await _own(db, actor, contract_id)
    if not ct.scan_key:
        raise not_found("scan")
    return await run_in_threadpool(storage.get, ct.scan_key), ct.scan_type or "application/octet-stream", ct.scan_name or "scan"


# --- ro'yxat ---
async def used_m3(db: AsyncSession, contracts: list[Contract]) -> dict[int, float]:
    """Shartnoma muddati ichida yashil murojaatlarning kubi (varaqa yoki akt)."""
    if not contracts:
        return {}
    custs = list((await db.execute(select(Customer).where(Customer.id.in_({c.customer_id for c in contracts})))).scalars())
    led = await billing.load(db, custs)
    return {c.id: float(led.usage.get(c.id, 0)) for c in contracts}


def _text(q: str):
    """Qidiruv: korxona nomi (kirill / lotin, tirnoqsiz — `name_key`; filialda bosh tashkilot nomi va STIR'i ham), brend, kod, STIR,
    shartnoma raqami, platforma ID. `%` va `_` — oddiy belgi."""
    t = q.strip().lower()
    has = lambda col, v: col.contains(v, autoescape=True)  # noqa: E731
    head = aliased(Customer)
    k = name_key(t)
    cond = [has(func.lower(Customer.name), t), has(func.lower(Customer.brand), t), has(func.lower(Customer.code), t), has(Customer.stir, t),
            has(func.lower(Contract.number), t), has(Contract.platform_id, t),
            Customer.parent_id.in_(select(head.id).where(or_(has(head.stir, t), *([has(head.name_key, k)] if k else []))))]
    if k:
        cond.append(has(Customer.name_key, k))
    return or_(*cond)


def _filtered(qry, actor: User, q: str | None, district_id: int | None, sign: str | None, source: str | None, only: set[int] | None = None):
    """Ro'yxat va holatlar soni uchun umumiy filtrlar (doira, tuman, imzo usuli, manba, qidiruv; only — OKED bo'yicha korxonalar)."""
    qry = qry.join(Customer, Customer.id == Contract.customer_id)
    s = access.scope(actor)
    if s is not None:
        qry = qry.where(Customer.district_id.in_(s or {-1}))
    if district_id:
        qry = qry.where(Customer.district_id == district_id)
    if sign == "paper":
        qry = qry.where(or_(Contract.sign_method.is_(None), Contract.sign_method != "electronic"))
    elif sign == "electronic":
        qry = qry.where(Contract.sign_method == "electronic")
    if source == "existing":
        qry = qry.where(Contract.source.in_(("manual", "import")))
    elif source:
        qry = qry.where(Contract.source == source)
    if q and q.strip():
        qry = qry.where(_text(q))
    if only is not None:
        qry = qry.where(Customer.id.in_(only or {-1}))
    return qry


async def counts(db: AsyncSession, actor: User, q: str | None = None, district_id: int | None = None, sign: str | None = None,
                 source: str | None = None) -> dict[str, int]:
    """D1: holatlar bo'yicha sonlar (filtr tugmalari uchun) — joriy filtrlar bilan, cheklovsiz."""
    qry = _filtered(select(Contract.status, func.count(Contract.id)), actor, q, district_id, sign, source).where(Contract.status != "deleted")
    out = dict((await db.execute(qry.group_by(Contract.status))).all())
    out["all"] = sum(out.values())
    return out


# S8: shartnomalar paneli — bosqich toifalari (KPI kartalari va jadval filtri). Toifalar kesishishi mumkin (GPS toifalari — korxona joylashuvi).
_SCAN = and_(Contract.status == "draft", Contract.number.is_not(None), Contract.draft_data.is_(None),
             or_(Contract.source.in_(("manual", "import")), Contract.sign_method == "paper"))
_ELEC = Contract.sign_method == "electronic"
_SUBMITTED = Contract.status.in_(("review", "ready", "sent", "signed", "approved"))
CATS = {
    "draft": and_(Contract.status == "draft", not_(_SCAN)),
    "review": Contract.status == "review",
    "ready": Contract.status == "ready",
    "sent": Contract.status == "sent",
    "signed_el": and_(Contract.status == "signed", _ELEC),
    "signed_paper": and_(Contract.status == "signed", or_(Contract.sign_method.is_(None), not_(_ELEC))),
    "returned": Contract.status == "returned",
    "scan": _SCAN,
    "loc_none": and_(_SUBMITTED, Customer.location_status == LocationStatus.none),
    "loc_pending": and_(_SUBMITTED, Customer.location_status == LocationStatus.pending),
    "approved": Contract.status == "approved",
}


def _period(qry, since: datetime | None, until: datetime | None):
    if since is not None:
        qry = qry.where(Contract.created_at >= since)
    if until is not None:
        qry = qry.where(Contract.created_at < until)
    return qry


async def kpis(db: AsyncSession, actor: User, period: str = "month", d_from: date | None = None, d_to: date | None = None,
               q: str | None = None, district_id: int | None = None, sign: str | None = None, source: str | None = None,
               now: datetime | None = None, oked: str | None = None) -> dict:
    """S8: toifalar soni (tanlangan davrda kiritilgan shartnomalar) + «Kiritilgan»: joriy hafta / oy / yil (davr filtrisiz)."""
    from app.services.stats_topics import window
    now = now or utcnow()
    w = window(period, d_from, d_to, now)
    only = await contract_oked.customers(db, oked) if oked else None
    base = _filtered(select(func.count(Contract.id)), actor, q, district_id, sign, source, only).where(Contract.status != "deleted")
    cats = {k: (await db.execute(_period(base.where(cond), w.since, w.until))).scalar_one() for k, cond in CATS.items()}
    cats["all"] = (await db.execute(_period(base, w.since, w.until))).scalar_one()
    entered = {}
    for p in ("week", "month", "year"):
        pw = window(p, now=now)
        entered[p] = (await db.execute(_period(base, pw.since, pw.until))).scalar_one()
    return {"from": w.d0, "to": w.d1 - timedelta(days=1), "cats": cats, "entered": entered}


STATUS_ORDER = ("draft", "returned", "review", "ready", "sent", "signed", "approved")
BALANCE_SORTS = ("debit", "credit")
SORTS = ("number", "customer", "district", "type", "total", "valid_from", "valid_to", "duration", "status", *BALANCE_SORTS)


def _sort_expr(key: str, dialect: str):
    """Ustun → SQL ifoda. `total` — `totals()` bilan bir xil qoida, `duration` — kunlar."""
    if key == "number":
        return func.coalesce(func.nullif(Contract.platform_id, ""), Contract.number)
    if key == "customer":  # filialda ro'yxatda bosh tashkilot nomi ko'rinadi
        head = aliased(Customer)
        return func.coalesce(select(head.name_key).where(head.id == Customer.parent_id).correlate(Customer).scalar_subquery(), Customer.name_key)
    if key == "district":
        return select(District.name).where(District.id == Customer.district_id).correlate(Customer).scalar_subquery()
    if key == "total":
        y = lambda c: extract("year", c) * 12 + extract("month", c)  # noqa: E731
        qty = case((Contract.type == ContractType.per_trip, func.coalesce(Contract.annual_trips, 0)),
                   (Contract.type == ContractType.monthly, case((Contract.valid_to >= Contract.valid_from, y(Contract.valid_to) - y(Contract.valid_from) + 1),
                                                                else_=0)),
                   (Contract.type == ContractType.one_off, 1), else_=func.coalesce(Contract.annual_volume, 0))
        return qty * func.coalesce(Contract.price, 0)
    if key == "duration":
        return (func.julianday(Contract.valid_to) - func.julianday(Contract.valid_from) if dialect == "sqlite"
                else func.datediff(Contract.valid_to, Contract.valid_from))
    if key == "status":
        return case(*((Contract.status == x, i) for i, x in enumerate(STATUS_ORDER)), else_=len(STATUS_ORDER))
    return {"type": Contract.type, "valid_from": Contract.valid_from, "valid_to": Contract.valid_to}[key]


async def search(db: AsyncSession, actor: User, status: str | None = None, q: str | None = None, district_id: int | None = None,
                 limit: int = 100, offset: int = 0, sign: str | None = None, source: str | None = None, cat: str | None = None,
                 since: datetime | None = None, until: datetime | None = None, sort: str | None = None, desc: bool = False,
                 oked: str | None = None) -> tuple[list[Contract], int]:
    """sort — SORTS dan ustun (bo'sh qiymat doim oxirida), berilmasa — yangisi yuqorida. Debet / kredit bazada saqlanmaydi: filtrga tushgan
    barcha korxonalar qoldig'i hisoblanib tartiblanadi (faqat `accounting.view`)."""
    if sort and (sort not in SORTS or (sort in BALANCE_SORTS and not actor.can("accounting.view"))):
        raise invalid("bad_sort", "Tartib: " + ", ".join(SORTS))
    if cat and cat not in CATS:
        raise invalid("bad_cat", "Toifa: " + ", ".join(CATS))
    only = await contract_oked.customers(db, oked) if oked else None

    def narrow(qry):
        qry = _period(_filtered(qry, actor, q, district_id, sign, source, only), since, until)
        if cat:
            qry = qry.where(CATS[cat])
        if status:
            return qry.where(Contract.status.in_([x for x in status.split(",") if x != "deleted"] or ["-"]))
        return qry.where(Contract.status != "deleted")

    total = (await db.execute(narrow(select(func.count(Contract.id))))).scalar_one()
    load = (selectinload(Contract.customer).selectinload(Customer.parent), selectinload(Contract.events))
    if sort in BALANCE_SORTS:
        pairs = (await db.execute(narrow(select(Contract.id, Contract.customer_id)))).all()
        custs = list((await db.execute(select(Customer).where(Customer.id.in_({c for _, c in pairs} or {-1})))).scalars())
        led = await billing.load(db, custs)
        val = {c.id: led.row(c.id)[sort] for c in custs}
        ids = [i for i, c in sorted(pairs, key=lambda p: (-val[p[1]] if desc else val[p[1]], p[1], -p[0]))][offset:offset + limit]
        by = {c.id: c for c in (await db.execute(select(Contract).where(Contract.id.in_(ids or [-1])).options(*load))).scalars()}
        return [by[i] for i in ids], total
    qry = narrow(select(Contract)).options(*load)
    if sort:
        e = _sort_expr(sort, db.get_bind().dialect.name)
        qry = qry.order_by(case((e.is_(None), 1), else_=0), e.desc() if desc else e.asc())
    rows = list((await db.execute(qry.order_by(Contract.id.desc()).limit(limit).offset(offset))).scalars())
    return rows, total


async def money_rows(db: AsyncSession, actor: User, contracts: list[Contract]) -> dict[int, dict]:
    """Ro'yxat qatorlari uchun: olib ketilgan m³ (shartnoma bo'yicha) va debet / kredit — korxona qoldig'i (to'lov korxonaga yoziladi,
    shartnomaga emas), faqat `accounting.view` huquqi borlarga."""
    if not contracts:
        return {}
    custs = list((await db.execute(select(Customer).where(Customer.id.in_({c.customer_id for c in contracts})))).scalars())
    led = await billing.load(db, custs)
    bal = {c.id: led.row(c.id) for c in custs} if actor.can("accounting.view") else {}
    return {c.id: {"used": float(led.usage.get(c.id, 0)), **({k: bal[c.customer_id][k] for k in BALANCE_SORTS} if bal else {})} for c in contracts}


STATUS_LABEL = {"draft": "loyiha", "review": "buxgalter tekshiruvida", "ready": "Didox'ga yuborishga tayyor", "sent": "kontragentga yuborildi",
                "signed": "tasdiq kutilmoqda", "returned": "qaytarilgan", "approved": "tasdiqlangan"}


def requisites(c: Customer) -> dict:
    """Shartnoma ustasi uchun kontragent rekvizitlari: filialda (D3a) — bosh tashkilotniki + filialning o'z manzili / joylashuvi."""
    h = (c.parent or c) if c.parent_id else c
    return {"id": c.id, "name": h.name, "brand": c.brand, "code": c.code, "stir": h.stir, "kind": h.kind, "pinfl": h.pinfl,
            "parent_id": c.parent_id, "branch_name": c.name if c.parent_id else None, "site_id": c.site_id,
            "district_id": c.district_id, "director": h.director,
            "phone": c.phone, "legal_address": h.legal_address, "address": c.address, "bank": h.bank, "mfo": h.mfo,
            "account": h.account, "oked": h.oked, "cadastre": c.cadastre, "is_rented": c.is_rented,
            "lat": c.lat, "lng": c.lng, "location_status": c.location_status.value,
            "geofence": json.loads(c.geofence) if c.geofence else None}


async def requisites_of(db: AsyncSession, actor: User, customer_id: int) -> dict:
    c = await db.get(Customer, customer_id)
    if not c:
        raise not_found("customer")
    access.check_scope(actor, c.district_id)
    await load_parent(db, c)
    return requisites(c)


def out(ct: Contract, used: float | None = None, with_events: bool = False) -> dict:
    t = totals(ct.type, ct.price, ct.annual_volume, ct.annual_trips, ct.valid_from, ct.valid_to)
    c = ct.customer
    d = {"id": ct.id, "number": ct.number, "platform": ct.platform, "platform_id": ct.platform_id, "display_number": ct.display_number,
         "status": ct.status, "type": ct.type.value, "price": float(ct.price) if ct.price is not None else None,
         "annual_volume": float(ct.annual_volume) if ct.annual_volume is not None else None, "annual_trips": ct.annual_trips,
         "valid_from": ct.valid_from, "valid_to": ct.valid_to, "signed_on": ct.signed_on, "place": ct.place, "sign_method": ct.sign_method,
         "has_scan": bool(ct.scan_key), "return_comment": ct.return_comment, "signed_at": ct.signed_at, "approved_at": ct.approved_at,
         "created_at": ct.created_at, "total": float(t["total"]), "vat": float(t["vat"]), "is_active": ct.is_active,
         "customer": requisites(c) if c else None,  # D3a: filial — kontragent rekvizitlari bosh tashkilotdan
         "draft": json.loads(ct.draft_data) if ct.draft_data else None, "source": ct.source, "awaiting_scan": awaiting_scan(ct),
         "tariff_price": float(ct.tariff_price) if ct.tariff_price is not None else None, "price_reason": ct.price_reason,
         "reviewed_at": ct.reviewed_at, "sent_at": ct.sent_at, "didox_state": ct.didox_state, "didox_checked_at": ct.didox_checked_at,
         "paper_reason": ct.paper_reason, "paper_note": ct.paper_note,
         "submitted_by": next((e.actor.full_name for e in reversed(ct.events) if e.action in ("signed", "resubmitted", "imported") and e.actor),
                              None) if "events" in ct.__dict__ else None}
    if used is not None:
        d["used_m3"] = used
        if ct.annual_volume:
            pct = used / float(ct.annual_volume) * 100
            d["usage_pct"] = round(pct, 1)
            d["usage_level"] = "over" if pct >= 100 else "warn" if pct >= 90 else "ok"
    if with_events:
        d["events"] = [{"action": e.action, "comment": e.comment, "at": e.created_at, "actor": e.actor.full_name if e.actor else None}
                       for e in ct.events]
    return d


# --- hujjat ---
def _blank(v) -> str:
    return (str(v).strip() if v not in (None, "") else "") or "______"


def _se_blank(cust: Customer, v, empty: str = "—") -> str:
    """O'zini o'zi band qilganda bo'sh bank rekvizitlari — chiziqcha (to'ldiriladigan joy emas)."""
    return empty if cust.kind == SELF_EMPLOYED and not (v or "").strip() else _blank(v)


def context(ct: Contract, cust: Customer, prov: Provider | None) -> dict:
    t = totals(ct.type, ct.price, ct.annual_volume, ct.annual_trips, ct.valid_from, ct.valid_to)
    qty_dec = 0 if t["qty"] == t["qty"].to_integral() else 3
    vf, vt = ct.valid_from, ct.valid_to
    p = prov
    h = cust.parent or cust  # D3a: filial — buyurtmachi bosh tashkilot (nomi yonida qavsda filial), obyekt — filial
    se = h.kind == SELF_EMPLOYED
    name = h.name + (f" ({cust.name})" if cust.parent_id else "")
    return {
        "number": ct.platform_id or ct.number or "______", "place": _blank(ct.place), "date": (ct.signed_on or ct.valid_from).strftime("%d.%m.%Y"),
        "valid_from": vf.strftime("%d.%m.%Y"), "valid_to": vt.strftime("%d.%m.%Y"),
        "vf_d": f"{vf.day:02d}", "vf_m": f"{vf.month:02d}", "vf_y": str(vf.year), "vt_d": f"{vt.day:02d}", "vt_m": f"{vt.month:02d}", "vt_y": str(vt.year),
        "provider_name": _blank(p.full_name or p.name if p else None), "provider_director": _blank(p.director if p else None),
        "provider_address": _blank(p.address if p else None), "provider_phone": _blank(p.phone if p else None),
        "provider_inn": _blank(p.inn if p else None), "provider_oked": _blank(p.oked if p else None),
        "provider_account": _blank(p.account if p else None), "provider_bank": _blank(p.bank if p else None),
        "provider_mfo": _blank(p.mfo if p else None),
        "customer_name": _blank(name + (f" («{cust.brand.strip()}»)" if (cust.brand or "").strip() else "")),
        "customer_brand": (cust.brand or "").strip(), "customer_director": _blank(h.director or (h.name if se else None)),
        "customer_address": _blank(h.legal_address or cust.address), "customer_phone": _blank(cust.phone),
        "customer_stir": _blank(h.stir), "customer_oked": _blank(h.oked), "customer_account": _se_blank(h, h.account),
        "customer_bank": _se_blank(h, h.bank, "plastik karta orqali"), "customer_mfo": _se_blank(h, h.mfo),
        "customer_pinfl": (h.pinfl or "") if se else "", "customer_id_label": "ЖШШИР" if se else "СТИР",
        "customer_id": _blank(h.pinfl if se else h.stir), "payment_clause": PAYMENT_CLAUSE_SE if se else "",
        "object_address": _blank(cust.address or h.legal_address), "cadastre": _blank(cust.cadastre),
        "cadastre_clause": f", kadastr raqami: {cust.cadastre.strip()} bo‘lgan" if (cust.cadastre or "").strip() else "",
        "ownership": "ijara" if cust.is_rented else "mulk",
        "ownership_text": "ijara huquqi asosida foydalanishga berilgan" if cust.is_rented else "mulk huquqi asosida tegishli",
        "qty": f"{t['qty']:,.{qty_dec}f}".replace(",", " "), "unit": t["unit"],
        "unit_net": _fmt(t["unit_net"]), "net": _fmt(t["net"]), "vat": _fmt(t["vat"]), "total": _fmt(t["total"]),
        "total_words": money_words(t["total"]), "price": _fmt(t["price"], 0), "price_words": money_words(t["price"]).split(" so‘m")[0],
    }


async def document(db: AsyncSession, actor: User, contract_id: int, fmt: str) -> tuple[bytes, str, str]:
    from app.services.contract_doc import render_docx, render_pdf
    ct = await _own(db, actor, contract_id)
    prov = await _provider(db, ct.customer.district_id)
    v = await contract_tpl.version_for(db, ct, prov.id if prov else None)
    blocks = contract_tpl.drop_empty(contract_tpl.fill(contract_tpl.blocks_of(v), context(ct, ct.customer, prov)))
    title = f"Shartnoma {ct.display_number}"
    paper = ct.sign_method == "paper"
    fname = re.sub(r"[^\w\-]+", "_", f"shartnoma_{ct.display_number}")
    if fmt == "docx":
        data = await run_in_threadpool(render_docx, blocks, title, paper)
        return data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", f"{fname}.docx"
    mark = "LOYIHA — imzolanmagan" if ct.status == "draft" else None
    return await run_in_threadpool(render_pdf, blocks, title, paper, mark), "application/pdf", f"{fname}.pdf"


# --- GPS: «Yangi shartnoma» belgisi ---
def is_new(ct: Contract | None, today: date | None = None) -> bool:
    if not ct or ct.status not in LIVE or not ct.signed_at:
        return False
    today = today or local_day(utcnow())
    return (today - local_day(ct.signed_at)).days < NEW_BADGE_DAYS
