"""PR #17: «Yangi shartnoma» jarayoni — forma, tekshirish, raqam, hujjat (PDF/DOCX), imzolash, buxgalter tasdig'i/qaytarish, hisob-kitob."""
import io
from datetime import date, timedelta

from docx import Document
import pytest
from sqlalchemy import select, update

from app.db.base import utcnow
from app.models import OrderForm, Request
from app.models.enums import RequestStatus
from app.services.contracts import months_between, totals
from app.models.enums import ContractType
from tests.test_accounting import _setup

T = date.today()


@pytest.fixture(autouse=True)
async def tariffs(world, sessionmaker):
    """Ikkala viloyatga ta'rif: 84 000 so'm/m³ (QQS bilan)."""
    from app.models import District, Tariff
    async with sessionmaker() as s:
        for rid in {d.region_id for d in (await s.execute(select(District))).scalars()}:
            s.add(Tariff(region_id=rid, price=84000, valid_from=date(T.year - 1, 1, 1)))
        await s.commit()
REQ = {"name": "\"Yangi Test\" MChJ", "stir": "309111222", "director": "Aliyev Vali", "phone": "90 123 45 67",
       "legal_address": "Asaka sh., Bog'bon ko'chasi 5", "address": "Asaka sh., Bog'bon ko'chasi 5", "bank": "DEMO bank",
       "mfo": "00873", "account": "20208000900123456001", "oked": "56290", "cadastre": "17:15:41:01:02:0001",
       "lat": 40.6415, "lng": 72.2390}


def body(cid, **kw):
    b = {"customer_id": cid, "requisites": dict(REQ), "type": "by_volume", "price": 84000, "annual_volume": 100,
         "valid_from": str(T - timedelta(days=20)), "valid_to": str(T.replace(month=12, day=31) if T.month < 12 else T + timedelta(days=200)),
         "place": "Asaka tumani", "sign_method": "electronic"}
    b.update(kw)
    return b


