"""GPS H3: МСП/konteyner tashriflari agentdagidek (msp_qamrov.py) — SmartGPS tashrif shabloni (mashinalar guruhi),
kun 05:00–05:00, ≥2 daqiqa — xizmat, 5 holat, Excel (kun / hafta / «Гуруҳлар текшируви»). Faqat sun'iy ma'lumot."""
import copy
import io
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import ASGITransport
from openpyxl import load_workbook
from sqlalchemy import select

from app.gps import mock_server, visits
from app.gps.live import LivePoller
from app.gps_worker import tick as sync_tick
from app.models import GpsObject, GpsVisit
from app.services import schedule

SERVER = "http://mock.gps.test"
T = ASGITransport(app=mock_server.app)
TZ = timezone(timedelta(hours=5))
MON = date(2026, 3, 9)


def ts(d: date, h: int, m: int = 0) -> int:
    return int(datetime(d.year, d.month, d.day, h, m, tzinfo=TZ).timestamp())


def utc(d: date, h: int, m: int = 0) -> datetime:
    return datetime.fromtimestamp(ts(d, h, m), tz=timezone.utc).replace(tzinfo=None)


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    mock_server.STATE["synthetic_messages"] = False
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


def test_parse_rows_like_agent():
    tb = {"header": ["№", "Группировка", "Геозона", "Время входа", "Время выхода", "Общее время"], "rows": [
        {"c": ["1", "60 101 AB", "-----", "09.03.2026 09:00:00", "09.03.2026 10:00:00", "0:10:00"], "r": [
            {"c": ["1.1", "", "Test МСП-1", "09.03.2026 09:00:00", "09.03.2026 09:05:00", "0:05:00"]},
            {"c": ["1.2", "09.03.2026", "Test МСП-1", "09.03.2026 09:00:00", "", ""]},  # sana — mashina emas; takror
            {"c": ["1.3", "", "", "09.03.2026 09:30:00", "09.03.2026 09:31:00", "0:01:00"]},  # geozonasiz — tashlanadi
        ]}]}
    vs = visits.dedupe(visits.parse([tb], "msp"))
    assert vs == [{"geozona": "Test МСП-1", "mashina": "60 101 AB", "kirish": ts(MON, 9), "chiqish": ts(MON, 9, 5),
                   "davom": 300, "tur": "msp"}]
    assert visits.nkey("Тест МСП-1 (қўшимча)") == visits.nkey("ТЕСТ МСП 1 (КУШИМЧА)")
    assert visits.same_plate("HOWO 60 101 AB", "60101AB") and not visits.same_plate("60 101 AB", "60 102 AB")


async def _setup(admin, sessionmaker, world):
    a = world["districts"]["a"]
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": a, "unit_group": "Test tumani mashinalari"})
    sid = r.json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {
        "msp": "Test МСП hisoboti", "kon": "Test konteyner hisoboti",
        "msp_tashrif": "Test МСП tashrif", "kon_tashrif": "Test konteyner tashrif"}})
    assert await sync_tick(sessionmaker, transport=T) == 1
    async with sessionmaker() as db:
        o = {x.name: x.id for x in (await db.execute(select(GpsObject).where(GpsObject.district_id == a))).scalars()}
        await schedule.save_day(db, None, a, MON, [{"vehicle_id": world["vehicles"]["v1"], "service": "individual",
                                                    "mahalla_ids": [], "object_ids": [o["Test МСП-1"], o["Test МСП-2"],
                                                                                      o["Test konteyner-1"]]}])
    return a, o


