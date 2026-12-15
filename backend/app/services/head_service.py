"""R2a: rol rahbari — o'z roli xodimlari (yaratish, tahrir, bloklash, tumanlar, parol, huquqlar) va o'zgarishlar jurnali.

Qoidalar (wireframe v2.1, qaror 2026-12-10):
- rahbar faqat o'z roli oddiy xodimlarini boshqaradi (rahbar va admin hisoblariga tegmaydi); doira — barcha tumanlar;
- rahbar yaratgan xodim darhol faol (admin tasdig'i yo'q) — admin har amalni Vaziyat panelida ko'radi (`head_staff`);
- huquqlar: faqat shu rol shablonidagilarni olib tashlash / qaytarish (qo'shimcha huquq — faqat admin);
- har amal `role_journal`ga (kim, qachon, nima)."""
import json

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, forbidden, invalid, not_found
from app.core.permissions import template
from app.core.security import hash_password
from app.core.functions import BY_KEY, NAME_UZ, role_functions
from app.models import District, RoleClosure, RoleJournal, User
from app.models.enums import SituationLevel
from app.repositories import catalog
from app.repositories import users as users_repo
from app.schemas import HeadStaffIn, HeadStaffUpdateIn
from app.services import access, listing, situation
from app.services.admin_service import _district_names, _resolve_districts, _set_districts, _set_permissions
from app.services.auth_service import check_password_strength

ACTION_UZ = {"created": "yangi xodim yaratdi", "updated": "xodim ma'lumotini o'zgartirdi", "blocked": "xodimni blokladi",
             "unblocked": "xodimni blokdan chiqardi", "password": "xodim parolini tikladi", "access": "xodim huquqlarini o'zgartirdi"}


def require_head(actor: User) -> None:
    if not access.is_head(actor):
        raise forbidden("Faqat rol rahbari uchun")


async def _target(db: AsyncSession, actor: User, user_id: int) -> User:
    user = await users_repo.by_id(db, user_id)
    if not user:
        raise not_found("user")
    if user.role != actor.role or user.is_head or user.id == actor.id:
        raise forbidden("Bu xodim sizning rolingizda emas")
    return user


def _log(db: AsyncSession, actor: User, action: str, user: User, detail: str = "") -> None:
    """Jurnal + admin Vaziyat paneli (`head_staff`)."""
    text = f"{actor.full_name} {ACTION_UZ[action]}: {user.full_name} ({user.username})" + (f" — {detail}" if detail else "")
    params = {"head": actor.full_name, "role": actor.role.value, "action": action, "name": user.full_name, "username": user.username,
              "detail": detail}
    db.add(RoleJournal(role=actor.role.value, actor_id=actor.id, kind=f"staff_{action}", target_user_id=user.id, text=text[:1000],
                       params=json.dumps(params, ensure_ascii=False)))
    situation.add(db, SituationLevel.info if action not in ("blocked", "access") else SituationLevel.warning, "head_staff", text,
                  params=params, district_id=(user.district_ids or [None])[0], actor_id=actor.id, ref=("user", user.id))


async def list_staff(db: AsyncSession, actor: User) -> list[User]:
    return [u for u in await catalog.list_users(db, actor.role, None, None) if not u.is_head]


async def create_staff(db: AsyncSession, actor: User, body: HeadStaffIn) -> User:
    if await users_repo.by_username(db, body.username):
        raise conflict("username_taken", "Bu login band")
    district_id, district_ids = await _resolve_districts(db, actor, actor.role, body.district_id, body.district_ids)
    check_password_strength(body.password)
    user = User(username=body.username, full_name=body.full_name.strip(), phone=body.phone, role=actor.role, district_id=district_id,
                language=body.language, password_hash=hash_password(body.password), must_change_password=True,
                created_by_id=actor.id, approval_status="approved", is_active=True)
    _set_districts(user, district_ids)
    _set_permissions(user, template(actor.role), actor)
    db.add(user)
    await db.flush()
    user = await users_repo.by_id(db, user.id)
    _log(db, actor, "created", user)
    await situation.commit(db)
    return user


