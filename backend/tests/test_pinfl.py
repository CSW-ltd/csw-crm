"""J (2026-12-14): JSHSHIR (14 raqam, o'zini o'zi band qilgan) — Excel import va mavjud kontragent bo'yicha so'rov."""
from datetime import date

from sqlalchemy import select

from app.models import Contract, ContractRequest, Customer
from app.models.enums import ContractType
from tests.test_db_errors import _import, _row

PINFL = "31234567890123"


def _se_row(name, pinfl, num, bank="", mfo="", acc=""):
    r = _row(name, pinfl, num, acc)
    r[3], r[7], r[8] = "", bank, mfo  # direktor, bank, MFO — o'zini o'zi band qilganda ixtiyoriy
    return r


async def test_import_self_employed(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    dry, up = await _import(legal, [_se_row("Aliyev Vali", PINFL, "SE-1"),
                                    _se_row("Karimov Ali", "3123456789012", "SE-2"),           # 13 raqam
                                    _se_row("Aliyev Vali", PINFL, "SE-3")])                    # ustma-ust davr — faylda
    errs = {e["line"]: e["error"] for e in dry["errors"]}
    assert dry["ok"] == 1 and errs == {4: "stir", 5: "overlap_in_file"}, dry
    r = await up(False)
    assert r.status_code == 200 and r.json()["created"] == 1, r.text
    async with sessionmaker() as db:
        c = (await db.execute(select(Customer).where(Customer.pinfl == PINFL))).scalar_one()
        assert c.kind == "self_employed" and c.stir is None and c.bank is None
    # ikkinchi marta — shu JSHSHIR bazada: yangi davr o'sha korxonaga (yangi korxona yaratilmaydi)
    nxt = _se_row("Aliyev Vali", PINFL, "SE-5")
    nxt[17], nxt[18], nxt[19] = "01.01.2027", "01.01.2027", "31.12.2027"
    dry, _ = await _import(legal, [nxt])
    assert dry["ok"] == 1 and dry["rows"][0]["existing_customer"] == c.id, dry


async def test_import_pinfl_vs_legal_same_name(world, client_factory):
    legal = await client_factory("legal")
    dry, _ = await _import(legal, [_row("Bir MChJ", "301112223", "L-1", "20208000900123456001")])
    assert dry["ok"] == 1
    _, up = dry, None
    dry, up = await _import(legal, [_row("Bir MChJ", "301112223", "L-1", "20208000900123456001")])
    assert (await up(False)).status_code == 200
    dry, _ = await _import(legal, [_se_row("Bir MChJ", PINFL, "L-2")])  # bazada shu nom — STIR bilan
    assert dry["errors"][0]["error"] == "stir_mismatch", dry


async def test_request_by_pinfl(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    async with sessionmaker() as db:
        c = Customer(fixed_no="A-9001", name="Aliyev Vali", name_key="aliyev vali", district_id=world["districts"]["a"],
                     kind="self_employed", pinfl=PINFL, source="manual")
        db.add(c)
        await db.flush()
        db.add(Contract(customer_id=c.id, number="SE-9", type=ContractType.by_volume, price=84000, annual_volume=10,
                        signed_on=date(2026, 1, 1), valid_from=date(2026, 1, 1), valid_to=date(2026, 12, 31), status="approved",
                        is_active=True, source="manual", created_by_id=world["users"]["legal"]))
        await db.commit()
    r = await legal.post("/api/v1/contracts/requests", json={"stir": PINFL, "kind": "amendment"})
    assert r.status_code in (200, 201), r.text
    async with sessionmaker() as db:
        assert (await db.execute(select(ContractRequest).where(ContractRequest.customer_id == c.id))).scalar_one().kind == "amendment"


async def test_new_company_appeal_pinfl(world, client_factory):
    op = await client_factory("operator")
    body = {"phone": "94 512 11 17", "stir": PINFL, "contact_name": "Aliyev Vali", "district_id": world["districts"]["a"]}
    r = await op.post("/api/v1/appeals/new-company", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["stir"] == PINFL and "JSHSHIR" in r.json()["org_name"]
    r = await op.post("/api/v1/appeals/new-company", json={**body, "stir": "3123456789012"})
    assert r.status_code == 422 and r.json()["error"]["details"]["field"] == "stir"
