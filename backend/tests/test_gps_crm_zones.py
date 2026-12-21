"""Joylashuv → SmartGPS (2026-12-21): yozish tokeni, shartnoma geozonasi navbati, worker yozuvi, drift, xato, o'chirish, ruxsatlar.
Faqat sun'iy ma'lumot (app/gps/mock_server.py)."""
import copy
from datetime import date, timedelta

import pytest
from httpx import ASGITransport
from sqlalchemy import select, update

from app.gps import mock_server, writer
from app.gps.client import GpsForbidden, WialonClient
from app.models import Contract, CustomerZone, GpsAlert, GpsSource, SituationEvent

SERVER = "http://mock.gps.test"
T = ASGITransport(app=mock_server.app)
CIRCLE = {"type": "circle", "radius": 50}


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


async def _source(admin, district_id) -> int:
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": district_id})
    sid = r.json()["id"]
    r = await admin.put(f"/api/v1/dispatch/sources/{sid}/token", params={"slot": "write"}, json={"token": mock_server.MOCK_WRITE_TOKEN})
    assert r.status_code == 200 and r.json()["token_status"] == "pending"
    return sid


async def _write_info(admin, sid) -> dict:
    return next(s for s in (await admin.get("/api/v1/dispatch/sources")).json()["sources"] if s["id"] == sid)["write"]


async def _confirm(client, cid, radius=50, **kw):
    return await client.post(f"/api/v1/gps/locations/{cid}/confirm",
                             json={"lat": 40.6415, "lng": 72.2390, "geofence": {"type": "circle", "radius": radius}, **kw})


async def _row(sessionmaker, cid) -> CustomerZone | None:
    async with sessionmaker() as db:
        return (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == cid))).scalar_one_or_none()


def _crm_group() -> dict | None:
    return next((g for g in mock_server.STATE["zgroups"].values() if g["n"] == "CRM yuridiklar"), None)