async def test_worker_status_and_excel(world, client_factory, sessionmaker):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a, o = await _setup(admin, sessionmaker, world)
    v = lambda z, u, h, m, dur: {"zone": z, "unit": u, "t_in": ts(MON, h, m), "t_out": ts(MON, h, m) + dur}  # noqa: E731
    mock_server.STATE["visits"] = [
        v(4, 9002, 9, 10, 300), v(4, 9002, 13, 40, 200),  # МСП-1: rejadagi mashina, ikki marta → Борилди
        v(6, 9001, 10, 0, 180),                           # МСП-2: boshqa mashina → Бошқа техника борди
        v(7, 9002, 11, 0, 60),                            # konteyner-2: 1 daqiqa — xizmat emas → Режада йўқ
        v(8, 9002, 12, 0, 150),                           # konteyner-3: rejada yo'q → Режада йўқ, борилган
        {"zone": 4, "unit": 9002, "t_in": ts(MON, 4, 0), "t_out": ts(MON, 4, 10)},  # 05:00 dan oldin — oldingi kun
    ]                                                     # konteyner-1: rejada, tashrif yo'q → Борилмади
    runner = visits.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        r = await runner.run_day(db, a, MON, utc(MON, 15, 0))
    assert r == {"visits": 5, "final": False, "error": None}
    async with sessionmaker() as db:
        r = await runner.run_day(db, a, MON, utc(MON + timedelta(days=1), 6, 5))  # ertasi 05:00 + 1 soat — yakuniy
        rows = list((await db.execute(select(GpsVisit).where(GpsVisit.day == MON))).scalars())
    assert r["final"] is True and len(rows) == 5
    assert {(x.zone_name, x.vehicle_id) for x in rows if x.zone_name == "Test МСП-1"} == {("Test МСП-1", world["vehicles"]["v1"])}
    await runner.poller.close()

    s = (await gps.get("/api/v1/gps/objects/status", params={"day": MON.isoformat()})).json()
    assert s["final"] is True and s["rule"] == {"min_s": 120, "day_start": "05:00"}
    msp = {i["name"]: i for i in s["kinds"]["msp"]["items"]}
    assert (msp["Test МСП-1"]["status"], msp["Test МСП-1"]["served"]) == ("bordi", 2)
    assert [x["in"] for x in msp["Test МСП-1"]["visits"]] == ["09:10", "13:40"]
    assert (msp["Test МСП-2"]["status"], msp["Test МСП-2"]["other"]) == ("boshqa", ["01 001 AAA (test)"])
    kon = {i["name"]: i["status"] for i in s["kinds"]["kon"]["items"]}
    assert kon == {"Test konteyner-1": "bormadi", "Test konteyner-2": "yoq", "Test konteyner-3": "qoshimcha"}
    assert s["kinds"]["msp"]["kpi"] == {"plan": 2, "done": 1, "other": 1, "missed": 0, "extra": 0, "pct": 50.0}
    assert s["kinds"]["kon"]["kpi"] == {"plan": 1, "done": 0, "other": 0, "missed": 1, "extra": 1, "pct": 0.0}
    assert [x["status"] for x in s["kinds"]["kon"]["items"]] == ["bormadi", "qoshimcha", "yoq"]  # agent tartibi

    x = await gps.get("/api/v1/gps/objects/export", params={"kind": "msp", "day": MON.isoformat()})
    assert x.status_code == 200 and x.headers["content-disposition"].endswith('msp-2026-03.xlsx"')
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["09.03.2026", "09-15.03.2026", "Гуруҳлар текшируви"]
    ws = wb["09.03.2026"]
    assert ws["B1"].value.startswith("МСП қамрови — 09.03.2026 (Душанба)") and ws["B1"].value.endswith("ЯКУНИЙ")
    assert (ws["C3"].value, ws["E3"].value, ws["G3"].value, ws["I3"].value, ws["K3"].value, ws["M3"].value) == (2, 1, 1, 0, 0, 0.5)
    assert [ws.cell(5, c).value for c in range(2, 13)] == ["№", "Группировка", "Геозона", "Время входа", "Время выхода",
                                                           "Общее время", "Посещений", "Тури", "Гуруҳ", "Бириктирилган техника", "Ҳолат"]
    # boshqa (1-qator), keyin bordi — ikki tashrif, ikki qator, umumiy kataklar birlashtirilgan
    assert (ws["D6"].value, ws["L6"].value) == ("Test МСП-2", "⚠ Бошқа техника борди: 01 001 AAA (test)")
    assert (ws["D7"].value, ws["H7"].value, ws["E7"].value, ws["E8"].value, ws["L7"].value) == ("Test МСП-1", 2, "09:10", "13:40", "✓ Борилди")
    assert "D7:D8" in {str(m) for m in ws.merged_cells.ranges} and ws["J7"].value == "Test МСП guruhi"
    assert ws.cell(7, 13 + 9 - 7).fill.fgColor.rgb.endswith("63BE7B") and len(ws._charts) == 1
    wk = wb["09-15.03.2026"]
    assert (wk["C4"].value, wk["E4"].value, wk["L4"].value, wk["M4"].value) == ("Test МСП-1", "✓", 1, 1)
    assert (wk["C5"].value, wk["E5"].value, wk["N5"].value) == ("Test МСП-2", "⚠", 1)
    ck = wb["Гуруҳлар текшируви"]
    assert (ck["C4"].value, ck["E4"].value, ck["F4"].value) == ("Test МСП guruhi", "✓ SmartGPS'да бор", "2 та: Test МСП-1, Test МСП-2")
    k = load_workbook(io.BytesIO((await gps.get("/api/v1/gps/objects/export", params={"kind": "kon", "day": MON.isoformat()})).content))
    assert k["09.03.2026"]["B1"].value.startswith("Контейнерлар қамрови") and k["09-15.03.2026"]["C3"].value == "Контейнер"

    # boshqa tuman — rad
    assert (await gps.get("/api/v1/gps/objects/status", params={"district_id": world["districts"]["b"]})).status_code == 403


