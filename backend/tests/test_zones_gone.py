"""Ommaviy o'chirishdan himoya (G1a, 2026-12-22): SmartGPS'da geozonalar birdan ko'p yo'qolsa — CRM'da faol qoladi (gone_at),
admin Vaziyat + bildirishnoma, «Tasdiqlash» / «Saqlab turish»; kam o'chirish — avvalgidek; mahalla bog'lanishi o'chirilmaydi.
Faqat sun'iy ma'lumot (app/gps/mock_server.py)."""
import copy
from types import SimpleNamespace as NS

import pytest
from httpx import ASGITransport
from sqlalchemy import func, select

from app.gps import mock_server
from app.gps_worker import tick
from app.models import Geozone, MahallaGeozone, Notification, SituationEvent
from app.scenarios import zones_gone as sc
from app.services.gps import zones_gone

SERVER = "http://gps-mock:8765"
T = ASGITransport(app=mock_server.app)
CENTER = (40.6415, 72.2390)


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    zones = mock_server.scenario_zones(CENTER)
    mock_server.STATE["zones"].update(zones)
    mock_server.STATE["zgroups"][mock_server.SCENARIO_GROUP] = {"id": mock_server.SCENARIO_GROUP, "n": "[TEST] YURIDIKLAR", "zns": sorted(zones)}
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


def test_plan_thresholds():
    act = {i: NS(gone_at=None) for i in range(100)}
    assert zones_gone.plan(act, set(range(95))) == (set(), 5, False)             # 5% — kundalik o'chirish
    hold, new, trig = zones_gone.plan(act, set(range(89)))                        # 11% — himoya
    assert (len(hold), new, trig) == (11, 11, True)
    big = {i: NS(gone_at=None) for i in range(1000)}
    assert zones_gone.plan(big, set(range(979)))[2] is True                       # 21 ta (2%) — himoya
    assert zones_gone.plan(big, set(range(980)))[2] is False                      # 20 ta — yo'q
    small = {i: NS(gone_at=None) for i in range(10)}
    assert zones_gone.plan(small, set(range(8)))[2] is False                      # 20%, lekin 2 ta — yo'q
    act[99].gone_at = act[98].gone_at = "x"                                       # avval ushlanganlar ushlanishda qoladi
    assert zones_gone.plan(act, set(range(97))) == ({98, 99}, 1, False)       # yangi bittasi — darhol faolsiz


async def _src(admin, sid) -> dict:
    return next(s for s in (await admin.get("/api/v1/dispatch/sources")).json()["sources"] if s["id"] == sid)


async def _sync(admin, sessionmaker, sid):
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)


