"""B1: shartnoma shablonlari bazada, versiyalar bilan — 1-versiya avvalgi shablon bilan aynan bir xil; yangi versiya loyihalarga
ta'sir qiladi, imzolangan (qulflangan) shartnoma o'z versiyasida qoladi; tekshiruv, faollashtirish, ko'rib chiqish. Sun'iy ma'lumot."""
import io
import json
from datetime import date, timedelta

from docx import Document
from sqlalchemy import select, update

from app.models import Contract, ContractTemplateVersion, Customer, Provider
from app.models.enums import ContractType
from app.services import contract_templates as legacy
from app.services import contract_tpl, contracts


def _text(data: bytes) -> str:
    d = Document(io.BytesIO(data))
    return "\n".join(p.text for p in d.paragraphs)


async def test_v1_equals_legacy(world, sessionmaker):
    async with sessionmaker() as db:
        ct = (await db.execute(select(Contract).where(Contract.customer_id == world["customer"].id))).scalar_one()
        cust = await db.get(Customer, ct.customer_id)
        prov = (await db.execute(select(Provider))).scalars().first()
        for cad in (None, "10:01:02:03:04"):
            cust.cadastre = cad
            ctx = contracts.context(ct, cust, prov)
            for build in (legacy.didox, legacy.ommaviy):
                assert contract_tpl.fill(legacy.placeholder_blocks(build), ctx) == json.loads(json.dumps(build(ctx)))
        v = await contract_tpl.active_version(db, None)
        assert v.version == 1 and contract_tpl.blocks_of(v) == legacy.placeholder_blocks(legacy.didox)


