"""GPS PR-E: MFY qamrovi (agent qoidalari), МСП/konteyner tashrifi, worker aylanishi soxta SmartGPS bilan, o'qish API'si.
Faqat sun'iy ma'lumot (app/gps/mock_server.py): «Test MFY-1» — tayoqchalar 1, 2 va chegara 3; МСП-1 — doira (zona 4)."""
import copy
import io
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import ASGITransport
from openpyxl import load_workbook
from sqlalchemy import select

from app.gps import coverage, geometry, mock_server
from app.gps.live import LivePoller
from app.gps_worker import tick as sync_tick
from app.models import Geozone, GpsObject, Mahalla, MahallaGeozone
from app.services import schedule
from app.services.gps.names import mfy_key

SERVER = "http://mock.gps.test"
T = ASGITransport(app=mock_server.app)
TZ = timezone(timedelta(hours=5))
MON, TUE = date(2026, 3, 9), date(2026, 3, 10)  # bir hafta: dushanba, seshanba


def ts(d: date, h: int, m: int, s: int = 0) -> int:
    return int(datetime(d.year, d.month, d.day, h, m, tzinfo=TZ).timestamp()) + s


def utc(d: date, h: int, m: int) -> datetime:
    return datetime.fromtimestamp(ts(d, h, m), tz=timezone.utc).replace(tzinfo=None)


def msg(t: int, x: float, y: float, s: float) -> dict:
    return {"t": t, "pos": {"x": x, "y": y, "s": s, "c": 0}}


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    mock_server.STATE["synthetic_messages"] = False
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


# --- algoritm (agent bilan bir xil qoidalar) ---
STICK = {"id": 1, "p": [{"x": 70.501, "y": 40.501}, {"x": 70.502, "y": 40.502}], "w": 10}


def test_zone_status_slow_fast_far():
    cross = lambda v, t0=1000: [(t0, 70.5012, 40.5018, v), (t0 + 30, 70.5018, 40.5012, v)]  # noqa: E731 — stick ustidan
    tr = lambda m: [geometry.Track(m, 40.5, 600)]  # noqa: E731
    assert geometry.zone_status(STICK, tr(cross(8)), 15) == ("ok", None, 0.0, 1030)
    st, v, d, t = geometry.zone_status(STICK, tr(cross(40)), 15)
    assert (st, round(v), d, t) == ("tez", 40, 0.0, None)
    # tezlik kesishish nuqtasida: oldingi nuqta tez (40), keyingisi sekin (0) — o'rtada 20 > 15 → tez; 0 va 20 → 10 → ok
    assert geometry.zone_status(STICK, tr([(0, 70.5012, 40.5018, 0), (30, 70.5018, 40.5012, 20)]), 15)[0] == "ok"
    far = [(0, 70.5010, 40.5015, 5), (30, 70.5011, 40.5016, 5)]  # chiziqqa ~35 m
    st, _, d, _ = geometry.zone_status(STICK, tr(far), 15)
    assert st == "yoq" and 20 <= d <= 50
    # GPS uzilishi (gap dan uzun) — segment emas
    assert geometry.zone_status(STICK, [geometry.Track(cross(8)[:1] + [(2000, 70.5018, 40.5012, 8)], 40.5, 600)], 15)[0] == "yoq"


# --- worker → baza → API ---
async def _setup(admin, sessionmaker, world):
    a = world["districts"]["a"]
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": a, "unit_group": "Test tumani mashinalari"})
    sid = r.json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"msp": "Test МСП hisoboti"}})
    assert await sync_tick(sessionmaker, transport=T) == 1
    async with sessionmaker() as db:
        z = {g.ext_id: g.id for g in (await db.execute(select(Geozone).where(Geozone.source_id == sid))).scalars()}
        m = Mahalla(district_id=a, name="Test MFY-1", name_key=mfy_key("Test MFY-1"), source_id=sid)
        db.add(m)
        await db.flush()
        db.add_all([MahallaGeozone(mahalla_id=m.id, geozone_id=z[1], role="stick"),
                    MahallaGeozone(mahalla_id=m.id, geozone_id=z[2], role="stick"),
                    MahallaGeozone(mahalla_id=m.id, geozone_id=z[3], role="boundary")])
        await db.commit()
        msp = (await db.execute(select(GpsObject).where(GpsObject.name == "Test МСП-1"))).scalar_one().id
        v1 = world["vehicles"]["v1"]  # 60 101 AB ↔ soxta obyekt 9002
        for d, objs in ((MON, [msp]), (TUE, [])):
            await schedule.save_day(db, None, a, d, [{"vehicle_id": v1, "service": "individual", "mahalla_ids": [m.id],
                                                      "object_ids": objs}])
        return a, m.id, msp, z


