"""M (2026-12-23): tuman chegaralari xaritalar uchun — doira, manba, yo'q bo'lsa `missing`, ssenariy. Sun'iy ma'lumot."""
from sqlalchemy import select

from app.gps import mock_server
from app.models import District, User, UserDistrict
from tests.test_zone_tree import API, CENTER, T, _by, _gid, _setup, fresh_mock  # noqa: F401 — fixture

URL = "/api/v1/maps/boundaries"


async def test_boundaries_scope_and_missing(world, client_factory, sessionmaker):
    admin, sid = await _setup(world, client_factory, sessionmaker)
    gps, a, b = await client_factory("gps"), world["districts"]["a"], world["districts"]["b"]
    r = (await gps.get(URL)).json()
    assert r["missing"] == [] and (r["items"][0]["source"], len(r["items"][0]["rings"])) == ("mahalla", 2)  # chizma yo'q — mahallalardan
    assert [m["id"] for m in (await admin.get(URL, params={"districts": f"{a},{b}"})).json()["missing"]] == [b]
    assert (await gps.get(URL, params={"districts": str(b)})).status_code == 403
    dist = _by((await gps.get(f"{API}/tree")).json()["nodes"], "Asaka tumani")["id"]
    g202, g206, g1 = [await _gid(sessionmaker, sid, e) for e in (202, 206, 1)]
    await admin.put(f"{API}/folders/{dist}/shape", json={"geozone_id": g206})
    r = (await gps.get(URL, params={"districts": str(a)})).json()
    assert r["missing"] == [] and len(r["items"][0]["rings"][0]) == 320 and 40 < r["items"][0]["rings"][0][0][0] < 41  # [lat, lng]
    await admin.put(f"{API}/folders/{dist}/shape", json={"geozone_id": g202})  # doira — ko'pburchakka
    ring = (await admin.get(URL)).json()["items"][0]["rings"][0]
    assert len(ring) == 72 and abs(max(p[0] for p in ring) - min(p[0] for p in ring) - 160 / 111320) < 1e-5
    await admin.put(f"{API}/folders/{dist}/shape", json={"geozone_id": g1})  # chiziq — chegara emas
    assert (await gps.get(URL)).json()["items"][0]["source"] == "mahalla"


async def test_scenario_and_not_pickable(world, client_factory, sessionmaker):
    from app.scenarios import district_boundary as sc
    from app.services.gps.zone_pick import pool
    await _setup(world, client_factory, sessionmaker)
    async with sessionmaker() as db:
        assert "!" in (await sc.apply(db, transport=T))[-1]  # mock'da hali yo'q
    mock_server.STATE["zones"].update(mock_server.boundary_zone(CENTER))
    async with sessionmaker() as db:
        assert "belgilandi" in "\n".join(await sc.apply(db, transport=T))
    async with sessionmaker() as db:
        assert "allaqachon" in (await sc.apply(db, transport=T))[0]
        assert "[TEST] Tuman chegarasi" not in {g.name for g in await pool(db, world["districts"]["a"])}  # korxonaga tanlanmaydi
    legal = await client_factory("legal")  # shartnoma ustasi xaritasi uchun boshqa rollar ham o'qiydi
    r = await legal.get(URL, params={"districts": str(world["districts"]["a"])})
    assert r.status_code == 200 and len(r.json()["items"][0]["rings"][0]) == 48


async def test_scenario_two_districts(world, client_factory, sessionmaker):
    from app.core.security import hash_password
    from app.models.enums import Role
    from app.scenarios import two_districts as sc
    from tests.conftest import PASSWORD
    await _setup(world, client_factory, sessionmaker)
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        db.add(User(username="csw.gps", password_hash=hash_password(PASSWORD), full_name="Demo GPS", role=Role.gps, district_id=a))
        db.add(District(name="Ikkinchi tuman", region_id=(await db.get(District, a)).region_id))
        await db.commit()
    async with sessionmaker() as db:
        assert "3 ta" in "\n".join(await sc.apply(db))
    async with sessionmaker() as db:
        assert "allaqachon" in "\n".join(await sc.apply(db))
        assert len((await db.execute(select(UserDistrict))).scalars().all()) >= 1
    c = await client_factory("csw.gps")
    r = (await c.get(URL)).json()
    assert r["missing"] == [] and sorted(len(i["rings"]) for i in r["items"]) == [2, 3]
    live = (await c.get("/api/v1/gps/live", params={"all_districts": True})).json()
    assert len(live["district_ids"]) == 2