async def test_versions_lock_and_editor(world, client_factory, sessionmaker):
    """D1: respublika bo'yicha yagona «Standart» shablon; viloyat («Ommaviy») shabloni arxivda — unda qulflangan shartnoma o'zgarmaydi."""
    admin, legal = await client_factory("admin"), await client_factory("legal")
    assert (await legal.get("/api/v1/admin/contract-templates")).status_code == 403
    async with sessionmaker() as db:
        bte, btk = [(await db.execute(select(Provider.id).where(Provider.code == c))).scalar() for c in ("BTE", "BTK")]
    d = (await admin.get("/api/v1/admin/contract-templates")).json()
    assert [(t["name"], t["provider_id"], t["archived"]) for t in d["templates"]] == [("Standart shartnoma", None, False),
                                                                                     ("Ommaviy shartnoma", bte, True)]
    std = next(t for t in d["templates"] if t["provider_id"] is None)
    omm = next(t for t in d["templates"] if t["provider_id"] == bte)  # Asaka (Andijon) — arxivdagi ommaviy shablon
    v1, o1 = std["versions"][0], omm["versions"][0]
    assert (std["kind"], v1["version"], v1["active"]) == ("main", 1, True)
    assert "customer_name" in d["placeholders"] and "cadastre_clause" in d["placeholders"]
    # eski imzolangan shartnoma — ommaviy 1-versiyada qulflangan; yangi loyiha (Andijonda ham) — Standart
    today = date.today()
    async with sessionmaker() as db:
        await db.execute(update(Contract).where(Contract.customer_id == world["customer"].id).values(template_version_id=o1["id"]))
        draft = Contract(customer_id=world["customer"].id, number="SH-T/9", type=ContractType.monthly, status="draft",
                         valid_from=today + timedelta(days=400), valid_to=today + timedelta(days=700), created_by_id=world["users"]["legal"])
        db.add(draft)
        await db.commit()
        old_id = (await db.execute(select(Contract.id).where(Contract.number == "SH-2026/0001"))).scalar()
        draft_id = draft.id
        assert (await contract_tpl.active_version(db, bte)).id == v1["id"]

    blocks = (await admin.get(f"/api/v1/admin/contract-templates/versions/{v1['id']}")).json()["blocks"]
    assert blocks[0] == ["title", "Шартнома"]
    # arxivdagi shablon tahrirlanmaydi, faollashtirilmaydi
    r = await admin.post(f"/api/v1/admin/contract-templates/{omm['id']}/versions", json={"blocks": blocks})
    assert r.status_code == 409 and r.json()["error"]["code"] == "template_archived"
    assert (await admin.post(f"/api/v1/admin/contract-templates/{omm['id']}/versions/{o1['id']}/activate")).status_code == 409
    # tekshiruv
    bad = [["title", "Yangi {nomalum_kalit}"]] + blocks[1:]
    r = await admin.post(f"/api/v1/admin/contract-templates/{std['id']}/versions", json={"blocks": bad})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_placeholder" and "{nomalum_kalit}" in r.json()["error"]["message"]
    r = await admin.post(f"/api/v1/admin/contract-templates/{std['id']}/versions", json={"blocks": [["table", {"head": ["A", "B"], "rows": [["1"]]}]]})
    assert r.json()["error"]["code"] == "bad_contract_template"
    # yangi versiya
    new = [["title", "YANGI SHARTNOMA {number}"]] + blocks[1:]
    r = await admin.post(f"/api/v1/admin/contract-templates/{std['id']}/versions", json={"blocks": new, "note": "test"})
    assert r.json()["version"] == 2
    doc = lambda cid: legal.get(f"/api/v1/contracts/{cid}/document", params={"format": "docx"})  # noqa: E731
    assert "YANGI SHARTNOMA SH-T/9" in _text((await doc(draft_id)).content)            # loyiha — faol (2-) versiya
    old = _text((await doc(old_id)).content)
    assert "YANGI SHARTNOMA" not in old and "OMMAVIY SHARTNOMA № SH-2026/0001" in old  # qulflangan — arxivdagi ommaviy
    d = (await admin.get("/api/v1/admin/contract-templates")).json()
    std = next(t for t in d["templates"] if t["provider_id"] is None)
    assert [(v["version"], v["active"], v["contracts"]) for v in std["versions"]] == [(2, True, 0), (1, False, 0)]
    # 1-versiyani qayta faollashtirish
    assert (await admin.post(f"/api/v1/admin/contract-templates/{std['id']}/versions/{v1['id']}/activate")).status_code == 204
    assert "YANGI SHARTNOMA" not in _text((await doc(draft_id)).content)
    # imzoga yuborish versiyani qulflaydi
    async with sessionmaker() as db:
        c = await db.get(Contract, draft_id)
        await contract_tpl.lock(db, c, bte)
        await db.commit()
        assert c.template_version_id == v1["id"]
    # ko'rib chiqish (PDF, namuna ma'lumot); viloyat shabloni yaratilmaydi, respublika qo'shimcha shartnoma shabloni — mumkin
    p = await admin.post("/api/v1/admin/contract-templates/preview", json={"blocks": new})
    assert p.status_code == 200 and p.content[:4] == b"%PDF"
    r = await admin.post("/api/v1/admin/contract-templates", json={"provider_id": btk, "kind": "main", "name": "Viloyat shabloni"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "single_template"
    async with sessionmaker() as db:
        n = (await db.execute(select(ContractTemplateVersion))).scalars().all()
    r = await admin.post("/api/v1/admin/contract-templates", json={"provider_id": None, "kind": "amendment", "name": "Qo'shimcha"})
    assert r.status_code == 200
    assert (await admin.post("/api/v1/admin/contract-templates", json={"provider_id": None, "kind": "amendment", "name": "Takror"})).status_code == 409
    async with sessionmaker() as db:
        assert len((await db.execute(select(ContractTemplateVersion))).scalars().all()) == len(n) + 1
        v = await contract_tpl.active_version(db, btk, "amendment")
        assert v.version == 1 and contract_tpl.blocks_of(v)[0] == ["title", "Шартнома"]  # faol standart versiyadan nusxa
