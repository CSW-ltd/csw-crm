"""T (2026-12-14): yuridik bo'lim rahbari — tumanni tozalash (noto'g'ri import). Admin doim xabardor. Sun'iy ma'lumot."""
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.security import hash_password
from app.models import Contract, Customer, Notification, RegistryEntity, SituationEvent, User
from app.models.enums import Role
from tests.conftest import HEADERS, PASSWORD
from tests.test_db_errors import _import, _row

A1 = "20208000900123456001"


async def _login(app, username):
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=HEADERS)
    r = await c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


async def test_head_cleanup(world, app, client_factory, sessionmaker):
    async with sessionmaker() as db:
        db.add(User(username="legal.boss", password_hash=hash_password(PASSWORD), full_name="Legal rahbari", role=Role.legal, is_head=True))
        await db.commit()
    legal, admin = await client_factory("legal"), await client_factory("admin")
    a = world["districts"]["a"]
    _, up = await _import(legal, [_row("Bir MChJ", "301130001", "C-1", A1), _row("Ikki MChJ", "301130002", "C-2", A1),
                                  _row("Uch MChJ", "301130003", "C-3", A1)])
    assert (await up(False)).json()["created"] == 3
    async with sessionmaker() as s:
        c3 = (await s.execute(select(Contract).where(Contract.number == "C-3"))).scalar_one()
        c3.status = "approved"  # tasdiqlangan — tegilmaydi
        await s.commit()
        reg_before = (await s.execute(select(func.count()).select_from(RegistryEntity).where(RegistryEntity.stir.in_(["301130001", "301130002"])))).scalar()
    assert reg_before == 2  # shartnomadan avtomatik reestr yozuvi
    boss = await _login(app, "legal.boss")
    # oddiy legal va boshqa rol rahbari — yo'q
    assert (await legal.post("/api/v1/head/cleanup", json={"district_ids": [a]})).status_code == 403
    r = (await boss.post("/api/v1/head/cleanup", json={"district_ids": [a]})).json()
    assert (r["contracts"], r["customers"], r["kept"]["approved"]) == (2, 2, 2), r  # world + C-3
    body = {"district_ids": [a], "dry_run": False, "reason": "Aralash tumanlar bilan noto'g'ri import"}
    assert (await boss.post("/api/v1/head/cleanup", json={**body, "confirm": "boshqa"})).json()["error"]["code"] == "confirm_mismatch"
    assert (await boss.post("/api/v1/head/cleanup", json={**body, "reason": "qisqa", "confirm": "Asaka tumani"})).json()["error"]["code"] == "reason_required"
    r = await boss.post("/api/v1/head/cleanup", json={**body, "confirm": "Asaka tumani"})
    assert r.status_code == 200 and r.json()["contracts"] == 2, r.text
    async with sessionmaker() as s:
        left = {c.number for c in (await s.execute(select(Contract))).scalars()}
        custs = {c.stir for c in (await s.execute(select(Customer).where(Customer.stir.like("30113000%")))).scalars()}
        reg = (await s.execute(select(func.count()).select_from(RegistryEntity).where(RegistryEntity.stir.in_(["301130001", "301130002"])))).scalar()
        ev = (await s.execute(select(SituationEvent).where(SituationEvent.kind == "head_cleanup"))).scalars().all()
        admin_id = world["users"]["admin"]
        notes = (await s.execute(select(Notification).where(Notification.user_id == admin_id, Notification.kind == "head_cleanup"))).scalars().all()
    assert "C-1" not in left and "C-2" not in left and "C-3" in left
    assert custs == {"301130003"} and reg == 0
    assert len(ev) == 1 and "2 ta import shartnoma" in ev[0].message and len(notes) == 1
    # qayta import — STIR bo'sh
    dry, _ = await _import(legal, [_row("Bir MChJ", "301130001", "C-1", A1)])
    assert dry["ok"] == 1 and not dry["errors"], dry
    assert admin is not None


async def test_delete_draft_notifies_admin(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    _, up = await _import(legal, [_row("To'rt MChJ", "301130004", "C-4", A1)])
    await up(False)
    async with sessionmaker() as s:
        cid = (await s.execute(select(Contract.id).where(Contract.number == "C-4"))).scalar_one()
    r = await legal.post(f"/api/v1/contracts/{cid}/delete", json={"reason": "Xato kiritilgan shartnoma"})
    assert r.status_code in (200, 204), r.text
    async with sessionmaker() as s:
        n = (await s.execute(select(func.count()).select_from(Notification).where(Notification.user_id == world["users"]["admin"],
                                                                                 Notification.kind == "contract_deleted"))).scalar()
    assert n == 1