async def test_tick_every_30_min_and_final(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a, _ = await _setup(admin, sessionmaker, world)
    mock_server.STATE["visits"] = []
    runner = visits.Runner(LivePoller(transport=T))
    # 04:30 — tashrif kuni hali kechagi (05:00 dan oldin): kecha va undan oldingi kun
    assert visits.current_day(utc(MON, 4, 30), "05:00") == MON - timedelta(days=1)
    assert await visits.tick(sessionmaker, runner, utc(MON, 9, 0)) == 2   # kecha (yakuniy) va bugun
    assert await visits.tick(sessionmaker, runner, utc(MON, 9, 20)) == 0  # shu 30 daqiqalik bo'lakda — qayta yo'q
    assert await visits.tick(sessionmaker, runner, utc(MON, 9, 31)) == 1  # yangi bo'lak — faqat bugun (kecha yakunlangan)
    await runner.poller.close()
    runner2 = visits.Runner(LivePoller(transport=T))  # worker qayta ishga tushdi — yakunlangan kecha bazadan bilinadi
    assert await visits.tick(sessionmaker, runner2, utc(MON, 10, 0)) == 1
    await runner2.poller.close()


def test_compare_visits():
    from app.gps.compare import diff_visits
    a = [{"geozona": "Test МСП-1", "mashina": "60 101 AB", "kirish": 100, "davom": 300, "tur": "МСП"},
         {"geozona": "Test МСП-2", "mashina": "60 101 AB", "kirish": 900, "davom": 200, "tur": "МСП"}]
    c = [{"geozona": "TEST МСП-1", "mashina": "60101AB", "kirish": 100, "davom": 330, "tur": "msp"},
         {"geozona": "Test МСП-2", "mashina": "60 101 AB", "kirish": 900, "davom": 500, "tur": "msp"}]
    assert diff_visits(a, c) == ["  Test МСП-2 / 60 101 AB: davom agent 200, CRM 500"]
    assert diff_visits(a, c[:1]) == ["  faqat agent: Test МСП-2 / 60 101 AB / 900"]
