"""Statistika › Shartnomalar v4 (2026-12-12): kiritilganlar (kun / hafta / oy, solishtiruv), Viloyat → Tuman → Xodim → shartnomalar,
summa (davr + top-10 oy), voronka va muddatlar, doira. Sun'iy ma'lumot, qat'iy `now` (payshanba 10.12.2026 12:00 Toshkent)."""
from datetime import date, datetime

import pytest
from sqlalchemy import select, update

from app.models import Contract, ContractEvent, Customer, User
from app.models.enums import ContractType
from app.services import stats_ctr as sc

NOW = datetime(2026, 12, 10, 7, 0)  # UTC → 12:00 Toshkent


def utc(d: int, h: int, m: int = 12) -> datetime:
    return datetime(2026, m, d, h, 0)


@pytest.fixture
async def data(world, sessionmaker):
    a = world["districts"]["a"]
    async with sessionmaker() as s:
        u = {x.username: x for x in (await s.execute(select(User))).scalars()}
        await s.execute(update(Contract).values(created_at=datetime(2020, 1, 1), signed_on=date(2020, 1, 1)))  # world shartnomasi — davrdan tashqarida
        c2 = Customer(fixed_no="A-0190", stir="305000090", name="Sinov MChJ", name_key="sinov mchj", district_id=a)
        s.add(c2)
        await s.flush()
        one = lambda n, price, st, at, by="legal", **kw: Contract(  # noqa: E731
            customer_id=c2.id, number=n, type=kw.pop("type", ContractType.one_off), price=price, status=st, created_at=at,
            created_by_id=u[by].id, valid_from=kw.pop("vf", date(2026, 12, 1)), valid_to=kw.pop("vt", date(2026, 12, 31)), **kw)
        cts = {
            "A": one("V-A", 100_000, "draft", utc(10, 5), source="flow"),                                  # bugun 10:00
            "B": one("V-B", 50_000, "approved", utc(9, 5), type=ContractType.monthly, signed_on=date(2026, 12, 9),
                     vt=date(2027, 2, 28)),                                                                 # kecha 10:00; 3 oy = 150 000
            "C": one("V-C", 200_000, "sent", utc(1, 5)),                                                    # o'tgan hafta
            "D": one("V-D", 10_000, "review", utc(20, 5, 11)),                                              # o'tgan oy
            "E": one("V-E", 30_000, "signed", utc(9, 8), by="admin"),                                      # kecha 13:00
        }
        s.add_all(cts.values())
        await s.flush()
        ev = lambda k, a, at: ContractEvent(contract_id=cts[k].id, action=a, created_at=at)  # noqa: E731
        s.add_all([ev("A", "created", utc(10, 5)),
                   ev("B", "created", utc(9, 5)), ev("B", "review", utc(9, 5)), ev("B", "review_ok", utc(9, 17)), ev("B", "sent", utc(9, 17)),
                   ev("B", "didox_signed", utc(10, 0)), ev("B", "approved", utc(10, 6)),
                   ev("C", "created", utc(1, 5)), ev("C", "review", utc(1, 5)), ev("C", "review_ok", utc(2, 5)), ev("C", "sent", utc(3, 5))])
        await s.commit()
    return a


async def _user(sessionmaker, name: str) -> User:
    async with sessionmaker() as s:
        return (await s.execute(select(User).where(User.username == name))).scalar_one()


async def test_entered_cards(data, sessionmaker):
    admin = await _user(sessionmaker, "admin")
    async with sessionmaker() as db:
        r = await sc.entered(db, admin, now=NOW)
        d, w, m = r["day"], r["week"], r["month"]
        assert (d["total"], d["prev"], d["current"], d["now_idx"], d["bins"][10], len(d["bins"])) == (1, 1, True, 12, 1, 24)  # kecha 13:00 — sanalmaydi
        assert (w["from"], w["to"], w["total"], w["prev"], w["now_idx"]) == ("2026-12-07", "2026-12-13", 3, 1, 3)
        assert (m["total"], m["prev"], len(m["bins"])) == (4, 0, 31)
        y = r["year"]
        assert (y["from"], y["total"], y["prev"], y["now_idx"], y["bins"][11], y["bins"][10], len(y["bins"])) == ("2026-01-01", 5, 0, 11, 4, 1, 12)  # o'tgan oyning 20-si — «shu vaqtgacha»dan keyin
        past = await sc.entered(db, admin, day="2026-12-09", week="2026-11-18", month="2026-11", now=NOW)
        assert (past["day"]["total"], past["day"]["current"], past["day"]["now_idx"]) == (2, False, None)
        assert (past["week"]["from"], past["week"]["total"]) == ("2026-11-16", 1)
        assert (past["month"]["total"], past["month"]["prev"]) == (1, 0)
        py = (await sc.entered(db, admin, year="2025", now=NOW))["year"]
        assert (py["total"], py["current"], py["now_idx"]) == (0, False, None)
        with pytest.raises(Exception):
            await sc.entered(db, admin, month="2027-01", now=NOW)


