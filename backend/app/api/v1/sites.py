"""D3b: umumiy nuqtalar (bozor): ko'rish — customers.view (legal tanlaydi); yaratish / tasdiqlash / ko'chirish — customers.location_confirm (GPS)."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_perm
from app.models import User
from app.services import sites as svc

router = APIRouter(prefix="/sites", tags=["sites"])
Reader = Depends(require_perm("customers.view"))
Locator = Depends(require_perm("customers.location_confirm"))


@router.get("")
async def list_sites(district_id: int | None = Query(None), user: User = Reader, db: AsyncSession = DB) -> list[dict]:
    return await svc.list_(db, user, district_id)


@router.get("/{site_id}")
async def get_site(site_id: int, user: User = Reader, db: AsyncSession = DB) -> dict:
    return await svc.detail(db, user, site_id)


@router.post("", status_code=201)
async def create_site(body: svc.SiteIn, user: User = Locator, db: AsyncSession = DB) -> dict:
    return await svc.create(db, user, body)


@router.put("/{site_id}")
async def update_site(site_id: int, body: svc.SiteUpdateIn, user: User = Locator, db: AsyncSession = DB) -> dict:
    """Bozorni tasdiqlash / ko'chirish — ichidagi tashkilotlar ro'yxati va ikkinchi tasdiq bilan (T1c)."""
    return await svc.update(db, user, site_id, body)
