"""GPS arxivi (A bosqich): xom xabarlar va hisobotlar S3'ga, qayta urinish, to'xtatish, geozona versiyalari. Faqat sun'iy ma'lumot."""
import asyncio
import copy
import json
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.gps import archive, mock_server
from app.gps.live import LivePoller
from app.gps_worker import tick as sync_tick
from app.models import Geozone, GeozoneVersion, GpsArchiveDay, GpsArchiveRef
from app.services.gps import archive_cfg
from app.services.storage import MemoryStorage
from tests.test_gps_texnika import MON, T, TUE, _setup, drive, ts, utc

D = "/api/v1/dispatch/archive"
WED = TUE + timedelta(days=1)


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    mock_server.STATE["synthetic_messages"] = False
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


def _msgs(day: date, n: int) -> list[dict]:
    return [{"t": ts(day, 8) + 60 * i, "pos": {"x": 70.5, "y": 40.5, "s": 20}, "p": {"pwr_ext": 27.5}} for i in range(n)]


@pytest.fixture
async def arc(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a = await _setup(admin, sessionmaker, world)
    mock_server.STATE["messages"] = {9002: _msgs(MON, 5) + [{"t": ts(MON, 9), "p": {"io_239": 0}}] + _msgs(TUE, 7)}
    mock_server.STATE["calls"].clear()
    runner = archive.Runner(LivePoller(transport=T), MemoryStorage(), pause=0)
    yield {"admin": admin, "a": a, "runner": runner, "store": runner.storage.objects}
    await runner.poller.close()


async def _rows(sessionmaker):
    async with sessionmaker() as db:
        return {(r.ext_unit_id, r.day): r for r in (await db.execute(select(GpsArchiveDay))).scalars()}


def test_window_and_last_day():
    w = "20:00-05:00"
    assert archive_cfg.in_window(w, (20, 0)) and archive_cfg.in_window(w, (4, 59)) and not archive_cfg.in_window(w, (5, 0))
    assert not archive_cfg.in_window(w, (19, 59)) and archive_cfg.in_window("10:00-12:00", (11, 0))
    from datetime import datetime
    assert archive.last_day(datetime(2026, 3, 11, 20), "10:05") == TUE and archive.last_day(datetime(2026, 3, 11, 2), "10:05") == MON
    assert archive.unpack(archive.pack({"b": 1, "a": [2]})) == {"a": [2], "b": 1} and archive.pack({"b": 1, "a": 2}) == archive.pack({"a": 2, "b": 1})


async def test_archive_flow(arc, sessionmaker, client_factory):
    admin, a, runner, store = arc["admin"], arc["a"], arc["runner"], arc["store"]
    assert (await runner.tick(sessionmaker, utc(WED, 21))) == 0 and mock_server.STATE["calls"] == []  # standart — o'chiq, so'rov ketmaydi
    gps = await client_factory("gps")
    assert (await gps.get(D)).status_code == 403
    r = (await admin.put(D, json={"enabled": True, "districts": [a], "days_back": 2})).json()
    assert r["settings"] == {"enabled": True, "districts": [a], "days_back": 2, "window": "20:00-05:00"} and r["rows"][0]["on"]
    assert (await admin.put(D, json={"days_back": 46})).status_code == 422 and (await admin.put(D, json={"window": "25:00-1"})).status_code == 422
    assert (await runner.tick(sessionmaker, utc(WED, 12))) == 0 and mock_server.STATE["calls"] == []  # kunduzi ishlamaydi
    n = await runner.tick(sessionmaker, utc(WED, 21))
    rows = await _rows(sessionmaker)
    assert n == len(rows) == 2 * len({u for u, _ in rows})
    m, tu = rows[9002, MON], rows[9002, TUE]
    assert (m.status, m.messages, tu.messages, m.has_report, m.settled, m.vehicle_id) == ("ok", 6, 7, True, False, m.vehicle_id)
    raw = archive.unpack(store[archive.raw_key(m.source_id, 9002, MON)][0])
    assert raw["messages"][0]["p"] == {"pwr_ext": 27.5} and len(raw["messages"]) == 6  # datchiklar va pozitsiyasiz xabar ham
    rep = archive.unpack(store[archive.raw_key(m.source_id, 9002, MON, "rep")][0])
    assert set(rep["tables"]) == {"moto", "speed"} and rep["tables"]["moto"][0]["label"] == "Моточасы"
    assert not [c for c in mock_server.STATE["calls"] if c not in __import__("app.gps.client", fromlist=["x"]).READ_ONLY]
    async with sessionmaker() as db:
        refs = list((await db.execute(select(GpsArchiveRef))).scalars())
    assert len(refs) == 1 and archive.unpack(store[refs[0].key][0])["zones"] and json.loads(refs[0].stats)["imei"] == 0
    k = len(store)
    assert (await runner.tick(sessionmaker, utc(WED, 22))) == 0 and len(store) == k  # qayta olinmaydi
    runner.refs_done.clear()
    await runner.tick(sessionmaker, utc(WED, 23))
    assert len(store) == k  # ma'lumotnoma o'zgarmagan — yangi fayl yo'q
    o = (await admin.get(D)).json()["rows"][0]
    assert (o["from"], o["to"], o["error"], o["oldest"], o["messages"]) == (MON.isoformat(), TUE.isoformat(), 0, MON.isoformat(), 13)
    # 7 kundan keyin kechikkan xabarlar: ko'pi — yangilanadi; tarixdan o'chgani — arxivdagi nusxa qoladi
    mock_server.STATE["messages"][9002] = _msgs(MON, 9)
    assert await runner.tick(sessionmaker, utc(TUE + timedelta(days=8), 21)) > 0
    rows = await _rows(sessionmaker)
    assert (rows[9002, MON].messages, rows[9002, MON].settled, rows[9002, TUE].messages, rows[9002, TUE].status) == (9, True, 7, "ok")
    assert len(archive.unpack(store[archive.raw_key(m.source_id, 9002, TUE)][0])["messages"]) == 7


async def test_errors_halt_retry_stop(arc, sessionmaker, monkeypatch):
    admin, a, runner = arc["admin"], arc["a"], arc["runner"]
    monkeypatch.setattr(archive, "HALT_AFTER", 3)
    await admin.put(D, json={"enabled": True, "districts": [a], "days_back": 5})
    mock_server.STATE["cut"] = 1  # server to'liq bermadi — «ok» deb yozilmaydi
    assert await runner.tick(sessionmaker, utc(WED, 21)) == 0
    rows = await _rows(sessionmaker)
    assert len(rows) == 3 and {r.status for r in rows.values()} == {"error"} and "to'liq kelmadi" in rows[9002, TUE].error
    mock_server.STATE["cut"] = 0
    assert await runner.tick(sessionmaker, utc(WED, 21, 20)) == 0  # 1 soatga to'xtatilgan
    n = await runner.tick(sessionmaker, utc(WED, 22, 5))
    rows = await _rows(sessionmaker)
    assert n == len(rows) and not [r for r in rows.values() if r.status == "error"]
    # S3 ishlamasa — kun «xato», keyin admin «qayta urinish»
    def down(*_a):
        raise OSError("s3")
    good, runner.storage.put = runner.storage.put, down
    mock_server.STATE["messages"][9002] += _msgs(WED, 3)
    await runner.tick(sessionmaker, utc(WED + timedelta(days=1), 21))
    assert (await _rows(sessionmaker))[9002, WED].status == "error"
    runner.storage.put = good
    assert (await admin.post(f"{D}/retry")).json()["n"] == 1
    await runner.tick(sessionmaker, utc(WED + timedelta(days=1), 23))
    assert (await _rows(sessionmaker))[9002, WED].status == "ok"
    # to'xtatish — darhol: navbatdagi mashinadan keyin so'rov ketmaydi
    await admin.put(D, json={"enabled": False})
    mock_server.STATE["calls"].clear()
    assert await runner.tick(sessionmaker, utc(WED + timedelta(days=3), 21)) == 0 and mock_server.STATE["calls"] == []
    ev = asyncio.Event()
    ev.set()
    await admin.put(D, json={"enabled": True})
    assert await runner.tick(sessionmaker, utc(WED + timedelta(days=3), 21), stop=ev) == 0


async def test_zone_versions(arc, sessionmaker):
    admin, a = arc["admin"], arc["a"]

    async def sync():
        sid = (await admin.get("/api/v1/dispatch/sources")).json()["sources"][0]["id"]
        await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
        await sync_tick(sessionmaker, transport=T)
    async with sessionmaker() as db:
        n = len((await db.execute(select(GeozoneVersion))).scalars().all())
        assert n == len((await db.execute(select(Geozone))).scalars().all())
    assert (await admin.get(f"{D}/zone-changes")).json() == []  # dastlabki holat — o'zgarish emas
    await sync()
    z = mock_server.STATE["zones"]
    z[4]["p"][0]["r"] = 40
    z[77] = {"id": 77, "n": "Yangi", "t": 3, "c": 1, "p": [{"x": 70.51, "y": 40.51, "r": 20}]}
    gone = z.pop(5)
    await sync()
    ch = {(c["name"], c["action"]) for c in (await admin.get(f"{D}/zone-changes", params={"district_id": a})).json()}
    assert ch == {("Test МСП-1", "changed"), ("Yangi", "new"), ("Test konteyner-1", "gone")}
    async with sessionmaker() as db:
        vs = (await db.execute(select(GeozoneVersion).join(Geozone).where(Geozone.ext_id == 4).order_by(GeozoneVersion.id))).scalars().all()
        assert [v.radius_m for v in vs] == [25, 40] and vs[0].valid_to == vs[1].valid_from and vs[1].valid_to is None
    z[5] = gone
    await sync()
    async with sessionmaker() as db:
        assert len((await db.execute(select(GeozoneVersion).join(Geozone).where(Geozone.ext_id == 5))).scalars().all()) == 2


async def test_trace_retry_and_message(world, client_factory, sessionmaker, monkeypatch):
    """Iz: SmartGPS javob bermagan kun keyinroq qayta olinadi; tarixda yo'q kun — «gone», kutilayotgani — «pending»."""
    from app.gps import texnika
    from app.gps.client import GpsError, WialonClient
    admin = await client_factory("admin")
    a = await _setup(admin, sessionmaker, world)
    mock_server.STATE["messages"][9002] = [{"t": t, "pos": {"x": x, "y": y, "s": s}} for t, x, y, s in drive(MON, 7, 12)]
    mock_server.STATE["report_values"] = {"tezlik_qator": [70]}
    runner = texnika.Runner(LivePoller(transport=T))
    now = utc(TUE, 19)
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(TUE, 11))
        await runner.run_day(db, a, TUE, now)
        from app.models import VehicleDay
        r = (await db.execute(select(VehicleDay).where(VehicleDay.day == MON, VehicleDay.vehicle_id == world["vehicles"]["v1"]))).scalar_one()
        v = json.loads(r.report)
        r.report = json.dumps({k: x for k, x in v.items() if k not in ("iz", "tezlik_list", "reyslar")})
        await db.commit()
    runner.ran = {(a, MON): -1, (a, TUE): 18}
    monkeypatch.setattr(texnika, "_missing_day", lambda *_: asyncio.sleep(0))
    real = WialonClient.messages

    async def bad(*_):
        raise GpsError("javob yo'q")
    monkeypatch.setattr(WialonClient, "messages", bad)
    await texnika.tick(sessionmaker, runner, now)
    key = next(iter(runner.retry))
    assert key[:2] == (a, MON) and runner.retry[key][0] == 1 and not runner.traced
    monkeypatch.setattr(WialonClient, "messages", real)
    await texnika.tick(sessionmaker, runner, now + timedelta(minutes=5))
    assert runner.retry  # hali vaqti kelmagan
    mock_server.STATE["messages"][9002] = []
    await texnika.tick(sessionmaker, runner, now + timedelta(minutes=35))
    assert not runner.retry and key in runner.traced
    await runner.poller.close()
    d = (await admin.get(f"/api/v1/gps/book/{a}/tex/detail", params={"kind": "speed", "period": "range", "from": MON.isoformat(), "to": MON.isoformat()})).json()
    assert (d["pending"], d["gone"]) == (0, 1), d
