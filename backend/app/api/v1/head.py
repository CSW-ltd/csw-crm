"""R2a: rol rahbari «Boshqaruv» — o'z roli xodimlari va o'zgarishlar jurnali. Faqat rahbar (`users.is_head`, HEAD_ROLES)."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, current_user
from app.models import User
from app.schemas import AdminUserOut, HeadAccessIn, HeadCloseIn, HeadOpenIn, HeadStaffIn, HeadStaffUpdateIn, PasswordResetIn
from app.services import head_service as svc

router = APIRouter(prefix="/head", tags=["head"])


async def _head(user: User = Depends(current_user)) -> User:
    svc.require_head(user)
    return user


Head = Depends(_head)


@router.get("/staff", response_model=list[AdminUserOut])
async def staff(user: User = Head, db: AsyncSession = DB):
    return await svc.list_staff(db, user)


@router.post("/staff", response_model=AdminUserOut, status_code=201)
async def create(body: HeadStaffIn, user: User = Head, db: AsyncSession = DB):
    return await svc.create_staff(db, user, body)


@router.patch("/staff/{user_id}", response_model=AdminUserOut)
async def update(user_id: int, body: HeadStaffUpdateIn, user: User = Head, db: AsyncSession = DB):
    return await svc.update_staff(db, user, user_id, body)


@router.post("/staff/{user_id}/reset-password", response_model=AdminUserOut)
async def reset_password(user_id: int, body: PasswordResetIn, user: User = Head, db: AsyncSession = DB):
    return await svc.reset_password(db, user, user_id, body.password)


@router.get("/staff/{user_id}/access")
async def get_access(user_id: int, user: User = Head, db: AsyncSession = DB) -> dict:
    return await svc.get_access(db, user, user_id)


@router.put("/staff/{user_id}/access")
async def put_access(user_id: int, body: HeadAccessIn, user: User = Head, db: AsyncSession = DB) -> dict:
    return await svc.set_access(db, user, user_id, body.permissions)


@router.get("/journal")
async def journal(page: int = Query(0, ge=0), limit: int = Query(10, ge=1, le=200),
                  q: str | None = Query(None, max_length=100), sort: str | None = Query(None, max_length=20), desc: bool = False, user: User = Head, db: AsyncSession = DB) -> dict:
    """Rol bo'yicha o'zgarishlar jurnali, yangisi yuqorida."""
    return await svc.journal(db, user, page * limit, limit, q, sort, desc)


@router.get("/districts")
async def districts(user: User = Head, db: AsyncSession = DB) -> list[dict]:
    return await svc.districts(db)


@router.get("/functions")
async def functions(user: User = Head, db: AsyncSession = DB) -> list[dict]:
    """R2b: rol funksiyalari va yopilish holati."""
    return await svc.functions(db, user)


@router.put("/functions/{key}")
async def close_fn(key: str, body: HeadCloseIn, user: User = Head, db: AsyncSession = DB) -> list[dict]:
    return await svc.close_fn(db, user, key, body.district_ids, body.reason)


@router.post("/functions/{key}/open")
async def open_fn(key: str, body: HeadOpenIn, user: User = Head, db: AsyncSession = DB) -> list[dict]:
    return await svc.open_fn(db, user, key, body.reason)


class CleanupIn(BaseModel):
    district_ids: list[int] = Field(min_length=1, max_length=20)
    dry_run: bool = True
    reason: str | None = Field(None, max_length=500)
    confirm: str | None = Field(None, max_length=500)  # tuman nomi(lar)i — aynan, vergul bilan


@router.post("/cleanup")
async def cleanup(body: CleanupIn, user: User = Head, db: AsyncSession = DB) -> dict:
    """T: yuridik bo'lim rahbari — tanlangan tumanlarda Excel'dan kiritilgan tasdiqlanmagan shartnomalar va shu import yaratgan
    korxonalarni bazadan o'chirish (avval dry_run). Admin — Vaziyat paneli va bildirishnoma."""
    from app.services import contract_cleanup
    return await contract_cleanup.cleanup(db, user, body.district_ids, body.dry_run, body.reason, body.confirm)
