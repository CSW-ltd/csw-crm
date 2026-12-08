"""D2b: o'zini o'zi band qilganlar — JSHSHIR (14) bilan, bank rekvizitlarisiz, shartnomada karta orqali to'lov bandi."""
import io
import json
from datetime import date

from docx import Document
from sqlalchemy import select

from app.models import ContractTemplate, ContractTemplateVersion, District, Tariff
from app.services import contract_tpl
from tests.test_contracts import REQ, body

PINFL = "31234567890123"
SE_REQ = {**REQ, "name": "Valiyev Ali Karimovich", "kind": "self_employed", "stir": None, "pinfl": PINFL, "director": None,
          "bank": None, "mfo": None, "account": None, "oked": None}


async def _prepare(sessionmaker, world):
    """Ta'rif va «Standart» shablonining D2b versiyasi (prod'da 0042 migratsiyasi qiladi)."""
    async with sessionmaker() as s:
        for k in ("a", "b"):
            d = await s.get(District, world["districts"][k])
            s.add(Tariff(region_id=d.region_id, price=84000, valid_from=date(date.today().year - 1, 1, 1)))
        await contract_tpl.ensure_defaults(s)
        v = (await s.execute(select(ContractTemplateVersion).join(ContractTemplate)
                             .where(ContractTemplate.provider_id.is_(None), ContractTemplateVersion.is_active.is_(True)))).scalars().first()
        blocks, changed = contract_tpl.with_self_employed(json.loads(v.blocks))
        assert changed
        v.is_active = False
        s.add(ContractTemplateVersion(template_id=v.template_id, version=v.version + 1, is_active=True, blocks=json.dumps(blocks, ensure_ascii=False)))
        await s.commit()


def test_with_self_employed_is_idempotent():
    from app.services import contract_templates as legacy
    base = legacy.placeholder_blocks(legacy.DEFAULT[1])
    once, changed = contract_tpl.with_self_employed(base)
    assert changed and ["p", "{payment_clause}"] in once
    assert ["{customer_id_label}", "{customer_id}"] in next(b for b in once if b[0] == "req")[1]["right"]
    again, changed2 = contract_tpl.with_self_employed(once)
    assert not changed2 and again == once
    assert contract_tpl.validate(once)  # yangi o'rinbosarlar ma'lum


async def _doc_text(legal, ct_id) -> str:
    dx = await legal.get(f"/api/v1/contracts/{ct_id}/document", params={"format": "docx"})
    d = Document(io.BytesIO(dx.content))
    return "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])


async def test_self_employed_contract_flow(world, client_factory, sessionmaker):
    await _prepare(sessionmaker, world)
    legal = await client_factory("legal")
    a = world["districts"]["a"]
    # Lookup: 14 raqam — JSHSHIR; bazada yo'q
    assert (await legal.get("/api/v1/contracts/lookup", params={"stir": PINFL})).json()["customer"] is None
    assert (await legal.get("/api/v1/contracts/lookup", params={"stir": "123"})).status_code == 422
    # Kontragent JSHSHIR bilan — o'zini o'zi band qilgan
    r = await legal.post("/api/v1/contracts/counterparty", json={"pinfl": PINFL, "name": SE_REQ["name"], "district_id": a})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert (await legal.post("/api/v1/contracts/counterparty", json={"name": "XY", "district_id": a})).json()["error"]["code"] == "stir_required"
    lk = (await legal.get("/api/v1/contracts/lookup", params={"stir": PINFL})).json()
    assert lk["customer"]["id"] == cid and lk["customer"]["kind"] == "self_employed"
    cust = (await legal.get(f"/api/v1/customers/{cid}")).json()
    assert cust["kind"] == "self_employed" and cust["pinfl"] == PINFL and cust["stir"] is None

    ct = (await legal.post("/api/v1/contracts/start", json={"customer_id": cid})).json()
    # JSHSHIR noto'g'ri — xato; bank, MFO, hisob, rahbar, STIR — ixtiyoriy
    chk = (await legal.post(f"/api/v1/contracts/{ct['id']}/check", json=body(cid, requisites={**SE_REQ, "pinfl": "123"}))).json()
    assert {"field": "pinfl", "code": "pinfl"} in chk["errors"]
    chk = (await legal.post(f"/api/v1/contracts/{ct['id']}/check", json=body(cid, requisites=SE_REQ))).json()
    assert chk["ok"], chk
    # Bank rekvizitlari kiritilsa — formati tekshiriladi
    chk = (await legal.post(f"/api/v1/contracts/{ct['id']}/check", json=body(cid, requisites={**SE_REQ, "mfo": "12"}))).json()
    assert {"field": "mfo", "code": "mfo"} in chk["errors"]
    r = (await legal.put(f"/api/v1/contracts/{ct['id']}", json=body(cid, requisites=SE_REQ))).json()
    assert r["number"] and r["customer"]["kind"] == "self_employed" and r["customer"]["pinfl"] == PINFL
    text = await _doc_text(legal, ct["id"])
    assert "ЖШШИР" in text and PINFL in text and "plastik kartasi orqali" in text and "plastik karta orqali" in text

    # Boshqa korxona shu JSHSHIR bilan — band
    cid2 = (await legal.post("/api/v1/customers", json={"name": "Ikkinchi shaxs", "district_id": a})).json()["id"]
    ct2 = (await legal.post("/api/v1/contracts/start", json={"customer_id": cid2})).json()
    chk = (await legal.post(f"/api/v1/contracts/{ct2['id']}/check", json=body(cid2, requisites={**SE_REQ, "name": "Ikkinchi shaxs"}))).json()
    assert {"field": "pinfl", "code": "pinfl_taken"} in chk["errors"]

    # Ro'yxat: tur bo'yicha filtr va JSHSHIR bo'yicha qidiruv
    items = (await legal.get("/api/v1/customers", params={"kind": "self_employed"})).json()["items"]
    assert [x["id"] for x in items] == [cid]
    assert [x["id"] for x in (await legal.get("/api/v1/customers", params={"q": PINFL})).json()["items"]] == [cid]


async def test_legal_entity_document_has_stir_and_no_payment_clause(world, client_factory, sessionmaker):
    await _prepare(sessionmaker, world)
    legal = await client_factory("legal")
    cid = (await legal.post("/api/v1/customers", json={"name": "Yuridik MChJ", "district_id": world["districts"]["a"]})).json()["id"]
    ct = (await legal.post("/api/v1/contracts/start", json={"customer_id": cid})).json()
    chk = (await legal.post(f"/api/v1/contracts/{ct['id']}/check", json=body(cid, requisites={**REQ, "pinfl": PINFL}))).json()
    assert chk["ok"], chk  # yuridik shaxsda JSHSHIR e'tiborga olinmaydi
    # Yuridik shaxsda STIR majburiy
    chk = (await legal.post(f"/api/v1/contracts/{ct['id']}/check", json=body(cid, requisites={**REQ, "stir": None}))).json()
    assert {"field": "stir", "code": "stir"} in chk["errors"]
    r = (await legal.put(f"/api/v1/contracts/{ct['id']}", json=body(cid))).json()
    assert r["customer"]["kind"] == "legal" and r["customer"]["pinfl"] is None
    text = await _doc_text(legal, ct["id"])
    assert "СТИР" in text and REQ["stir"] in text and "plastik kartasi" not in text and "ЖШШИР" not in text
