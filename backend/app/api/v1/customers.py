"""Korxonalar bazasi. Har amal ruxsat kodi bilan (customers.*), admin bo'lmaganlar faqat o'z tumanlari doirasida."""
from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, get_storage, require_perm
from app.core.errors import not_found
from app.models import User
from app.models.enums import LocationStatus
from app.repositories import customers as repo
from app.schemas import (
    ContactIn,
    ContractIn,
    CustomerDetailOut,
    CustomerIn,
    CustomerListOut,
    CustomerPage,
    CustomerUpdateIn,
    LocationConfirmIn,
)
from app.services import access
from app.services import customer_photos as photos
from app.services import customer_service as svc
from app.services import locations
from app.services.storage import Storage

router = APIRouter(prefix="/customers", tags=["customers"])
Reader = Depends(require_perm("customers.view"))
Creator = Depends(require_perm("customers.create"))
Editor = Depends(require_perm("customers.edit"))
Contracts = Depends(require_perm("customers.contract"))
Confirmer = Depends(require_perm("customers.location_confirm"))


def _detail(c) -> CustomerDetailOut:
    out = CustomerDetailOut.model_validate(c)
    out.contacts_count = len(c.contacts)
    return out


@router.get("", response_model=CustomerPage)
async def search(district_id: int | None = None, q: str | None = Query(None, max_length=100), incomplete: bool = False,
                 location: LocationStatus | None = None, kind: str | None = Query(None, pattern="^(legal|self_employed)$"),
                 limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                 sort: str | None = Query(None, max_length=20), desc: bool = False, user: User = Reader, db: AsyncSession = DB):
    rows, total, counts = await repo.search(db, district_id=district_id, q=q, incomplete=incomplete, location=location,
                                            limit=limit, offset=offset, scope=access.scope(user), kind=kind, sort=sort, desc=desc)
    items = []
    for c in rows:
        item = CustomerListOut.model_validate(c)
        item.contacts_count = counts.get(c.id, 0)
        items.append(item)
    return CustomerPage(items=items, total=total)


@router.post("", response_model=CustomerDetailOut, status_code=201)
async def create(body: CustomerIn, user: User = Creator, db: AsyncSession = DB):
    return _detail(await svc.create(db, body, user))


@router.get("/{customer_id}", response_model=CustomerDetailOut)
async def detail(customer_id: int, user: User = Reader, db: AsyncSession = DB):
    cust = await repo.get(db, customer_id)
    if not cust:
        raise not_found("customer")
    svc.check_district_access(user, cust.district_id)
    out = _detail(cust)
    await _family(db, cust, out)
    return out


async def _family(db: AsyncSession, cust, out: CustomerDetailOut) -> None:
    """D3a: filialda — bosh tashkilot; bosh tashkilotda — filiallar ro'yxati, har birining hisoboti (hisoblangan / to'langan / qoldiq)."""
    from datetime import date

    from sqlalchemy import select

    from app.models import Customer
    from app.services import billing
    from app.services.contracts import load_parent
    await load_parent(db, cust)
    if cust.parent:
        p = cust.parent
        out.head = {"id": p.id, "name": p.name, "code": p.code, "stir": p.stir, "pinfl": p.pinfl, "district_id": p.district_id}
        return
    kids = list((await db.execute(select(Customer).where(Customer.parent_id == cust.id).order_by(Customer.id))).scalars())
    if not kids:
        return
    led = await billing.load(db, kids)
    today = date.today()
    for k in kids:
        charged, paid = led.totals(k.id, None, today)
        out.branches.append({"id": k.id, "name": k.name, "code": k.code, "district_id": k.district_id, "address": k.address,
                             "charged": float(charged), "paid": float(paid), "balance": float(paid - charged)})


@router.patch("/{customer_id}", response_model=CustomerDetailOut)
async def update(customer_id: int, body: CustomerUpdateIn, user: User = Editor, db: AsyncSession = DB):
    return _detail(await svc.update(db, customer_id, body, user))


@router.post("/{customer_id}/contacts", response_model=CustomerDetailOut, status_code=201)
async def add_contact(customer_id: int, body: ContactIn, user: User = Editor, db: AsyncSession = DB):
    return _detail(await svc.add_contact(db, customer_id, body, user))


@router.post("/{customer_id}/contracts", response_model=CustomerDetailOut, status_code=201)
async def add_contract(customer_id: int, body: ContractIn, user: User = Contracts, db: AsyncSession = DB):
    return _detail(await svc.add_contract(db, customer_id, body, user))


@router.post("/{customer_id}/location/confirm", response_model=CustomerDetailOut)
async def confirm_location(customer_id: int, body: LocationConfirmIn, user: User = Confirmer, db: AsyncSession = DB):
    return _detail(await svc.confirm_location(db, customer_id, body, user))


@router.get("/{customer_id}/location")
async def location_info(customer_id: int, user: User = Reader, db: AsyncSession = DB) -> dict:
    """L: joylashuv holati — kim/qachon tasdiqlagan, GPS ko'chirgan bo'lsa izohi (legal shartnoma ustasida ko'radi)."""
    return await locations.info(db, user, customer_id)


# --- D2c: bino rasmlari (3 tagacha): yuklash — legal (customers.contract), ko'rish — customers.view (GPS ham) ---
@router.get("/{customer_id}/photos")
async def photo_list(customer_id: int, user: User = Reader, db: AsyncSession = DB) -> list[dict]:
    return await photos.list_(db, user, customer_id)


@router.post("/{customer_id}/photos", status_code=201)
async def photo_add(customer_id: int, file: UploadFile = File(...), user: User = Contracts, db: AsyncSession = DB,
                    storage: Storage = Depends(get_storage)) -> dict:
    """JPG, PNG, HEIC/HEIF → JPEG (1600 px, metama'lumotsiz)."""
    return await photos.add(db, storage, user, customer_id, await file.read())


@router.get("/{customer_id}/photos/{photo_id}")
async def photo_get(customer_id: int, photo_id: int, user: User = Reader, db: AsyncSession = DB,
                    storage: Storage = Depends(get_storage)) -> Response:
    data = await photos.content(db, storage, user, customer_id, photo_id)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/{customer_id}/photos/{photo_id}", status_code=204)
async def photo_remove(customer_id: int, photo_id: int, user: User = Contracts, db: AsyncSession = DB,
                       storage: Storage = Depends(get_storage)) -> Response:
    await photos.remove(db, storage, user, customer_id, photo_id)
    return Response(status_code=204)
