"""T1c (2026-12-25): bozor shartnomasi — legal bozorni ochadi va tashkilotlarni biriktiradi, GPS tarkibi bilan bir marta tasdiqlaydi."""
import json

from sqlalchemy import select

from app.models import Contract, Customer, Notification, Site, SituationEvent
from tests.test_customer_links import tariffs  # noqa: F401

NOTE, C = "Shartnoma bo'yicha aniqlandi", "/api/v1/contracts/customers"
GF = {"type": "circle", "radius": 150}


async def _member(legal, sid, name, **kw):
    return await legal.post(f"{C}/market-member", json={"site_id": sid, "name": name, "note": NOTE, **kw})


async def test_market_flow(world, client_factory, sessionmaker):
    legal, gps = await client_factory("legal"), await client_factory("gps")
    a, own = world["districts"]["a"], world["customer"].id  # amaldagi shartnomali korxona — bozorning o'zi
    x = (await legal.post("/api/v1/customers", json={"name": "Shartnomasiz", "district_id": a})).json()["id"]
    assert (await legal.post(f"{C}/{x}/market", json={})).json()["error"]["code"] == "market_contract_required"
    assert (await gps.post(f"{C}/{own}/market", json={})).status_code == 403
    async with sessionmaker() as s:
        c = await s.get(Customer, own)
        c.lat, c.lng, was = 40.64, 72.24, c.location_status
        await s.commit()
    r = await legal.post(f"{C}/{own}/market", json={})
    assert r.status_code == 200 and r.json()["status"] == "pending", r.text
    sid = r.json()["id"]
    assert (await legal.post(f"{C}/{own}/market", json={})).json()["error"]["code"] == "already_in_site"
    # Tarkib: CRM'da bori va yangisi (shartnomasiz) — bozor tasdiqlanmaguncha tasdiqlanmaydi, navbatda alohida chiqmaydi
    assert (await legal.post(f"{C}/{x}/site", json={"site_id": sid, "note": NOTE})).status_code == 200
    r = await _member(legal, sid, "Yangi do'kon", stir="301000777")
    assert r.status_code == 201 and r.json()["location_status"] != "confirmed", r.text
    y = r.json()["id"]
    z = (await _member(legal, sid, "Boshqa joydagi")).json()["id"]
    assert (await _member(legal, sid, "Takror", stir="301000777")).status_code == 409
    assert (await legal.post(f"{C}/{own}/site", json={"site_id": None, "note": NOTE})).json()["error"]["code"] == "site_owner"
    q = (await gps.get("/api/v1/gps/locations")).json()
    assert q["markets_pending"] == 1 and not {own, x, y, z} & {i["customer"]["id"] for i in q["items"]}
    d = (await gps.get(f"/api/v1/sites/{sid}")).json()
    assert (d["status"], d["owner"]["id"], d["customers"]) == ("pending", own, 3) and d["owner"]["contract"]["number"]
    assert {m["id"]: m["contract"] for m in d["customers_list"]} == {x: None, y: None, z: None}
    # GPS: ro'yxat to'liq bo'lmasa, ikkinchi tasdiq yoki izoh bo'lmasa — saqlanmaydi
    url, body = f"/api/v1/sites/{sid}", {"district_id": a, "name": d["name"], "lat": 40.64, "lng": 72.24, "geofence": GF}
    err = lambda r: r.json()["error"]["code"]  # noqa: E731
    assert err(await gps.put(url, json={**body, "member_ids": [x, y], "members_ok": True})) == "site_members_changed"
    assert err(await gps.put(url, json={**body, "member_ids": [x, y, z]})) == "site_members_confirm"
    assert err(await gps.put(url, json={**body, "member_ids": [x, y], "exclude": [z], "members_ok": True})) == "site_exclude_note"
    assert err(await gps.put(url, json={**body, "lat": 40.65, "member_ids": [x, y, z], "members_ok": True})) == "comment_required"
    assert err(await gps.post(f"/api/v1/gps/locations/{own}/confirm", json={"lat": 40.6, "lng": 72.2, "geofence": GF})) == "site_owner_location"
    r = await gps.put(url, json={**body, "member_ids": [x, y], "exclude": [z], "members_ok": True, "comment": "Do'kon boshqa ko'chada"})
    assert r.status_code == 200 and r.json()["status"] == "confirmed", r.text
    async with sessionmaker() as s:
        for i in (own, x, y):
            c = await s.get(Customer, i)
            assert (c.location_status.value, c.location_source, c.lat, json.loads(c.geofence)) == ("confirmed", "site", 40.64, GF)
        assert (await s.get(Customer, z)).site_id is None and (await s.get(Customer, z)).location_status.value == "none"
        n = (await s.execute(select(Notification).where(Notification.kind == "site_confirmed"))).scalar_one()
        assert "1 ta tashkilot chiqarildi" in n.message
        assert (await s.execute(select(SituationEvent).where(SituationEvent.kind == "act_site_confirmed"))).scalar_one()
    assert (await gps.get("/api/v1/gps/locations")).json()["markets_pending"] == 0
    # Tasdiqdan keyin biriktirilgani darhol tasdiqlanadi, GPS'ga xabar; nomini o'zgartirish — tarkib so'ralmaydi
    r = await _member(legal, sid, "Kech qo'shilgan")
    assert r.json()["location_status"] == "confirmed"
    async with sessionmaker() as s:
        assert (await s.execute(select(Notification).where(Notification.kind == "site_member"))).scalars().first()
    assert (await gps.put(url, json={**body, "name": "Yangi nom"})).status_code == 200
    assert err(await legal.post(f"{C}/{own}/market/undo", json={"note": NOTE})) == "market_has_members"
    for i in (x, y, r.json()["id"]):
        await legal.post(f"{C}/{i}/site", json={"site_id": None, "note": NOTE})
    assert (await legal.post(f"{C}/{own}/market/undo", json={"note": NOTE})).status_code == 200
    async with sessionmaker() as s:
        c = await s.get(Customer, own)
        assert (c.site_id, c.location_status.value, c.location_source) == (None, "confirmed", "gps") and await s.get(Site, sid) is None
    assert was is not None


