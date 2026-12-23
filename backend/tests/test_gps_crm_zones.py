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


YUR, BANK = 60, 62  # SmartGPS'dagi mavjud (qo'lda yaratilgan) guruhlar
STYLE_YUR = {"f": 0x10, "c": 0x887744AA, "tc": 0xFF112233, "ts": 14, "min": 1, "max": 18, "path": "library/yur.png", "libId": "5"}
STYLE_BANK = {"f": 0x10, "c": 0x885500FF, "tc": 0xFF000000, "ts": 12, "min": 0, "max": 19, "path": "library/bank.png", "libId": "7"}


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    sq = [{"x": 72.20, "y": 40.60, "r": 0}, {"x": 72.21, "y": 40.60, "r": 0}, {"x": 72.21, "y": 40.61, "r": 0}]
    # Qo'lda chizilgan yuridik — CRM'dagi korxona bilan bir xil nomli (o'zlashtirilmasligi kerak)
    mock_server.STATE["zones"][61] = {"id": 61, "n": "\"Asaka Avto\" MChJ", "d": "", "t": 2, "w": 2, **STYLE_YUR, "p": sq}
    mock_server.STATE["zones"][63] = {"id": 63, "n": "Namuna bank", "d": "", "t": 2, "w": 2, **STYLE_BANK, "p": sq}
    mock_server.STATE["zgroups"][YUR] = {"id": YUR, "n": "TEST TUMAN YURIDIK TASHKILOTLAR", "d": "qo'lda", "f": 0, "zns": [61]}
    mock_server.STATE["zgroups"][BANK] = {"id": BANK, "n": "TEST TUMAN BANKLAR", "d": "", "f": 0, "zns": [63]}
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


async def _source(admin, district_id, sessionmaker=None) -> int:
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": district_id})
    sid = r.json()["id"]
    r = await admin.put(f"/api/v1/dispatch/sources/{sid}/token", params={"slot": "write"}, json={"token": mock_server.MOCK_WRITE_TOKEN})
    assert r.status_code == 200 and r.json()["token_status"] == "pending"
    if sessionmaker is not None:  # token tekshiruvi → guruhlar ro'yxati → admin umumiy guruhni tanlaydi
        await writer.tick(sessionmaker, transport=T)
        await writer.tick(sessionmaker, transport=T)
        assert {g["id"] for g in (await _write_info(admin, sid))["groups"]} >= {YUR, BANK}
        r = await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"default_group_id": YUR})
        assert r.status_code == 200, r.text
    return sid


async def _write_info(admin, sid) -> dict:
    return next(s for s in (await admin.get("/api/v1/dispatch/sources")).json()["sources"] if s["id"] == sid)["write"]


async def _confirm(client, cid, radius=50, **kw):
    return await client.post(f"/api/v1/gps/locations/{cid}/confirm",
                             json={"lat": 40.6415, "lng": 72.2390, "geofence": {"type": "circle", "radius": radius}, **kw})


async def _row(sessionmaker, cid) -> CustomerZone | None:
    async with sessionmaker() as db:
        return (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == cid))).scalar_one_or_none()


def _group(gid) -> dict:
    return mock_server.STATE["zgroups"][gid]


async def test_write_token_create_update_drift_delete(world, client_factory, sessionmaker):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    cid = world["customer"].id
    sid = await _source(admin, world["districts"]["a"], sessionmaker)
    w = await _write_info(admin, sid)
    assert (w["status"], w["resource_id"], w["resources"]) == ("ok", mock_server.RID, [{"id": mock_server.RID, "name": "Test resurs"}])
    assert "token" not in str(w).lower() or mock_server.MOCK_WRITE_TOKEN not in str(w)

    # Dispetcher tasdiqlaydi («SmartGPS'ga kiritilsin» — sukut) → navbat → worker yozadi: oddiy yuridikdek, mavjud guruhga
    r = await _confirm(gps, cid)
    assert r.status_code == 200 and r.json()["smartgps"] == "pending"
    assert (await writer.tick(sessionmaker, transport=T))["written"] == 1
    row = await _row(sessionmaker, cid)
    assert row.state == "ok" and row.ext_resource_id == mock_server.RID and row.source_id == sid
    z = mock_server.STATE["zones"][row.ext_zone_id]
    assert z["n"] == "\"Asaka Avto\" MChJ" and z["d"] == "" and z["t"] == 3 and z["p"][0]["r"] == 50 and z["w"] == 50 and z["ar"] > 0
    assert {k: z[k] for k in STYLE_YUR} == STYLE_YUR  # ko'rinish — guruhdagi qo'lda chizilgan geozonadan
    assert row.ext_zone_id != 61 and mock_server.STATE["zones"][61]["t"] == 2  # bir xil nomli qo'lda chizilgani — tegilmagan
    assert row.ext_zone_id in _group(YUR)["zns"] and _group(YUR)["d"] == "qo'lda" and _group(YUR)["n"] == "TEST TUMAN YURIDIK TASHKILOTLAR"
    assert not any(g["n"] == "CRM yuridiklar" for g in mock_server.STATE["zgroups"].values())  # CRM guruh yaratmaydi

    # Joylashuv o'zgardi → o'sha geozona yangilanadi (yangisi yaratilmaydi)
    n_zones = len(mock_server.STATE["zones"])
    assert (await _confirm(gps, cid, radius=80)).json()["smartgps"] == "pending"
    await writer.tick(sessionmaker, transport=T)
    row2 = await _row(sessionmaker, cid)
    assert row2.state == "ok" and row2.ext_zone_id == row.ext_zone_id and len(mock_server.STATE["zones"]) == n_zones
    assert mock_server.STATE["zones"][row.ext_zone_id]["p"][0]["r"] == 80 and mock_server.STATE["zones"][row.ext_zone_id]["w"] == 80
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
    assert row.ext_zone_id not in mock_server.STATE["zones"] and row.ext_zone_id not in _group(YUR)["zns"]
    assert 61 in mock_server.STATE["zones"] and _group(YUR)["zns"] == [61]


