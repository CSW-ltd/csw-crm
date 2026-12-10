"""GPS PR-C: jonli joylashuv — gps-worker soxta SmartGPS'dan oxirgi pozitsiyani oladi (faqat o'qish), vehicle_positions +
vehicle_tracks, takror xabar yozilmaydi, sessiya qayta ishlatiladi; API: tuman doirasi, xarita qatlamlari (ETag), kunlik iz,
socket uchun o'zgarishlar; GPS xodimi bir nechta tumanda. Faqat sun'iy ma'lumot (app/gps/mock_server.py)."""
import copy
import json
import time
from datetime import date, datetime, timedelta

import pytest
from httpx import ASGITransport
from sqlalchemy import func, select

from app.db.base import utcnow
from app.gps import live, mock_server
from app.gps.client import READ_ONLY
from app.gps_worker import live_tick, tick
from app.models import Geozone, GpsSource, Mahalla, MahallaGeozone, VehiclePosition, VehicleTrack
from app.services.gps.live_view import Feed

SERVER = "http://mock.gps.test"
T = ASGITransport(app=mock_server.app)
UNIT = 9002  # mock guruhida — CRM'dagi «60 101 AB» (v1) ga bog'lanadi


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


async def _linked_source(admin, sessionmaker, district_id) -> int:
    mock_server.STATE["unit_groups"][7001]["u"] = [9002]  # faqat 60 101 AB (CRM v1) — sinxron boshqa mashina yaratmasin
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": district_id, "unit_group": "Test tumani mashinalari"})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert (await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})).status_code == 200
    assert await tick(sessionmaker, transport=T) == 1  # sinxron: mashina ↔ GPS obyekti
    return sid


def _pos(t: int, lat=40.511, lng=70.512, speed=23, course=90) -> dict:
    return {"t": t, "y": lat, "x": lng, "s": speed, "c": course}


