"""Tuman doirasi va "o'z xodimlari" qoidalari (manager uchun). Admin — cheklovsiz."""
from app.core.errors import forbidden
from app.core.permissions import HEAD_ROLES, STAFF_ROLES
from app.models import User
from app.models.enums import Role


def is_admin(user: User) -> bool:
    return user.role == Role.admin


def is_head(user: User) -> bool:
    """R1: rol rahbari — doirasi respublika (barcha tumanlar), faqat o'z roli funksiyalarida."""
    return bool(getattr(user, "is_head", False)) and user.role in HEAD_ROLES


def scope(user: User) -> set[int] | None:
    """Ko'rish/o'zgartirish mumkin bo'lgan tumanlar; None — hammasi (admin, rol rahbari)."""
    return None if is_admin(user) or is_head(user) else set(user.district_ids)


def in_scope(user: User, district_id: int | None) -> bool:
    s = scope(user)
    return s is None or (district_id is not None and district_id in s)


def check_scope(user: User, district_id: int | None) -> None:
    if not in_scope(user, district_id):
        raise forbidden("Bu tuman sizning doirangizda emas")


def is_own_staff(actor: User, target: User) -> bool:
    """Manager uchun "o'z xodimi": GPS/yurist/operator/haydovchi, barcha tumanlari manager doirasida."""
    if is_admin(actor):
        return True
    if is_head(target) or is_head(actor):  # rahbarni faqat admin boshqaradi; rahbar o'z xodimlarini /head orqali (head_service)
        return False
    s = scope(actor) or set()
    ids = set(target.district_ids)
    return target.role in STAFF_ROLES and bool(ids) and ids <= s


def check_own_staff(actor: User, target: User) -> None:
    if not is_own_staff(actor, target):
        raise forbidden("Bu xodim sizning doirangizda emas")