async def _new_customer(legal, world) -> int:
    r = await legal.post("/api/v1/customers", json={"name": "Yangi Test MChJ", "district_id": world["districts"]["a"]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_totals_vat_inside():
    t = totals(ContractType.by_volume, 84000, 142.92, None, None, None)
    assert str(t["total"]) == "12005280.00" and str(t["vat"]) == "1286280.00" and str(t["unit_net"]) == "75000.00"
    assert months_between(date(2026, 3, 1), date(2026, 12, 31)) == 10


async def test_full_flow(world, client_factory, sessionmaker):
    await _setup(world, sessionmaker)  # buxgalter foydalanuvchisi
    legal, acc, gps, op = [await client_factory(u) for u in ("legal", "buxgalter", "gps", "operator")]
    cid = await _new_customer(legal, world)
    # Tekshirish: rekvizitlar yetishmasa — maydonlar bo'yicha xatolar
    bad = body(cid, requisites={"name": "X MChJ", "stir": "12"}, annual_volume=None)
    r = (await legal.post("/api/v1/contracts/check", json=bad)).json()
    fields = {e["field"] for e in r["errors"]}
    assert not r["ok"] and {"stir", "director", "account", "mfo", "phone", "annual_volume"} <= fields
    r = (await legal.post("/api/v1/contracts/check", json=body(cid))).json()
    assert r["ok"] and r["totals"]["total"] == 8_400_000 and r["totals"]["words"].startswith("Sakkiz million")
    assert (await op.post("/api/v1/contracts/check", json=body(cid))).status_code == 403
    # Saqlash: ichki raqam viloyat bo'yicha, loyiha — faol emas
    r = await legal.post("/api/v1/contracts", json=body(cid))
    assert r.status_code == 201, r.text
    ct = r.json()
    assert ct["number"] == f"BTE-{(T - timedelta(days=20)).year}/00001" and ct["status"] == "draft" and not ct["is_active"]
    assert ct["customer"]["account"] == REQ["account"] and ct["customer"]["phone"] == "+998 90 123-45-67"
    # Hujjat: PDF (loyiha belgisi bilan) va DOCX
    pdf = await legal.get(f"/api/v1/contracts/{ct['id']}/document", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    dx = await legal.get(f"/api/v1/contracts/{ct['id']}/document", params={"format": "docx"})
    text = "\n".join(p.text for p in Document(io.BytesIO(dx.content)).paragraphs)
    assert "Шартнома №" in text and "OMMAVIY" not in text and "Sakkiz million" in text and REQ["cadastre"] in text  # D1: yagona shablon
    # B2: elektron — to'g'ridan «imzolandi» yo'q; avval buxgalter tekshiruvi
    r = await legal.post(f"/api/v1/contracts/{ct['id']}/sign", data={"sign_method": "electronic"})
    assert r.json()["error"]["code"] == "use_review"
    ct = (await legal.post(f"/api/v1/contracts/{ct['id']}/review")).json()
    assert ct["status"] == "review" and not ct["is_active"]
    # Yuborilgan shartnoma o'zgartirilmaydi; yangi ustma-ust shartnoma — xato (tekshiruvdagi ham hisobga olinadi)
    assert (await legal.put(f"/api/v1/contracts/{ct['id']}", json=body(cid))).json()["error"]["code"] == "contract_locked"
    r = (await legal.post("/api/v1/contracts/check", json=body(cid))).json()
    assert {"field": "valid_from", "code": "overlap"} in r["errors"]
    # Buxgalter navbati; legal tekshira olmaydi; ruxsatsiz Didox ID kiritilmaydi
    q = (await acc.get("/api/v1/contracts", params={"status": "review"})).json()
    assert any(x["id"] == ct["id"] for x in q["items"])
    assert (await legal.post(f"/api/v1/contracts/{ct['id']}/review-ok")).status_code == 403
    assert (await legal.post(f"/api/v1/contracts/{ct['id']}/send", json={"didox_id": "e0f94e102ced"})).json()["error"]["code"] == "contract_not_ready"
    assert (await gps.get("/api/v1/contracts")).status_code == 403
    # Oldindan tekshiruvda qaytarish (izoh bilan) → legal tuzatadi → qayta tekshiruvga
    r = (await acc.post(f"/api/v1/contracts/{ct['id']}/return", json={"comment": "Narx noto'g'ri"})).json()
    assert r["status"] == "returned" and r["return_comment"] == "Narx noto'g'ri" and not r["is_active"]
    r = await legal.put(f"/api/v1/contracts/{ct['id']}", json=body(cid, annual_volume=120))
    assert r.status_code == 200 and r.json()["price"] == 84000 and r.json()["annual_volume"] == 120
    r = (await legal.post(f"/api/v1/contracts/{ct['id']}/review")).json()
    assert r["status"] == "review" and r["return_comment"] is None
    r = (await acc.post(f"/api/v1/contracts/{ct['id']}/review-ok")).json()
    assert r["status"] == "ready" and r["reviewed_at"]
    # Legal Didox'da yubordi — ID; noto'g'ri ID rad etiladi
    assert (await legal.post(f"/api/v1/contracts/{ct['id']}/send", json={"didox_id": "e0f9 4e1"})).json()["error"]["code"] == "bad_didox_id"
    r = (await legal.post(f"/api/v1/contracts/{ct['id']}/send", json={"didox_id": "e0f94e102ced"})).json()
    assert r["status"] == "sent" and r["platform"] == "didox" and r["platform_id"] == "e0f94e102ced" and not r["is_active"]
    assert (await acc.post(f"/api/v1/contracts/{ct['id']}/approve", json={})).json()["error"]["code"] == "contract_not_signed"
    # Viloyatda Didox ulanishi yo'q — legal «kontragent imzoladi»ni qo'lda belgilaydi
    assert (await legal.get(f"/api/v1/contracts/{ct['id']}")).json()["didox_auto"] is False
    r = (await legal.post(f"/api/v1/contracts/{ct['id']}/mark-signed", json={"signed_on": str(T)})).json()
    assert r["status"] == "signed" and r["signed_on"] == str(T) and not r["is_active"]
    # Buxgalter yakuniy tasdig'i: Didox ID allaqachon bor; tasdiqlangach faol, raqam — platforma ID
    r = (await acc.post(f"/api/v1/contracts/{ct['id']}/approve", json={})).json()
    assert r["status"] == "approved" and r["is_active"] and r["display_number"] == "e0f94e102ced" and r["signed_on"] == str(T)
    assert [e["action"] for e in r["events"]] == ["created", "review", "returned", "edited", "review", "review_ok", "sent", "didox_signed",
                                                   "approved"]
    c = (await legal.get(f"/api/v1/customers/{cid}")).json()
    assert c["missing_fields"] == [] and c["new_contract"] is True


async def test_pending_not_billed_until_approved(world, client_factory, sessionmaker):
    await _setup(world, sessionmaker)
    legal, acc = await client_factory("legal"), await client_factory("buxgalter")
    cid = await _new_customer(legal, world)
    ct = (await legal.post("/api/v1/contracts", json=body(cid, sign_method="paper"))).json()
    # Qog'ozda: skansiz «Imzolandi» bo'lmaydi — «Tugallanmagan»da skan kutadi
    r = await legal.post(f"/api/v1/contracts/{ct['id']}/sign", data={"signed_on": str(T), "sign_method": "paper"})
    assert r.json()["error"]["code"] == "paper_reason_required"
    r = await legal.post(f"/api/v1/contracts/{ct['id']}/sign", data={"signed_on": str(T), "sign_method": "paper", "paper_reason": "other",
                                                                      "paper_note": "-"})
    assert r.json()["error"]["code"] == "paper_note_required"
    r = await legal.post(f"/api/v1/contracts/{ct['id']}/sign", data={"signed_on": str(T), "sign_method": "paper", "paper_reason": "no_eri"})
    assert r.json()["error"]["code"] == "scan_required_paper"
    assert (await legal.get(f"/api/v1/contracts/{ct['id']}")).json()["awaiting_scan"]
    bad = await legal.post(f"/api/v1/contracts/{ct['id']}/sign", data={"signed_on": str(T), "sign_method": "paper", "paper_reason": "no_eri"},
                           files={"file": ("s.png", b"png", "image/png")})
    assert bad.json()["error"]["code"] == "bad_scan"
    ct = (await legal.post(f"/api/v1/contracts/{ct['id']}/sign", data={"signed_on": str(T), "sign_method": "paper", "paper_reason": "no_eri"},
                           files={"file": ("s.pdf", b"%PDF-1.4", "application/pdf")})).json()
    assert ct["status"] == "signed" and ct["platform_id"] is None and ct["has_scan"] and not ct["awaiting_scan"]
    assert ct["paper_reason"] == "no_eri"
    # Shu korxonaga bajarilgan murojaat (5 m³)
    rid = world["requests"][2]
    async with sessionmaker() as s:
        await s.execute(update(Request).where(Request.id == rid).values(customer_id=cid, contract_id=ct["id"], status=RequestStatus.done,
                                                                        finished_at=utcnow() - timedelta(days=1)))
        s.add(OrderForm(request_id=rid, number="7777777", print_count=1, volume_m3=5, waste_kind="solid",
                        closed_at=utcnow() - timedelta(days=1), closed_via="form"))
        await s.commit()
    month = {"month": str((T - timedelta(days=1)).replace(day=1))}
    f = (await acc.get("/api/v1/accounting/order-forms", params=month)).json()
    item = next(x for x in f["items"] if x["customer_id"] == cid)
    assert item["pending"] and item["amount"] == 0 and f["pending"] >= 1
    g = (await acc.post("/api/v1/accounting/invoices/generate", params=month)).json()
    assert g["pending_forms"] >= 1
    invs = (await acc.get("/api/v1/accounting/invoices", params=month)).json()["items"]
    assert not any(i["customer_id"] == cid for i in invs)
    row = next((x for x in (await acc.get("/api/v1/accounting/companies")).json()["items"] if x["customer_id"] == cid), None)
    assert row is not None and row["debit"] == 0
    # Tasdiqdan keyin — hisobga kiradi (5 m³ × 84 000)
    await acc.post(f"/api/v1/contracts/{ct['id']}/approve")
    row = next(x for x in (await acc.get("/api/v1/accounting/companies")).json()["items"] if x["customer_id"] == cid)
    assert row["debit"] == 420_000
    await acc.post("/api/v1/accounting/invoices/generate", params=month)
    inv = next(i for i in (await acc.get("/api/v1/accounting/invoices", params=month)).json()["items"] if i["customer_id"] == cid)
    assert inv["total"] == 420_000
    lst = (await acc.get("/api/v1/contracts", params={"q": "Yangi"})).json()["items"]
    assert lst[0]["used_m3"] == 5 and lst[0]["usage_pct"] == 5.0


async def test_draft_delete_and_scope(world, client_factory):
    legal = await client_factory("legal")
    cid = await _new_customer(legal, world)
    ct = (await legal.post("/api/v1/contracts", json=body(cid))).json()
    # PR #22: izohsiz o'chmaydi
    r = await legal.post(f"/api/v1/contracts/{ct['id']}/delete", json={"reason": " "})
    assert r.json()["error"]["code"] == "reason_required"
    assert (await legal.get(f"/api/v1/contracts/{ct['id']}")).status_code == 200
    assert (await legal.post(f"/api/v1/contracts/{ct['id']}/delete", json={"reason": "Korxona boshqa tumanga o'tdi"})).status_code == 204
    assert (await legal.get(f"/api/v1/contracts/{ct['id']}")).status_code == 404
    assert not any(x["id"] == ct["id"] for x in (await legal.get("/api/v1/contracts")).json()["items"])
    # Avtomatik raqam qayta berilmaydi
    ct2 = (await legal.post("/api/v1/contracts", json=body(cid))).json()
    assert ct2["number"] != ct["number"] and ct2["number"].endswith("00002"), ct2["number"]
    # Surxondaryo (BTK) — Didox shabloni
    r = await legal.post("/api/v1/customers", json={"name": "Termiz Test MChJ", "district_id": world["districts"]["b"]})
    ct = (await legal.post("/api/v1/contracts", json=body(r.json()["id"], requisites={**REQ, "stir": "309111333"}))).json()
    assert ct["number"].startswith("BTK-")
    dx = await legal.get(f"/api/v1/contracts/{ct['id']}/document", params={"format": "docx"})
    text = "\n".join(p.text for p in Document(io.BytesIO(dx.content)).paragraphs)
    assert "Шартнома №" in text and "Sakkiz million" in text and "11.5." in text and "mulk huquqi asosida tegishli" in text


async def test_brand_name(world, client_factory):
    """D1: brend nomi ixtiyoriy — korxonada saqlanadi, qidiruvda topiladi, shartnoma matnida yuridik nomdan keyin qavsda."""
    legal = await client_factory("legal")
    cid = await _new_customer(legal, world)
    ct = (await legal.post("/api/v1/contracts", json=body(cid, requisites={**REQ, "brand": "  Lazzat  "}))).json()
    assert ct["customer"]["brand"] == "Lazzat"
    assert [x["id"] for x in (await legal.get("/api/v1/contracts", params={"q": "lazz"})).json()["items"]] == [ct["id"]]
    assert (await legal.get("/api/v1/customers", params={"q": "Lazzat"})).json()["items"][0]["brand"] == "Lazzat"
    dx = await legal.get(f"/api/v1/contracts/{ct['id']}/document", params={"format": "docx"})
    text = "\n".join(p.text for p in Document(io.BytesIO(dx.content)).paragraphs)
    assert "\"Yangi Test\" MChJ («Lazzat»)" in text
    r = await legal.post("/api/v1/customers", json={"name": "Boshqa Test MChJ", "district_id": world["districts"]["a"]})
    ct2 = (await legal.post("/api/v1/contracts", json=body(r.json()["id"], requisites={**REQ, "stir": "309111444"}))).json()
    assert ct2["customer"]["brand"] is None


async def test_list_counts_and_filters(world, client_factory):
    """D1: sahifalash (limit/offset), holatlar soni (cheklovsiz), manba va imzo usuli filtrlari."""
    legal = await client_factory("legal")
    ids = []
    for i in range(3):
        r = await legal.post("/api/v1/customers", json={"name": f"Sahifa {i} MChJ", "district_id": world["districts"]["a"]})
        ids.append((await legal.post("/api/v1/contracts", json=body(r.json()["id"], requisites={**REQ, "stir": f"30922200{i}"},
                                                                     sign_method="paper" if i else "electronic"))).json()["id"])
    c = (await legal.get("/api/v1/contracts/counts")).json()
    assert c["draft"] == 3 and c["all"] == sum(v for k, v in c.items() if k != "all")
    p1 = (await legal.get("/api/v1/contracts", params={"status": "draft", "limit": 2, "offset": 0})).json()
    p2 = (await legal.get("/api/v1/contracts", params={"status": "draft", "limit": 2, "offset": 2})).json()
    assert p1["total"] == p2["total"] == 3 and len(p1["items"]) == 2 and len(p2["items"]) == 1
    assert {x["id"] for x in p1["items"] + p2["items"]} == set(ids)
    assert (await legal.get("/api/v1/contracts/counts", params={"sign": "paper", "source": "flow"})).json()["draft"] == 2
    el = (await legal.get("/api/v1/contracts", params={"sign": "electronic", "status": "draft"})).json()
    assert [x["id"] for x in el["items"]] == [ids[0]]
    assert (await legal.get("/api/v1/contracts/counts", params={"source": "existing"})).json().get("draft", 0) == 0
    assert (await legal.get("/api/v1/contracts", params={"sign": "x"})).status_code == 422


async def test_panel_kpis(world, client_factory, sessionmaker):
    """S8: shartnomalar paneli — toifalar (davrda kiritilgan), «Kiritilgan» hafta / oy / yil, cat filtri, doira."""
    from datetime import timedelta
    from sqlalchemy import update
    from app.db.base import utcnow
    from app.models import Contract, Customer
    legal = await client_factory("legal")
    b0 = (await legal.get("/api/v1/contracts/kpis", params={"period": "month"})).json()  # demo dunyodagi shartnomalar — boshlang'ich
    z = lambda k: b0["cats"][k]  # noqa: E731
    ids, cids = [], []
    for i in range(4):
        r = await legal.post("/api/v1/customers", json={"name": f"Panel {i} MChJ", "district_id": world["districts"]["a"]})
        cids.append(r.json()["id"])
        ids.append((await legal.post("/api/v1/contracts", json=body(r.json()["id"], requisites={**REQ, "stir": f"30922210{i}"},
                                                                     sign_method="paper" if i else "electronic"))).json()["id"])
    async with sessionmaker() as s:
        await s.execute(update(Contract).where(Contract.id == ids[0]).values(status="review"))
        await s.execute(update(Contract).where(Contract.id == ids[1]).values(status="signed"))
        await s.execute(update(Contract).where(Contract.id == ids[2]).values(status="approved"))
        # legal nuqta kiritgan — «kutilmoqda» (pending); 0 va 1 — joylashuvsiz
        await s.execute(update(Customer).where(Customer.id.in_(cids[:2])).values(location_status="none", lat=None, lng=None))
        # 4-shartnoma — o'tgan yil kiritilgan: joriy oy / yil davrida ko'rinmaydi
        await s.execute(update(Contract).where(Contract.id == ids[3]).values(created_at=utcnow() - timedelta(days=400)))
        await s.commit()
    k = (await legal.get("/api/v1/contracts/kpis", params={"period": "month"})).json()
    c = k["cats"]
    assert (c["review"], c["signed_paper"], c["signed_el"], c["approved"], c["all"]) == (
        z("review") + 1, z("signed_paper") + 1, z("signed_el"), z("approved") + 1, z("all") + 3)
    assert (c["loc_pending"], c["loc_none"], c["draft"]) == (z("loc_pending") + 1, z("loc_none") + 2, z("draft"))
    assert k["entered"]["year"] == b0["entered"]["year"] + 3 and k["entered"]["month"] == b0["entered"]["month"] + 3
    old = (utcnow() - timedelta(days=400)).date()
    ko = (await legal.get("/api/v1/contracts/kpis", params={"period": "year", "from": f"{old.year}-01-01"})).json()
    assert ko["cats"]["all"] >= 1 and ko["from"] == f"{old.year}-01-01"
    lo = (await legal.get("/api/v1/contracts", params={"period": "year", "from": f"{old.year}-01-01"})).json()
    assert ids[3] in {x["id"] for x in lo["items"]}
    r = (await legal.get("/api/v1/contracts", params={"cat": "loc_none", "period": "month"})).json()
    assert {ids[0], ids[1]} <= {x["id"] for x in r["items"]} and ids[2] not in {x["id"] for x in r["items"]}
    assert (await legal.get("/api/v1/contracts", params={"cat": "xyz"})).status_code == 422
    # tuman filtri: b tumanida bizning shartnomalar yo'q
    k2 = (await legal.get("/api/v1/contracts/kpis", params={"period": "month", "district_id": world["districts"]["b"]})).json()
    assert k2["cats"]["review"] == 0 or k2["cats"]["all"] < c["all"]
