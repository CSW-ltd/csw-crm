"""4-bosqich: firmalar (rahbar / admin), texnika pasporti, narx va firma ko'rinishi, fayllar, jurnal. Sun'iy ma'lumot."""
import io
from datetime import timedelta

from PIL import Image
from sqlalchemy import select

from app.core.permissions import apply_template
from app.core.security import hash_password
from app.models import User, Vehicle, VehicleFile
from app.models.enums import Role
from app.services import schedule
from tests.conftest import PASSWORD

G = "/api/v1/gps"
FULL = {"kind": "Test kompaktor", "fuel": "methane", "year": 2021, "engine_no": "te 00-01", "chassis_no": "TSH0001", "tech_no": "AAA 0000001", "camera": True,
        "price": 450000000.5, "price_on": "2021-05-10"}


def code(r):
    return r.json()["error"]["code"]


async def _head(sessionmaker, client_factory):
    async with sessionmaker() as db:
        u = User(username="gpshead", full_name="GPS rahbar", role=Role.gps, is_head=True, password_hash=hash_password(PASSWORD))
        apply_template(u)
        db.add(u)
        await db.commit()
    return await client_factory("gpshead")


async def test_passport(world, client_factory, sessionmaker):
    gps, admin, manager, legal = [await client_factory(u) for u in ("gps", "admin", "manager", "legal")]
    v1, v2, vb = (world["vehicles"][k] for k in ("v1", "v2", "vb"))
    url = f"{G}/vehicles/{v1}/passport"
    d = (await gps.get(url)).json()
    assert len(d["missing"]) == 9 and d["broken"] is None and d["has_gps"] is False and "firm" not in d
    # qisman saqlash mumkin
    r = await gps.put(url, json={"kind": "  Test   kompaktor ", "year": 2021})
    assert r.status_code == 200 and r.json()["kind"] == "Test kompaktor" and len(r.json()["missing"]) == 7
    for patch, err in (({"fuel": "coal"}, "vp_fuel"), ({"year": 1900}, "vp_year"), ({"engine_no": "<b>1"}, "vp_number"), ({"price_on": None}, "vp_price_pair"),
                       ({"price": -1}, "vp_price"), ({"price_on": str(schedule.today() + timedelta(days=1))}, "vp_price_date")):
        r = await gps.put(url, json=FULL | patch)
        assert r.status_code == 422 and code(r) == err, (patch, r.text)
    d = (await gps.put(url, json=FULL)).json()
    assert d["missing"] == [] and (d["engine_no"], d["tech_no"], d["price"]) == ("TE00-01", "AAA0000001", 450000000.5)
    n = len(d["events"])
    assert n == 3 and d["events"][0]["summary"].startswith("Narxi: — → 450 000 000.50 so'm")
    assert len((await gps.put(url, json=FULL)).json()["events"]) == n  # o'zgarishsiz — jurnalga yozilmaydi
    r = await gps.put(f"{G}/vehicles/{v2}/passport", json=FULL)
    assert r.status_code == 409 and code(r) == "vp_taken"
    # manager: narxsiz, faqat o'qiydi; admin: narx bilan, faqat o'qiydi; boshqa tuman / rol — yopiq
    m = (await manager.get(url)).json()
    assert m["price"] is None and m["price_on"] is None and not m["sees_price"] and m["missing"] == [] and "firm" not in m
    assert not any("so'm" in e["summary"] for e in m["events"]) and "450" not in (await manager.get(url)).text
    assert (await admin.get(url)).json()["price"] == 450000000.5
    for c in (manager, admin):
        assert (await c.put(url, json=FULL)).status_code == 403
    assert (await legal.get(url)).status_code == 403 and (await gps.get(f"{G}/vehicles/{vb}/passport")).status_code == 403
    # ro'yxat: to'liqlik, filtr
    items = {x["id"]: x for x in (await gps.get(f"{G}/vehicles")).json()["items"]}
    assert (items[v1]["passport"], items[v1]["passport_of"], items[v2]["passport"]) == (9, 9, 0) and "firm" not in items[v1]
    assert [x["id"] for x in (await gps.get(f"{G}/vehicles", params={"passport": "missing"})).json()["items"]] == [v2]
    assert {x["id"]: x for x in (await manager.get(f"{G}/vehicles")).json()["items"]}[v1]["passport_of"] == 7


