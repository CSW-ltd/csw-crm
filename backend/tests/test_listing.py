"""Ro'yxatlar (D, 2026-12-15): server sahifalaydigan jadvallarda ustun bo'yicha tartib, qidiruv, noto'g'ri ustun — 422."""
from datetime import date, timedelta

import pytest

from app.models import Customer, Payment

LISTS = {"/customers": ("no", "name", "district", "stir", "phone", "location"),
         "/accounting/payments": ("date", "customer", "code", "amount", "doc", "source"),
         "/requests": ("number", "customer", "district", "status", "created", "due"),
         "/situation": ("date", "event", "district", "actor"),
         "/gps/vehicles": ("plate", "gps_name", "district", "status", "last_at", "in_schedule", "origin")}


@pytest.fixture
async def rows(world, sessionmaker):
    async with sessionmaker() as s:
        c = Customer(fixed_no="B-0301", stir="305000301", name="«Baraka» savdo", name_key="baraka savdo", district_id=world["districts"]["b"])
        s.add(c)
        await s.flush()
        s.add_all([Payment(customer_id=c.id, paid_on=date.today(), amount=100), Payment(customer_id=world["customer"].id, amount=900,
                                                                                         paid_on=date.today() - timedelta(days=3))])
        await s.commit()


async def test_every_column_sorts(rows, client_factory):
    c = await client_factory("admin")
    for path, cols in LISTS.items():
        base = (await c.get(f"/api/v1{path}")).json()["total"]
        for k in cols:
            for desc in (False, True):
                r = await c.get(f"/api/v1{path}", params={"sort": k, "desc": desc})
                assert r.status_code == 200 and r.json()["total"] == base, (path, k, r.text)
        assert (await c.get(f"/api/v1{path}", params={"sort": "nope"})).status_code == 422, path


async def test_order_and_search(rows, client_factory):
    c = await client_factory("admin")
    get = lambda path, **p: c.get(f"/api/v1{path}", params=p)  # noqa: E731
    assert [x["amount"] for x in (await get("/accounting/payments", sort="amount", desc=True)).json()["items"]] == [900, 100]
    assert [x["amount"] for x in (await get("/accounting/payments", sort="amount")).json()["items"]] == [100, 900]
    assert (await get("/accounting/payments", q="барака")).json()["total"] == 1  # kirill yozuvi lotin nomini topadi
    names = [x["name"] for x in (await get("/customers", sort="name", desc=True)).json()["items"]]
    assert names[0] == "«Baraka» savdo"
    assert (await get("/requests", q="асака авто")).json()["total"] == 3
    plates = [x["plate"] for x in (await get("/gps/vehicles", sort="plate", desc=True)).json()["items"]]
    assert plates == sorted(plates, reverse=True)
    assert (await get("/situation", q="bunday hodisa yo'q")).json()["total"] == 0