async def test_entered_drill(data, sessionmaker, world):
    admin = await _user(sessionmaker, "admin")
    async with sessionmaker() as db:
        r = await sc.entered_drill(db, admin, "week", now=NOW)
        assert r["level"] == "regions"
        row = next(x for x in r["rows"] if x["n"])
        assert (row["n"], row["draft"], row["approved"], row["signed"], row["sum"]) == (3, 1, 1, 1, 280_000)
        d = await sc.entered_drill(db, admin, "week", region_id=row["region_id"], now=NOW)
        assert d["level"] == "districts" and next(x for x in d["rows"] if x["district_id"] == data)["n"] == 3
        st = await sc.entered_drill(db, admin, "week", district_id=data, now=NOW)
        assert st["level"] == "staff" and [(x["name"], x["n"]) for x in st["rows"]] == [("Yurist", 2), ("Admin", 1)]
        rec = await sc.entered_drill(db, admin, "week", district_id=data, staff_id=world["users"]["legal"], now=NOW)
        assert rec["level"] == "records" and rec["total"] == 2 and [x["number"] for x in rec["rows"]] == ["V-A", "V-B"]
        assert rec["rows"][1]["sum"] == 150_000


async def test_sums_and_top(data, sessionmaker):
    admin = await _user(sessionmaker, "admin")
    async with sessionmaker() as db:
        s = await sc.sums(db, admin, "month", now=NOW)
        assert (s["sum"], s["count"], s["avg"], s["prev"]) == (180_000, 2, 90_000, 0)
        assert s["top"] == [{"district_id": data, "name": "Asaka tumani", "sum": 180_000, "count": 2}] and s["month"] == "2026-12"
        p = await sc.sums(db, admin, "month", mode="process", now=NOW)
        assert (p["sum"], p["count"]) == (300_000, 2)
        nov = await sc.sums(db, admin, "month", mode="process", month="2026-11", now=NOW)
        assert nov["top"] == [{"district_id": data, "name": "Asaka tumani", "sum": 10_000, "count": 1}]


async def test_funnel_and_stages(data, sessionmaker):
    admin = await _user(sessionmaker, "admin")
    async with sessionmaker() as db:
        f = await sc.funnel(db, admin, "month", now=NOW)
        assert {x["key"]: x["value"] for x in f["funnel"]} == {"created": 4, "review": 2, "review_ok": 2, "sent": 2, "signed": 2, "approved": 1}
        stg = {x["key"]: x for x in f["stages"]}
        assert stg["s_review"]["avg"] == pytest.approx(0.75, abs=0.06) and stg["s_review"]["max"] == 1.0
        assert stg["s_counterparty"]["avg"] == pytest.approx(0.29, abs=0.06)
        assert (stg["s_draft"]["waiting"], stg["s_draft"]["late"]) == (1, None)                # loyihada chegara yo'q
        assert (stg["s_counterparty"]["waiting"], stg["s_counterparty"]["late"]) == (1, 1)     # 7 kun > 5
        assert (stg["s_review"]["waiting"], stg["s_review"]["late"]) == (1, 1)                 # o'tgan oydan beri
        assert (stg["s_approve"]["waiting"], stg["s_approve"]["late"]) == (1, 0)
        assert f["total"]["avg"] == pytest.approx(1.04, abs=0.06) and f["total"]["late"] == 2


async def test_scope(data, world, client_factory):
    """Legal — ochiq (doira stats_topics._scope bilan, test_stats_topics), GPS xodimiga yopiq; noto'g'ri kind — 422."""
    legal, gps = await client_factory("legal"), await client_factory("gps")
    assert (await legal.get("/api/v1/stats/topics/ctr/entered")).status_code == 200
    assert (await gps.get("/api/v1/stats/topics/ctr/sum")).status_code == 403
    assert (await legal.get("/api/v1/stats/topics/ctr/entered/drill", params={"kind": "quarter"})).status_code == 422
    for path in ("entered", "types", "sum", "funnel"):
        assert (await legal.get(f"/api/v1/stats/topics/ctr/{path}")).status_code == 200, path