async def test_files(world, client_factory, sessionmaker):
    gps, manager = await client_factory("gps"), await client_factory("manager")
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buf, "PNG")
    up = lambda kind, data, c=gps: c.post(f"{G}/vehicles/{v1}/files", data={"kind": kind}, files={"file": ("a.bin", data)})  # noqa: E731
    d = (await up("photo", buf.getvalue())).json()
    f = d["files"]["photo"]
    r = await manager.get(f"{G}/vehicles/{v1}/files/{f['id']}")
    assert f["ctype"] == "image/jpeg" and r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    assert code(await up("photo", b"%PDF-1.4 x")) == "bad_photo" and code(await up("tech", b"oddiy matn")) == "bad_photo"
    assert (await up("tech", b"%PDF-1.4 x")).json()["files"]["tech"]["ctype"] == "application/pdf"
    assert code(await up("boshqa", b"x")) == "bad_kind" and (await up("photo", buf.getvalue(), manager)).status_code == 403
    assert (await gps.get(f"{G}/vehicles/{v2}/files/{f['id']}")).status_code == 404
    assert (await up("photo", buf.getvalue())).json()["files"]["photo"]["id"] != f["id"]
    async with sessionmaker() as db:  # eskisi saqlanadi
        assert len((await db.execute(select(VehicleFile).where(VehicleFile.kind == "photo"))).scalars().all()) == 2


async def test_firms(world, client_factory, sessionmaker):
    gps, admin, manager = [await client_factory(u) for u in ("gps", "admin", "manager")]
    head = await _head(sessionmaker, client_factory)
    v1, v2, vb = (world["vehicles"][k] for k in ("v1", "v2", "vb"))
    for c in (gps, manager):
        assert (await c.get(f"{G}/firms")).status_code == 403
        assert (await c.post(f"{G}/firms/assign", json={"vehicle_ids": [v1], "firm_id": None})).status_code == 403
        assert (await c.get(f"{G}/vehicles", params={"firm": 0})).status_code == 403
    assert (await gps.post(f"{G}/firms", json={"name": "Test MChJ", "stir": "300000001"})).status_code == 403
    assert code(await head.post(f"{G}/firms", json={"name": "Test MChJ", "stir": "12"})) == "bad_stir"
    f1 = (await head.post(f"{G}/firms", json={"name": "Test-1 MChJ", "stir": "300 000 001"})).json()["items"][0]["id"]
    r = await head.post(f"{G}/firms", json={"name": "test-1 mchj", "stir": "300000002"})
    assert r.status_code == 409 and code(r) == "firm_taken"
    f2 = next(x["id"] for x in (await admin.post(f"{G}/firms", json={"name": "Test-2 MChJ", "stir": "300000002"})).json()["items"] if x["id"] != f1)
    assert (await head.post(f"{G}/firms/assign", json={"vehicle_ids": [v1, v2, vb], "firm_id": f1})).json() == {"changed": 3}
    assert (await head.post(f"{G}/firms/assign", json={"vehicle_ids": [v1, v2], "firm_id": f2})).json() == {"changed": 2}
    assert (await head.post(f"{G}/firms/assign", json={"vehicle_ids": [v1, v2], "firm_id": f2})).json() == {"changed": 0}
    assert (await head.post(f"{G}/firms/assign", json={"vehicle_ids": [v1], "firm_id": 9999})).status_code == 404
    x = (await head.get(f"{G}/firms")).json()
    assert {i["id"]: i["vehicles"] for i in x["items"]} == {f1: 1, f2: 2} and x["none"] == 0
    assert {i["id"] for i in (await head.get(f"{G}/vehicles", params={"firm": f2, "sort": "firm"})).json()["items"]} == {v1, v2}
    assert code(await head.delete(f"{G}/firms/{f1}")) == "firm_has_vehicles"
    await head.post(f"{G}/firms/assign", json={"vehicle_ids": [vb], "firm_id": None})
    assert (await head.get(f"{G}/vehicles", params={"firm": 0})).json()["total"] == 1
    # chap ro'yxat sonlari jadval filtrlari bilan (firma tanlovidan oldin); faolsiz — faqat «Faolsizlarni ko'rsatish»da
    async with sessionmaker() as db:
        (await db.get(Vehicle, vb)).is_active = False
        await db.commit()
    fc = (await head.get(f"{G}/vehicles", params={"firm": f2})).json()["firm_counts"]
    assert (fc[str(f2)], fc["0"]) == (2, 1)
    fc = (await head.get(f"{G}/vehicles", params={"active": True})).json()["firm_counts"]
    assert fc.get("0", 0) == 0 and fc[str(f2)] == 2
    assert "firm_counts" not in (await gps.get(f"{G}/vehicles")).json()
    assert [i["id"] for i in (await head.delete(f"{G}/firms/{f1}")).json()["items"]] == [f2]
    assert (await head.put(f"{G}/firms/{f2}", json={"name": "Test-3 MChJ", "stir": "300000002"})).json()["items"][0]["name"] == "Test-3 MChJ"
    # firma — rahbarga ko'rinadi, dispetcher va managerga yo'q (jurnalda ham)
    d = (await head.get(f"{G}/vehicles/{v1}/passport")).json()
    assert d["firm"] == {"id": f2, "name": "Test-3 MChJ", "stir": "300000002"} and "Test-1 MChJ → Test-2 MChJ" in d["events"][0]["summary"]
    for c in (gps, manager):
        assert "MChJ" not in (await c.get(f"{G}/vehicles/{v1}/passport")).text and "MChJ" not in (await c.get(f"{G}/vehicles")).text
