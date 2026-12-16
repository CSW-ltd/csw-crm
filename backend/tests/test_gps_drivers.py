"""Haydovchilar kartasi: majburiy hujjatlar, bitta haydovchi ↔ bitta texnika, arxiv, grafikka tayyor biriktirish. Sun'iy ma'lumot."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import DriverEvent, DriverFile, DriverProfile, Mahalla, User, Vehicle
from app.services import schedule
from tests.conftest import PASSWORD

URL = "/api/v1/gps/drivers"
PDF = b"%PDF-1.4\n" + b"0" * 64


@pytest.fixture
async def mahallas(world, sessionmaker):
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        ms = [Mahalla(district_id=a, name="Test MFY-1", name_key="t1"), Mahalla(district_id=a, name="Test MFY-2", name_key="t2"),
              Mahalla(district_id=b, name="Boshqa MFY", name_key="b1")]
        db.add_all(ms)
        await db.commit()
        return [m.id for m in ms]


async def _file(c, kind, data=PDF, name="hujjat.pdf"):
    r = await c.post(f"{URL}/files", data={"kind": kind}, files={"file": (name, data, "application/pdf")})
    return r.json()["id"] if r.status_code == 201 else r


async def _docs(c, *kinds):
    return {k: await _file(c, k) for k in (kinds or ("license", "vehicle_doc", "hire_order", "application"))}


def _body(**kw):
    t = schedule.today()
    return {"last_name": "Namunaev", "first_name": "Sinov", "middle_name": "Testovich", "phone": "90 000 00 01", "license_no": "aa 0000001",
            "license_categories": ["C", "B"], "license_issued_on": str(t - timedelta(days=900)), "license_expires_on": str(t + timedelta(days=900)),
            "vehicle_id": None, "mahalla_ids": [], "files": {}} | kw


def code(r):
    return r.json()["error"]["code"]


async def test_create_rules(world, client_factory, sessionmaker, mahallas):
    gps, admin, manager = await client_factory("gps"), await client_factory("admin"), await client_factory("manager")
    v1, v2, vb = (world["vehicles"][k] for k in ("v1", "v2", "vb"))
    m1, m2, mb = mahallas
    # fayl: faqat PDF (mazmuni bo'yicha)
    assert code(await _file(gps, "license", b"\x89PNG....")) == "driver_file_pdf"
    assert code(await _file(gps, "passport")) == "bad_kind"
    assert (await manager.post(f"{URL}/files", data={"kind": "license"}, files={"file": ("a.pdf", PDF)})).status_code == 403
    docs = await _docs(gps)
    ok = _body(vehicle_id=v1, mahalla_ids=[m1, m2], files=docs)
    for patch, err in (({"vehicle_id": None}, "driver_vehicle_required"), ({"vehicle_id": vb}, "bad_vehicle"), ({"mahalla_ids": [mb]}, "bad_mahalla"),
                       ({"phone": "12-34-56-78"}, "driver_phone"), ({"license_no": "ABCDEF"}, "driver_license_no"),
                       ({"license_categories": ["Z"]}, "driver_license_cat"), ({"license_expires_on": "2001-01-01"}, "driver_license_dates"),
                       ({"files": {**docs, "license": docs["hire_order"]}}, "driver_file_lost")):
        r = await gps.post(URL, json=ok | patch)
        assert r.status_code == 422 and code(r) == err, (patch, r.text)
    for k in docs:  # to'rtalasi ham majburiy
        r = await gps.post(URL, json=ok | {"files": {x: i for x, i in docs.items() if x != k}})
        assert code(r) == "driver_docs_required", k
    assert (await admin.post(URL, params={"district_id": world["districts"]["a"]}, json=ok)).status_code == 403
    assert (await gps.post(URL, params={"district_id": world["districts"]["b"]}, json=ok)).status_code == 403
    async with sessionmaker() as db:  # rad etilganlar iz qoldirmaydi
        assert not (await db.execute(select(DriverProfile))).scalars().all()

    r = await gps.post(URL, json=ok)
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["full_name"], d["license_no"], d["license_categories"], d["vehicle"]["id"]) == ("Namunaev Sinov Testovich", "AA0000001", ["B", "C"], v1)
    assert [m["id"] for m in d["mahallas"]] == [m1, m2] and d["missing"] == [] and d["is_active"] and not d["has_login"] and d["license_state"] == "ok"
    # login ochilmagan: hech qanday parol bilan kirib bo'lmaydi; admin parol bergach — kiradi
    anon = await client_factory()
    for p in ("!", PASSWORD):
        assert (await anon.post("/api/v1/auth/login", json={"username": d["username"], "password": p})).status_code == 401
    assert (await admin.post(f"/api/v1/admin/users/{d['id']}/reset-password", json={"password": "Yangi123!x"})).status_code == 200
    assert (await anon.post("/api/v1/auth/login", json={"username": d["username"], "password": "Yangi123!x"})).status_code == 200

    # bitta texnika — bitta haydovchi; guvohnoma takrorlanmaydi; mahalla — bir nechta haydovchida mumkin
    docs2 = await _docs(gps)
    two = _body(first_name="Ikkinchi", license_no="AA 0000002", vehicle_id=v1, mahalla_ids=[m1], files=docs2)
    r = await gps.post(URL, json=two)
    assert r.status_code == 409 and code(r) == "vehicle_has_driver"
    r = await gps.post(URL, json=two | {"vehicle_id": v2, "license_no": "AA-0000001"})
    assert r.status_code == 409 and code(r) == "driver_license_taken"
    assert (await gps.post(URL, json=two | {"vehicle_id": v2})).status_code == 201
    o = (await gps.get(f"{URL}/options")).json()
    assert {x["id"]: x["driver"] for x in o["vehicles"]}[v1] == "Namunaev Sinov Testovich" and [x["drivers"] for x in o["mahallas"]] == [2, 1]
    # fayl: ko'rish faqat doirada, boshqa rolga yopiq
    f = d["files"]["license"]["id"]
    r = await gps.get(f"{URL}/files/{f}")
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"
    assert (await manager.get(f"{URL}/files/{f}")).status_code == 403
    async with sessionmaker() as db:
        (await db.execute(select(User).where(User.id == d["id"]))).scalar_one().district_id = world["districts"]["b"]
        await db.commit()
    assert (await gps.get(f"{URL}/files/{f}")).status_code == 403 and (await gps.get(f"{URL}/{d['id']}")).status_code == 403


async def test_update_archive_and_schedule(world, client_factory, sessionmaker, mahallas):
    gps, admin = await client_factory("gps"), await client_factory("admin")
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    m1, m2, _ = mahallas
    body = _body(vehicle_id=v1, mahalla_ids=[m1], files=await _docs(gps))
    d = (await gps.post(URL, json=body)).json()
    me, edit = f"{URL}/{d['id']}", body | {"files": {}}
    # o'zgarishsiz saqlash — hujjatlar qayta so'ralmaydi, tarixga yozilmaydi
    assert len((await gps.put(me, json=edit)).json()["events"]) == 1
    # texnika almashsa — yangi biriktirish hujjati
    r = await gps.put(me, json=edit | {"vehicle_id": v2})
    assert code(r) == "driver_docs_required"
    r = await gps.put(me, json=edit | {"vehicle_id": v2, "mahalla_ids": [m2], "files": await _docs(gps, "vehicle_doc")})
    assert r.status_code == 200 and r.json()["vehicle"]["id"] == v2 and r.json()["missing"] == []
    assert "60 101 AB →" in r.json()["events"][0]["summary"] and "+ Test MFY-2; − Test MFY-1" in r.json()["events"][0]["summary"]
    async with sessionmaker() as db:  # eski hujjat saqlanadi
        assert len((await db.execute(select(DriverFile).where(DriverFile.kind == "vehicle_doc", DriverFile.user_id == d["id"]))).scalars().all()) == 2
    # guvohnoma muddati
    soon = str(schedule.today() + timedelta(days=30))
    assert (await gps.put(me, json=edit | {"vehicle_id": v2, "license_expires_on": soon})).json()["license_state"] == "soon"

    # grafik: doimiy biriktirish tayyor keladi
    g = (await gps.get("/api/v1/gps/schedule")).json()
    assert g["defaults"] == {str(v2): {"driver_id": d["id"], "mahalla_ids": [m1]}}
    day = schedule.today().isoformat()
    row = {"vehicle_id": v2, "driver_id": d["id"], "service": "individual", "mahalla_ids": [m1]}
    assert (await gps.put("/api/v1/gps/schedule", params={"day": day}, json={"rows": [row]})).status_code == 200

    # arxiv: sabab majburiy, texnika bo'shaydi, login yopiladi, o'tgan grafik saqlanadi
    assert code(await gps.post(f"{me}/archive", json={"reason": "ketdi"})) == "driver_archive_reason"
    a = (await gps.post(f"{me}/archive", json={"reason": "O'z xohishi bilan ishdan ketdi"})).json()
    assert (a["is_active"], a["vehicle"], len(a["files"])) == (False, None, 4)
    assert code(await gps.put(me, json=edit)) == "driver_archived"
    g = (await gps.get("/api/v1/gps/schedule")).json()
    assert g["defaults"] == {} and d["id"] in [x["id"] for x in g["drivers"]]
    r = await gps.put("/api/v1/gps/schedule", params={"day": day}, json={"rows": [row | {"mahalla_ids": [m2]}], "reason": "Mahalla noto'g'ri edi"})
    assert r.status_code == 200, r.text
    b = (await gps.post(f"{me}/restore")).json()
    assert b["is_active"] and b["vehicle"] is None

    # «Xodimlar»da bloklansa — texnika bo'shaydi, GPS xodimi ocholmaydi
    await gps.put(me, json=edit | {"vehicle_id": v2})  # hujjati bor texnikaga qaytdi
    assert (await admin.patch(f"/api/v1/admin/users/{d['id']}", json={"is_active": False})).status_code == 200
    assert (await gps.get(me)).json()["vehicle"] is None and (await gps.post(f"{me}/restore")).status_code == 403


async def test_old_driver_and_moved_vehicle(world, client_factory, sessionmaker):
    """Avval ochilgan haydovchi kartasiz ham ro'yxatda; tahrirda hujjatlar so'raladi. Mashina boshqa tumanga o'tsa bo'shaydi."""
    gps = await client_factory("gps")
    lst = (await gps.get(URL)).json()
    old = lst[0]
    assert not old["has_card"] and old["missing"] == ["license", "hire_order", "application"] and old["has_login"]
    r = await gps.put(f"{URL}/{old['id']}", json=_body(files=await _docs(gps, "license", "hire_order")))
    assert code(r) == "driver_docs_required"
    assert code(await gps.post(f"{URL}/{old['id']}/archive", json={"reason": "Ishdan bo'shagan xodim"})) == "driver_no_card"
    v1 = world["vehicles"]["v1"]
    r = await gps.put(f"{URL}/{old['id']}", json=_body(vehicle_id=v1, files=await _docs(gps)))
    assert r.status_code == 200 and r.json()["has_card"], r.text
    async with sessionmaker() as db:
        (await db.get(Vehicle, v1)).district_id = world["districts"]["b"]
        await db.commit()
        assert len((await db.execute(select(DriverEvent))).scalars().all()) == 1
    assert (await gps.get(f"{URL}/{old['id']}")).json()["vehicle"] is None
