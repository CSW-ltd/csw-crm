"""Kutilmagan xato (E2): foydalanuvchiga xato turi (`server_bug`, `db_busy`, ...) + so'rov kodi (rid); texnik tafsilot faqat admin /
rol rahbariga; admin Vaziyat panelida `server_error` (takrorlanmaydi). Summa so'z bilan — trillion; yillik hajm / qatnov chegarasi."""
from sqlalchemy import select

from app import middleware
from app.models import SituationEvent
from app.services.invoice_pdf import words_uz
from tests.test_contracts import _new_customer, body, tariffs  # noqa: F401 — ta'rif fixture'i


def test_words_uz_large():
    assert words_uz(1_250_000) == "bir million ikki yuz ellik ming"
    assert words_uz(2_000_000_000_000) == "ikki trillion"
    assert words_uz(1_234_000_000_005_000) == "bir ming ikki yuz o'ttiz to'rt trillion besh ming"


async def test_check_volume_too_big(world, client_factory):
    legal = await client_factory("legal")
    cid = await _new_customer(legal, world)
    r = (await legal.post("/api/v1/contracts/check", json=body(cid, annual_volume=20_000_000))).json()
    assert not r["ok"] and {"field": "annual_volume", "code": "too_big"} in r["errors"]
    assert r["totals"]["words"].startswith("Bir trillion")  # 20 mln m³ × 84 000 — endi qulamaydi
    r = (await legal.post("/api/v1/contracts/check", json=body(cid, type="per_trip", annual_volume=None, annual_trips=50_000))).json()
    assert {"field": "annual_trips", "code": "too_big"} in r["errors"]


async def test_unexpected_error_has_rid(world, client_factory, sessionmaker, monkeypatch):
    legal = await client_factory("legal")
    cid = await _new_customer(legal, world)
    middleware._said.clear()

    def boom(*_a, **_k):
        raise ValueError("maxfiy ichki tafsilot")

    monkeypatch.setattr("app.services.contracts.totals", boom)
    rids = []
    for _ in range(2):
        r = await legal.post("/api/v1/contracts/check", json=body(cid))
        assert r.status_code == 500
        err = r.json()["error"]
        assert err["code"] == "server_bug" and err["details"]["rid"] == r.headers["x-request-id"]
        assert "maxfiy" not in r.text and "tech" not in err["details"]  # oddiy xodimga texnik tafsilot chiqmaydi
        rids.append(err["details"]["rid"])
    assert rids[0] != rids[1]
    async with sessionmaker() as s:
        evs = list((await s.execute(select(SituationEvent).where(SituationEvent.kind == "server_error"))).scalars())
    assert len(evs) == 1  # bir xil xato 10 daqiqada bir marta
    assert "/api/v1/contracts/check" in evs[0].message and "ValueError" in evs[0].message and rids[0] in evs[0].message
    assert "services/contracts.py" in evs[0].message and evs[0].actor_id is not None


async def test_admin_sees_tech_details(world, client_factory, monkeypatch):
    admin = await client_factory("admin")
    cid = await _new_customer(admin, world)
    middleware._said.clear()

    def boom(*_a, **_k):
        raise KeyError("ichki_kalit")

    monkeypatch.setattr("app.services.contracts.totals", boom)
    r = await admin.post("/api/v1/contracts/check", json=body(cid))
    assert r.status_code == 500, r.text
    tech = r.json()["error"]["details"]["tech"]
    assert tech["type"] == "KeyError" and "ichki_kalit" in tech["text"] and tech["where"].startswith("services/")


def test_classify():
    import zipfile

    from sqlalchemy.exc import OperationalError
    from sqlalchemy.exc import TimeoutError as PoolTimeout

    def op(msg):
        return OperationalError("SELECT 1", {}, Exception(msg))
    assert middleware.classify(op("(1205, 'Lock wait timeout exceeded; try restarting transaction')")) == (503, "db_busy")
    assert middleware.classify(op("(1213, 'Deadlock found when trying to get lock')")) == (503, "db_busy")
    assert middleware.classify(op("(2013, 'Lost connection to MySQL server during query')")) == (503, "db_unavailable")
    assert middleware.classify(PoolTimeout("QueuePool limit of size 5 overflow 10 reached")) == (503, "db_unavailable")
    assert middleware.classify(zipfile.BadZipFile("File is not a zip file")) == (422, "file_unreadable")
    assert middleware.classify(ValueError("x")) == (500, "server_bug")
    import httpx
    assert middleware.classify(httpx.ConnectTimeout("t")) == (503, "external_unavailable")


async def test_validation_error_names_field(world, client_factory):
    """E2: pydantic 422 — maydon nomi bilan (oldin frontendda «Kutilmagan xato»)."""
    legal = await client_factory("legal")
    r = await legal.post("/api/v1/contracts/counterparty", json={"stir": "12345678901234", "name": "Test", "district_id": world["districts"]["a"]})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "value_invalid" and err["details"]["field"] == "stir"
    r = await legal.post("/api/v1/contracts/counterparty", json={"stir": "123456789"})
    assert r.json()["error"]["code"] == "value_required"