async def test_mass_delete_guard(world, client_factory, sessionmaker):
    did = world["districts"]["a"]
    admin = await client_factory("admin")
    sid = (await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                              "district_id": did})).json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"mahalla": "Test MFY hisoboti"}})
    await tick(sessionmaker, transport=T)
    row = await _src(admin, sid)
    assert row["zones"] == 23 and row["zones_gone"] is None

    # 1 ta tayoqcha o'chirildi (4%) — avvalgidek faolsiz; mahalla bog'lanishi saqlanadi
    del mock_server.STATE["zones"][2]
    await _sync(admin, sessionmaker, sid)
    async with sessionmaker() as db:
        g2 = (await db.execute(select(Geozone).where(Geozone.source_id == sid, Geozone.ext_id == 2))).scalar_one()
        assert g2.is_active is False and g2.gone_at is None
        assert (await db.execute(select(func.count()).select_from(MahallaGeozone).where(MahallaGeozone.geozone_id == g2.id))).scalar_one() == 1
    assert (await _src(admin, sid))["zones_gone"] is None

    # 8 ta [TEST] geozona birdan yo'qoldi (36%) — faol qoladi, ogohlantirish
    for z in mock_server.scenario_zones(CENTER):
        del mock_server.STATE["zones"][z]
    await _sync(admin, sessionmaker, sid)
    row = await _src(admin, sid)
    assert row["zones_gone"]["state"] == "pending" and row["zones_gone"]["n"] == 8
    assert row["zones"] == 22 and row["last_stats"]["zones_held"] == 8 and row["last_stats"]["zones_deactivated"] == 0
    assert "ommaviy o'chirish himoyasi" in row["last_error"]
    async with sessionmaker() as db:
        held = list((await db.execute(select(Geozone).where(Geozone.source_id == sid, Geozone.gone_at.is_not(None)))).scalars())
        assert len(held) == 8 and all(g.is_active for g in held)
        assert (await db.execute(select(func.count()).select_from(SituationEvent).where(SituationEvent.kind == "gps_zones_gone"))).scalar_one() == 1
        assert (await db.execute(select(func.count()).select_from(Notification).where(Notification.kind == "gps_zones_gone"))).scalar_one() >= 1

    # qayta sinxron — yana ushlanadi, yangi ogohlantirish yo'q; «Saqlab turish»
    await _sync(admin, sessionmaker, sid)
    async with sessionmaker() as db:
        assert (await db.execute(select(func.count()).select_from(SituationEvent).where(SituationEvent.kind == "gps_zones_gone"))).scalar_one() == 1
    assert (await admin.post(f"/api/v1/dispatch/sources/{sid}/zones-gone", json={"action": "keep"})).json()["n"] == 8
    assert (await _src(admin, sid))["zones_gone"]["state"] == "kept"

    # 3 tasi SmartGPS'ga qaytdi — belgi olinadi, qolgani 5
    for z in (201, 202, 203):
        mock_server.STATE["zones"][z] = mock_server.scenario_zones(CENTER)[z]
    await _sync(admin, sessionmaker, sid)
    row = await _src(admin, sid)
    assert row["zones_gone"] == {**row["zones_gone"], "state": "kept", "n": 5}

    # «Tasdiqlash» — CRM'da ham faolsiz, holat tozalanadi; ikkinchi marta — xato
    gps = await client_factory("gps")
    assert (await gps.post(f"/api/v1/dispatch/sources/{sid}/zones-gone", json={"action": "confirm"})).status_code == 403
    assert (await admin.post(f"/api/v1/dispatch/sources/{sid}/zones-gone", json={"action": "confirm"})).json()["n"] == 5
    row = await _src(admin, sid)
    assert row["zones_gone"] is None and row["zones"] == 17
    r = await admin.post(f"/api/v1/dispatch/sources/{sid}/zones-gone", json={"action": "confirm"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "zones_gone_none"
    async with sessionmaker() as db:
        assert (await db.execute(select(func.count()).select_from(SituationEvent).where(SituationEvent.kind == "act_gps_zones_gone"))).scalar_one() == 2


async def test_scenario_zones_gone(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    sid = (await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                              "district_id": world["districts"]["a"]})).json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    await tick(sessionmaker, transport=T)
    async with sessionmaker() as db:
        out = await sc.apply(db)
    assert "8 ta [TEST] geozona" in out[0], out
    assert (await _src(admin, sid))["zones_gone"]["n"] == 8
    async with sessionmaker() as db:
        assert "allaqachon" in (await sc.apply(db))[0]
    assert (await admin.post(f"/api/v1/dispatch/sources/{sid}/zones-gone", json={"action": "confirm"})).json()["n"] == 8
    async with sessionmaker() as db:
        assert "allaqachon" in (await sc.apply(db))[0]
        out = await sc.apply(db, reset=True)
    assert "8 ta" in out[0]
    row = await _src(admin, sid)
    assert row["zones_gone"]["n"] == 8 and row["zones"] == 23
    # gps-mock'da geozonalar bor — keyingi sinxron belgini oladi
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)
    assert (await _src(admin, sid))["zones_gone"] is None
