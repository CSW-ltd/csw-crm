"""Test ssenariylari (app/scenarios): faqat ruxsat etilgan muhitda, takrorlamaydi, --reset boshlang'ich holatga qaytaradi;
`zone_pick` — gps-mock geozonalari sinxronlanadi, navbat va avto-moslash kutilgandek. Faqat sun'iy ma'lumot."""
from types import SimpleNamespace

from sqlalchemy import func, select

from app import scenarios
from app.gps import mock_server
from app.models import Customer, CustomerZone, Geozone
from app.models.enums import LocationStatus
from app.scenarios import zone_pick as sc
from tests.test_gps_crm_zones import T, fresh_mock  # noqa: F401


def test_allowed_only_on_test(monkeypatch):
    monkeypatch.delenv("CSW_SCENARIOS", raising=False)
    monkeypatch.setattr(scenarios, "get_settings", lambda: SimpleNamespace(app_env="production", didox_mode=""))
    assert scenarios.allowed() is False
    monkeypatch.setenv("CSW_SCENARIOS", "1")
    assert scenarios.allowed() is True
    monkeypatch.setattr(scenarios, "get_settings", lambda: SimpleNamespace(app_env="production", didox_mode="live"))
    assert scenarios.allowed() is False  # haqiqiy Didox — prod belgisi
    monkeypatch.delenv("CSW_SCENARIOS")
    monkeypatch.setattr(scenarios, "get_settings", lambda: SimpleNamespace(app_env="demo", didox_mode="mock"))
    assert scenarios.allowed() is True
    from app.scenarios.__main__ import main
    monkeypatch.setattr(scenarios, "get_settings", lambda: SimpleNamespace(app_env="production", didox_mode=""))
    import app.scenarios.__main__ as m
    monkeypatch.setattr(m, "allowed", scenarios.allowed)
    assert main(["zone_pick"]) == 1 and main(["yoq"]) == 2 and main(["--list"]) == 0


async def test_zone_pick_scenario(world, client_factory, sessionmaker, monkeypatch):
    monkeypatch.setenv("GPS_MOCK_CENTER", "40.6415,72.2390")
    zones = mock_server.scenario_zones((40.6415, 72.2390))
    mock_server.STATE["zones"].update(zones)
    mock_server.STATE["zgroups"][mock_server.SCENARIO_GROUP] = {"id": mock_server.SCENARIO_GROUP, "n": "[TEST] YURIDIKLAR", "zns": sorted(zones)}
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a = world["districts"]["a"]
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": "http://gps-mock:8765",
                                                           "account": mock_server.MOCK_USER, "district_id": a})
    sid = r.json()["id"]
    assert (await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})).status_code == 200

    async with sessionmaker() as db:
        out = await sc.apply(db, transport=T)
    assert "yangi 8" in out[0] and not [x for x in out if x.strip().startswith("!")], out
    async with sessionmaker() as db:
        assert (await db.execute(select(func.count()).select_from(Geozone).where(Geozone.ext_id.in_(list(zones))))).scalar_one() == len(zones)
        big = (await db.execute(select(Geozone).where(Geozone.ext_id == 206))).scalar_one()
        assert big.kind == "polygon"
        row = (await db.execute(select(CustomerZone).join(Customer, Customer.id == CustomerZone.customer_id)
                                .where(Customer.fixed_no == "TS-ZP-06"))).scalar_one()
        assert row.linked and row.ext_zone_id == 207 and row.state == "ok"

    # Navbat: 7 ta [TEST] (6-chi tasdiqlangan); avto-moslash — 4 ta ishonchli juft
    q = (await gps.get("/api/v1/gps/locations")).json()["items"]
    test_q = {x["customer"]["name"] for x in q if x["customer"]["name"].startswith("[TEST]")}
    assert len(test_q) == 7 and "[TEST] Band Obyekt MChJ" not in test_q
    am = (await gps.get("/api/v1/gps/locations/auto-match")).json()["items"]
    got = {x["customer"]["name"]: x["zone"]["name"] for x in am if x["customer"]["name"].startswith("[TEST]")}
    assert got == {"[TEST] Bog'bon Savdo MChJ": "[TEST] Bog'bon Savdo", "[TEST] Doira Servis MChJ": "[TEST] Doira Servis",
                   "[TEST] Katta Bozor MChJ": "[TEST] Katta Bozor", "[TEST] Yashil Choyxona Markazi": "[TEST] Yashil Choyxona"}
    # 1-korxona ro'yxatida: o'z geozonasi birinchi, yaqindagi «Band Obyekt» — band
    c1 = next(x for x in q if x["customer"]["name"] == "[TEST] Bog'bon Savdo MChJ")["customer"]["id"]
    items = (await gps.get(f"/api/v1/gps/locations/{c1}/zones")).json()["items"]
    assert items[0]["name"] == "[TEST] Bog'bon Savdo" and items[0]["distance_m"] == 0
    assert next(x for x in items if x["name"] == "[TEST] Band Obyekt")["taken"]["customer"] == "[TEST] Band Obyekt MChJ"

    # Sinovchi tasdiqladi → qayta ishga tushirish tegmaydi; --reset — boshlang'ich holat
    r = await gps.post("/api/v1/gps/locations/auto-match", json={"items": [{"customer_id": x["customer"]["id"], "geozone_id": x["zone"]["id"]} for x in am]})
    assert r.json()["confirmed"] == 4
    async with sessionmaker() as db:
        out = await sc.apply(db, transport=T)
    assert "yangi 0, tiklangan 0" in out[0]
    async with sessionmaker() as db:
        assert (await db.get(Customer, c1)).location_status == LocationStatus.confirmed
        out = await sc.apply(db, reset=True, transport=T)
    assert "tiklangan 8" in out[0]
    async with sessionmaker() as db:
        c = await db.get(Customer, c1)
        assert c.location_status == LocationStatus.pending and c.geofence is None
        n = (await db.execute(select(func.count()).select_from(Customer).where(Customer.fixed_no.like("TS-ZP-%")))).scalar_one()
        assert n == 8
    assert len([x for x in (await gps.get("/api/v1/gps/locations/auto-match")).json()["items"] if x["customer"]["name"].startswith("[TEST]")]) == 4