async def test_write_token_create_update_drift_delete(world, client_factory, sessionmaker):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    cid = world["customer"].id
    sid = await _source(admin, world["districts"]["a"])
    await writer.tick(sessionmaker, transport=T)
    w = await _write_info(admin, sid)
    assert (w["status"], w["resource_id"], w["resources"]) == ("ok", mock_server.RID, [{"id": mock_server.RID, "name": "Test resurs"}])
    assert "token" not in str(w).lower() or mock_server.MOCK_WRITE_TOKEN not in str(w)

    # Dispetcher tasdiqlaydi («SmartGPS'ga kiritilsin» — sukut) → navbat → worker yozadi, guruh yaratiladi
    r = await _confirm(gps, cid)
    assert r.status_code == 200 and r.json()["smartgps"] == "pending"
    assert (await writer.tick(sessionmaker, transport=T))["written"] == 1
    row = await _row(sessionmaker, cid)
    assert row.state == "ok" and row.ext_resource_id == mock_server.RID and row.source_id == sid
    z = mock_server.STATE["zones"][row.ext_zone_id]
    assert z["n"] == "\"Asaka Avto\" MChJ · 305123456" and z["t"] == 3 and z["p"][0]["r"] == 50 and "SH-2026/0001" in z["d"]
    assert row.ext_zone_id in _crm_group()["zns"]

    # Joylashuv o'zgardi → o'sha geozona yangilanadi (yangisi yaratilmaydi)
    n_zones = len(mock_server.STATE["zones"])
    assert (await _confirm(gps, cid, radius=80)).json()["smartgps"] == "pending"
    await writer.tick(sessionmaker, transport=T)
    row2 = await _row(sessionmaker, cid)
    assert row2.state == "ok" and row2.ext_zone_id == row.ext_zone_id and len(mock_server.STATE["zones"]) == n_zones
    assert mock_server.STATE["zones"][row.ext_zone_id]["p"][0]["r"] == 80
    # O'zgarishsiz qayta tasdiq — navbatga tushmaydi
    assert (await _confirm(gps, cid, radius=80)).json()["smartgps"] == "ok"

    # SmartGPS'da qo'lda o'zgartirildi → soatlik tekshiruv: drift, ogohlantirish (manager — gps_alerts, admin — Vaziyat)
    mock_server.STATE["zones"][row.ext_zone_id]["p"][0]["r"] = 99
    async with sessionmaker() as db:
        await db.execute(update(CustomerZone).values(checked_at=None))
        await db.commit()
    assert (await writer.tick(sessionmaker, transport=T, check_drift=True))["drift"] == 1
    assert (await _row(sessionmaker, cid)).state == "drift"
    async with sessionmaker() as db:
        al = list((await db.execute(select(GpsAlert).where(GpsAlert.kind == "zone_drift"))).scalars())
        ev = list((await db.execute(select(SituationEvent).where(SituationEvent.kind == "smartgps_zone"))).scalars())
    assert len(al) == 1 and al[0].ended_at is None and al[0].district_id == world["districts"]["a"] and len(ev) == 1
    # Manager «Ogohlantirishlar»da ko'radi: obyekt — geozona nomi
    mgr = await client_factory("manager")
    items = (await mgr.get("/api/v1/gps/alerts", params={"day": al[0].day.isoformat(), "district_id": world["districts"]["a"]})).json()["items"]
    assert any(x["kind"] == "zone_drift" and x["places"] == [row.name] for x in items)
    # CRM o'zgarmaydi; «Qayta yuborish» — CRM'dagisi qayta yoziladi, ogohlantirish yopiladi
    zl = (await gps.get("/api/v1/gps/zones")).json()
    item = next(x for x in zl["items"] if x["customer_id"] == cid)
    assert item["state"] == "drift" and zl["can_write"] is True
    assert (await gps.post(f"/api/v1/gps/zones/{item['id']}/retry")).status_code == 200
    await writer.tick(sessionmaker, transport=T)
    assert (await _row(sessionmaker, cid)).state == "ok" and mock_server.STATE["zones"][row.ext_zone_id]["p"][0]["r"] == 80
    async with sessionmaker() as db:
        assert (await db.get(GpsAlert, al[0].id)).ended_at is not None

    # Shartnoma tugadi → «O'chirish kerak»; izoh ≥15, keyin worker o'chiradi (guruhdan ham)
    async with sessionmaker() as db:
        await db.execute(update(Contract).values(valid_to=date.today() - timedelta(days=1)))
        await db.commit()
    item = next(x for x in (await gps.get("/api/v1/gps/zones")).json()["items"] if x["customer_id"] == cid)
    assert item["need_delete"] is True
    r = await gps.post(f"/api/v1/gps/zones/{item['id']}/delete", json={"note": "qisqa"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "zone_delete_note"
    r = await gps.post(f"/api/v1/gps/zones/{item['id']}/delete", json={"note": "Shartnoma muddati tugadi, uzaytirilmadi"})
    assert r.status_code == 200 and r.json()["state"] == "pending"
    await writer.tick(sessionmaker, transport=T)
    assert (await _row(sessionmaker, cid)).state == "deleted"
    assert row.ext_zone_id not in mock_server.STATE["zones"] and row.ext_zone_id not in _crm_group()["zns"]


async def test_error_after_five_attempts_and_rights(world, client_factory, sessionmaker):
    admin, gps, mgr = await client_factory("admin"), await client_factory("gps"), await client_factory("manager")
    cid = world["customer"].id
    # Yozish tokeni yo'q — navbatda kutadi, SmartGPS'ga hech narsa ketmaydi
    assert (await _confirm(gps, cid)).json()["smartgps"] == "pending"
    zl = (await gps.get("/api/v1/gps/zones")).json()
    assert zl["ready"][str(world["districts"]["a"])] is False
    await writer.tick(sessionmaker, transport=T)
    assert (await _row(sessionmaker, cid)).state == "pending"

    await _source(admin, world["districts"]["a"])
    mock_server.STATE["write_fail"] = 5  # SmartGPS yozuvni rad etadi (token tekshiruvi o'tadi)
    for _ in range(5):
        async with sessionmaker() as db:
            await db.execute(update(CustomerZone).values(next_try_at=None))
            await db.commit()
        await writer.tick(sessionmaker, transport=T)
    row = await _row(sessionmaker, cid)
    assert row.state == "error" and row.attempts == 5 and "xato 5" in row.last_error
    async with sessionmaker() as db:
        assert len(list((await db.execute(select(GpsAlert).where(GpsAlert.kind == "zone_error"))).scalars())) == 1

    # Manager yubora olmaydi, qayta yuborish ham — faqat GPS xodimi / admin
    assert (await mgr.post(f"/api/v1/gps/zones/{row.id}/retry")).status_code == 403
    del mock_server.STATE["write_fail"]
    assert (await gps.post(f"/api/v1/gps/zones/{row.id}/retry")).status_code == 200
    await writer.tick(sessionmaker, transport=T)
    assert (await _row(sessionmaker, cid)).state == "ok"


async def test_manager_confirm_not_sent_then_sent_from_unsent(world, client_factory, sessionmaker):
    admin, gps, mgr = await client_factory("admin"), await client_factory("gps"), await client_factory("manager")
    cid = world["customer"].id
    await _source(admin, world["districts"]["a"])
    await writer.tick(sessionmaker, transport=T)
    assert (await _confirm(mgr, cid)).json()["smartgps"] is None  # manager — yozilmaydi
    assert (await _confirm(gps, cid, radius=60, smartgps=False)).json()["smartgps"] is None  # belgisiz — yozilmaydi
    assert await _row(sessionmaker, cid) is None
    zl = (await gps.get("/api/v1/gps/zones")).json()
    assert [x["customer_id"] for x in zl["unsent"]] == [cid]
    assert (await mgr.post("/api/v1/gps/zones/send", json={"customer_ids": [cid]})).status_code == 403
    r = await gps.post("/api/v1/gps/zones/send", json={"customer_ids": [cid]})
    assert r.status_code == 200 and r.json()["queued"] == 1
    await writer.tick(sessionmaker, transport=T)
    assert (await _row(sessionmaker, cid)).state == "ok"
    assert (await gps.get("/api/v1/gps/zones")).json()["unsent"] == []
    # Geozonasi bor korxona — manager o'zgartirsa ham SmartGPS'dagi yangilanadi
    assert (await _confirm(mgr, cid, radius=70)).json()["smartgps"] == "pending"


async def test_write_test_and_token_rules(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    sid = await _source(admin, world["districts"]["a"])
    assert (await admin.post(f"/api/v1/dispatch/sources/{sid}/write-test")).status_code == 422  # hali tekshirilmagan
    await writer.tick(sessionmaker, transport=T)
    n = len(mock_server.STATE["zones"])
    assert (await admin.post(f"/api/v1/dispatch/sources/{sid}/write-test")).status_code == 200
    await writer.tick(sessionmaker, transport=T)
    w = await _write_info(admin, sid)
    assert w["test"]["ok"] is True and not w["test_requested"] and len(mock_server.STATE["zones"]) == n
    assert {"resource/update_zone"} <= set(mock_server.STATE["calls"])

    # Ortiqcha huquqli (0x800+) token rad etiladi
    big = "c3" * 36
    mock_server.STATE["tokens"][big] = {"user": mock_server.MOCK_USER, "at": 0xFF00}
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", params={"slot": "write"}, json={"token": big})
    await writer.tick(sessionmaker, transport=T)
    assert (await _write_info(admin, sid))["status"] == "invalid"
    # Yozish tokeni o'qish tokenlariga ta'sir qilmaydi; tokenli ulanish o'chirilmaydi
    async with sessionmaker() as db:
        src = await db.get(GpsSource, sid)
        assert src.token_status == "none" and src.alert_state == "ok"
    assert (await admin.delete(f"/api/v1/dispatch/sources/{sid}")).status_code == 409
    # Yozish tokeni uchun «Ulash» havolasi 0x700 so'raydi, oddiysi — 0x300
    url = (await admin.get(f"/api/v1/dispatch/sources/{sid}/connect-url",
                           params={"redirect": f"https://test/admin/gps-callback/{sid}/write"})).json()["url"]
    assert "access_type=0x700" in url
    url = (await admin.get(f"/api/v1/dispatch/sources/{sid}/connect-url",
                           params={"redirect": f"https://test/admin/gps-callback/{sid}"})).json()["url"]
    assert "access_type=0x300" in url


async def test_clients_refuse_unlisted_commands():
    async with WialonClient(SERVER, transport=T) as c:  # o'qish klienti geozonani o'zgartira olmaydi
        with pytest.raises(GpsForbidden):
            await c.call("resource/update_zone", {})
    async with writer.WialonWriter(SERVER, transport=T) as c:  # yozuvchi faqat geozona buyruqlarini yuboradi
        with pytest.raises(GpsForbidden):
            await c.call("item/delete_item", {})
        with pytest.raises(GpsForbidden):
            await c.call("unit/update_name", {})
    assert writer.write_ok(0x700) and not writer.write_ok(0x300) and not writer.write_ok(0xF00) and not writer.write_ok(-1)


async def test_polygon_zone_and_retry_pending_with_error(world, client_factory, sessionmaker):
    """2026-12-21 (prod): poligon nuqtalari r'siz yuborilgan — Wialon xato 4. Endi {x, y, r: 0}; navbatdagi eski payload ham
    to'g'rilanib yuboriladi; xato bilan qayta urinish kutayotgan geozona «Qayta yuborish» bilan darhol yangidan tuziladi."""
    import json
    admin, gps = await client_factory("admin"), await client_factory("gps")
    cid = world["customer"].id
    await _source(admin, world["districts"]["a"])
    await writer.tick(sessionmaker, transport=T)
    poly = {"type": "polygon", "points": [[40.6410, 72.2385], [40.6420, 72.2385], [40.6420, 72.2395], [40.6410, 72.2395]]}
    r = await gps.post(f"/api/v1/gps/locations/{cid}/confirm", json={"lat": 40.6415, "lng": 72.2390, "geofence": poly})
    assert r.json()["smartgps"] == "pending"
    # Eski (tuzatishdan oldingi) payload: nuqtalarda r yo'q — worker baribir to'g'ri yuboradi
    async with sessionmaker() as db:
        row = (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == cid))).scalar_one()
        data = json.loads(row.payload)
        data["p"] = [{"x": q["x"], "y": q["y"]} for q in data["p"]]
        row.payload = json.dumps(data)
        await db.commit()
    assert (await writer.tick(sessionmaker, transport=T))["written"] == 1
    row = await _row(sessionmaker, cid)
    z = mock_server.STATE["zones"][row.ext_zone_id]
    assert row.state == "ok" and z["t"] == 2 and len(z["p"]) == 4 and all(q["r"] == 0 for q in z["p"])
    # Xato bilan qayta urinish kutayotgan geozona: «Qayta yuborish» ruxsat, urinishlar 0 dan
    async with sessionmaker() as db:
        await db.execute(update(CustomerZone).values(state="pending", attempts=2, last_error="resource/update_zone: xato 4",
                                                     next_try_at=None))
        await db.commit()
    item = next(x for x in (await gps.get("/api/v1/gps/zones")).json()["items"] if x["customer_id"] == cid)
    assert (await gps.post(f"/api/v1/gps/zones/{item['id']}/retry")).status_code == 200
    row = await _row(sessionmaker, cid)
    assert (row.state, row.attempts, row.last_error) == ("pending", 0, None)
    assert all(q["r"] == 0 for q in json.loads(row.payload)["p"])
