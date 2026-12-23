"""GPS PR-E1: МСП va konteynerlar tuman hisobot shablonlaridan (soxta SmartGPS), jadvalga biriktirish, mahalla guruhlari.
Faqat sun'iy ma'lumot (app/gps/mock_server.py)."""
import copy
from datetime import date

import pytest
from httpx import ASGITransport
from sqlalchemy import select

from app.gps import mock_server
from app.gps_worker import tick
from app.models import Geozone, GpsObject, Mahalla, MahallaGeozone
from app.services.gps.names import mfy_key

SERVER = "http://mock.gps.test"
T = ASGITransport(app=mock_server.app)
DAY, DAY2 = date(2027, 3, 8), date(2027, 3, 9)  # kelajak — G1 izoh qoidasi tushmaydi


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


async def _synced(admin, sessionmaker, district_id, templates: dict) -> int:
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": district_id, "unit_group": "Test tumani mashinalari"})
    sid = r.json()["id"]
    assert (await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})).status_code == 200
    assert (await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": templates})).status_code == 200
    assert await tick(sessionmaker, transport=T) == 1
    return sid


async def _src(admin, sid) -> dict:
    return next(s for s in (await admin.get("/api/v1/dispatch/sources")).json()["sources"] if s["id"] == sid)


async def _objects(sessionmaker, sid) -> dict[str, GpsObject]:
    async with sessionmaker() as db:
        return {o.name: o for o in (await db.execute(select(GpsObject).where(GpsObject.source_id == sid))).scalars()}


async def test_objects_from_templates(world, client_factory, sessionmaker):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a = world["districts"]["a"]
    assert (await admin.patch("/api/v1/dispatch/sources/999", json={"templates": {"msp": "x"}})).status_code == 404
    sid = await _synced(admin, sessionmaker, a, {"msp": "Test МСП hisoboti", "kon": "Test konteyner hisoboti", "texnika": "Yo'q shablon"})
    row = await _src(admin, sid)
    assert row["seen_templates"] == ["[TEST] Reyslar hisoboti", "Test konteyner hisoboti", "Test konteyner tashrif", "Test MFY hisoboti", "Test motochas hisoboti",
                                     "Test tezlik hisoboti", "Test МСП hisoboti", "Test МСП tashrif"]
    assert row["templates"]["msp"] == "Test МСП hisoboti" and row["objects"] == {"msp": 2, "kon": 3}
    assert row["last_error"] is None  # texnika shabloni bu bosqichda o'qilmaydi
    st = row["last_stats"]
    assert (st["msp_total"], st["msp_groups"], st["kon_total"], st["kon_groups"], st["kon_new"]) == (2, 1, 3, 2, 3)
    objs = await _objects(sessionmaker, sid)
    assert {n: (o.kind, o.group_name) for n, o in objs.items()} == {
        "Test МСП-1": ("msp", "Test МСП guruhi"), "Test МСП-2": ("msp", "Test МСП guruhi"),
        "Test konteyner-1": ("kon", "Test konteynerlar — 1-zona"), "Test konteyner-2": ("kon", "Test konteynerlar — 1-zona"),
        "Test konteyner-3": ("kon", "Test konteynerlar — 2-zona")}
    assert all(o.mahalla_id is None for o in objs.values())

    # Mahalla chegarasi paydo bo'ldi → obyekt markazi ichida bo'lsa — mahallaga bog'lanadi; shablondan chiqqan — faolsiz
    async with sessionmaker() as db:
        m = Mahalla(district_id=a, name="Test MFY-1", name_key=mfy_key("Test MFY-1"), source_id=sid)
        db.add(m)
        await db.flush()
        z = (await db.execute(select(Geozone).where(Geozone.source_id == sid, Geozone.ext_id == 3))).scalar_one()
        db.add(MahallaGeozone(mahalla_id=m.id, geozone_id=z.id, role="boundary"))
        await db.commit()
        mid = m.id
    mock_server.STATE["zgroups"][3]["zns"] = []
    mock_server.STATE["zones"][7]["p"][0].update(x=71.0, y=41.0)  # chegaradan tashqarida
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)
    objs = await _objects(sessionmaker, sid)
    assert objs["Test МСП-1"].mahalla_id == mid and objs["Test konteyner-2"].mahalla_id is None
    assert objs["Test konteyner-3"].is_active is False and (await _src(admin, sid))["objects"] == {"msp": 2, "kon": 2}

    # Shablon topilmadi — ogohlantirish, obyektlar o'chirilmaydi
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"kon": "Yo'q konteyner"}})
    await tick(sessionmaker, transport=T)
    row = await _src(admin, sid)
    assert "«Yo'q konteyner»" in row["last_error"] and row["objects"]["kon"] == 2
    r = await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"boshqa": "x"}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "gps_bad_template"
    assert (await gps.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"msp": "x"}})).status_code == 403