async def test_market_on_existing_point(world, client_factory, sessionmaker):
    """GPS avval chizgan bozorga boshqaruvi shartnomasi bog'lanadi — joylashuvi darhol tasdiqlangan."""
    legal, gps = await client_factory("legal"), await client_factory("gps")
    a, own = world["districts"]["a"], world["customer"].id
    sid = (await gps.post("/api/v1/sites", json={"district_id": a, "name": "Eski bozor", "lat": 40.6, "lng": 72.2, "geofence": GF})).json()["id"]
    r = await legal.post(f"{C}/{own}/market", json={"site_id": sid})
    assert r.json() == {"id": sid, "status": "confirmed"}, r.text
    async with sessionmaker() as s:
        assert (await s.get(Customer, own)).location_status.value == "confirmed"


async def test_scenario(world, client_factory, sessionmaker):
    from app.scenarios import market_contract as sc
    from app.models import User
    async with sessionmaker() as s:
        u = (await s.execute(select(User).where(User.role == "gps").limit(1))).scalar_one()
        u.username = "csw.gps"
        await s.commit()
        assert "tasdiq kutmoqda" in "".join(await sc.apply(s))
        assert "tegilmadi" in "".join(await sc.apply(s))
        site = (await s.execute(select(Site))).scalar_one()
        site.status = "confirmed"
        await s.commit()
        await sc.apply(s, reset=True)
        assert (site.status, len((await s.execute(select(Customer).where(Customer.site_id == site.id))).scalars().all())) == ("pending", 5)
        assert len((await s.execute(select(Contract).where(Contract.number.like("TS-BZ-%")))).scalars().all()) == 3
