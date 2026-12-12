"""Admin › Sozlamalar › «Korxona turlari» (qaror 2026-12-12): tur ↔ OKED prefikslari — faqat admin."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_roles
from app.models import User
from app.models.enums import Role
from app.services import business_types as svc

router = APIRouter(tags=["business-types"])
Admin = Depends(require_roles(Role.admin))


class TypeIn(BaseModel):
    name_uz: str = Field(max_length=100)
    name_ru: str | None = Field(None, max_length=100)
    name_en: str | None = Field(None, max_length=100)
    prefixes: str | None = Field(None, max_length=2000)  # «47.73, 10-33»; «Boshqalar»da e'tiborsiz
    visible: bool = True


class OrderIn(BaseModel):
    ids: list[int]


@router.get("/settings/business-types")
async def overview(_: User = Admin, db: AsyncSession = DB) -> dict:
    return await svc.overview(db)


@router.post("/settings/business-types")
async def create(body: TypeIn, _: User = Admin, db: AsyncSession = DB) -> dict:
    return await svc.create(db, body.name_uz, body.name_ru, body.name_en, body.prefixes or "", body.visible)


@router.put("/settings/business-types/order")
async def reorder(body: OrderIn, _: User = Admin, db: AsyncSession = DB) -> dict:
    return await svc.reorder(db, body.ids)


@router.post("/settings/business-types/reset")
async def reset(_: User = Admin, db: AsyncSession = DB) -> dict:
    return await svc.reset(db)


@router.put("/settings/business-types/{type_id}")
async def update(type_id: int, body: TypeIn, _: User = Admin, db: AsyncSession = DB) -> dict:
    return await svc.update(db, type_id, body.name_uz, body.name_ru, body.name_en, body.prefixes, body.visible)


@router.delete("/settings/business-types/{type_id}")
async def remove(type_id: int, _: User = Admin, db: AsyncSession = DB) -> dict:
    return await svc.remove(db, type_id)