async def update_staff(db: AsyncSession, actor: User, user_id: int, body: HeadStaffUpdateIn) -> User:
    user = await _target(db, actor, user_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("is_active") and user.approval_status != "approved":
        raise conflict("user_not_approved", "Xodim hali admin tomonidan tasdiqlanmagan")
    parts: list[str] = []
    for key, label in (("full_name", "F.I.Sh."), ("phone", "telefon"), ("language", "til")):
        if key in data and (data[key] is not None or key == "phone"):
            new = data[key].strip() if key == "full_name" and data[key] else data[key]
            if new != getattr(user, key):
                parts.append(f"{label}: {getattr(user, key) or '—'} → {new or '—'}")
                setattr(user, key, new)
    if "district_id" in data or data.get("district_ids") is not None:
        old = user.district_ids
        district_id, district_ids = await _resolve_districts(
            db, actor, user.role, data.get("district_id", user.district_id),
            data["district_ids"] if data.get("district_ids") is not None else [d for d in old if d != user.district_id])
        user.district_id = district_id
        _set_districts(user, district_ids)
        if sorted(old) != user.district_ids:
            names = await _district_names(db)
            parts.append(f"tumanlar: {', '.join(names.get(d, str(d)) for d in old) or '—'} → "
                         f"{', '.join(names.get(d, str(d)) for d in user.district_ids) or '—'}")
    if parts:
        _log(db, actor, "updated", user, "; ".join(parts))
    if "is_active" in data and data["is_active"] is not None and data["is_active"] != user.is_active:
        user.is_active = data["is_active"]
        _log(db, actor, "unblocked" if user.is_active else "blocked", user)
    await situation.commit(db)
    return await users_repo.by_id(db, user.id)


async def reset_password(db: AsyncSession, actor: User, user_id: int, password: str) -> User:
    user = await _target(db, actor, user_id)
    check_password_strength(password)
    user.password_hash, user.must_change_password, user.failed_logins, user.locked_until = hash_password(password), True, 0, None
    _log(db, actor, "password", user)
    await situation.commit(db)
    return user


async def get_access(db: AsyncSession, actor: User, user_id: int) -> dict:
    user = await _target(db, actor, user_id)
    return {"user_id": user.id, "permissions": user.permissions, "template": sorted(template(user.role))}


async def set_access(db: AsyncSession, actor: User, user_id: int, permissions: list[str]) -> dict:
    """Faqat shablon ichida: shablondagi huquqni olib tashlash / qaytarish. Shablondan tashqari (admin bergan) huquqlar saqlanadi."""
    user = await _target(db, actor, user_id)
    tpl = set(template(user.role))
    wanted = set(permissions)
    if wanted - tpl:
        raise forbidden("Shablonda yo'q huquqni bera olmaysiz: " + ", ".join(sorted(wanted - tpl)))
    current = set(user.permissions)
    final = (current - tpl) | wanted
    added, removed = sorted(final - current), sorted(current - final)
    if added or removed:
        _set_permissions(user, sorted(final), actor)
        _log(db, actor, "access", user, "; ".join(([f"+{', '.join(added)}"] if added else []) + ([f"−{', '.join(removed)}"] if removed else [])))
        await situation.commit(db)
    return await get_access(db, actor, user.id)


async def journal(db: AsyncSession, actor: User, offset: int = 0, limit: int = 10, text: str | None = None, sort: str | None = None,
                  desc: bool = False) -> dict:
    q = select(RoleJournal).where(RoleJournal.role == actor.role.value)
    who = select(User.full_name).where(User.id == RoleJournal.actor_id).scalar_subquery()
    if text and text.strip():
        t = text.strip().lower()
        q = q.where(or_(func.lower(RoleJournal.text).contains(t, autoescape=True), func.lower(who).contains(t, autoescape=True)))
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = list((await db.execute(q.order_by(*listing.order(sort, desc, {"at": RoleJournal.created_at, "who": who}, (RoleJournal.id.desc(),))).offset(offset).limit(limit))).scalars())
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({r.actor_id for r in rows} or {-1})))).all())
    return {"total": total, "items": [{"id": r.id, "at": r.created_at.isoformat(timespec="seconds"), "who": names.get(r.actor_id, "—"),
                                       "kind": r.kind, "text": r.text} for r in rows]}


