"""Firmalar va texnika pasporti (4-bosqich, qaror 2026-12-16).

- Firma (nomi va STIR) — GPS rol rahbari va admin yuritadi, mashinalarni ham ular biriktiradi; dispetcher va manager ko'rmaydi.
- Pasport — GPS xodimi (tuman dispetcheri yoki rahbar) to'ldiradi; qisman saqlash mumkin («to'liq emas» belgisi). Har o'zgarish jurnalda.
- Narxni dispetcher, rahbar va admin ko'radi; managerga yuborilmaydi.
- Holati (soz / nosoz) — grafikdagi «Nosoz»dan, GPS bor-yo'qligi — SmartGPS bog'lanishidan."""
import re
from datetime import date
from decimal import Decimal
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.errors import conflict, forbidden, invalid, not_found
from app.db.base import utcnow
from app.models import District, DriverProfile, User, Vehicle, VehicleEvent, VehicleFile, VehicleFirm, VehicleLink, VehiclePassport
from app.models.enums import Role
from app.services import access, schedule, situation
from app.services.storage import Storage

FUELS = ("diesel", "petrol", "methane", "propane", "electric")
FUEL_UZ = {"diesel": "dizel", "petrol": "benzin", "methane": "metan", "propane": "propan", "electric": "elektr"}
FIELDS = ("kind", "fuel", "year", "engine_no", "chassis_no", "tech_no", "camera", "price", "price_on")  # to'liqlik shu bo'yicha
LABEL = {"kind": "Turi", "fuel": "Yoqilg'i", "year": "Ishlab chiqarilgan yili", "engine_no": "Dvigatel", "chassis_no": "Shassi",
         "tech_no": "Texpasport", "camera": "Kamera", "price": "Narxi", "price_on": "Narx sanasi"}
FILE_KINDS = ("tech", "photo")


class PassportIn(BaseModel):
    kind: str | None = Field(None, max_length=80)
    fuel: str | None = Field(None, max_length=10)
    year: int | None = None
    engine_no: str | None = Field(None, max_length=40)
    chassis_no: str | None = Field(None, max_length=40)
    tech_no: str | None = Field(None, max_length=30)
    camera: bool | None = None
    price: Decimal | None = Field(None, max_digits=15, decimal_places=2)
    price_on: date | None = None


class FirmIn(BaseModel):
    name: str = Field(max_length=150)
    stir: str = Field(max_length=20)


class AssignIn(BaseModel):
    vehicle_ids: list[int] = Field(min_length=1, max_length=500)
    firm_id: int | None = None


def sees_firm(user: User) -> bool:
    return user.role == Role.admin or (user.role == Role.gps and access.is_head(user))


def sees_price(user: User) -> bool:
    return user.role in (Role.admin, Role.gps)


def missing(p: VehiclePassport | None) -> list[str]:
    return [k for k in FIELDS if p is None or getattr(p, k) is None]


async def _vehicle(db: AsyncSession, user: User, vehicle_id: int, lock: bool = False) -> Vehicle:
    q = select(Vehicle).where(Vehicle.id == vehicle_id)
    v = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if v is None:
        raise not_found("vehicle")
    access.check_scope(user, v.district_id)
    return v


def _event(db: AsyncSession, vehicle_id: int, actor: User, action: str, summary: str) -> None:
    db.add(VehicleEvent(vehicle_id=vehicle_id, actor_id=actor.id, action=action, summary=summary))


