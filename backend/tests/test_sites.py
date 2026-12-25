"""D3b: bozor (umumiy nuqta) — GPS yaratadi / ko'chiradi, legal korxonani bog'laydi, joylashuv nuqtadan (tasdiqlangan)."""
from datetime import date

from app.models import Customer, District, Tariff
from tests.test_contracts import REQ, body

T = date.today()
GF = {"type": "circle", "radius": 120}


async def _tariffs(sessionmaker, world):
    async with sessionmaker() as s:
        for k in ("a", "b"):
            d = await s.get(District, world["districts"][k])
            s.add(Tariff(region_id=d.region_id, price=84000, valid_from=date(T.year - 1, 1, 1)))
        await s.commit()


async def test_site_lifecycle(world, client_factory, sessionmaker):
    await _tariffs(sessionmaker, world)
    gps, legal, admin = await client_factory("gps"), await client_factory("legal"), await client_factory("admin")
    a, b = world["districts"]["a"], world["districts"]["b"]
    site = {"district_id": a, "name": "Asaka dehqon bozori", "lat": 40.64, "lng": 72.24, "geofence": GF}
    # Legal yarata olmaydi; GPS yaratadi
    assert (await legal.post("/api/v1/sites", json=site)).status_code == 403
    assert (await gps.post("/api/v1/sites", json={**site, "geofence": {"type": "circle", "radius": 1}})).json()["error"]["code"]
    r = await gps.post("/api/v1/sites", json=site)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    sb = (await admin.post("/api/v1/sites", json={**site, "district_id": b, "name": "B bozori"})).json()["id"]
    assert [x["id"] for x in (await legal.get("/api/v1/sites", params={"district_id": a})).json()] == [sid]

    # Legal: korxonani bozorga bog'laydi — joylashuv nuqtadan, tasdiqlangan; boshqa tuman nuqtasi — xato
    cid = (await legal.post("/api/v1/customers", json={"name": "Bozor do'koni", "district_id": a})).json()["id"]
    ct = (await legal.post("/api/v1/contracts/start", json={"customer_id": cid})).json()
    chk = (await legal.post(f"/api/v1/contracts/{ct['id']}/check", json=body(cid, requisites={**REQ, "site_id": sb}))).json()
    assert {"field": "site_id", "code": "site_district"} in chk["errors"]
    req = {**REQ, "site_id": sid, "lat": 41.0, "lng": 71.0}  # legal kiritgan nuqta e'tiborga olinmaydi
    r = (await legal.put(f"/api/v1/contracts/{ct['id']}", json=body(cid, requisites=req))).json()
    assert r["number"] and r["customer"]["site_id"] == sid
    async with sessionmaker() as s:
        c = await s.get(Customer, cid)
        assert (c.lat, c.lng, c.location_status.value, c.location_source) == (40.64, 72.24, "confirmed", "site")
    # Joylashuv navbatiga tushmaydi
    assert cid not in [x["customer"]["id"] for x in (await gps.get("/api/v1/gps/locations")).json()["items"]]
    d = (await legal.get(f"/api/v1/sites/{sid}")).json()
    assert d["customers"] == 1 and [x["id"] for x in d["customers_list"]] == [cid] and d["customers_list"][0]["contract"]["number"]

    # GPS nuqtani ko'chiradi — bog'langan korxona ham
    move = {**site, "lat": 40.65, "geofence": {"type": "circle", "radius": 200}}
    assert (await gps.put(f"/api/v1/sites/{sid}", json=move)).json()["error"]["code"] == "site_members_changed"  # tarkib ko'rilmagan
    r = await gps.put(f"/api/v1/sites/{sid}", json={**move, "member_ids": [cid], "members_ok": True})
    assert r.status_code == 200, r.text
    async with sessionmaker() as s:
        c = await s.get(Customer, cid)
        assert c.lat == 40.65 and '"radius": 200' in c.geofence and c.location_status.value == "confirmed"
    assert (await gps.put(f"/api/v1/sites/{sid}", json={**site, "district_id": b})).json()["error"]["code"] == "site_district"
    # Bozordan chiqarish — joylashuv saqlanadi, bog'lanish yo'q
    r = (await legal.post(f"/api/v1/contracts/{ct['id']}/check", json=body(cid, requisites={**REQ, "site_id": None}))).json()
    assert r["ok"]
