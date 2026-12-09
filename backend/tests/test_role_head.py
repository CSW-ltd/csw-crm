"""R1: rol rahbari (users.is_head) — faqat admin belgilaydi, tuman kerak emas, doirasi respublika, 2FA majburiy. Sun'iy ma'lumot."""
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import User
from app.models.enums import Role
from tests.conftest import HEADERS, PASSWORD

U = "/api/v1/admin/users"


async def test_admin_sets_head_manager_cannot(world, client_factory):
    admin, manager = await client_factory("admin"), await client_factory("manager")
    body = {"username": "gps.head", "full_name": "GPS rahbari", "role": "gps", "is_head": True, "password": "Kuchli-Parol-2026!"}
    r = await admin.post(U, json=body)
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    assert r.json()["is_head"] is True and r.json()["district_id"] is None and r.json()["district_ids"] == []
    r = await manager.post(U, json={**body, "username": "gps.head2", "district_id": world["districts"]["a"]})
    assert r.status_code == 403
    assert (await admin.post(U, json={**body, "username": "drv.head", "role": "driver"})).json()["error"]["code"] == "head_role"
    # manager rahbarni tahrirlay olmaydi; admin rahbarlikni oladi — tuman majburiy bo'ladi
    assert (await manager.patch(f"{U}/{uid}", json={"full_name": "X Y"})).status_code == 403
    r = await admin.patch(f"{U}/{uid}", json={"is_head": False})
    assert r.json()["error"]["code"] == "district_required"
    r = await admin.patch(f"{U}/{uid}", json={"is_head": False, "district_id": world["districts"]["a"]})
    assert r.status_code == 200 and r.json()["is_head"] is False and r.json()["district_id"] == world["districts"]["a"]


@pytest.fixture
async def head(world, sessionmaker):
    async with sessionmaker() as db:
        u = User(username="gps.boss", password_hash=hash_password(PASSWORD), full_name="GPS rahbari", role=Role.gps, is_head=True)
        db.add(u)
        await db.commit()
        return u.id


async def test_head_scope_is_republic(world, app, head):
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=HEADERS)
    r = await c.post("/api/v1/auth/login", json={"username": "gps.boss", "password": PASSWORD})
    assert r.status_code == 200, r.text
    me = (await c.get("/api/v1/auth/me")).json()
    assert me["is_head"] is True
    ids = {d["id"] for d in (await c.get("/api/v1/gps/districts")).json()}
    assert {world["districts"]["a"], world["districts"]["b"]} <= ids
    b = world["districts"]["b"]
    assert (await c.get("/api/v1/gps/schedule", params={"district_id": b})).status_code == 200


async def test_head_requires_2fa(world, app, head, monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_2fa", True)
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=HEADERS)
    r = await c.post("/api/v1/auth/login", json={"username": "gps.boss", "password": PASSWORD})
    assert r.status_code == 401 and r.json()["error"]["code"] == "mfa_required"
