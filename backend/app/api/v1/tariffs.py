"""Ta'riflar (QQS bilan, shartnoma turi bo'yicha: m³ / reys / oy / bir martalik): ko'rish — admin, manager, legal, buxgalter; o'zgartirish — admin va manager (o'z tumanlari)."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_roles
from app.db.base import utcnow
from app.models import User
from app.models.enums import ContractType, Role
from app.services import tariffs as svc
from app.services.billing import local_day

router = APIRouter(prefix="/tariffs", tags=["tariffs"])
Viewer = Depends(require_roles(Role.admin, Role.manager, Role.legal, Role.accountant))
Editor = Depends(require_roles(Role.admin, Role.manager))
Admin = Depends(require_roles(Role.admin))


class TariffIn(BaseModel):
    region_id: int | None = None
    district_id: int | None = None
    type: ContractType = ContractType.by_volume
    price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    valid_from: date
    order_no: str | None = Field(None, max_length=50)  # buyruq raqami — majburiy (servisda order_required)
    order_date: date | None = None
    note: str | None = Field(None, max_length=255)


class LockIn(BaseModel):
    region_id: int | None = None
    district_id: int | None = None
    locked: bool


@router.get("")
async def overview(type: ContractType = ContractType.by_volume, user: User = Viewer, db: AsyncSession = DB) -> dict:
    return await svc.overview(db, user, local_day(utcnow()), type)


@router.get("/price")
async def price(district_id: int, day: date | None = None, type: ContractType = ContractType.by_volume, user: User = Viewer,
                db: AsyncSession = DB) -> dict:
    """Shartnoma formasi uchun: tumanning shu kundagi, shu turdagi ta'rifi."""
    p = await svc.price_for(db, district_id, day or local_day(utcnow()), type)
    return {"district_id": district_id, "type": type.value, "price": float(p) if p is not None else None}


@router.post("", status_code=201)
async def set_price(body: TariffIn, user: User = Editor, db: AsyncSession = DB) -> dict:
    t = await svc.set_price(db, user, body.region_id, body.district_id, body.price, body.valid_from, body.note, body.type,
                            body.order_no, body.order_date)
    return {"id": t.id, "type": t.type.value, "price": float(t.price), "valid_from": t.valid_from}


@router.delete("/{tariff_id}", status_code=204)
async def remove(tariff_id: int, user: User = Editor, db: AsyncSession = DB) -> Response:
    await svc.remove(db, user, tariff_id, local_day(utcnow()))
    return Response(status_code=204)


@router.put("/lock", status_code=204)
async def lock(body: LockIn, user: User = Admin, db: AsyncSession = DB) -> Response:
    """Admin: managerga ta'rifni o'zgartirishni viloyat yoki tuman bo'yicha yopish / ochish."""
    await svc.set_lock(db, user, body.region_id, body.district_id, body.locked)
    return Response(status_code=204)