async def test_manager_scope(data, world, client_factory):
    """Manager (stats.view) — faqat o'z tumani: boshqa tuman — 403, viloyatlar ro'yxatida faqat o'z tumani hisoblanadi."""
    from tests.test_permissions import _manager_a
    admin = await client_factory("admin")
    _, mgr = await _manager_a(world, client_factory, admin, ["stats.view"])
    b = world["districts"]["b"]
    for path, extra in (("entered", {}), ("types", {}), ("sum", {}), ("funnel", {}), ("entered/drill", {"kind": "week"})):
        assert (await mgr.get(f"/api/v1/stats/topics/ctr/{path}", params={**extra, "district_id": b})).status_code == 403, path
    d = (await mgr.get("/api/v1/stats/topics/ctr/entered/drill", params={"kind": "month", "value": "2026-12"})).json()
    assert d["level"] == "regions" and len(d["rows"]) == 1


async def test_types_registry_not_loaded(data, world, sessionmaker):
    """K4: tumanda faqat shartnomadan qo'shilganlar (reestr yuklanmagan) — jamiga kirmaydi, tuman darajasida loaded=False."""
    from sqlalchemy import delete
    from app.models import RegistryEntity
    admin = await _user(sessionmaker, "admin")
    async with sessionmaker() as db:
        await db.execute(delete(RegistryEntity).where(RegistryEntity.origin == "registry"))
        await db.commit()
        r = await sc.types(db, admin)
        assert (r["total"], r["loaded"]) == (0, 0) and r["districts"] >= 2
        t = await sc.types(db, admin, district_id=data)
        assert t["loaded"] is False and t["total"] == 2  # world + «Sinov MChJ» — shartnomadan
        db.add(RegistryEntity(district_id=data, stir="300000099", name="Namuna", oked="47730"))
        await db.commit()
        r = await sc.types(db, admin)
        assert (r["total"], r["loaded"]) == (3, 1)
        assert (await sc.types(db, admin, district_id=data))["loaded"] is True


async def test_registry_compare(data, sessionmaker, world, client_factory):
    """C (2026-12-15): «Reestr» ustuni — mos / farq / yo'q, solishtirma jadval, qidiruv va tartib."""
    from sqlalchemy import delete

    from app.models import RegistryEntity
    admin, legal_id = await _user(sessionmaker, "admin"), world["users"]["legal"]
    api = await client_factory("admin")

    async def recs(**kw):
        async with sessionmaker() as db:
            return await sc.entered_drill(db, admin, "year", district_id=data, staff_id=legal_id, now=NOW, **kw)

    async def detail(cid):
        r = await api.get(f"/api/v1/stats/topics/ctr/registry/{cid}")
        assert r.status_code == 200, r.text
        return r.json()

    r = await recs()
    assert {x["registry"] for x in r["rows"]} == {"none"}  # faqat shartnomadan qo'shilgan yozuv (origin=contract) — reestrda yo'q
    cid = r["rows"][0]["id"]
    assert (d := await detail(cid))["state"] == "none" and all(f["registry"] is None for f in d["fields"])

    async with sessionmaker() as s:
        await s.execute(delete(RegistryEntity).where(RegistryEntity.stir == "305000090"))
        s.add(RegistryEntity(district_id=data, stir="305000090", name="«СИНОВ» mas'uliyati cheklangan jamiyati", oked="47110", address="Boshqa manzil"))
        await s.commit()
    assert {x["registry"] for x in (await recs())["rows"]} == {"match"}  # yozuv va huquqiy shakl farqi — farq emas
    async with sessionmaker() as s:
        await s.execute(update(RegistryEntity).where(RegistryEntity.stir == "305000090").values(status="idle", name="Butunlay boshqa"))
        await s.commit()
    assert {x["registry"] for x in (await recs())["rows"]} == {"diff"}
    d = await detail(cid)
    assert {f["key"] for f in d["fields"] if f["diff"]} == {"name", "status"}

    async with sessionmaker() as db:
        top = await sc.entered_drill(db, admin, "year", now=NOW)
        assert top["total"]["reg_diff"] == top["total"]["n"] == 5 and top["total"]["registry"] == 0  # reestrdagi — faqat faollar
    assert [x["sum"] for x in (await recs(sort="sum", desc=True, limit=2))["rows"]] == [200_000, 150_000]
    assert (await recs(q="V-C"))["total"] == 1 and (await recs(q="синов"))["total"] == 4
    mgr = await client_factory("driver")
    assert (await mgr.get(f"/api/v1/stats/topics/ctr/registry/{cid}")).status_code == 403
