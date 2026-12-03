"""GPS PR-G1: ogohlantirishlar — holat oraliqlari, out_long / no_gps / no_entry / cov_same, Vaziyat paneli xulosalari,
o'qish API'si va «Ko'rdim». Faqat sun'iy ma'lumot (soxta SmartGPS, «Test MFY-1» chegarasi 70.50–70.52 × 40.50–40.52)."""
import json

import pytest
from sqlalchemy import select

from app.gps import alerts, coverage, geometry, mock_server
from app.gps.live import LivePoller
from app.models import GpsAlert, SituationEvent, VehiclePosition
from app.services.gps import alerts_view
from tests.test_gps_coverage import MON, T, _setup, fresh_mock, msg, ts, utc  # noqa: F401 — fixture

IN, OUT = (70.515, 40.515), (70.6, 40.6)


def test_segments():
    pb = geometry.boundary([[0, 0], [10, 0], [10, 10], [0, 10]])
    m = [(100, 20, 20, 0), (200, 5, 5, 0), (300, 5, 5, 0), (1500, 20, 20, 0), (1600, 20, 20, 0)]
    # 0–100 xabar yo'q; 100–200 tashqarida; 200–300 ichida; 300–1500 uzilish (holat o'zgardi) — no; 1500–2000 tashqarida
    assert alerts.segments(m, [pb], 0, 2000, 600) == [[0, 100, "no"], [100, 200, "out"], [200, 300, "in"], [300, 1500, "no"],
                                                       [1500, 2000, "out"]]
    assert alerts.segments(m, [pb], 0, 3000, 600)[-1] == [1600, 3000, "no"]  # oxirgi xabardan keyin uzoq jimlik
    assert alerts.segments([], [pb], 0, 50, 600) == [[0, 50, "no"]]


def _day_track():
    every = lambda h0, m0, h1, m1, p: [msg(t, *p, 5) for t in range(ts(MON, h0, m0), ts(MON, h1, m1), 300)]  # noqa: E731
    mock_server.STATE["messages"][9002] = [
        *every(7, 0, 9, 30, OUT),                                                   # garaj
        msg(ts(MON, 9, 30), 70.5012, 40.5018, 8), msg(ts(MON, 9, 30, 30), 70.5018, 40.5012, 8),  # tayoqcha 1, 09:30
        *every(9, 35, 10, 0, (70.51, 40.505)),
        *every(10, 0, 11, 30, OUT),                                                 # 10:00–11:30 tashqarida (90 daq)
        *every(11, 30, 18, 30, IN),
    ]


async def _alerts(sessionmaker, district_id):
    async with sessionmaker() as db:
        return {a.key: a for a in (await db.execute(select(GpsAlert).where(GpsAlert.district_id == district_id))).scalars()}


