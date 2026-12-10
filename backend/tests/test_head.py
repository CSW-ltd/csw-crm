"""R2a: rol rahbari «Boshqaruv» — o'z roli xodimlari (yaratish darhol faol, tahrir, bloklash, parol, huquqlar shablon ichida),
jurnal va admin Vaziyat paneli. Sun'iy ma'lumot."""
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.permissions import template
from app.core.security import hash_password
from app.models import RoleJournal, SituationEvent, User
from app.models.enums import Role
from tests.conftest import HEADERS, PASSWORD

H = "/api/v1/head"
PW = "Kuchli-Parol-2026!"


async def _login(app, username: str) -> AsyncClient:
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=HEADERS)
    r = await c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
async def heads(world, sessionmaker):
    async with sessionmaker() as db:
        for name, role in (("gps.boss", Role.gps), ("legal.boss", Role.legal), ("gps.boss2", Role.gps)):
            db.add(User(username=name, password_hash=hash_password(PASSWORD), full_name=name.replace(".", " ").title(), role=role,
                        is_head=True))
        await db.commit()


async def test_head_staff_lifecycle(world, app, heads, sessionmaker, client_factory):
    boss = await _login(app, "gps.boss")
    a, b = world["districts"]["a"], world["districts"]["b"]
    staff = (await boss.get(f"{H}/staff")).json()
    names = {u["username"] for u in staff}
    assert "gps" in names and not names & {"gps.boss", "gps.boss2", "legal", "admin"}  # o'z roli, rahbarlarsiz

    # yaratish — darhol faol, rol majburan gps, tuman kerak
    r = await boss.post(f"{H}/staff", json={"username": "gps.new", "full_name": "Yangi Dispetcher", "password": PW})
    assert r.status_code == 422 and r.json()["error"]["code"] == "district_required"
    r = await boss.post(f"{H}/staff", json={"username": "gps.new", "full_name": "Yangi Dispetcher", "password": PW,
                                            "district_id": a, "district_ids": [b]})
    assert r.status_code == 201, r.text
    u = r.json()
    assert (u["role"], u["is_active"], u["approval_status"], u["is_head"]) == ("gps", True, "approved", False)
    assert u["district_ids"] == [a, b] and sorted(u["permissions"]) == sorted(template(Role.gps))
    uid = u["id"]

    # tahrir, bloklash / ochish, parol
    r = await boss.patch(f"{H}/staff/{uid}", json={"full_name": "Yangi Dispetcher 2", "district_ids": []})
    assert r.status_code == 200 and r.json()["full_name"] == "Yangi Dispetcher 2" and r.json()["district_ids"] == [a]
    assert (await boss.patch(f"{H}/staff/{uid}", json={"is_active": False})).json()["is_active"] is False
    assert (await boss.patch(f"{H}/staff/{uid}", json={"is_active": True})).json()["is_active"] is True
    assert (await boss.post(f"{H}/staff/{uid}/reset-password", json={"password": PW})).status_code == 200

    # huquqlar — faqat shablon ichida
    acc = (await boss.get(f"{H}/staff/{uid}/access")).json()
    assert acc["template"] == sorted(template(Role.gps))
    keep = [c for c in acc["template"] if c != "orders.print"]
    r = await boss.put(f"{H}/staff/{uid}/access", json={"permissions": keep})
    assert r.status_code == 200 and "orders.print" not in r.json()["permissions"]
    r = await boss.put(f"{H}/staff/{uid}/access", json={"permissions": keep + ["staff.create"]})
    assert r.status_code == 403  # shablonda yo'q

    # jurnal va admin Vaziyat paneli
    j = (await boss.get(f"{H}/journal")).json()
    assert j["total"] == 6 and j["items"][0]["kind"] == "staff_access" and j["items"][-1]["kind"] == "staff_created"
    assert len(j["items"]) == 6 and (await boss.get(f"{H}/journal", params={"page": 1})).json()["items"] == []
    async with sessionmaker() as db:
        evs = list((await db.execute(select(SituationEvent).where(SituationEvent.kind == "head_staff"))).scalars())
        assert len(evs) == 6 and all(e.actor_id for e in evs)
        assert {r.role for r in (await db.execute(select(RoleJournal))).scalars()} == {"gps"}
    legal_boss = await _login(app, "legal.boss")
    assert (await legal_boss.get(f"{H}/journal")).json()["total"] == 0  # boshqa rol jurnali ko'rinmaydi


async def test_head_cannot_touch_others(world, app, heads, sessionmaker, client_factory):
    boss = await _login(app, "gps.boss")
    async with sessionmaker() as db:
        ids = {u.username: u.id for u in (await db.execute(select(User))).scalars()}
    for name in ("legal", "admin", "gps.boss2", "gps.boss", "driver"):  # boshqa rol, admin, boshqa rahbar, o'zi
        assert (await boss.patch(f"{H}/staff/{ids[name]}", json={"full_name": "X Y"})).status_code == 403, name
        assert (await boss.post(f"{H}/staff/{ids[name]}/reset-password", json={"password": PW})).status_code == 403, name
    # oddiy xodim, manager, admin — /head ga kira olmaydi
    for who in ("gps", "manager", "admin"):
        c = await client_factory(who)
        assert (await c.get(f"{H}/staff")).status_code == 403, who