# ---------------- pasport ----------------
async def detail(db: AsyncSession, user: User, vehicle_id: int, year: int | None = None) -> dict:
    from app.services.gps import repairs, yearly
    v = await _vehicle(db, user, vehicle_id)
    p = await db.get(VehiclePassport, v.id)
    price, firm = sees_price(user), sees_firm(user)
    broken = (await repairs.active(db, v.district_id, schedule.today())).get(v.id)
    linked = (await db.execute(select(VehicleLink.id).where(VehicleLink.vehicle_id == v.id, VehicleLink.has_gps.is_(True)).limit(1))).first()
    files = {f.kind: f for f in (await db.execute(select(VehicleFile).where(VehicleFile.vehicle_id == v.id, VehicleFile.replaced_at.is_(None))
                                                  .order_by(VehicleFile.id))).scalars()}
    hide = [a for a, ok in (("price", price), ("firm", firm)) if not ok]
    ev = (await db.execute(select(VehicleEvent, User.full_name).outerjoin(User, User.id == VehicleEvent.actor_id).where(
        VehicleEvent.vehicle_id == v.id, VehicleEvent.action.not_in(hide)).order_by(VehicleEvent.id.desc()).limit(100))).all()
    d = await db.get(District, v.district_id)
    out = {"id": v.id, "plate": v.plate, "model": v.model, "gps_name": v.gps_name, "district_id": v.district_id, "district": d.name if d else None,
           "is_active": v.is_active, "has_gps": linked is not None, "broken": {"from_day": broken.from_day, "reason": broken.reason} if broken else None,
           "missing": [k for k in missing(p) if price or k not in ("price", "price_on")],
           "files": {k: {"id": f.id, "name": f.name, "ctype": f.ctype, "at": f.created_at} for k, f in files.items()},
           "events": [{"at": e.at, "by": by, "summary": e.summary} for e, by in ev], "fuels": list(FUELS), "max_mb": get_settings().max_upload_mb,
           "sees_price": price, **{k: getattr(p, k) if p else None for k in FIELDS}}
    out["price"] = float(out["price"]) if out["price"] is not None else None
    if not price:
        out["price"] = out["price_on"] = None
    if firm:
        f = await db.get(VehicleFirm, v.firm_id) if v.firm_id else None
        out["firm"] = {"id": f.id, "name": f.name, "stir": f.stir} if f else None
    drv = (await db.execute(select(User.full_name, User.phone).join(DriverProfile, DriverProfile.user_id == User.id).where(
        DriverProfile.vehicle_id == v.id, DriverProfile.archived_at.is_(None)))).first()
    out["driver"] = {"name": drv[0], "phone": drv[1]} if drv else None
    out["total"] = await yearly.vehicle(db, v.id, year)
    from app.services.gps import transfers
    out["transfers"] = await transfers.history(db, v.id)
    out["can_transfer"] = transfers.can(user) and v.is_active
    kinds = (await db.execute(select(VehiclePassport.kind).where(VehiclePassport.kind.is_not(None)).distinct().limit(50))).scalars()
    out["kinds"] = sorted(kinds)
    return out


def _code(x: str | None) -> str | None:
    return re.sub(r"\s+", "", x or "").upper() or None


def _clean(body: PassportIn) -> dict:
    v = body.model_dump()
    v["kind"] = re.sub(r"\s+", " ", v["kind"] or "").strip() or None
    v["fuel"] = v["fuel"] or None
    if v["fuel"] and v["fuel"] not in FUELS:
        raise invalid("vp_fuel", "Yoqilg'i: " + ", ".join(FUELS))
    if v["year"] is not None and not 1950 <= v["year"] <= schedule.today().year + 1:
        raise invalid("vp_year", "Ishlab chiqarilgan yili noto'g'ri")
    for k in ("engine_no", "chassis_no", "tech_no"):
        v[k] = _code(v[k])
        if v[k] and (not 3 <= len(v[k]) <= (20 if k == "tech_no" else 40) or not re.fullmatch(r"[A-ZА-ЯЁ0-9/.*-]+", v[k])):
            raise invalid("vp_number", f"{LABEL[k]} raqami noto'g'ri")
    if (v["price"] is None) != (v["price_on"] is None):
        raise invalid("vp_price_pair", "Narx va sotib olingan sana birga kiritiladi")
    if v["price"] is not None and v["price"] <= 0:
        raise invalid("vp_price", "Narx musbat bo'lsin")
    if v["price_on"] and not date(1950, 1, 1) <= v["price_on"] <= schedule.today():
        raise invalid("vp_price_date", "Sotib olingan sana noto'g'ri")
    return v


