"""GPS PR-G1: ogohlantirishlar — holat oraliqlari, out_long / no_gps / no_entry / cov_same, Vaziyat paneli xulosalari,
o'qish API'si, manager «Ko'rdim»i va oylik hisobot. Faqat sun'iy ma'lumot (soxta SmartGPS, «Test MFY-1» chegarasi 70.50–70.52 × 40.50–40.52)."""
import io
import json

import pytest
from sqlalchemy import select

from app.gps import alerts, coverage, geometry, mock_server
from app.gps.live import LivePoller
from app.models import Geozone, GpsAlert, SituationEvent, User, VehiclePosition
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
    # poligon (PR-G2): mahalladan tashqarida, poligon ichida — «pol»; doira ham
    pol = [("poly", geometry.boundary([[15, 15], [30, 15], [30, 30], [15, 30]]))]
    assert [s[2] for s in alerts.segments(m, [pb], 0, 2000, 600, pol)] == ["no", "pol", "in", "no", "pol"]
    assert alerts.in_area(70.5001, 40.5, ("circle", (70.5, 40.5), 20)) and not alerts.in_area(70.501, 40.5, ("circle", (70.5, 40.5), 20))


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
    # texnika va obyekt doim ko'rinadi: mahalla ogohlantirishida — biriktirilgan mashina, mashinanikida — mahallasi
    assert (e["vehicles"], e["places"]) == (["60 101 AB"], ["Test MFY-1"])
    assert (out["vehicles"], out["places"]) == (["60 101 AB"], ["Test MFY-1", "Test МСП-1"])
    # «Ko'rdim» — faqat manager, izoh majburiy
    for c in (gps, admin):
        assert (await c.post(f"/api/v1/gps/alerts/{e['id']}/ack", json={"note": "haydovchi kasal"})).status_code == 403
    for bad in ({}, {"note": "  qisqa   "}):
        r = await manager.post(f"/api/v1/gps/alerts/{e['id']}/ack", json=bad)
        assert r.status_code == 422 and r.json()["error"]["code"] == "alert_note_required"
    assert (await gps.get("/api/v1/gps/alerts", params={"district_id": world["districts"]["b"]})).status_code == 403

    monkeypatch.setattr(alerts_view.schedule, "today", lambda: MON)
    feed = alerts_view.Feed()
    async with sessionmaker() as db:
        assert await feed.changes(db) == {}  # birinchi chaqiriq — faqat eslab qoladi
    r = await manager.post(f"/api/v1/gps/alerts/{e['id']}/ack", json={"note": "  haydovchi kasal  "})
    assert r.status_code == 200 and r.json()["ack"]["note"] == "haydovchi kasal" and r.json()["ack"]["at"]
    r2 = await manager.post(f"/api/v1/gps/alerts/{e['id']}/ack", json={"note": "boshqa izoh yozildi"})
    assert r2.json()["ack"]["note"] == "haydovchi kasal"  # takror bosish o'zgartirmaydi
    async with sessionmaker() as db:
        assert await feed.changes(db) == {a: 3}
        assert await feed.changes(db) == {}
    lst = (await gps.get("/api/v1/gps/alerts", params=day)).json()
    assert lst["open"] == 3 and lst["items"][-1]["id"] == e["id"]  # ko'rilgani pastda

    # oylik hisobot: admin va GPS rahbari; oddiy GPS xodimi va manager — rad
    url, mon = "/api/v1/gps/alerts/report", {"month": MON.strftime("%Y-%m")}
    for c in (gps, manager):
        for tail in ("", "/items", "/export"):
            assert (await c.get(url + tail, params=mon)).status_code == 403
    assert (await admin.get(url, params={"month": "2026-13"})).status_code == 422
    rep = (await admin.get(url, params=mon)).json()
    assert (rep["total"]["total"], rep["total"]["seen"], rep["total"]["unseen"]) == (6, 1, 5)
    assert rep["districts"][0]["district_id"] == a and rep["districts"][0]["kinds"]["cov_same"] == 3
    me = next(p for p in rep["managers"] if p["seen"])
    assert (me["manager"], me["total"], me["unseen"]) == (True, 6, 5) and me["name"] in rep["districts"][0]["managers"]
    it = (await admin.get(f"{url}/items", params={**mon, "state": "seen"})).json()
    assert it["total"] == 1 and it["items"][0]["ack"]["note"] == "haydovchi kasal" and it["items"][0]["minutes_to_ack"] is not None
    for p, n in (({"q": "ҳайдовчи касал"}, 1), ({"q": "60 101"}, 6), ({"state": "unseen"}, 5), ({"manager_id": me["user_id"]}, 1),
                 ({"district_id": world["districts"]["b"]}, 0)):
        assert (await admin.get(f"{url}/items", params={**mon, **p})).json()["total"] == n, p
    for s in ("day", "district", "kind", "vehicles", "places", "minutes_to_ack", "by", "note"):
        for d in ("false", "true"):
            assert (await admin.get(f"{url}/items", params={**mon, "sort": s, "desc": d})).json()["total"] == 6
    assert (await admin.get(f"{url}/items", params={**mon, "sort": "x"})).json()["error"]["code"] == "bad_sort"
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO((await admin.get(f"{url}/export", params=mon)).content))
    assert wb.sheetnames == ["Tumanlar", "Managerlar", "Izohlar"] and wb["Izohlar"].max_row == 7
    async with sessionmaker() as db:
        u = (await db.execute(select(User).where(User.username == "gps"))).scalar_one()
        u.is_head = True
        await db.commit()
    assert (await gps.get(url, params=mon)).json()["total"]["total"] == 6