async def test_worker_alerts_and_api(world, client_factory, sessionmaker, monkeypatch):
    admin, gps, manager = await client_factory("admin"), await client_factory("gps"), await client_factory("manager")
    a, mid, _, _ = await _setup(admin, sessionmaker, world)
    v1 = world["vehicles"]["v1"]
    _day_track()

    # no_gps: 07:00 dan signal yo'q → 07:40 da ochiq; 07:45 da signal keldi → yopildi
    assert await alerts.gps_tick(sessionmaker, utc(MON, 6, 50)) == 0  # ish kunidan oldin
    assert await alerts.gps_tick(sessionmaker, utc(MON, 7, 40)) == 1
    assert await alerts.gps_tick(sessionmaker, utc(MON, 7, 41)) == 0  # takror yozilmaydi
    async with sessionmaker() as db:
        db.add(VehiclePosition(vehicle_id=v1, lat=40.6, lng=70.6, at=utc(MON, 7, 45)))
        await db.commit()
    await alerts.gps_tick(sessionmaker, utc(MON, 7, 46))
    g = (await _alerts(sessionmaker, a))[f"nogps:{v1}:{ts(MON, 7, 0)}"]
    assert (g.kind, g.ended_at, g.value) == ("no_gps", utc(MON, 7, 46), 46)

    runner = coverage.Runner(LivePoller(transport=T))
    for h, m in ((10, 20), (10, 25)):
        async with sessionmaker() as db:
            await runner.run_day(db, a, MON, utc(MON, h, m))
    al = await _alerts(sessionmaker, a)
    assert set(al) == {f"nogps:{v1}:{ts(MON, 7, 0)}", f"entry:{mid}"}  # 09:30 da kirdi — 09:00 gacha emas; tashqarida 25 daq
    async with sessionmaker() as db:
        segs = json.loads((await db.execute(select(alerts.CoverageVehicle))).scalar_one().segments)
    assert [s[2] for s in segs] == ["out", "in", "out"] and segs[0][0] == ts(MON, 7, 0)

    async with sessionmaker() as db:
        r = await runner.run_day(db, a, MON, utc(MON, 11, 5))
    o = (await _alerts(sessionmaker, a))[f"out:{v1}:{ts(MON, 10, 0)}"]
    assert (o.kind, o.ended_at, r["alerts"]) == ("out_long", None, 2)  # ochiq: tashqarida + kirmagan
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(MON, 12, 10))
    al = await _alerts(sessionmaker, a)
    o = al[f"out:{v1}:{ts(MON, 10, 0)}"]
    assert (o.ended_at, o.value) == (utc(MON, 11, 30), 90)
    s = al[f"same:{mid}:12:00"]  # 10:00 da 50%, 12:00 da ham 50% — texnika kirgan, to'liq emas
    assert (s.kind, s.value) == ("cov_same", 50.0) and f"same:{mid}:09:00" not in al

    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(MON, 18, 10))
        await runner.run_day(db, a, MON, utc(MON, 18, 15))
    await runner.poller.close()
    async with sessionmaker() as db:
        ev = {e.kind: e for e in (await db.execute(select(SituationEvent).where(
            SituationEvent.kind.in_(["gps_no_entry", "gps_day_summary"])))).scalars()}
        n = (await db.execute(select(SituationEvent).where(SituationEvent.kind.in_(["gps_no_entry", "gps_day_summary"])))).all()
    assert len(n) == 2  # har biri kuniga bir marta
    assert json.loads(ev["gps_no_entry"].params) == {"n": 1, "time": "09:00", "names": "Test MFY-1"}
    assert json.loads(ev["gps_day_summary"].params) == {"pct": 50.0, "out": 1, "nogps": 1, "entry": 1, "same": 3, "idle": 0,
                                                        "vehicles": 1}

    # API: ko'rilmagan va ochiqlar yuqorida; manager — faqat o'qish; boshqa tuman — rad
    day = {"day": MON.isoformat()}
    lst = (await gps.get("/api/v1/gps/alerts", params=day)).json()
    assert lst["open"] == 4 and [(x["kind"], x["started"]) for x in lst["items"]] == [
        ("cov_same", "18:00"), ("cov_same", "15:00"), ("cov_same", "12:00"), ("no_entry", "09:00"),
        ("out_long", "10:00"), ("no_gps", "07:00")]  # ochiqlar (yangisi oldin), keyin tugaganlar
    e = lst["items"][3]
    assert (e["mahalla"], e["started"], e["active"]) == ("Test MFY-1", "09:00", True)
    out = next(x for x in lst["items"] if x["kind"] == "out_long")
    assert (out["plate"], out["started"], out["ended"], out["minutes"]) == ("60 101 AB", "10:00", "11:30", 90)
    assert (await manager.get("/api/v1/gps/alerts", params={**day, "district_id": a})).status_code == 200
    assert (await manager.post(f"/api/v1/gps/alerts/{e['id']}/ack", json={})).status_code == 403
    assert (await gps.get("/api/v1/gps/alerts", params={"district_id": world["districts"]["b"]})).status_code == 403

    monkeypatch.setattr(alerts_view.schedule, "today", lambda: MON)
    feed = alerts_view.Feed()
    async with sessionmaker() as db:
        assert await feed.changes(db) == {}  # birinchi chaqiriq — faqat eslab qoladi
    r = await gps.post(f"/api/v1/gps/alerts/{e['id']}/ack", json={"note": "  haydovchi kasal  "})
    assert r.status_code == 200 and r.json()["ack"]["note"] == "haydovchi kasal" and r.json()["ack"]["at"]
    r2 = await gps.post(f"/api/v1/gps/alerts/{e['id']}/ack", json={"note": "boshqa"})
    assert r2.json()["ack"]["note"] == "haydovchi kasal"  # takror bosish o'zgartirmaydi
    async with sessionmaker() as db:
        assert await feed.changes(db) == {a: 3}
        assert await feed.changes(db) == {}
    lst = (await gps.get("/api/v1/gps/alerts", params=day)).json()
    assert lst["open"] == 3 and lst["items"][-1]["id"] == e["id"]  # ko'rilgani pastda


async def test_alert_settings(world, client_factory):
    admin = await client_factory("admin")
    s = (await admin.get("/api/v1/dispatch/coverage-settings")).json()
    assert (s["alert_out_min"], s["alert_nogps_min"], s["alert_entry"], s["alert_same"]) == (60, 30, "09:00", True)
    r = await admin.put("/api/v1/dispatch/coverage-settings", json={"alert_entry": "8:30", "alert_same": False, "alert_out_min": 45})
    assert (r.json()["alert_entry"], r.json()["alert_same"], r.json()["alert_out_min"]) == ("08:30", False, 45)
    for bad in ({"alert_out_min": 2}, {"alert_nogps_min": 1000}, {"alert_entry": "9"}):
        r = await admin.put("/api/v1/dispatch/coverage-settings", json=bad)
        assert r.status_code == 422 and r.json()["error"]["code"] == "gps_bad_settings", bad


@pytest.fixture(autouse=True)
def _mock(fresh_mock):  # noqa: F811
    yield