def _show(k: str, x) -> str:
    if x is None:
        return "—"
    if k == "fuel":
        return FUEL_UZ.get(x, x)
    if k == "camera":
        return "bor" if x else "yo'q"
    if k == "price":
        return f"{Decimal(x):,.2f}".replace(",", " ").removesuffix(".00") + " so'm"
    return x.strftime("%d.%m.%Y") if isinstance(x, date) else str(x)


async def save(db: AsyncSession, actor: User, vehicle_id: int, body: PassportIn) -> dict:
    vals = _clean(body)
    v = await _vehicle(db, actor, vehicle_id, lock=True)
    if not v.is_active:
        raise conflict("vehicle_inactive", "Mashina faol emas")
    for k in ("chassis_no", "tech_no"):
        if vals[k]:
            other = (await db.execute(select(Vehicle.plate).join(VehiclePassport, VehiclePassport.vehicle_id == Vehicle.id).where(
                getattr(VehiclePassport, k) == vals[k], Vehicle.id != v.id))).scalar()
            if other:
                raise conflict("vp_taken", f"{LABEL[k]} raqami boshqa mashinada kiritilgan")
    p = await db.get(VehiclePassport, v.id)
    if p is None:
        p = VehiclePassport(vehicle_id=v.id)
        db.add(p)
    diff = {k: f"{LABEL[k]}: {_show(k, getattr(p, k))} → {_show(k, vals[k])}" for k in FIELDS if getattr(p, k) != vals[k]}
    for k, x in vals.items():
        setattr(p, k, x)
    money = [diff.pop(k) for k in ("price", "price_on") if k in diff]
    if diff:
        _event(db, v.id, actor, "passport", "\n".join(diff.values()))
    if money:  # alohida yozuv — narxni ko'rmaydiganlarga chiqmaydi
        _event(db, v.id, actor, "price", "\n".join(money))
    if diff or money:
        situation.activity(db, "act_vehicle_passport", f"Texnika pasporti o'zgardi: {v.plate}", params={"plate": v.plate}, district_id=v.district_id,
                           actor_id=actor.id, ref=("vehicle", v.id))
    await db.commit()
    return await detail(db, actor, v.id)


async def upload(db: AsyncSession, storage: Storage, actor: User, vehicle_id: int, kind: str, data: bytes, name: str) -> dict:
    from app.services.customer_photos import to_jpeg
    if kind not in FILE_KINDS:
        raise invalid("bad_kind", "Fayl turi: " + ", ".join(FILE_KINDS))
    v = await _vehicle(db, actor, vehicle_id, lock=True)
    mb = get_settings().max_upload_mb
    if not data or len(data) > mb * 1024 * 1024:
        raise invalid("file_too_large", f"Fayl bo'sh yoki {mb} MB dan katta")
    if kind == "tech" and b"%PDF-" in data[:1024]:
        ctype, ext = "application/pdf", "pdf"
    else:
        data, _, _ = await run_in_threadpool(to_jpeg, data)  # metama'lumotsiz; rasm bo'lmasa — bad_photo
        ctype, ext = "image/jpeg", "jpg"
    key = f"vehicles/{v.id}/{uuid4().hex}.{ext}"
    await run_in_threadpool(storage.put, key, data, ctype)
    for old in (await db.execute(select(VehicleFile).where(VehicleFile.vehicle_id == v.id, VehicleFile.kind == kind,
                                                           VehicleFile.replaced_at.is_(None)))).scalars():
        old.replaced_at = utcnow()
    db.add(VehicleFile(vehicle_id=v.id, kind=kind, file_key=key, ctype=ctype, name=(name or f"fayl.{ext}").strip()[-150:], size=len(data), uploaded_by_id=actor.id))
    _event(db, v.id, actor, "file", "Texpasport skani yuklandi" if kind == "tech" else "Mashina rasmi yuklandi")
    await db.commit()
    return await detail(db, actor, v.id)


async def file(db: AsyncSession, storage: Storage, user: User, vehicle_id: int, file_id: int) -> tuple[bytes, str, str]:
    await _vehicle(db, user, vehicle_id)
    f = await db.get(VehicleFile, file_id)
    if f is None or f.vehicle_id != vehicle_id:
        raise not_found("file")
    return await run_in_threadpool(storage.get, f.file_key), f.ctype, f.name