def _track():
    mock_server.STATE["messages"][9002] = [
        # dushanba: 09:30 — tayoqcha 1 sekin; 11:00 — tayoqcha 2 tez; 13:00 — МСП-1 da 90 s turdi
        msg(ts(MON, 9, 30), 70.5012, 40.5018, 8), msg(ts(MON, 9, 30, 30), 70.5018, 40.5012, 8),
        msg(ts(MON, 11, 0), 70.5052, 40.5058, 40), msg(ts(MON, 11, 0, 20), 70.5058, 40.5052, 40),
        *[msg(ts(MON, 13, 0, 30 * i), 70.51, 40.51, 0) for i in range(4)],
        # seshanba: 10:15 — tayoqcha 2 sekin
        msg(ts(TUE, 10, 15), 70.5052, 40.5058, 6), msg(ts(TUE, 10, 15, 30), 70.5058, 40.5052, 6),
    ]


async def test_worker_and_api(world, client_factory, sessionmaker):
    admin, gps, manager = await client_factory("admin"), await client_factory("gps"), await client_factory("manager")
    a, mid, msp, z = await _setup(admin, sessionmaker, world)
    _track()
    runner = coverage.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:  # kun davomida: 12:00 holati, keyin 19:00
        r = await runner.run_day(db, a, MON, utc(MON, 12, 0))
    assert r == {"mahallas": 1, "vehicles": 1, "final": False, "alerts": 2}  # 09:00 gacha kirmagan, 12:00 da qamrov o'zgarmagan
    async with sessionmaker() as db:
        r = await runner.run_day(db, a, MON, utc(TUE, 10, 10))  # ertasi 10:05 dan keyin — yakun
    assert r["final"] is True
    loads = [c for c in mock_server.STATE["calls"] if c == "messages/load_interval"]
    assert len(loads) == 2  # ikkinchi marta faqat yangi bo'lak so'raldi
    async with sessionmaker() as db:
        await runner.run_day(db, a, TUE, utc(TUE, 19, 0))
    await runner.poller.close()

    day = lambda d: {"day": d.isoformat()}  # noqa: E731
    h = (await gps.get("/api/v1/gps/coverage", params=day(MON))).json()
    g = h["groups"][0]
    assert (h["final"], g["name"], g["total"], g["day"], g["yesterday"]) == (True, "Test MFY-1", 2, 50.0, 0.0)
    assert [c and (c["pct"], c["same"]) for c in g["checkpoints"]] == [(0.0, True), (50.0, False), (50.0, True), (50.0, True), (50.0, True)]
    v = g["vehicles"][0]
    assert (v["plate"], v["first_in"], v["has_gps"]) == ("60 101 AB", "09:30", True) and v["inside_s"] > 0
    assert h["kpi"]["pct"] == 50.0 and h["kpi"]["assigned"] == 1
    # seshanba: hafta davomi — kechagi 50% dan, tayoqcha 2 sekin o'tildi → 100%
    g2 = (await gps.get("/api/v1/gps/coverage", params=day(TUE))).json()["groups"][0]
    assert (g2["yesterday"], g2["day"], g2["checkpoints"][0]["pct"], g2["checkpoints"][1]["pct"]) == (50.0, 100.0, 50.0, 50.0)
    assert g2["checkpoints"][2]["pct"] == 100.0

    d = (await gps.get(f"/api/v1/gps/coverage/mahallas/{mid}", params=day(TUE))).json()
    assert {s["id"]: s["status"] for s in d["sticks"]} == {z[1]: "prev", z[2]: "ok"} and d["pct"] == 100.0
    assert [x["pct"] for x in d["history"]][-2:] == [50.0, 100.0] and d["boundary"] and d["vehicles"] == ["60 101 AB"]
    d = (await gps.get(f"/api/v1/gps/coverage/mahallas/{mid}", params=day(MON))).json()
    tez = next(s for s in d["sticks"] if s["id"] == z[2])
    assert tez["status"] == "tez" and round(tez["speed"]) == 40

    x = await gps.get("/api/v1/gps/coverage/export", params=day(TUE))
    assert x.status_code == 200 and x.headers["content-disposition"].endswith('qamrov-2026-03.xlsx"')
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Соатлик", "09-15.03.2026"]  # agentdagidek: «Соатлик», keyin haftalar (eng yangi birinchi)
    ws = wb["Соатлик"]
    # eng yangi kun tepada: 2–4-qator sarlavha (B — texnika, C — МФЙ), 5-qator ma'lumot, 6 — «Жами (туман)»
    assert [ws.cell(2, c).value for c in (1, 2, 3, 4, 5)] == ["Т/р", "Бириктирилган техника", "МФЙ", "МФЙ га биринчи кирган вақт", "Кечаги якун %"]
    assert ws["F2"].value == "10.03.2026 (Сеш)" and ws["F4"].value == "09:00" and ws["K2"].value == "Кунлик қамров %"
    assert [ws.cell(5, c).value for c in (1, 2, 3, 5, 6, 11)] == [1, "60 101 AB", "Test MFY-1", 0.5, None, 1.0]
    assert ws["F5"].fill.fgColor.rgb.endswith("FF4B4B") and ws["H5"].value == 1.0  # 09:00 — o'zgarmagan (qizil), 12:00 — 100%
    assert ws["A6"].value == "Жами (туман)" and ws["K6"].value == 1.0 and ws["D5"].number_format == "hh:mm"
    mon = next(r for r in range(7, 20) if ws.cell(r, 6).value == "09.03.2026 (Душ)")
    assert ws.cell(mon + 3, 5).value == 0  # dushanba — yangi hafta: kechagi yakun 0%
    wk = wb["09-15.03.2026"]
    assert [wk.cell(5, c).value for c in (1, 2, 3, 4, 5, 6)] == [1, "Test MFY-1", 2, 2, 0, 0]
    assert (wk["H5"].value, wk["I5"].value, wk["G5"].value, wk["B6"].value, wk["C6"].value) == (0.5, 1.0, '=IF(C5=0,"",(C5-E5)/C5)', "Жами", "=SUM(C5:C5)")

    # S6a: statistikadagi brauzer jadvali — Excel bilan aynan bir xil qiymatlar
    q = {"district_id": a, "month": "2026-03"}
    j = (await admin.get("/api/v1/stats/topics/cov/agent/mfy", params=q)).json()
    assert [x["label"] for x in j["sheets"]] == wb.sheetnames and j["sheet"] == "hourly"
    blk = j["hourly"][0]
    assert blk["day"] == "2026-03-10" and blk["wd"] == "Сеш" and blk["mahallas"] == 1
    row = blk["rows"][0]
    assert (row["vehicle"]["plate"], row["vehicle"]["n"], row["mahalla"]["name"], row["mahalla"]["yesterday"], row["mahalla"]["day"]) == (
        ws["B5"].value, ws["A5"].value, ws["C5"].value, ws["E5"].value, ws["K5"].value)
    assert row["mahalla"]["cps"][0] == {"same": True} and row["mahalla"]["cps"][2] == {"v": ws["H5"].value}
    assert blk["total"]["day"] == ws["K6"].value and "first_in_ts" not in row
    w = (await admin.get("/api/v1/stats/topics/cov/agent/mfy", params={**q, "sheet": "2026-03-09"})).json()["week"]
    x = w["rows"][0]
    assert [x["n"], x["name"], x["jami"], x["cov"], x["unc"], x["fast"]] == [wk.cell(5, c).value for c in (1, 2, 3, 4, 5, 6)]
    assert (x["days"][0]["v"], x["days"][1]["v"], x["pct"], w["total"]["jami"], w["label"]) == (0.5, 1.0, 1.0, 2, "09-15.03.2026")
    assert (await admin.get("/api/v1/stats/topics/cov/agent/mfy", params={**q, "sheet": "2026-03-16"})).status_code == 404
    assert (await admin.get("/api/v1/stats/topics/cov/agent/mfy", params={**q, "month": "2099-01"})).json()["error"]["code"] == "bad_month"
    assert (await gps.get("/api/v1/stats/topics/cov/agent/mfy", params=q)).status_code == 403

    # doira: boshqa tuman — rad; menejer — faqat o'qish (ruxsat)
    b = world["districts"]["b"]
    assert (await gps.get("/api/v1/gps/coverage", params={"district_id": b})).status_code == 403
    assert (await manager.get("/api/v1/gps/coverage", params={**day(MON), "district_id": a})).status_code == 200