async def districts(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(select(District).where(District.is_active.is_(True)).order_by(District.name))).scalars()
    return [{"id": d.id, "name": d.name} for d in rows]


# --- R2b: funksiyalarni yopish ---

async def functions(db: AsyncSession, actor: User) -> list[dict]:
    rows = list((await db.execute(select(RoleClosure).where(RoleClosure.role == actor.role.value))).scalars())
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({r.closed_by_id for r in rows} or {-1})))).all())
    out = []
    for f in role_functions(actor.role):
        mine = [r for r in rows if r.fn == f.key]
        last = max(mine, key=lambda r: r.id) if mine else None
        out.append({"key": f.key, "kind": f.kind, "group": f.group, "parent": f.parent,
                    "all": any(r.district_id is None for r in mine), "district_ids": sorted(r.district_id for r in mine if r.district_id),
                    "reason": last.reason if last else None, "by": names.get(last.closed_by_id) if last else None,
                    "at": last.closed_at.isoformat(timespec="seconds") if last else None})
    return out


def _fn(actor: User, key: str):
    hit = BY_KEY.get(key)
    if not hit or hit[0] != actor.role:
        raise not_found("function")
    return hit[1]


def _reason(reason: str) -> str:
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise invalid("reason_required", "Izoh kamida 10 belgi")
    return reason[:500]


def _log_fn(db: AsyncSession, actor: User, action: str, key: str, scope: str, reason: str) -> None:
    text = f"{actor.full_name} funksiyani {'yopdi' if action == 'closed' else 'ochdi'}: «{NAME_UZ.get(key, key)}» — {scope}. Izoh: {reason}"
    params = {"head": actor.full_name, "role": actor.role.value, "action": f"fn_{action}", "fn": key, "name": NAME_UZ.get(key, key),
              "scope": scope, "reason": reason}
    db.add(RoleJournal(role=actor.role.value, actor_id=actor.id, kind=f"fn_{action}", text=text[:1000],
                       params=json.dumps(params, ensure_ascii=False)))
    situation.add(db, SituationLevel.warning if action == "closed" else SituationLevel.info, "head_function", text, params=params,
                  actor_id=actor.id)


async def _scope_text(db: AsyncSession, district_ids: list[int] | None) -> str:
    if not district_ids:
        return "butun rol"
    names = await _district_names(db)
    return ", ".join(names.get(d, str(d)) for d in district_ids)


async def close_fn(db: AsyncSession, actor: User, key: str, district_ids: list[int] | None, reason: str) -> list[dict]:
    """Yopish yoki doirani o'zgartirish: district_ids bo'sh/None — butun rolda, aks holda o'sha tumanlarda."""
    _fn(actor, key)
    reason = _reason(reason)
    ids = sorted(set(district_ids or []))
    if ids:
        found = set((await db.execute(select(District.id).where(District.id.in_(ids)))).scalars())
        if found != set(ids):
            raise invalid("district_not_found", "Tuman topilmadi")
    await db.execute(RoleClosure.__table__.delete().where(RoleClosure.role == actor.role.value, RoleClosure.fn == key))
    for d in ids or [None]:
        db.add(RoleClosure(role=actor.role.value, fn=key, district_id=d, reason=reason, closed_by_id=actor.id))
    _log_fn(db, actor, "closed", key, await _scope_text(db, ids), reason)
    await situation.commit(db)
    return await functions(db, actor)


async def open_fn(db: AsyncSession, actor: User, key: str, reason: str) -> list[dict]:
    _fn(actor, key)
    reason = _reason(reason)
    res = await db.execute(RoleClosure.__table__.delete().where(RoleClosure.role == actor.role.value, RoleClosure.fn == key))
    if res.rowcount:
        _log_fn(db, actor, "opened", key, "butun rol", reason)
        await situation.commit(db)
    return await functions(db, actor)
