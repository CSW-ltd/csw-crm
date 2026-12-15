"""Shartnomalar jadvali (B, 2026-12-15): ustun bo'yicha tartib, debet / kredit, kirill-lotin qidiruv, OKED ↔ korxona turi taklifi."""
from datetime import date, timedelta

import pytest
from sqlalchemy import delete

from app.models import Contract, Customer, Payment, RegistryEntity
from app.models.enums import ContractType

T = date.today()
D = timedelta(days=1)


@pytest.fixture
async def data(world, sessionmaker):
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as s:
        await s.execute(delete(Contract).where(Contract.number == "SH-2026/0001"))
        cs = {"bozor": Customer(fixed_no="A-0201", stir="305000201", name="«Markaz Savdo» MChJ", name_key="markaz savdo mchj", district_id=a, oked="47.81.0"),
              "dorixona": Customer(fixed_no="A-0202", stir="305000202", name="Dorixona Plus", name_key="dorixona plus", district_id=a),
              "kafe": Customer(fixed_no="B-0203", stir="305000203", name="Kafe 100%", name_key="kafe 100", district_id=b, oked="56290")}
        s.add_all(cs.values())
        await s.flush()
        # OKED'i korxonada yo'q — reestrdan (STIR bo'yicha)
        (await s.execute(delete(RegistryEntity).where(RegistryEntity.stir == "305000202")))
        s.add_all([RegistryEntity(district_id=a, stir="305000202", name="Dorixona Plus", oked="47730"),
                   RegistryEntity(district_id=a, stir="305000299", name="Boshqa bozor", oked="47820")])
        mk = lambda c, n, t, **kw: Contract(customer_id=cs[c].id, number=n, type=t, status=kw.pop("status", "approved"), source="flow", **kw)  # noqa: E731
        s.add_all([
            mk("bozor", "L-1", ContractType.one_off, price=500_000, valid_from=T - 10 * D, valid_to=T + 20 * D),             # 500 000, 30 kun
            mk("dorixona", "L-2", ContractType.monthly, price=100_000, valid_from=date(T.year, 1, 1), valid_to=date(T.year, 12, 31)),  # 1 200 000
            mk("kafe", "L-3", ContractType.by_volume, price=1000, annual_volume=10, valid_from=T - 5 * D, valid_to=T + 5 * D),  # 10 000, 10 kun
            mk("kafe", "L-4", ContractType.per_trip, status="draft", price=None, annual_trips=3, valid_from=T, valid_to=T + 90 * D)])  # 0
        s.add(Payment(customer_id=cs["kafe"].id, paid_on=T, amount=70_000))
        await s.commit()
    return {"a": a, "b": b}


async def _list(c, **p):
    r = await c.get("/api/v1/contracts", params=p)
    assert r.status_code == 200, r.text
    return r.json()


def nums(r):
    return [x["number"] for x in r["items"]]


async def test_sort(data, client_factory):
    c = await client_factory("admin")
    r = await _list(c, sort="total", desc=True)
    assert nums(r) == ["L-2", "L-1", "L-3", "L-4"]
    assert [x["total"] for x in r["items"]] == [1_200_000, 500_000, 10_000, 0]  # SQL tartibi = totals()
    assert nums(await _list(c, sort="total")) == ["L-4", "L-3", "L-1", "L-2"]
    assert nums(await _list(c, sort="duration")) == ["L-3", "L-1", "L-4", "L-2"]
    vt = [x["valid_to"] for x in (await _list(c, sort="valid_to"))["items"]]
    assert vt == sorted(vt)
    assert nums(await _list(c, sort="customer")) == ["L-2", "L-4", "L-3", "L-1"]
    assert nums(await _list(c, sort="status"))[0] == "L-4"
    for k in ("number", "district", "type", "valid_from"):
        assert len(nums(await _list(c, sort=k))) == 4
    # sahifalash butun ro'yxat tartibida
    assert nums(await _list(c, sort="total", desc=True, limit=1, offset=1)) == ["L-1"]
    assert (await c.get("/api/v1/contracts", params={"sort": "price; drop"})).status_code == 422


async def test_debit_credit(data, client_factory):
    c = await client_factory("admin")
    by = {x["number"]: x for x in (await _list(c))["items"]}
    assert (by["L-1"]["debit"], by["L-1"]["credit"]) == (500_000, 0)
    assert by["L-3"]["credit"] == by["L-4"]["credit"] == 70_000  # korxona qoldig'i — har ikki shartnomasida
    assert set(nums(await _list(c, sort="debit", desc=True))[:2]) == {"L-2", "L-1"}
    assert set(nums(await _list(c, sort="credit", desc=True, limit=2))) == {"L-3", "L-4"}


async def test_search_text(data, client_factory):
    c = await client_factory("admin")
    assert nums(await _list(c, q="Дорихона")) == ["L-2"]
    assert nums(await _list(c, q="марказ савдо")) == ["L-1"]
    assert nums(await _list(c, q="305000203")) == ["L-4", "L-3"]
    assert nums(await _list(c, q="%")) == ["L-4", "L-3"]  # «%» — oddiy belgi («Kafe 100%»)
    assert nums(await _list(c, q="_")) == []


async def test_oked(data, client_factory):
    c = await client_factory("admin")

    async def sug(q, **p):
        r = await c.get("/api/v1/contracts/oked", params={"q": q, **p})
        assert r.status_code == 200, r.text
        return r.json()

    r = await sug("bozor")
    assert r["by"] == "name" and [t["name_uz"] for t in r["types"]] == ["Bozorlar"]
    codes = {x["oked"]: x for x in r["types"][0]["codes"]}
    assert codes["47810"]["contracts"] == 1 and codes["47820"]["contracts"] == 0 and codes["47820"]["registry"] == 1
    assert "68201" in codes and "4789" in codes  # biriktirilgan, hali uchramagan
    assert (await sug("Бозор"))["types"][0]["name_uz"] == "Bozorlar"
    r = await sug("47.81")
    assert r["by"] == "code" and [t["name_uz"] for t in r["types"]] == ["Bozorlar"]
    assert [x["oked"] for x in r["types"][0]["codes"] if x["match"]] == ["47810"] and len(r["types"][0]["codes"]) >= 3
    assert [t["name_uz"] for t in (await sug("47730"))["types"]] == ["Dorixonalar"]
    assert (await sug("305000201"))["types"] == []  # STIR — OKED emas
    assert {x["oked"]: x["contracts"] for x in (await sug("bozor", district_id=data["b"]))["types"][0]["codes"]}.get("47810", 0) == 0

    assert nums(await _list(c, oked="47810")) == ["L-1"]
    assert nums(await _list(c, oked="47730")) == ["L-2"]  # OKED reestrdan
    k = (await c.get("/api/v1/contracts/kpis", params={"oked": "56290", "period": "year"})).json()
    assert k["cats"]["all"] == 2


async def test_balance_needs_permission(data, client_factory, sessionmaker, world):
    from app.models import UserPermission
    async with sessionmaker() as s:
        await s.execute(delete(UserPermission).where(UserPermission.user_id == world["users"]["legal"], UserPermission.code == "accounting.view"))
        await s.commit()
    c = await client_factory("legal")
    assert "debit" not in (await _list(c))["items"][0]
    assert (await c.get("/api/v1/contracts", params={"sort": "debit"})).status_code == 422
