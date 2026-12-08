"""Didox ulanishlari (B2, admin) va «Kontragentga yuborildi» shartnomalar holatini o'qish (API, har DIDOX_POLL_MIN daqiqada).

- Har ijrochi (viloyat) — bitta akkaunt: STIR + parol (DIDOX_ENC_KEY bilan shifrlangan, javobda hech qachon qaytarilmaydi).
- Faqat o'qish: kirish va hujjat holati. Didox'da hech narsa yaratilmaydi / o'zgartirilmaydi.
- Akkaunt ishlamay qolsa (parol xato / Didox javob bermaydi) — adminlarga Vaziyat paneli ogohlantirishi (holat o'zgarganda bir marta).
"""
import logging
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.errors import conflict, invalid, not_found
from app.db.base import utcnow
from app.didox import crypto
from app.didox.client import DidoxError, make
from app.models import Contract, Customer, DidoxAccount, District, Provider, User
from app.models.enums import SituationLevel
from app.services import situation

log = logging.getLogger("csw.didox")
INN = re.compile(r"^\d{9}(\d{5})?$")


def _out(a: DidoxAccount, prov: Provider | None) -> dict:
    return {"id": a.id, "provider_id": a.provider_id, "provider": prov.name if prov else None, "inn": a.inn, "status": a.status,
            "is_active": a.is_active, "has_password": bool(a.password_enc), "checked_at": a.checked_at, "last_ok_at": a.last_ok_at,
            "last_error": a.last_error}


async def listing(db: AsyncSession) -> dict:
    provs = {p.id: p for p in (await db.execute(select(Provider))).scalars()}
    rows = (await db.execute(select(DidoxAccount).order_by(DidoxAccount.id))).scalars().all()
    return {"mode": get_settings().didox_effective_mode, "key": crypto.available(), "items": [_out(a, provs.get(a.provider_id)) for a in rows]}


async def save(db: AsyncSession, actor: User, provider_id: int, inn: str, password: str | None, is_active: bool = True) -> dict:
    """Ulanish qo'shish / yangilash. Parol bo'sh — eskisi qoladi. Saqlangach darhol tekshiriladi."""
    if not crypto.available():
        raise conflict("didox_key_missing", "DIDOX_ENC_KEY sozlanmagan")
    prov = await db.get(Provider, provider_id)
    if prov is None:
        raise not_found("provider")
    inn = (inn or "").strip()
    if not INN.match(inn):
        raise invalid("bad_inn", "STIR 9 raqam (yoki JShShIR 14 raqam)")
    a = (await db.execute(select(DidoxAccount).where(DidoxAccount.provider_id == provider_id))).scalar_one_or_none()
    if a is None:
        if not password:
            raise invalid("password_required", "Parolni kiriting")
        a = DidoxAccount(provider_id=provider_id, inn=inn)
        db.add(a)
    a.inn, a.is_active = inn, is_active
    if password:
        a.password_enc = crypto.encrypt(password)
    situation.add(db, SituationLevel.info, "didox_account_changed", f"Didox ulanishi saqlandi: {prov.name} ({actor.full_name})",
                  params={"provider": prov.name, "by": actor.full_name}, actor_id=actor.id)
    await db.commit()
    await check(db, a)
    return _out(a, prov)


async def remove(db: AsyncSession, actor: User, account_id: int) -> None:
    a = await db.get(DidoxAccount, account_id)
    if a is None:
        raise not_found("didox_account")
    prov = await db.get(Provider, a.provider_id)
    await db.delete(a)
    situation.add(db, SituationLevel.info, "didox_account_changed", f"Didox ulanishi o'chirildi: {prov.name if prov else '—'} ({actor.full_name})",
                  params={"provider": prov.name if prov else None, "by": actor.full_name, "removed": True}, actor_id=actor.id)
    await db.commit()


async def _login(client, a: DidoxAccount) -> str:
    pw = crypto.decrypt(a.password_enc)
    if not pw:
        raise DidoxError("auth", "Parol o'qilmadi (DIDOX_ENC_KEY almashganmi?) — qayta kiriting")
    return await client.login(a.inn, pw)


def _mark(db: AsyncSession, a: DidoxAccount, prov: Provider | None, status: str, error: str | None) -> None:
    prev = a.status
    a.status, a.checked_at, a.last_error = status, utcnow(), error
    if status == "ok":
        a.last_ok_at = utcnow()
    name = prov.name if prov else str(a.provider_id)
    if status in ("invalid", "down") and prev != status:
        situation.add(db, SituationLevel.warning, "didox_down", f"Didox ulanishi ishlamayapti: {name} — {error}",
                      params={"provider": name, "error": error})
    elif status == "ok" and prev in ("invalid", "down"):
        situation.add(db, SituationLevel.info, "didox_ok", f"Didox ulanishi tiklandi: {name}", params={"provider": name})


async def check(db: AsyncSession, a: DidoxAccount) -> None:
    """Faqat kirishni tekshirish (saqlangandan keyin)."""
    client = make()
    if client is None:
        return
    prov = await db.get(Provider, a.provider_id)
    try:
        await _login(client, a)
        _mark(db, a, prov, "ok", None)
    except DidoxError as e:
        _mark(db, a, prov, "invalid" if e.code == "auth" else "down", str(e))
    finally:
        await client.close()
    await db.commit()


async def poll(db: AsyncSession) -> int:
    """«Kontragentga yuborildi» shartnomalar holati — har faol akkaunt bo'yicha. O'zgargan shartnomalar soni."""
    from app.services import contracts, notifications
    client = make()
    if client is None:
        return 0
    changed = 0
    try:
        accounts = (await db.execute(select(DidoxAccount).where(DidoxAccount.is_active.is_(True)))).scalars().all()
        for a in accounts:
            prov = await db.get(Provider, a.provider_id)
            q = (select(Contract).join(Customer, Customer.id == Contract.customer_id).join(District, District.id == Customer.district_id)
                 .where(Contract.status == "sent", Contract.platform == "didox", District.region_id == (prov.region_id if prov else -1))
                 .options(selectinload(Contract.customer).selectinload(Customer.parent), selectinload(Contract.events)))
            items = (await db.execute(q)).scalars().all()
            try:
                token = await _login(client, a)
            except DidoxError as e:
                _mark(db, a, prov, "invalid" if e.code == "auth" else "down", str(e))
                await db.commit()
                continue
            down = None
            for ct in items:
                try:
                    st = await client.document(token, ct.platform_id)
                except DidoxError as e:
                    if e.code == "not_found":
                        ct.didox_checked_at, ct.didox_state = utcnow(), "unknown"
                        continue
                    down = str(e)
                    break
                if contracts.apply_didox(db, ct, st.state, st.raw, None, _date(st.signed_on)):
                    changed += 1
            _mark(db, a, prov, "down" if down else "ok", down)
            await db.commit()
            await notifications.publish(db)
    finally:
        await client.close()
    return changed


def _date(s: str | None):
    from datetime import date
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None