async def test_error_after_five_attempts_and_rights(world, client_factory, sessionmaker):
    admin, gps, mgr = await client_factory("admin"), await client_factory("gps"), await client_factory("manager")
    cid = world["customer"].id
    # Yozish tokeni yo'q — navbatda kutadi, SmartGPS'ga hech narsa ketmaydi
    assert (await _confirm(gps, cid)).json()["smartgps"] == "pending"
    zl = (await gps.get("/api/v1/gps/zones")).json()
    assert zl["ready"][str(world["districts"]["a"])] is False
    await writer.tick(sessionmaker, transport=T)
    assert (await _row(sessionmaker, cid)).state == "pending"

    await _source(admin, world["districts"]["a"], sessionmaker)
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
    await _source(admin, world["districts"]["a"], sessionmaker)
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
    await _source(admin, world["districts"]["a"], sessionmaker)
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


async def test_type_groups_and_old_payload_upgrade(world, client_factory, sessionmaker):
    """Korxona turi → mavjud guruh (bank → «BANKLAR», ko'rinishi o'sha guruhdan); admin guruhlarni o'zgartirsa geozona ko'chadi;
    eski versiyadagi yozuv (nomida STIR, CRM guruhida) bir marta yangidan yoziladi va eski guruhdan olinadi."""
    import json
    from app.models import Customer
    admin, gps = await client_factory("admin"), await client_factory("gps")
    cid = world["customer"].id
    async with sessionmaker() as db:
        (await db.get(Customer, cid)).oked = "64190"  # bank
        await db.commit()
    # Guruh tanlanmaguncha yozilmaydi (tayyor emas)
    sid = await _source(admin, world["districts"]["a"])
    await writer.tick(sessionmaker, transport=T)
    await writer.tick(sessionmaker, transport=T)
    assert (await _confirm(gps, cid)).json()["smartgps"] == "pending"
    assert (await writer.tick(sessionmaker, transport=T))["written"] == 0
    assert (await gps.get("/api/v1/gps/zones")).json()["ready"][str(world["districts"]["a"])] is False
    ov = (await admin.get("/api/v1/dispatch/sources")).json()
    bank = next(t["id"] for t in ov["btypes"] if t["name"].startswith("Bank"))
    r = await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"default_group_id": 999})
    assert r.status_code == 422 and r.json()["error"]["code"] == "gps_bad_group"
    assert (await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"default_group_id": YUR})).status_code == 200
    await writer.tick(sessionmaker, transport=T)
    row = await _row(sessionmaker, cid)
    assert row.state == "ok" and row.ext_zone_id in _group(YUR)["zns"]
    # Admin bank turini «BANKLAR» guruhiga moslaydi → geozona ko'chadi, ko'rinishi bank guruhidan
    assert (await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"type_groups": {str(bank): BANK}})).status_code == 200
    assert (await _row(sessionmaker, cid)).state == "pending"
    await writer.tick(sessionmaker, transport=T)
    z = mock_server.STATE["zones"][row.ext_zone_id]
    assert row.ext_zone_id in _group(BANK)["zns"] and row.ext_zone_id not in _group(YUR)["zns"]
    assert {k: z[k] for k in STYLE_BANK} == STYLE_BANK
    # Eski versiyadagi yozuv: CRM guruhida, nomida STIR — bir marta yangidan yoziladi
    mock_server.STATE["zgroups"][70] = {"id": 70, "n": "CRM-Yuridiklar", "d": "CSW CRM", "f": 0, "zns": [row.ext_zone_id]}
    _group(BANK)["zns"] = [63]
    mock_server.STATE["zones"][row.ext_zone_id]["n"] = "\"Asaka Avto\" MChJ · 305123456"
    async with sessionmaker() as db:
        r_ = await db.get(CustomerZone, row.id)
        old = json.loads(r_.payload)
        old.pop("v"), old.pop("bt")
        r_.payload = json.dumps({**old, "n": "\"Asaka Avto\" MChJ · 305123456", "d": "CSW CRM · shartnoma SH-2026/0001"})
        await db.commit()
    await writer.tick(sessionmaker, transport=T)
    row2 = await _row(sessionmaker, cid)
    z = mock_server.STATE["zones"][row.ext_zone_id]
    assert row2.state == "ok" and row2.ext_zone_id == row.ext_zone_id and json.loads(row2.payload)["v"] == 2
    assert z["n"] == "\"Asaka Avto\" MChJ" and z["d"] == "" and _group(70)["zns"] == [] and row.ext_zone_id in _group(BANK)["zns"]


async def test_write_info_without_resource(world, client_factory, sessionmaker):
    """Yozish tokeni ulangan, resurs tanlanmagan (guruhlar o'qilmagan) — ro'yxatlar None emas: None admin sahifasini qulatgan edi."""
    from app.scenarios import write_no_resource as wr
    admin = await client_factory("admin")
    async with sessionmaker() as db:
        await wr.apply(db)
        await wr.apply(db)
    rows = [s for s in (await admin.get("/api/v1/dispatch/sources")).json()["sources"] if s["account"] == wr.ACCOUNT]
    assert len(rows) == 1
    w = rows[0]["write"]
    assert w["status"] == "ok" and w["resource_id"] is None and w["groups"] == [] and len(w["resources"]) == 2
    sid = await _source(admin, world["districts"]["a"])  # token hali tekshirilmagan
    assert (await _write_info(admin, sid))["groups"] == []
