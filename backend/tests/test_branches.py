"""D3a: bosh tashkilot va filiallar — filial o'z tumanida, o'z shartnomasi va hisob-kitobi bilan; rekvizitlar bosh tashkilotda."""
import io
from datetime import date, timedelta

from docx import Document
from sqlalchemy import update

from app.models import Contract, Customer, District, Tariff
from tests.test_accounting import _setup
from tests.test_contracts import REQ, body
from tests.test_permissions import _login_new
from tests.test_accounting import _statement

T = date.today()
HEAD_STIR = "305123456"  # world["customer"] — «Asaka Avto», A tumani


async def _legal_b(world, client_factory):
    admin = await client_factory("admin")
    r = await admin.post("/api/v1/admin/users", json={"username": "legal_b", "full_name": "Yurist B", "role": "legal",
                                                      "district_ids": [world["districts"]["b"]], "password": "Vaqtincha1"})
    assert r.status_code == 201, r.text
    return await _login_new(client_factory, "legal_b")


async def _tariffs(sessionmaker, world):
    async with sessionmaker() as s:
        for k in ("a", "b"):
            d = await s.get(District, world["districts"][k])
            s.add(Tariff(region_id=d.region_id, price=84000, valid_from=date(T.year - 1, 1, 1)))
        await s.commit()


async def test_branch_lifecycle(world, client_factory, sessionmaker):
    await _tariffs(sessionmaker, world)
    lb = await _legal_b(world, client_factory)
    head_id, b = world["customer"].id, world["districts"]["b"]
    # Bosh tashkilot boshqa tumanda — faqat filial taklifi (shartnoma ma'lumoti berilmaydi)
    lk = (await lb.get("/api/v1/contracts/lookup", params={"stir": HEAD_STIR})).json()
    assert lk["customer"]["id"] == head_id and lk["in_scope"] is False and lk["active_contract"] is None and lk["branches"] == []
    # Filial — faqat o'z tumanida
    nb = {"stir": HEAD_STIR, "name": "Asaka Avto — Baliqchi filiali", "address": "Baliqchi sh., 3-uy"}
    assert (await lb.post("/api/v1/contracts/branch", json={**nb, "district_id": world["districts"]["a"]})).status_code == 403
    r = await lb.post("/api/v1/contracts/branch", json={**nb, "district_id": b})
    assert r.status_code == 201, r.text
    br = r.json()
    assert br["parent_id"] == head_id and br["district_id"] == b and br["code"]
    lk = (await lb.get("/api/v1/contracts/lookup", params={"stir": HEAD_STIR})).json()
    assert [(x["id"], x["mine"]) for x in lk["branches"]] == [(br["id"], True)]

    # Filial shartnomasi: rekvizitlar (STIR — bosh tashkilotniki) bosh tashkilotga yoziladi, obyekt — filialga
    ct = (await lb.post("/api/v1/contracts/start", json={"customer_id": br["id"]})).json()
    assert ct["customer"]["name"] == world["customer"].name and ct["customer"]["branch_name"] == nb["name"]
    assert ct["customer"]["stir"] == HEAD_STIR and ct["customer"]["parent_id"] == head_id
    req = {**REQ, "name": world["customer"].name, "stir": HEAD_STIR, "address": nb["address"], "brand": "Avto B"}
    chk = (await lb.post(f"/api/v1/contracts/{ct['id']}/check", json=body(br["id"], requisites=req))).json()
    assert chk["ok"], chk
    r = (await lb.put(f"/api/v1/contracts/{ct['id']}", json=body(br["id"], requisites=req))).json()
    assert r["number"] and r["customer"]["stir"] == HEAD_STIR and r["customer"]["bank"] == REQ["bank"]
    async with sessionmaker() as s:
        h, bb = await s.get(Customer, head_id), await s.get(Customer, br["id"])
        assert h.bank == REQ["bank"] and h.stir == HEAD_STIR and h.address != nb["address"]
        assert bb.stir is None and bb.bank is None and bb.address == nb["address"] and bb.brand == "Avto B"
    dx = await lb.get(f"/api/v1/contracts/{ct['id']}/document", params={"format": "docx"})
    d = Document(io.BytesIO(dx.content))
    text = "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for row in t.rows for c in row.cells])
    assert f"{world['customer'].name} ({nb['name']}) («Avto B»)" in text and nb["address"] in text and HEAD_STIR in text

    # Kartalar: filialda — bosh tashkilot, bosh tashkilotda — filiallar
    admin = await client_factory("admin")
    assert (await lb.get(f"/api/v1/customers/{br['id']}")).json()["head"]["id"] == head_id
    hd = (await admin.get(f"/api/v1/customers/{head_id}")).json()
    assert [x["id"] for x in hd["branches"]] == [br["id"]] and hd["branches"][0]["balance"] == 0
    # Qidiruv: bosh tashkilot STIR'i bo'yicha filial ham topiladi (B tumani xodimiga — faqat filial)
    assert [x["id"] for x in (await lb.get("/api/v1/customers", params={"q": HEAD_STIR})).json()["items"]] == [br["id"]]
    # Qo'shimcha shartnoma so'rovida endi «branch» turi yo'q
    assert (await admin.post("/api/v1/contracts/requests", json={"stir": HEAD_STIR, "kind": "branch"})).status_code == 422


async def test_branch_payment_needs_code_and_coverage_uses_head_stir(world, client_factory, sessionmaker):
    await _setup(world, sessionmaker)
    lb = await _legal_b(world, client_factory)
    br = (await lb.post("/api/v1/contracts/branch", json={"stir": HEAD_STIR, "name": "Filial B", "district_id": world["districts"]["b"]})).json()
    acc = await client_factory("buxgalter")
    day = (T - timedelta(days=1)).strftime("%d.%m.%Y")
    files = _statement([[day, "", HEAD_STIR, 1000, "PP-1"], [day, br["code"], "", 2000, "PP-2"]])
    r = (await acc.post("/api/v1/accounting/payments/import", params={"dry_run": "true"}, files=files)).json()
    assert r["ok"] == 1 and r["total"] == 2000 and [e["error"] for e in r["errors"]] == ["branch_ambiguous"]

    # Qamrov: filialning imzolangan shartnomasi — bosh tashkilot STIR'i qamralgan
    from app.services.stats_topics import _covered_stirs
    async with sessionmaker() as s:
        await s.execute(update(Contract).where(Contract.customer_id == world["customer"].id).values(status="draft"))
        s.add(Contract(customer_id=br["id"], number="SH-B/1", status="signed", type="by_volume",
                       valid_from=T, valid_to=T + timedelta(days=30)))
        await s.commit()
        assert HEAD_STIR in await _covered_stirs(s)
