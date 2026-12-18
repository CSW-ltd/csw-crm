"""5-bosqich: «Mening mashinalarim» yillik hisobi — boshlanish oyi, jami, firma ko'rinishi, bento karta, Excel. Sun'iy ma'lumot."""
import io
import json
from datetime import date

import pytest
from openpyxl import load_workbook

from app.db.base import utcnow
from app.models import Vehicle, VehicleDay, VehicleFirm
from app.services import schedule
from app.services.gps import cov_settings, yearly
from tests.test_gps_passport import _head

G = "/api/v1/gps"


def _day(did, vid, day, km, went=True):
    rep = {"probeg": km, "poligon": 2, "umumiy": 7200, "yoqilgi": km / 4, "tezlik_soni": 3, "tezlik_oraliq": [2, 0, 1]} if went else {}
    return VehicleDay(district_id=did, day=day, vehicle_id=vid, has_gps=True, went=went, report=json.dumps(rep), computed_at=utcnow(), final=True)


@pytest.fixture
async def seeded(world, sessionmaker, monkeypatch):
    monkeypatch.setattr(schedule, "today", lambda: date(2027, 2, 3))
    a, b, v1, v2, vb = world["districts"]["a"], world["districts"]["b"], *(world["vehicles"][k] for k in ("v1", "v2", "vb"))
    async with sessionmaker() as db:
        f = VehicleFirm(name="Test-1 MChJ", stir="300000001")
        db.add(f)
        await db.flush()
        (await db.get(Vehicle, v1)).firm_id = f.id
        db.add_all([_day(a, v1, date(2026, 12, 31), 999), _day(a, v1, date(2027, 1, 1), 100), _day(b, v1, date(2027, 1, 20), 60.5),  # tumani almashgan
                    _day(a, v1, date(2027, 2, 2), 40), _day(a, v2, date(2027, 1, 5), 80), _day(a, v2, date(2027, 2, 2), 0, went=False), _day(b, vb, date(2027, 1, 9), 10)])
        await db.commit()
        assert await yearly.fill(db) == 2
    return {"firm": f.id, **world}


async def test_year_list(seeded, client_factory, sessionmaker):
    gps, manager, legal = [await client_factory(u) for u in ("gps", "manager", "legal")]
    v1, v2, vb, a = *(seeded["vehicles"][k] for k in ("v1", "v2", "vb")), seeded["districts"]["a"]
    d = (await gps.get(f"{G}/vehicles/year")).json()
    assert (d["year"], d["years"], d["from"], d["to"], d["started"]) == (2027, [2027], "2027-01-01", "2027-02-03", True)
    rows = {r["id"]: r for r in d["items"]}
    assert set(rows) == {v1, v2} and "firms" not in d and "firm_id" not in rows[v1]
    x = rows[v1]["values"]  # 2026-yil qo'shilmaydi; boshqa tumandagi kuni — o'sha tumanda (2026-12-18: oylar tuman bo'yicha)
    assert (x["days"], x["km"], x["poligon"], x["trip_km"], x["speed_n"], x["sp3"], x["stuck"]) == (2, 140, 4, 35.0, 6, 2, None)
    assert rows[v2]["values"]["stuck"] and rows[v2]["passport_of"] == 9
    assert {r["passport_of"] for r in (await manager.get(f"{G}/vehicles/year")).json()["items"]} == {7}
    assert "MChJ" not in (await manager.get(f"{G}/vehicles/year")).text and (await legal.get(f"{G}/vehicles/year")).status_code == 403
    assert (await gps.get(f"{G}/vehicles/year", params={"district_id": seeded["districts"]["b"]})).status_code == 403
    assert (await gps.get(f"{G}/vehicles/year", params={"year": 2026})).json()["error"]["code"] == "bad_year"
    head = await _head(sessionmaker, client_factory)
    h = (await head.get(f"{G}/vehicles/year")).json()
    assert h["firms"] == [{"id": seeded["firm"], "name": "Test-1 MChJ"}] and {r["id"]: r["firm_id"] for r in h["items"]} == {v1: seeded["firm"], v2: None, vb: None}
    moved = [r for r in h["items"] if r["id"] == v1 and r["moved"]]  # b tumanidagi kunlari — o'sha tumanda alohida qator
    assert len(moved) == 1 and moved[0]["district_id"] == seeded["districts"]["b"] and moved[0]["values"]["km"] == 60.5 and not moved[0]["is_active"]
    assert {r["id"] for r in (await head.get(f"{G}/vehicles/year", params={"district_id": a})).json()["items"]} == {v1, v2}
    # Excel: rahbarda firma ustuni bor, dispetcherda yo'q; oxirgi qator — «Жами»
    for c, has in ((head, True), (gps, False)):
        r = await c.get(f"{G}/vehicles/year/export")
        ws = load_workbook(io.BytesIO(r.content)).active
        hd = [x.value for x in ws[2]]
        assert r.status_code == 200 and ("Фирма" in hd) is has
        assert ws.cell(ws.max_row, hd.index("Умумий масофа (км)") + 1).value == (290.5 if has else 220)  # dispetcher: faqat o'z tumani kunlari


async def test_card_and_recount(seeded, client_factory, sessionmaker):
    gps = await client_factory("gps")
    a, v1 = seeded["districts"]["a"], seeded["vehicles"]["v1"]
    t = (await gps.get(f"{G}/vehicles/{v1}/passport")).json()["total"]
    assert t["km_months"] == [160.5, 40] + [None] * 10 and t["values"]["km"] == 200.5
    async with sessionmaker() as db:  # kun qayta hisoblansa — qo'shilmaydi, almashtiriladi
        db.add(_day(a, v1, date(2027, 2, 3), 10))
        await db.flush()
        await yearly.refresh(db, [v1], date(2027, 2, 3))
        await yearly.refresh(db, [v1], date(2027, 2, 3))
        await db.commit()
    assert (await gps.get(f"{G}/vehicles/{v1}/passport")).json()["total"]["km_months"][1] == 50


async def test_not_started(world, client_factory, sessionmaker, monkeypatch):
    monkeypatch.setattr(schedule, "today", lambda: date(2026, 12, 20))
    gps = await client_factory("gps")
    a, v1 = world["districts"]["a"], world["vehicles"]["v1"]
    async with sessionmaker() as db:
        db.add(_day(a, v1, date(2026, 11, 10), 70))
        await db.commit()
        await yearly.fill(db)
    d = (await gps.get(f"{G}/vehicles/year")).json()
    assert d["started"] is False and d["from"] == "2027-01-01" and all(not r["values"]["km"] for r in d["items"]) and len(d["items"]) == 2
    async with sessionmaker() as db:  # test serverda boshlanish oyi oldinroq qo'yiladi
        await cov_settings.put(db, {"year_from": "2026-11"})
        await yearly.fill(db)
    d = (await gps.get(f"{G}/vehicles/year")).json()
    assert d["started"] and d["year"] == 2026 and {r["id"]: r["values"]["km"] for r in d["items"]}[v1] == 70
