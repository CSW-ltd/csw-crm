"""B2: Didox ulanishlari (admin, parol shifrlangan, javobda qaytmaydi) va «Kontragentga yuborildi» holatini avtomatik o'qish —
sun'iy Didox (mock): parol «mock-ok», ID oxiri «-S» imzolangan, «-R» rad etilgan. Sun'iy ma'lumot."""
from sqlalchemy import select

from app.didox import client as dclient
from app.models import Contract, DidoxAccount, Notification, Provider, SituationEvent
from app.services import didox
from tests.test_accounting import _setup
from tests.test_contracts import _new_customer, body, tariffs  # noqa: F401 — ta'rif (autouse)


def test_parse_status_shapes():
    assert dclient.parse({"doc_status": 2}).state == "signed"
    assert dclient.parse({"data": {"document": {"status": "3"}}}).state == "rejected"
    assert dclient.parse({"document": {"doc_status": 1, "updated": "2026-12-01 10:00"}}).signed_on == "2026-12-01"
    assert dclient.parse({"x": 1}).state == "sent"


async def test_accounts_and_poll(world, client_factory, sessionmaker):
    await _setup(world, sessionmaker)
    admin, legal, acc = [await client_factory(u) for u in ("admin", "legal", "buxgalter")]
    async with sessionmaker() as db:
        bte = (await db.execute(select(Provider.id).where(Provider.code == "BTE"))).scalar()
    assert (await legal.get("/api/v1/admin/didox")).status_code == 403
    # noto'g'ri parol — «invalid» va adminlarga ogohlantirish; to'g'risi — «ok»
    r = (await admin.post("/api/v1/admin/didox", json={"provider_id": bte, "inn": "300000000", "password": "xato"})).json()
    assert r["status"] == "invalid" and r["has_password"] and "password" not in r
    r = (await admin.post("/api/v1/admin/didox", json={"provider_id": bte, "inn": "300000000", "password": "mock-ok"})).json()
    assert r["status"] == "ok"
    lst = (await admin.get("/api/v1/admin/didox")).json()
    assert lst["mode"] == "mock" and len(lst["items"]) == 1 and "password_enc" not in str(lst)
    async with sessionmaker() as db:
        a = (await db.execute(select(DidoxAccount))).scalar_one()
        assert a.password_enc and "mock-ok" not in a.password_enc
        kinds = [k for (k,) in (await db.execute(select(SituationEvent.kind))).all()]
        assert "didox_down" in kinds and "didox_ok" in kinds

    cid = await _new_customer(legal, world)
    ct = (await legal.post("/api/v1/contracts", json=body(cid))).json()
    await legal.post(f"/api/v1/contracts/{ct['id']}/review")
    await acc.post(f"/api/v1/contracts/{ct['id']}/review-ok")
    r = (await legal.post(f"/api/v1/contracts/{ct['id']}/send", json={"didox_id": "DOC0001-R"})).json()
    assert r["status"] == "sent"
    d = (await legal.get(f"/api/v1/contracts/{ct['id']}")).json()
    assert d["didox_auto"] is True
    assert (await legal.post(f"/api/v1/contracts/{ct['id']}/mark-signed", json={})).json()["error"]["code"] == "didox_auto"
    # rad etildi → qaytarilgan (izoh bilan), legal'ga bildirishnoma
    assert (await admin.post("/api/v1/admin/didox/poll")).json()["changed"] == 1
    d = (await legal.get(f"/api/v1/contracts/{ct['id']}")).json()
    assert d["status"] == "returned" and "rad etdi" in d["return_comment"] and d["didox_state"] == "rejected"
    # qayta: tekshiruv → ruxsat → yangi ID → imzolandi (avtomatik) → buxgalter tasdig'i
    await legal.post(f"/api/v1/contracts/{ct['id']}/review")
    await acc.post(f"/api/v1/contracts/{ct['id']}/review-ok")
    await legal.post(f"/api/v1/contracts/{ct['id']}/send", json={"didox_id": "DOC0002"})
    async with sessionmaker() as db:
        assert await didox.poll(db) == 0  # hali kutilmoqda
        c = await db.get(Contract, ct["id"])
        c.platform_id = "DOC0002-S"
        await db.commit()
        assert await didox.poll(db) == 1
    d = (await acc.get(f"/api/v1/contracts/{ct['id']}")).json()
    assert d["status"] == "signed" and d["didox_state"] == "signed" and d["signed_on"] and not d["is_active"]
    d = (await acc.post(f"/api/v1/contracts/{ct['id']}/approve", json={})).json()
    assert d["status"] == "approved" and d["is_active"]
    acts = [e["action"] for e in d["events"]]
    assert acts.count("didox_rejected") == 1 and acts.count("didox_signed") == 1
    async with sessionmaker() as db:
        kinds = {k for (k,) in (await db.execute(select(Notification.kind))).all()}
        assert {"contract_ready", "contract_didox_rejected", "contract_didox_signed", "contract_approved"} <= kinds
    # ulanish o'chirilsa — qo'lda belgilash mumkin
    aid = (await admin.get("/api/v1/admin/didox")).json()["items"][0]["id"]
    assert (await admin.delete(f"/api/v1/admin/didox/{aid}")).status_code == 204
    assert (await admin.get("/api/v1/admin/didox")).json()["items"] == []