async def test_schedule_objects(world, client_factory, sessionmaker):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a, b = world["districts"]["a"], world["districts"]["b"]
    sid = await _synced(admin, sessionmaker, a, {"msp": "Test МСП hisoboti", "kon": "Test konteyner hisoboti"})
    objs = await _objects(sessionmaker, sid)
    msp1, kon1, kon2 = objs["Test МСП-1"].id, objs["Test konteyner-1"].id, objs["Test konteyner-2"].id
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    g = (await gps.get("/api/v1/gps/schedule", params={"day": DAY.isoformat()})).json()
    assert [(o["kind"], o["group"]) for o in g["objects"]][:2] == [("msp", "Test МСП guruhi")] * 2 and len(g["objects"]) == 5

    put = lambda rows, day=DAY: gps.put("/api/v1/gps/schedule", params={"day": day.isoformat()}, json={"rows": rows})  # noqa: E731
    r = await put([{"vehicle_id": v1, "service": "individual", "object_ids": [msp1, kon1, kon1]},
                   {"vehicle_id": v2, "service": "legal", "object_ids": [kon1, kon2]}])
    assert r.status_code == 200, r.text
    assert {x["vehicle_id"]: x["object_ids"] for x in r.json()} == {v1: sorted([msp1, kon1]), v2: sorted([kon1, kon2])}
    # object_ids berilmasa (ТЕХ СВОДКА / tashqi integratsiya) — eski biriktirish saqlanadi
    r = await put([{"vehicle_id": v1, "service": "individual"}, {"vehicle_id": v2, "service": "legal", "object_ids": []}])
    assert {x["vehicle_id"]: x["object_ids"] for x in r.json()} == {v1: sorted([msp1, kon1]), v2: []}
    c = await gps.post("/api/v1/gps/schedule/copy", params={"from_day": DAY.isoformat(), "day": DAY2.isoformat()})
    assert c.status_code == 200 and {x["vehicle_id"]: x["object_ids"] for x in c.json()}[v1] == sorted([msp1, kon1])

    # boshqa tuman obyekti / faolsiz obyekt — rad
    async with sessionmaker() as db:
        o = await db.get(GpsObject, kon2)
        db.add(GpsObject(district_id=b, source_id=sid, kind="kon", geozone_id=o.geozone_id, name="B", group_name="B", updated_at=o.updated_at))
        o.is_active = False
        await db.commit()
        other = (await db.execute(select(GpsObject.id).where(GpsObject.district_id == b))).scalar_one()
    for bad in (other, kon2):
        r = await put([{"vehicle_id": v1, "service": "individual", "object_ids": [bad]}])
        assert r.status_code == 422 and r.json()["error"]["code"] == "bad_object"


async def test_mahalla_groups(world, client_factory, sessionmaker):
    gps, legal = await client_factory("gps"), await client_factory("legal")
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        ms = [Mahalla(district_id=d, name=n, name_key=mfy_key(n), is_active=act)
              for n, d, act in (("Тест-1 МФЙ", a, True), ("Тест-2 МФЙ", a, True), ("Эски МФЙ", a, False), ("Б МФЙ", b, True))]
        db.add_all(ms)
        await db.commit()
        m1, m2, old, mb = (m.id for m in ms)
    url = "/api/v1/gps/mahalla-groups"
    r = await gps.post(url, json={"name": "  1-marshrut ", "mahalla_ids": [m1, m2, m1]})
    assert r.status_code == 200, r.text
    gid = r.json()["id"]
    assert r.json() == {"id": gid, "name": "1-marshrut", "mahalla_ids": sorted([m1, m2])}
    assert (await gps.post(url, json={"name": "1-marshrut", "mahalla_ids": [m1]})).json()["error"]["code"] == "group_exists"
    for bad in (old, mb):
        assert (await gps.post(url, json={"name": "X", "mahalla_ids": [bad]})).json()["error"]["code"] == "bad_mahalla"
    assert (await gps.post(url, json={"name": "X", "mahalla_ids": []})).status_code == 422
    assert (await gps.post(url, params={"district_id": b}, json={"name": "X", "mahalla_ids": [mb]})).status_code == 403
    assert (await legal.post(url, json={"name": "X", "mahalla_ids": [m1]})).status_code == 403

    r = await gps.put(f"{url}/{gid}", json={"name": "1-marshrut", "mahalla_ids": [m2]})
    assert r.status_code == 200 and r.json()["mahalla_ids"] == [m2]
    g = (await gps.get("/api/v1/gps/schedule", params={"day": DAY.isoformat()})).json()
    assert g["mahalla_groups"] == [{"id": gid, "name": "1-marshrut", "mahalla_ids": [m2]}]
    assert (await gps.delete(f"{url}/{gid}")).status_code == 200
    assert (await gps.delete(f"{url}/{gid}")).status_code == 404
