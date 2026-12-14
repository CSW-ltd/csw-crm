from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError, forbidden
from app.core.portals import check_portal
from app.core.security import ACCESS, decode_token
from app.db.session import get_session
from app.models import User
from app.models.enums import Role
from app.repositories import users as users_repo
from app.services import closures
from app.services.storage import Storage

DB = Depends(get_session)


def get_storage(request: Request) -> Storage:
    return request.app.state.storage


def _token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:]
    return request.cookies.get("access_token")


async def current_user(request: Request, db: AsyncSession = DB) -> User:
    token = _token(request)
    data = decode_token(token, ACCESS) if token else None
    if not data:
        raise AppError(401, "not_authenticated", "Tizimga kiring")
    user = await users_repo.by_id(db, int(data["sub"]))
    if not user or not user.is_active or not get_settings().role_active(user.role.value):
        raise AppError(401, "not_authenticated", "Tizimga kiring")
    request.state.user_id = user.id  # kutilmagan xato logi / Vaziyat uchun
    request.state.tech = user.role.value == "admin" or bool(user.is_head)  # E2: xato javobida texnik tafsilot faqat admin / rol rahbariga
    # Har rol faqat o'z subdomenida (ROLE_HOSTS) — /auth/me va butun API shu yerdan o'tadi
    check_portal(request.headers.get("host"), user.role.value)
    # Vaqtinchalik parol bilan faqat /auth/* (me, parol almashtirish, chiqish) ishlaydi
    if user.must_change_password and not request.url.path.startswith("/api/v1/auth/"):
        raise AppError(403, "password_change_required", "Avval parolni almashtiring")
    # R2b: rol rahbari yopgan funksiya — oddiy xodimga 403 (so'rovdagi tuman bo'yicha)
    await closures.check(db, request, user)
    return user


def require_roles(*roles: Role) -> Callable:
    async def checker(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise forbidden()
        return user
    return checker


def require_perm(*codes: str) -> Callable:
    """Ruxsat tekshiruvi: xodimda kodlardan kamida bittasi bo'lishi kerak (admin — hammasi)."""
    async def checker(user: User = Depends(current_user)) -> User:
        if not any(user.can(c) for c in codes):
            raise forbidden("Bu amal uchun ruxsat yo'q")
        return user
    return checker