POL = (70.7, 40.7)


async def test_poligon_and_panel(world, client_factory, sessionmaker):
    """Poligon (admin tanlaydi): poligonga qatnov «pol», out_long bermaydi, KPI'da tashqari vaqtiga kiradi. Panel ma'lumotlari."""
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a, mid, _, _ = await _setup(admin, sessionmaker, world)
    v1 = world["vehicles"]["v1"]
    async with sessionmaker() as db:
        sid = (await db.execute(select(Geozone.source_id))).scalars().first()
        line = (await db.execute(select(Geozone.id).where(Geozone.kind == "line"))).scalars().first()
        c = [[70.69, 40.69], [70.71, 40.69], [70.71, 40.71], [70.69, 40.71]]
        z = Geozone(source_id=sid, ext_resource_id=1, ext_id=999, kind="polygon", name="Test poligon", coords=json.dumps(c),
                    min_lat=40.69, max_lat=40.71, min_lng=70.69, max_lng=70.71, hash="x")
        db.add(z)
        await db.commit()
        zid = z.id
    r = await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"poligon": [line]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "gps_bad_poligon"  # tayoqcha — poligon emas
    assert (await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"poligon": [zid]})).status_code == 200
    zones = (await admin.get(f"/api/v1/dispatch/sources/{sid}/zones")).json()
    assert {"id": zid, "name": "Test poligon", "kind": "polygon"} in zones and all(x["kind"] != "line" for x in zones)
    assert (await admin.get("/api/v1/dispatch/sources")).json()["sources"][0]["poligon"] == [zid]
    assert (await gps.get(f"/api/v1/dispatch/sources/{sid}/zones")).status_code == 403

    every = lambda h0, m0, h1, m1, p: [msg(t, *p, 5) for t in range(ts(MON, h0, m0), ts(MON, h1, m1), 300)]  # noqa: E731
    mock_server.STATE["messages"][9002] = [
        *every(7, 0, 9, 30, OUT), msg(ts(MON, 9, 30), 70.5012, 40.5018, 8), msg(ts(MON, 9, 30, 30), 70.5018, 40.5012, 8),
        *every(9, 35, 10, 0, (70.51, 40.505)), *every(10, 0, 11, 30, POL), *every(11, 30, 12, 0, IN)]
    runner = coverage.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(MON, 11, 55))
    await runner.poller.close()
    assert not [k for k in await _alerts(sessionmaker, a) if k.startswith("out:")]  # poligonga qatnov — ogohlantirish emas

    # «GPS nazorat — bugun» (W4): o'tgan kun — barcha nazorat soatlari o'tgan; keyingi soat yo'q
    p = (await gps.get("/api/v1/gps/today", params={"day": MON.isoformat()})).json()
    assert p["checkpoints"] == ["09:00", "10:00", "12:00", "15:00", "18:00"] and p["next"] is None and p["current"] == 4
    k = p["kpi"]
    assert (k["vehicles"], k["went"], k["yesterday"]) == (1, 1, 0.0) and k["alerts"] >= 0
    r = p["rows"][0]
    assert (r["mahalla_id"], r["name"], [v["plate"] for v in r["vehicles"]]) == (mid, "Test MFY-1", ["60 101 AB"])
    # 09:00 — hali kirmagan (09:30 da kirdi); 10:00 — 50%; 12:00 dan — hisob 11:55 da bo'lgan, kutilmoqda
    assert [c["st"] for c in r["cells"]] == ["no_entry", "ok", "wait", "wait", "wait"]
    assert r["cells"][1]["pct"] == 50.0 and k["pct"] is None and k["day_pct"] == 50.0
    assert p["mahallas"] == {str(mid): 50.0} and p["worker"]["stale"] is False  # sinxron tick heartbeat yozgan
    assert (await gps.get("/api/v1/gps/today", params={"district_id": world["districts"]["b"]})).status_code == 403
    # kun o'rtasi (11:55): hozirgi — 10:00 nazorati, keyingi — 12:00 gacha 5 daqiqa
    from app.services.gps import today_view
    async with sessionmaker() as db:
        t = await today_view.today(db, a, MON, utc(MON, 11, 55))
    assert (t["current"], t["next"], t["kpi"]["pct"]) == (1, {"at": "12:00", "in_s": 300}, 50.0)
    assert v1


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