# ---------------- firmalar ----------------
def _guard(user: User) -> None:
    if not sees_firm(user):
        raise forbidden("Firmalar GPS rol rahbari va adminga ochiq")


async def firms(db: AsyncSession, user: User) -> dict:
    _guard(user)
    n = dict((await db.execute(select(Vehicle.firm_id, func.count()).group_by(Vehicle.firm_id))).all())  # faolsizlar ham — o'chirish shu songa qaraydi
    rows = (await db.execute(select(VehicleFirm).order_by(VehicleFirm.name))).scalars()
    return {"items": [{"id": f.id, "name": f.name, "stir": f.stir, "vehicles": n.get(f.id, 0)} for f in rows], "none": n.get(None, 0)}


async def save_firm(db: AsyncSession, actor: User, body: FirmIn, firm_id: int | None = None) -> dict:
    _guard(actor)
    name, stir = re.sub(r"\s+", " ", body.name).strip(), re.sub(r"\s", "", body.stir)
    if len(name) < 3:
        raise invalid("firm_name", "Firma nomini yozing")
    if not re.fullmatch(r"\d{9}", stir):
        raise invalid("bad_stir", "STIR 9 ta raqam")
    f = await db.get(VehicleFirm, firm_id) if firm_id else None
    if firm_id and f is None:
        raise not_found("firm")
    for o in (await db.execute(select(VehicleFirm))).scalars():
        if o.id != firm_id and (o.stir == stir or o.name.casefold() == name.casefold()):
            raise conflict("firm_taken", f"Bu firma bor: {o.name}")
    if f is None:
        f = VehicleFirm(name=name, stir=stir)
        db.add(f)
        text = f"Firma qo'shildi: {name}"
    else:
        text = f"Firma o'zgardi: {f.name} ({f.stir}) → {name} ({stir})"
        f.name, f.stir = name, stir
    situation.activity(db, "act_vehicle_firm", text, params={"name": name}, actor_id=actor.id)
    await db.commit()
    return await firms(db, actor)


async def delete_firm(db: AsyncSession, actor: User, firm_id: int) -> dict:
    """Faqat mashinasi yo'q firma (xato kiritilgani) o'chiriladi."""
    _guard(actor)
    f = await db.get(VehicleFirm, firm_id)
    if f is None:
        raise not_found("firm")
    if (await db.execute(select(Vehicle.id).where(Vehicle.firm_id == firm_id).limit(1))).first():
        raise conflict("firm_has_vehicles", "Firmada mashinalar bor — avval ularni boshqa firmaga o'tkazing")
    situation.activity(db, "act_vehicle_firm", f"Firma o'chirildi: {f.name}", params={"name": f.name}, actor_id=actor.id)
    await db.delete(f)
    await db.commit()
    return await firms(db, actor)


async def assign(db: AsyncSession, actor: User, body: AssignIn) -> dict:
    _guard(actor)
    names = dict((await db.execute(select(VehicleFirm.id, VehicleFirm.name))).all())
    if body.firm_id is not None and body.firm_id not in names:
        raise not_found("firm")
    ids = sorted(set(body.vehicle_ids))
    vs = list((await db.execute(select(Vehicle).where(Vehicle.id.in_(ids)).order_by(Vehicle.id).with_for_update())).scalars())
    if len(vs) != len(ids):
        raise not_found("vehicle")
    new = names.get(body.firm_id, "—")
    n = 0
    for v in vs:
        if v.firm_id == body.firm_id:
            continue
        _event(db, v.id, actor, "firm", f"Firma: {names.get(v.firm_id, '—')} → {new}")
        v.firm_id = body.firm_id
        n += 1
    if n:
        situation.activity(db, "act_vehicle_firm", f"{n} ta mashina firmasi belgilandi: {new}", params={"name": new, "n": n}, actor_id=actor.id)
    await db.commit()
    return {"changed": n}