# --- R2b: funksiyalarni yopish ---

async def test_functions_close_open(world, app, heads, sessionmaker, client_factory):
    boss = await _login(app, "gps.boss")
    a, b = world["districts"]["a"], world["districts"]["b"]
    gps = await client_factory("gps")  # tuman a
    fns = {f["key"]: f for f in (await boss.get(f"{H}/functions")).json()}
    assert fns["gps_schedule_edit"]["parent"] == "gps_schedule" and not fns["gps_schedule"]["all"]

    # izoh majburiy; boshqa rol funksiyasi — 404
    r = await boss.put(f"{H}/functions/gps_schedule_edit", json={"district_ids": [b], "reason": "qisqa"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "reason_required"
    assert (await boss.put(f"{H}/functions/legal_sign", json={"reason": "Sinov uchun yopildi"})).status_code == 404

    day = "2026-12-20"
    # b tumanida yopiq — a tumanidagi xodim ishlayveradi
    r = await boss.put(f"{H}/functions/gps_schedule_edit", json={"district_ids": [b], "reason": "Grafik bosh ofisda tuziladi"})
    assert r.status_code == 200
    put = lambda c: c.put("/api/v1/gps/schedule", params={"day": day}, json={"rows": []})
    assert (await put(gps)).status_code != 403
    assert (await gps.get("/api/v1/auth/closed")).json()["gps_schedule_edit"]["districts"] == [b]

    # a tumanida ham — 403, ko'rish ochiq
    await boss.put(f"{H}/functions/gps_schedule_edit", json={"district_ids": [a, b], "reason": "Grafik bosh ofisda tuziladi"})
    r = await put(gps)
    assert r.status_code == 403 and r.json()["error"]["code"] == "function_closed"
    assert (await gps.get("/api/v1/gps/schedule", params={"day": day})).status_code == 200

    # bo'lim butun rolda yopilsa — ko'rish ham yopiq; rahbarga ta'sir qilmaydi
    await boss.put(f"{H}/functions/gps_schedule", json={"reason": "Bo'lim vaqtincha yopildi"})
    assert (await gps.get("/api/v1/gps/schedule", params={"day": day})).json()["error"]["code"] == "function_closed"
    assert (await boss.get("/api/v1/gps/schedule", params={"day": day, "district_id": a})).status_code == 200
    assert (await boss.get("/api/v1/auth/closed")).json() == {}

    # ochish — izoh bilan; jurnal va Vaziyat
    for k in ("gps_schedule", "gps_schedule_edit"):
        assert (await boss.post(f"{H}/functions/{k}/open", json={"reason": "Tekshiruv tugadi, ochildi"})).status_code == 200
    assert (await gps.get("/api/v1/gps/schedule", params={"day": day})).status_code == 200
    assert (await gps.get("/api/v1/auth/closed")).json() == {}
    kinds = [j["kind"] for j in (await boss.get(f"{H}/journal")).json()["items"]]
    assert kinds[:5] == ["fn_opened", "fn_opened", "fn_closed", "fn_closed", "fn_closed"]
    async with sessionmaker() as db:
        assert len(list((await db.execute(select(SituationEvent).where(SituationEvent.kind == "head_function"))).scalars())) == 5


async def test_function_closed_by_request_district(world, app, heads, client_factory):
    """Legal (tumanlar a, b): b tumanida yopilgan «Yangi shartnoma» — a da ishlaydi, b da 403 (so'rov tanasidagi tuman)."""
    boss = await _login(app, "legal.boss")
    a, b = world["districts"]["a"], world["districts"]["b"]
    await boss.put(f"{H}/functions/legal_new_contract", json={"district_ids": [b], "reason": "Tuman tekshiruvdan o'tmoqda"})
    legal = await client_factory("legal")
    body = {"stir": "301234567", "name": "Namuna MChJ", "phone": "+998901234567"}
    r = await legal.post("/api/v1/contracts/counterparty", json={**body, "district_id": b})
    assert r.status_code == 403 and r.json()["error"]["code"] == "function_closed"
    r = await legal.post("/api/v1/contracts/counterparty", json={**body, "district_id": a})
    assert r.status_code != 403, r.text


def test_function_routes_exist(app):
    """Katalogdagi har (metod, yo'l) — ilovadagi haqiqiy yo'lga mos (prefiks* — kamida bittasiga)."""
    from app.core.functions import FUNCTIONS, _hit
    routes = [(m, r.path) for r in app.routes if hasattr(r, "methods") for m in r.methods]
    for fns in FUNCTIONS.values():
        for f in fns:
            for method, pattern in f.routes:
                assert any(m == method and _hit(pattern, p) for m, p in routes), (f.key, method, pattern)
