"""Kutilmagan xato (500): foydalanuvchiga `internal` + so'rov kodi (rid), ichki tafsilot chiqmaydi, admin Vaziyat panelida `server_error`
(takrorlanmaydi). Summa so'z bilan — trillion; yillik hajm / qatnov chegarasi."""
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
        assert err["code"] == "internal" and err["details"]["rid"] == r.headers["x-request-id"]
        assert "maxfiy" not in r.text
        rids.append(err["details"]["rid"])
    assert rids[0] != rids[1]
    async with sessionmaker() as s:
        evs = list((await s.execute(select(SituationEvent).where(SituationEvent.kind == "server_error"))).scalars())
    assert len(evs) == 1  # bir xil xato 10 daqiqada bir marta
    assert "/api/v1/contracts/check" in evs[0].message and "ValueError" in evs[0].message and rids[0] in evs[0].message
    assert "services/contracts.py" in evs[0].message and evs[0].actor_id is not None
