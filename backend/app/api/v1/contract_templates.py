"""Shartnoma shablonlari (B1): admin — ro'yxat, versiyalar, tahrir (yangi versiya), faollashtirish, ko'rib chiqish (PDF, namuna ma'lumot)."""
from typing import Any

from fastapi import APIRouter, Depends, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_roles
from app.models import User
from app.models.enums import Role
from app.services import contract_templates as legacy
from app.services import contract_tpl as svc

router = APIRouter(prefix="/admin/contract-templates", tags=["contract-templates"])
AdminOnly = Depends(require_roles(Role.admin))


class TemplateIn(BaseModel):
    provider_id: int | None = None
    kind: str = Field("main", pattern="^(main|amendment)$")
    name: str = Field(..., min_length=2, max_length=150)


class VersionIn(BaseModel):
    blocks: list[Any]
    note: str | None = Field(None, max_length=300)


class PreviewIn(BaseModel):
    blocks: list[Any]


@router.get("")
async def listing(user: User = AdminOnly, db: AsyncSession = DB) -> dict:
    return {"templates": await svc.listing(db), "placeholders": legacy.KEYS, "sample": svc.SAMPLE}


@router.post("")
async def create(body: TemplateIn, user: User = AdminOnly, db: AsyncSession = DB) -> dict:
    return await svc.create(db, user, body.provider_id, body.kind, body.name)


@router.get("/versions/{version_id}")
async def version(version_id: int, user: User = AdminOnly, db: AsyncSession = DB) -> dict:
    return await svc.get_version(db, version_id)


@router.post("/{template_id}/versions")
async def save(template_id: int, body: VersionIn, user: User = AdminOnly, db: AsyncSession = DB) -> dict:
    """«Saqlash» — yangi versiya (faol); eski versiyalar va ular bilan imzolangan shartnomalar o'zgarmaydi."""
    return await svc.save_version(db, user, template_id, body.blocks, body.note)


@router.post("/{template_id}/versions/{version_id}/activate", status_code=204)
async def activate(template_id: int, version_id: int, user: User = AdminOnly, db: AsyncSession = DB) -> Response:
    await svc.activate(db, user, template_id, version_id)
    return Response(status_code=204)


@router.post("/preview")
async def preview(body: PreviewIn, user: User = AdminOnly) -> Response:
    """Ko'rib chiqish — namuna (sun'iy) ma'lumot bilan PDF."""
    from app.services.contract_doc import render_pdf
    blocks = svc.preview(body.blocks)
    data = await run_in_threadpool(render_pdf, blocks, "Shablon — ko'rib chiqish", True, "NAMUNA — sun'iy ma'lumot")
    return Response(data, media_type="application/pdf", headers={"Cache-Control": "private, no-store"})


# --- Didox ulanishlari (B2): admin; parol faqat yoziladi, hech qachon qaytarilmaydi ---
didox_router = APIRouter(prefix="/admin/didox", tags=["didox"])


class DidoxIn(BaseModel):
    provider_id: int
    inn: str = Field(..., min_length=9, max_length=14)
    password: str | None = Field(None, max_length=200)
    is_active: bool = True


@didox_router.get("")
async def didox_list(user: User = AdminOnly, db: AsyncSession = DB) -> dict:
    from app.services import didox
    return await didox.listing(db)


@didox_router.post("")
async def didox_save(body: DidoxIn, user: User = AdminOnly, db: AsyncSession = DB) -> dict:
    from app.services import didox
    return await didox.save(db, user, body.provider_id, body.inn, body.password, body.is_active)


@didox_router.delete("/{account_id}", status_code=204)
async def didox_delete(account_id: int, user: User = AdminOnly, db: AsyncSession = DB) -> Response:
    from app.services import didox
    await didox.remove(db, user, account_id)
    return Response(status_code=204)


@didox_router.post("/poll")
async def didox_poll(user: User = AdminOnly, db: AsyncSession = DB) -> dict:
    """«Hozir tekshirish» — navbatdagi aylanishni kutmasdan."""
    from app.services import didox
    return {"changed": await didox.poll(db)}
