"""«Mening mashinalarim» (GET /gps/vehicles): doira (GPS xodimi — o'z tumani, admin — hammasi), holatlar, filtrlar, sahifa.
Faqat sun'iy ma'lumot."""
from datetime import timedelta

from app.db.base import utcnow
from app.models import Vehicle, VehicleLink, VehiclePosition


async def _prep(world, sessionmaker):
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        from app.models import GpsSource
        src = GpsSource(system="smartgps", server="mock.gps.test", account="x", district_id=a, token_status="none", is_active=True)
        db.add(src)
        await db.flush()
        db.add(VehicleLink(vehicle_id=world["vehicles"]["v1"], source_id=src.id, ext_unit_id=9002, ext_name="60 101 AB", has_gps=True))
        db.add(VehiclePosition(vehicle_id=world["vehicles"]["v1"], lat=40.5, lng=72.2, at=utcnow() - timedelta(minutes=2), speed=20))
        old = Vehicle(plate="60 999 ZZ", district_id=a, is_active=False, origin="gps", gps_name="60 999 ZZ eski")
        db.add(old)
        for i in range(12):  # sahifalash uchun
            db.add(Vehicle(plate=f"60 {300 + i} AC", district_id=a, origin="gps"))
        await db.commit()


async def test_vehicles_scope_status_filters(world, client_factory, sessionmaker):
    await _prep(world, sessionmaker)
    gps, admin, legal = await client_factory("gps"), await client_factory("admin"), await client_factory("legal")
    assert (await legal.get("/api/v1/gps/vehicles")).status_code == 403

    r = (await admin.get("/api/v1/gps/vehicles")).json()
    assert r["total"] == 16 and len(r["items"]) == 10 and len(r["regions"]) == 2 and len(r["districts"]) == 2
    assert r["counts"] == {"all": 16, "online": 1, "nosignal": 0, "nogps": 0, "unlinked": 14, "inactive": 1}

    g = (await gps.get("/api/v1/gps/vehicles", params={"page": 2})).json()
    assert g["total"] == 15 and len(g["items"]) == 5 and {x["district_id"] for x in g["items"]} == {world["districts"]["a"]}
    assert [d["id"] for d in g["districts"]] == [world["districts"]["a"]]
    assert (await gps.get("/api/v1/gps/vehicles", params={"district_id": world["districts"]["b"]})).status_code == 403

    on = (await gps.get("/api/v1/gps/vehicles", params={"status": "online"})).json()["items"]
    assert [(x["plate"], x["server"], x["status"]) for x in on] == [("60 101 AB", "mock.gps.test", "online")]
    off = (await gps.get("/api/v1/gps/vehicles", params={"status": "inactive"})).json()["items"]
    assert off[0]["gps_name"] == "60 999 ZZ eski" and off[0]["origin"] == "gps"
    assert (await gps.get("/api/v1/gps/vehicles", params={"q": "60101ab"})).json()["total"] == 1
    b = (await admin.get("/api/v1/gps/vehicles", params={"region_id": g["regions"][0]["id"]})).json()
    assert b["total"] == 15
