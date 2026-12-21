"""Mavjud shartnomalar uchun filial va bozor (2026-12-21): filialga mavjud shartnoma, Excel «Filial nomi», bozorga biriktirish /
chiqarish, bosh tashkilotga bog'lash / uzish (sun'iy ma'lumot)."""
import io
import json
from datetime import date, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.models import Contract, Customer, Site
from app.models.enums import LocationStatus

T = date.today()
NOTE = "Shartnoma bo'yicha aniqlandi"


@pytest.fixture(autouse=True)
async def tariffs(world, sessionmaker):
    from app.models import District, Tariff
    async with sessionmaker() as s:
        for rid in {d.region_id for d in (await s.execute(select(District))).scalars()}:
            s.add(Tariff(region_id=rid, price=84000, valid_from=date(T.year - 1, 1, 1)))
        await s.commit()


async def _site(sessionmaker, district_id, name="Markaziy bozor") -> int:
    async with sessionmaker() as s:
        st = Site(district_id=district_id, name=name, lat=40.64, lng=72.24,
                  geofence=json.dumps({"type": "circle", "center": [40.64, 72.24], "radius": 30}))
        s.add(st)
        await s.commit()
        return st.id


async def test_lookup_branch_has_contract_and_existing_for_branch(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    da, dbb = world["districts"]["a"], world["districts"]["b"]
    # Bosh tashkilot (Asaka) amaldagi shartnomasi bilan — Termizda filial ochiladi va unga mavjud shartnoma kiritiladi
    r = await legal.post("/api/v1/contracts/branch", json={"stir": "305123456", "district_id": dbb, "name": "Termiz filiali", "address": "Termiz"})
    assert r.status_code == 201, r.text
    bid = r.json()["id"]
    lk = (await legal.get("/api/v1/contracts/lookup", params={"stir": "305123456"})).json()
    assert [b["has_contract"] for b in lk["branches"]] == [False]
    req = (await legal.get(f"/api/v1/contracts/requisites/{bid}")).json()
    assert req["stir"] == "305123456" and req["branch_name"] == "Termiz filiali" and req["parent_id"]
    b = {"customer_id": bid, "requisites": {**req, "name": req["name"], "director": "Dir", "phone": "90 123 45 67", "legal_address": "A",
                                            "bank": "DEMO bank", "mfo": "00873", "account": "20208000900123456001", "address": "Termiz"},
         "type": "by_volume", "price": 84000, "price_reason": None, "annual_volume": 50, "valid_from": str(T - timedelta(days=10)),
         "valid_to": str(T + timedelta(days=100)), "place": "Termiz", "sign_method": "paper",
         "existing": {"number": "FIL-1", "signed_on": str(T - timedelta(days=10))}}
    r = await legal.post("/api/v1/contracts/existing", json=b)
    assert r.status_code in (200, 201), r.text
    assert r.json()["customer"]["branch_name"] == "Termiz filiali"
    lk = (await legal.get("/api/v1/contracts/lookup", params={"stir": "305123456"})).json()
    assert [b["has_contract"] for b in lk["branches"]] == [True]
    async with sessionmaker() as s:
        br = await s.get(Customer, bid)
        assert br.parent_id == world["customer"].id and br.district_id == dbb != da


async def test_site_attach_detach_any_status(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    cid = world["customer"].id  # amaldagi (eski) shartnomali korxona
    sid = await _site(sessionmaker, world["districts"]["a"])
    other = await _site(sessionmaker, world["districts"]["b"], "Termiz bozori")
    url = f"/api/v1/contracts/customers/{cid}/site"
    r = await legal.post(url, json={"site_id": sid, "note": "qisqa"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "link_note_required"
    r = await legal.post(url, json={"site_id": other, "note": NOTE})
    assert r.json()["error"]["code"] == "site_district"
    cands = (await legal.get(f"/api/v1/contracts/sites/{sid}/candidates", params={"q": "Asaka"})).json()
    assert [c["id"] for c in cands] == [cid]
    async with sessionmaker() as s:
        before = (await s.execute(select(Contract).where(Contract.customer_id == cid))).scalar_one()
        snap = (before.status, before.number, before.valid_to)
    r = await legal.post(url, json={"site_id": sid, "note": NOTE})
    assert r.status_code == 200 and r.json()["site_id"] == sid
    async with sessionmaker() as s:
        c = await s.get(Customer, cid)
        assert c.location_status == LocationStatus.confirmed and c.location_source == "site" and c.geofence
        ct = (await s.execute(select(Contract).where(Contract.customer_id == cid))).scalar_one()
        assert (ct.status, ct.number, ct.valid_to) == snap  # shartnoma o'zgarmaydi
    assert (await legal.get(f"/api/v1/contracts/sites/{sid}/candidates")).json() == []
    assert (await legal.post(url, json={"site_id": sid, "note": NOTE})).json()["error"]["code"] == "already_in_site"
    r = await legal.post(url, json={"site_id": None, "note": NOTE})
    assert r.status_code == 200 and r.json()["location_status"] == "pending"
    async with sessionmaker() as s:
        c = await s.get(Customer, cid)
        assert c.site_id is None and c.geofence is None and c.lat is not None
    assert (await legal.post(url, json={"site_id": None, "note": NOTE})).json()["error"]["code"] == "not_in_site"
    gps = await client_factory("gps")
    assert (await gps.post(url, json={"site_id": sid, "note": NOTE})).status_code == 403


async def test_parent_link_unlink(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    async with sessionmaker() as s:
        lone = Customer(fixed_no="A-0901", name="Do'kon 7", name_key="dokon 7", district_id=world["districts"]["b"],
                        location_status=LocationStatus.none)
        own = Customer(fixed_no="A-0902", name="Boshqa MChJ", name_key="boshqa mchj", stir="309000111",
                       district_id=world["districts"]["a"], location_status=LocationStatus.none)
        s.add_all([lone, own])
        await s.commit()
        lid, oid = lone.id, own.id
    assert (await legal.get("/api/v1/contracts/head", params={"stir": "305123456"})).json()["name"] == "\"Asaka Avto\" MChJ"
    url = f"/api/v1/contracts/customers/{lid}/parent"
    r = await legal.post(url, json={"stir": "305123456", "note": NOTE})
    assert r.status_code == 200 and r.json()["parent_id"] == world["customer"].id
    # O'z STIRi bor korxona filial bo'lmaydi; filialning filiali yo'q
    assert (await legal.post(f"/api/v1/contracts/customers/{oid}/parent", json={"stir": "305123456", "note": NOTE})).json()["error"]["code"] \
        == "branch_has_stir"
    async with sessionmaker() as s:
        x = Customer(fixed_no="A-0903", name="Kiosk", name_key="kiosk", district_id=world["districts"]["a"], location_status=LocationStatus.none)
        s.add(x)
        await s.commit()
        xid = x.id
    head_cust = world["customer"].id
    assert (await legal.post(f"/api/v1/contracts/customers/{head_cust}/parent", json={"stir": "309000111", "note": NOTE})).json()["error"]["code"] \
        == "branch_has_stir"
    assert (await legal.post(f"/api/v1/contracts/customers/{xid}/parent", json={"stir": "309999999", "note": NOTE})).status_code == 404
    # Filiali bor korxona boshqasining filiali bo'lmaydi
    assert (await legal.post(f"/api/v1/contracts/customers/{head_cust}/parent", json={"stir": "309000111", "note": NOTE})).json()["error"]["code"] \
        in ("branch_has_stir", "branch_has_branches")
    # Bosh tashkilot filial bo'lmasligi kerak: filialga STIR berib tekshiriladi (sun'iy holat)
    async with sessionmaker() as s:
        (await s.get(Customer, lid)).pinfl = "30000000000001"
        await s.commit()
    assert (await legal.post(f"/api/v1/contracts/customers/{xid}/parent", json={"stir": "30000000000001", "note": NOTE})).json()["error"]["code"] \
        == "head_is_branch"
    async with sessionmaker() as s:
        (await s.get(Customer, lid)).pinfl = None
        await s.commit()
    r = await legal.post(url, json={"stir": None, "note": NOTE})
    assert r.status_code == 200 and r.json()["parent_id"] is None
    assert (await legal.post(url, json={"stir": None, "note": NOTE})).json()["error"]["code"] == "not_branch"


async def test_excel_branch_column(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    tpl = await legal.get("/api/v1/contracts/existing/template")
    wb = load_workbook(io.BytesIO(tpl.content))
    ws = wb.active
    assert ws.cell(row=1, column=ws.max_column).value == "Filial nomi (ixtiyoriy)"

    def R(dist, name, stir, num, branch=""):
        return [dist, name, stir, "Dir", "90 111 22 33", "A", "A", "B", "00873", "20208000900123456001", "", num, "", "kub", "84000", "", "20",
                "01.02.2026", "01.02.2026", "31.12.2026", "", "", branch]
    rows = [R("Termiz shahri", "\"Asaka Avto\" MChJ", "305123456", "XF-1", "Termiz do'koni"),     # bazadagi bosh tashkilot (boshqa tuman)
            R("Termiz shahri", "\"Asaka Avto\" MChJ", "305123456", "XF-2", "Termiz do'koni"),     # o'sha filial — ikkinchi shartnoma
            R("Asaka tumani", "Yangi Bosh MChJ", "301777888", "XF-3"),                             # faylda yaratiladigan bosh
            R("Termiz shahri", "Yangi Bosh MChJ", "301777888", "XF-4", "Yangi Bosh Termiz"),       # uning filiali
            R("Termiz shahri", "Noma'lum MChJ", "301999000", "XF-5", "Noma'lum filial")]           # bosh topilmadi
    rows[1][18], rows[1][19] = "01.01.2027", "31.12.2027"  # davr ustma-ust emas
    rows[1][17] = "01.01.2027"
    for r_ in rows:
        ws.append(r_)
    buf = io.BytesIO()
    wb.save(buf)
    up = lambda dry: legal.post("/api/v1/contracts/existing/import", params={"dry_run": dry},  # noqa: E731
                                files={"file": ("s.xlsx", buf.getvalue(), "application/octet-stream")})
    dry = (await up(True)).json()
    assert {e["value"]: e["error"] for e in dry["errors"]} == {"XF-5": "branch_head_missing"}, dry
    assert dry["ok"] == 4 and dry["branches"] == 2 and dry["branch_rows"] == 3
    assert (await up(False)).json()["created"] == 4
    async with sessionmaker() as s:
        head = (await s.execute(select(Customer).where(Customer.stir == "301777888"))).scalar_one()
        brs = list((await s.execute(select(Customer).where(Customer.parent_id.is_not(None)).order_by(Customer.id))).scalars())
        assert [(b.name, b.district_id, b.stir) for b in brs] == [("Termiz do'koni", world["districts"]["b"], None),
                                                                 ("Yangi Bosh Termiz", world["districts"]["b"], None)]
        assert brs[1].parent_id == head.id and brs[0].parent_id == world["customer"].id
        n = (await s.execute(select(Contract).where(Contract.customer_id == brs[0].id))).scalars().all()
        assert len(n) == 2