async def test_compare(world, client_factory, sessionmaker):
    """«GPS nazorat» (PR-G3): admin/manager — tumanlar solishtiruvi; GPS xodimi — rad."""
    admin, gps, manager = await client_factory("admin"), await client_factory("gps"), await client_factory("manager")
    a, mid, _, _ = await _setup(admin, sessionmaker, world)
    _day_track()
    runner = coverage.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(MON, 18, 15))
    await runner.poller.close()
    r = await admin.get("/api/v1/gps/compare", params={"day": MON.isoformat()})
    assert r.status_code == 200
    ds = r.json()["districts"]
    assert [d["district_id"] for d in ds] == [a]  # faqat GPS ulangan tumanlar
    d = ds[0]
    assert (d["pct"], d["vehicles"], d["went"], d["alerts"], d["no_gps"], d["assigned"]) == (50.0, 1, 1, 4, 0, 1)
    assert [w["pct"] for w in d["week"]] == [None] * 6 + [50.0] and d["yesterday"] is None and d["stale"] is False
    assert (await manager.get("/api/v1/gps/compare", params={"day": MON.isoformat()})).json()["districts"][0]["district_id"] == a
    assert (await gps.get("/api/v1/gps/compare")).status_code == 403
    # manager tuman paneli
    r = await manager.get("/api/v1/gps/today", params={"day": MON.isoformat(), "district_id": a})
    assert r.status_code == 200
    t = r.json()
    # to'liq kun: 10:00 dan keyin qamrov o'zgarmagan, texnika kirgan — «o'zgarmadi»; hozirgi qamrov — oxirgi soat (18:00)
    assert [c["st"] for c in t["rows"][0]["cells"]] == ["no_entry", "ok", "same", "same", "same"]
    assert (t["kpi"]["pct"], t["kpi"]["alerts"], t["next"]) == (50.0, 4, None)


def test_week_pcts():
    """Hafta davomi: seshanba qiymati dushanba o'tilgan tayoqchalari bilan; yangi hafta — noldan."""
    from datetime import date, datetime
    from app.models import CoverageDay
    from app.services.gps.compare_view import _week_pcts
    mk = lambda d, ok: CoverageDay(mahalla_id=1, day=d, sticks=json.dumps({"ok": {str(k): 1 for k in ok}}),  # noqa: E731
                                   computed_at=datetime(2026, 1, 1))
    sun, mon, tue, nxt = date(2026, 3, 8), date(2026, 3, 9), date(2026, 3, 10), date(2026, 3, 16)
    rows = [mk(sun, [1, 2, 3, 4]), mk(mon, [1]), mk(tue, [2]), mk(nxt, [3])]
    assert _week_pcts(rows, {1: {1, 2, 3, 4}}, [sun, mon, tue, nxt, date(2026, 3, 11)]) == {
        sun: 100.0, mon: 25.0, tue: 50.0, nxt: 25.0, date(2026, 3, 11): None}