async def test_tick_finalizes_yesterday(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a, *_ = await _setup(admin, sessionmaker, world)
    _track()
    runner = coverage.Runner(LivePoller(transport=T))
    assert await coverage.tick(sessionmaker, runner, utc(MON, 18, 0)) == 1  # yakshanba — jadval yo'q (o'tkaziladi), dushanba
    n = await coverage.tick(sessionmaker, runner, utc(TUE, 10, 10))  # dushanba yakunlanadi, seshanba hisoblanadi
    assert n == 2 and (a, MON) in runner.done
    assert await coverage.tick(sessionmaker, runner, utc(TUE, 10, 15)) == 1  # endi faqat bugun
    await runner.poller.close()


async def test_coverage_settings(world, client_factory):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    s = (await admin.get("/api/v1/dispatch/coverage-settings")).json()
    assert s["vmax"] == 15 and s["checkpoints"] == ["09:00", "10:00", "12:00", "15:00", "18:00"]
    r = await admin.put("/api/v1/dispatch/coverage-settings", json={"vmax": 12, "checkpoints": ["9:00", "18:00", "13:30"]})
    assert r.status_code == 200 and (r.json()["vmax"], r.json()["checkpoints"]) == (12, ["09:00", "13:30", "18:00"])
    for bad in ({"vmax": 0}, {"visit_min_s": -1}, {"visit_day": "14:00"}, {"workday": "18:00-07:00"}, {"checkpoints": ["25:00"]}):
        r = await admin.put("/api/v1/dispatch/coverage-settings", json=bad)
        assert r.status_code == 422 and r.json()["error"]["code"] == "gps_bad_settings", bad
    assert (await gps.get("/api/v1/dispatch/coverage-settings")).status_code == 403


def test_compare_diff(tmp_path):
    """Solishtirish buyrug'i: kesh zip o'qiladi, tayoqcha va vaqt farqlari topiladi (CRM id → tashqi id)."""
    import json
    import zipfile
    from app.gps import compare
    agent = {"sana": MON.isoformat(), "biriktirish": [["60 101 AB", ["TESTMFY1"]]],
             "mahallalar": {"TESTMFY1": {"hisoblandi": True, "jami": [1, 2], "otilgan": [1], "tez": [2]}},
             "tashqari": {"60 101 AB": 100}, "kirgan": {"60 101 AB": {"TESTMFY1": 5000}}, "ichida": {}}
    z = tmp_path / "kesh.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("kesh/2026-03-09.json", json.dumps(agent))
        f.writestr("kesh/readme.txt", "x")
    assert list(compare.read_kesh(str(z))) == [MON]
    crm = {"mahallalar": {7: {"jami": [11, 12], "otilgan": [11], "tez": [12]}}, "tashqari": {"60 101 AB": 130},
           "kirgan": {"60 101 AB": {7: 5030}}, "ichida": {}}
    ext, key_of = {11: 1, 12: 2}, {7: "TESTMFY1"}
    assert compare.diff_day(agent, crm, ext, key_of) == []
    crm["mahallalar"][7]["otilgan"], crm["tashqari"]["60 101 AB"] = [], 500
    d = compare.diff_day(agent, crm, ext, key_of)
    assert len(d) == 2 and "faqat agent [1]" in d[0] and "tashqari" in d[1]


def test_calc_flag():
    """Agentning «hisoblandi»: sticks JSON «h»; eski yozuvlarda — GPS izi bor-yo'qligi."""
    from app.models import CoverageDay
    from app.services.gps.coverage_view import _calc
    assert _calc(None) is False
    assert _calc(CoverageDay(sticks='{"ok": {}, "h": false}', has_gps=True)) is False
    assert _calc(CoverageDay(sticks='{"ok": {}, "h": true}', has_gps=False)) is True
    assert _calc(CoverageDay(sticks='{"ok": {}}', has_gps=True)) is True


async def test_mock_sample_zip(world, client_factory, sessionmaker):
    """docs/samples/gps-eksport-namuna.zip generatori: import → «Test MFY-2» tayoqchalari jonli sinxronda «o'zgarmagan»,
    sun'iy mashinalar yo'lida — qamrov hisoblanadi (sekin yarim — o'tilgan, tez yarim — «tez»), Excel'da haftalik varaq."""
    import json as _json

    from app.gps import mock_sample
    from app.models import CoverageDay
    from app.services.gps import coverage_view
    admin = await client_factory("admin")
    a = world["districts"]["a"]
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": a, "unit_group": "Test tumani mashinalari"})
    sid = r.json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    assert await sync_tick(sessionmaker, transport=T) == 1
    files = {"file": ("namuna.zip", mock_sample.build(SERVER), "application/zip")}
    p = (await admin.post("/api/v1/dispatch/import/preview", files=files)).json()
    assert p["source_id"] == sid and (p["zones"]["new"], p["zones"]["changed"], p["zones"]["deactivated"]) == (0, 0, 0)
    res = (await admin.post("/api/v1/dispatch/import/apply", files=files, data={"mapping": _json.dumps({"Test tumani": a})})).json()
    assert res["stats"]["mahallas_created"] == 2

    mock_server.STATE["synthetic_messages"] = True  # sun'iy iz real vaqt bo'yicha (oxirgi 24 soat)
    loc = datetime.now(TZ)
    day = loc.date() if loc.hour >= 10 else loc.date() - timedelta(days=1)
    async with sessionmaker() as db:
        m2 = (await db.execute(select(Mahalla).where(Mahalla.district_id == a, Mahalla.name == "Test MFY-2"))).scalar_one()
        await schedule.save_day(db, None, a, day, [{"vehicle_id": world["vehicles"]["v1"], "service": "individual",
                                                    "mahalla_ids": [m2.id], "object_ids": []}])
    runner = coverage.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        await runner.run_day(db, a, day)
    await runner.poller.close()
    async with sessionmaker() as db:
        row = (await db.execute(select(CoverageDay).where(CoverageDay.mahalla_id == m2.id, CoverageDay.day == day))).scalar_one()
        data = _json.loads(row.sticks)
        assert data["h"] is True and data["ok"] and data.get("tez")
        xb = await coverage_view.export_month(db, a, "Test", day)
    assert len(load_workbook(io.BytesIO(xb)).sheetnames) >= 2  # «Соатлик» + hafta


async def test_backfill_past_days(world, client_factory, sessionmaker):
    """O'tgan kunlar (ТЕХ СВОДКА importidan keyin): worker'ning run_day funksiyalari bilan, eskidan yangiga, yakunlangan — skip."""
    from app.gps import backfill, texnika, visits
    from app.models import CoverageDay
    admin = await client_factory("admin")
    a, mid, *_ = await _setup(admin, sessionmaker, world)
    _track()
    runners = {"coverage": coverage.Runner(LivePoller(transport=T)), "texnika": texnika.Runner(LivePoller(transport=T)),
               "visits": visits.Runner(LivePoller(transport=T))}
    try:
        rep = await backfill.run(sessionmaker, a, runners=runners)
        assert [(r["day"], r["coverage"]) for r in rep] == [(MON.isoformat(), "ok"), (TUE.isoformat(), "ok")]
        assert all(not str(r[p]).startswith("xato") for r in rep for p in backfill.PARTS), rep
        async with sessionmaker() as db:
            rows = {c.day: c for c in (await db.execute(select(CoverageDay).where(CoverageDay.mahalla_id == mid))).scalars()}
            assert set(rows) == {MON, TUE} and all(c.final for c in rows.values())
        rep = await backfill.run(sessionmaker, a, runners=runners, only=("coverage",))  # yakunlangan — qayta hisoblanmaydi
        assert [r["coverage"] for r in rep] == ["skip", "skip"]
        rep = await backfill.run(sessionmaker, a, d_from=TUE, force=True, only=("coverage",), runners=runners)
        assert [(r["day"], r["coverage"]) for r in rep] == [(TUE.isoformat(), "ok")]
    finally:
        for r in runners.values():
            await r.poller.close()