async def _count(sessionmaker, model) -> int:
    async with sessionmaker() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def test_live_poll_positions_and_tracks(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    await _linked_source(admin, sessionmaker, world["districts"]["a"])
    v1 = world["vehicles"]["v1"]
    t0 = int(time.time()) - 120
    mock_server.STATE["pos"][UNIT] = _pos(t0)
    mock_server.STATE["calls"].clear()
    poller = live.LivePoller(transport=T)
    try:
        assert await live_tick(sessionmaker, poller) == 1
        assert await live_tick(sessionmaker, poller) == 0  # xabar vaqti o'zgarmadi — yozilmaydi
        mock_server.STATE["pos"][UNIT] = _pos(t0 + 60, lat=40.512, course=450)
        assert await live_tick(sessionmaker, poller) == 1
        # Sessiya qayta ishlatiladi: bitta login, har aylanishda bitta search_items; faqat o'qish buyruqlari
        calls = mock_server.STATE["calls"]
        assert calls.count("token/login") == 1 and calls.count("core/search_items") == 3
        assert set(calls) <= READ_ONLY

        # Sessiya eskirdi (xato 1) — qayta ulanadi, ma'lumot yo'qolmaydi
        mock_server.STATE["sids"].clear()
        mock_server.STATE["pos"][UNIT] = _pos(t0 + 90)
        assert await live_tick(sessionmaker, poller) == 1
        assert mock_server.STATE["calls"].count("token/login") == 2

        # Kelajakdagi vaqt va (0, 0) koordinata — rad etiladi
        mock_server.STATE["pos"][UNIT] = _pos(int(time.time()) + 3600)
        assert await live_tick(sessionmaker, poller) == 0
        mock_server.STATE["pos"][UNIT] = _pos(t0 + 200, lat=0, lng=0)
        assert await live_tick(sessionmaker, poller) == 0
    finally:
        await poller.close()

    async with sessionmaker() as db:
        p = await db.get(VehiclePosition, v1)
        assert (p.source, p.speed, p.course) == ("gps", 23, 90)
        assert abs(p.lat - 40.511) < 1e-9
    assert await _count(sessionmaker, VehicleTrack) == 3


async def test_dead_token_marked(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    sid = await _linked_source(admin, sessionmaker, world["districts"]["a"])
    mock_server.STATE["tokens"].clear()  # SmartGPS tokenni bekor qildi
    poller = live.LivePoller(transport=T)
    try:
        assert await live_tick(sessionmaker, poller) == 0
    finally:
        await poller.close()
    async with sessionmaker() as db:
        src = await db.get(GpsSource, sid)
        assert src.token_status == "invalid" and src.alert_state == "down"


async def test_live_api_scope_and_track(world, client_factory, sessionmaker):
    admin, gps, manager, legal = [await client_factory(u) for u in ("admin", "gps", "manager", "legal")]
    a, b = world["districts"]["a"], world["districts"]["b"]
    v1, vb = world["vehicles"]["v1"], world["vehicles"]["vb"]
    now = utcnow()
    day = date(2026, 3, 10)
    noon = datetime(2026, 3, 10, 7, 0)  # Toshkent 12:00 (UTC+5)
    async with sessionmaker() as db:
        db.add_all([VehiclePosition(vehicle_id=v1, lat=40.5, lng=70.5, at=now, source="gps", speed=12, course=45),
                    VehiclePosition(vehicle_id=vb, lat=37.2, lng=67.3, at=now, source="gps"),
                    VehicleTrack(vehicle_id=v1, at=noon + timedelta(minutes=2), lat=40.5, lng=70.5, speed=12),
                    VehicleTrack(vehicle_id=v1, at=noon, lat=40.49, lng=70.49, speed=10),
                    VehicleTrack(vehicle_id=v1, at=datetime(2026, 3, 9, 18, 59), lat=1, lng=1),   # Toshkent 9-mart 23:59
                    VehicleTrack(vehicle_id=v1, at=datetime(2026, 3, 10, 19, 0), lat=1, lng=1)])  # Toshkent 11-mart 00:00
        await db.commit()

    r = await gps.get("/api/v1/gps/live")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["district_ids"] == [a]
    plates = {v["plate"]: v for v in body["vehicles"]}
    assert set(plates) == {"60 101 AB", "60 102 AB"}  # boshqa tuman mashinasi yo'q
    assert plates["60 101 AB"]["position"]["course"] == 45 and plates["60 102 AB"]["position"] is None
    assert (await gps.get("/api/v1/gps/live", params={"district_id": b})).status_code == 403
    assert (await gps.get(f"/api/v1/gps/vehicles/{vb}/track")).status_code == 403
    assert (await legal.get("/api/v1/gps/live")).status_code == 403
    assert [d["id"] for d in (await gps.get("/api/v1/gps/districts")).json()] == [a]
    # Manager — o'z tumanlari; admin — tuman tanlab
    assert (await manager.get("/api/v1/gps/live", params={"district_id": b})).status_code == 200
    assert (await admin.get("/api/v1/gps/live")).json()["error"]["code"] == "district_required"
    assert {v["plate"] for v in (await admin.get("/api/v1/gps/live", params={"district_id": b})).json()["vehicles"]} == {"75 201 BA"}

    tr = (await gps.get(f"/api/v1/gps/vehicles/{v1}/track", params={"day": day.isoformat()})).json()
    assert len(tr["points"]) == 2 and tr["points"][0][2] == 10  # faqat shu Toshkent kuni, vaqt tartibida


async def test_map_layers_etag(world, client_factory, sessionmaker):
    gps = await client_factory("gps")
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        src = GpsSource(system="smartgps", server="mock.gps.test", account="x", district_id=a)
        db.add(src); await db.flush()
        m1, mb = Mahalla(district_id=a, name="Test MFY-1", name_key="test mfy-1"), Mahalla(district_id=b, name="Test MFY-B", name_key="test mfy-b")
        db.add_all([m1, mb]); await db.flush()
        box = [[70.5, 40.5], [70.52, 40.5], [70.52, 40.52], [70.5, 40.52]]
        zones = [Geozone(source_id=src.id, ext_resource_id=1, ext_id=i, kind=k, name=n, width_m=w, coords=json.dumps(c),
                         min_lat=40.5, max_lat=40.52, min_lng=70.5, max_lng=70.52, hash=str(i), is_active=act)
                 for i, (k, n, w, c, act) in enumerate([("polygon", "chegara", None, box, True),
                                                        ("line", "1", 30, [[70.501, 40.501], [70.502, 40.502]], True),
                                                        ("line", "2", 30, [[70.505, 40.505], [70.506, 40.506]], False),
                                                        ("polygon", "B chegara", None, box, True)], 1)]
        db.add_all(zones); await db.flush()
        db.add_all([MahallaGeozone(mahalla_id=m1.id, geozone_id=zones[0].id, role="boundary"),
                    MahallaGeozone(mahalla_id=m1.id, geozone_id=zones[1].id, role="stick"),
                    MahallaGeozone(mahalla_id=m1.id, geozone_id=zones[2].id, role="stick"),
                    MahallaGeozone(mahalla_id=mb.id, geozone_id=zones[3].id, role="boundary")])
        await db.commit()
    r = await gps.get("/api/v1/gps/map")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [m["name"] for m in body["mahallas"]] == ["Test MFY-1"]
    assert body["mahallas"][0]["boundary"] == [box]
    assert [s["name"] for s in body["sticks"]] == ["1"] and body["sticks"][0]["width_m"] == 30  # o'chgan tayoqcha yo'q
    r2 = await gps.get("/api/v1/gps/map", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304
    assert (await gps.get("/api/v1/gps/map", params={"district_id": b})).status_code == 403


async def test_feed_changes(world, sessionmaker):
    v1 = world["vehicles"]["v1"]
    feed = Feed()
    async with sessionmaker() as db:
        db.add(VehiclePosition(vehicle_id=v1, lat=40.5, lng=70.5, at=utcnow() - timedelta(minutes=1), source="gps"))
        await db.commit()
        assert await feed.changes(db) == {}  # birinchi chaqiriq — faqat eslab qoladi
        assert await feed.changes(db) == {}
        p = await db.get(VehiclePosition, v1)
        p.at, p.lat = utcnow(), 40.6
        await db.commit()
        ch = await feed.changes(db)
    assert list(ch) == [world["districts"]["a"]] and ch[world["districts"]["a"]][0]["lat"] == 40.6


async def test_purge_tracks(world, sessionmaker):
    v1 = world["vehicles"]["v1"]
    async with sessionmaker() as db:
        db.add_all([VehicleTrack(vehicle_id=v1, at=utcnow() - timedelta(days=200), lat=1, lng=1),
                    VehicleTrack(vehicle_id=v1, at=utcnow() - timedelta(days=10), lat=1, lng=1)])
        await db.commit()
        assert await live.purge_tracks(db) == 1
    assert await _count(sessionmaker, VehicleTrack) == 1


async def test_gps_user_many_districts(world, client_factory):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a, b = world["districts"]["a"], world["districts"]["b"]
    uid = world["users"]["gps"]
    r = await admin.patch(f"/api/v1/admin/users/{uid}", json={"district_ids": [b]})
    assert r.status_code == 200, r.text
    assert r.json()["district_id"] == a and r.json()["district_ids"] == sorted([a, b])
    assert [d["id"] for d in (await gps.get("/api/v1/gps/districts")).json()] == sorted([a, b], key=lambda d: {a: "Asaka", b: "Termiz"}[d])
    live_b = await gps.get("/api/v1/gps/live", params={"district_id": b})
    assert live_b.status_code == 200 and {v["plate"] for v in live_b.json()["vehicles"]} == {"75 201 BA"}
    assert (await gps.get("/api/v1/gps/schedule", params={"district_id": b})).json()["district_id"] == b
    assert (await gps.get("/api/v1/gps/schedule")).json()["district_id"] == a  # sukut — asosiy tuman
    # «Barcha tumanlarim» — faqat biriktirilgan tumanlar birlashadi (xarita, murojaatlar, joylashuvlar)
    allv = (await gps.get("/api/v1/gps/live", params={"all_districts": True})).json()
    assert sorted(allv["district_ids"]) == sorted([a, b])
    assert {v["plate"] for v in allv["vehicles"]} == {"60 101 AB", "60 102 AB", "75 201 BA"}
    assert {v["district_id"] for v in allv["vehicles"]} == {a, b}
    assert (await gps.get("/api/v1/gps/map", params={"all_districts": True})).status_code == 200
    red_all = (await gps.get("/api/v1/gps/requests", params={"all_districts": True})).json()
    red_b = (await gps.get("/api/v1/gps/requests", params={"district_id": b})).json()
    assert len(red_all) == 3 and red_b == []  # world: 3 ta murojaat A tumanida
    # Haydovchi — baribir bitta tuman
    r = await admin.patch(f"/api/v1/admin/users/{world['users']['driver']}", json={"district_ids": [b]})
    assert r.status_code == 200 and r.json()["district_ids"] == [a]


async def test_single_district_gps_sees_only_own(world, client_factory):
    """Bitta tumanli GPS xodimi: «Barchasi» = o'z tumani; boshqa tuman — 403 (xarita, murojaatlar, joylashuvlar, jadval)."""
    gps = await client_factory("gps")
    a, b = world["districts"]["a"], world["districts"]["b"]
    allv = (await gps.get("/api/v1/gps/live", params={"all_districts": True})).json()
    assert allv["district_ids"] == [a] and "75 201 BA" not in {v["plate"] for v in allv["vehicles"]}
    for path in ("/api/v1/gps/live", "/api/v1/gps/map", "/api/v1/gps/requests", "/api/v1/gps/locations", "/api/v1/gps/schedule"):
        assert (await gps.get(path, params={"district_id": b})).status_code == 403, path
    assert len((await gps.get("/api/v1/gps/requests", params={"all_districts": True})).json()) == 3


async def test_locations_filtered_by_district(world, client_factory, sessionmaker):
    from datetime import date, timedelta
    from app.models import Contract, Customer
    from app.models.enums import ContractType, LocationStatus
    admin = await client_factory("admin")
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        for d, name in ((a, "A korxona"), (b, "B korxona")):
            c = Customer(fixed_no=f"T-{d:04d}", stir=f"30900{d:04d}", name=name, name_key=name.lower(), district_id=d,
                         location_status=LocationStatus.pending)
            db.add(c); await db.flush()
            db.add(Contract(customer_id=c.id, number=f"T-{d}", type=ContractType.monthly, status="approved",
                            valid_from=date.today(), valid_to=date.today() + timedelta(days=30)))
        await db.commit()
    names = lambda r: {x["customer"]["name"] for x in r.json()["items"]}
    assert {"A korxona", "B korxona"} <= names(await admin.get("/api/v1/gps/locations"))
    only_b = names(await admin.get("/api/v1/gps/locations", params={"district_id": b}))
    assert "B korxona" in only_b and "A korxona" not in only_b
