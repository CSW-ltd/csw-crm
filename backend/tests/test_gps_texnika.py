"""GPS PR-F: texnika kunlik hisoboti — smena (agent qoidasi), SmartGPS shablonlari (soxta exec_report), turib qolgan kunlar,
o'qish API'si va oylik Excel. Faqat sun'iy ma'lumot (app/gps/mock_server.py)."""
import copy
import io
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import ASGITransport
from openpyxl import load_workbook

from app.gps import mock_server, texnika
from app.gps.live import LivePoller
from app.gps_worker import tick as sync_tick
from app.services import schedule

SERVER = "http://mock.gps.test"
T = ASGITransport(app=mock_server.app)
TZ = timezone(timedelta(hours=5))
MON, TUE = date(2026, 3, 9), date(2026, 3, 10)


def ts(d: date, h: int, m: int = 0, s: int = 0) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=TZ).timestamp()) + h * 3600 + m * 60 + s


def utc(d: date, h: int, m: int = 0) -> datetime:
    return datetime.fromtimestamp(ts(d, h, m), tz=timezone.utc).replace(tzinfo=None)


def drive(d: date, h0: int, h1: int, kmh: float = 30) -> list[tuple]:
    """Har 60 s nuqta, sharqqa qarab yurish (h0..h1), keyin to'xtash."""
    out, x = [], 70.50
    for i, t in enumerate(range(ts(d, h0), ts(d, h1), 60)):
        x += kmh / 60 / 85.0  # ~km → gradus (40° kenglikda 1° ≈ 85 km)
        out.append((t, round(x, 6), 40.5, kmh))
    out += [(ts(d, h1) + 600 * k, round(x, 6), 40.5, 0) for k in range(1, 6)]
    return out


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    mock_server.STATE["synthetic_messages"] = False
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


def test_parsers_and_shift():
    assert texnika.to_secs("5:23:10") == 19390 and texnika.to_secs("1 д 2:03:00") == 93780 and texnika.to_secs("45 мин") == 2700
    assert texnika.to_num("42,5 км") == 42.5 and texnika.to_num("-----") is None
    tbl = {"header": ["№", "Пробег"], "total": ["", "-----"], "rows": [{"c": ["1", "10 км"]}, {"c": ["2", "5.5 км"]}]}
    assert texnika.tval(tbl, "sum", "пробег") == 15.5  # «Итого» bo'sh — qatorlar yig'indisi
    msgs = drive(MON, 7, 12)
    sh = texnika.shift_for_day(msgs, MON, ts(TUE, 9), 1.0)
    assert sh[0] == ts(MON, 7) and sh[2] is False and ts(MON, 11, 58) <= sh[1] <= ts(MON, 12)
    # kun hali tugamagan, 3 soatdan kam to'xtagan — smena davom etmoqda
    assert texnika.shift_for_day(msgs, MON, ts(MON, 13), 1.0)[2] is True
    assert texnika.shift_for_day(msgs, TUE, ts(TUE, 20), 1.0) is None
    # tungi smena: dushanba 22:00 dan seshanba 02:00 gacha — dushanbaga yoziladi, seshanbada yangi smena yo'q
    night = drive(MON, 22, 26)
    assert texnika.shift_for_day(night, MON, ts(TUE, 20), 1.0)[0] == ts(MON, 22)
    assert texnika.shift_for_day(night, TUE, ts(TUE, 20), 1.0) is None
    segs = texnika.timeline(msgs, ts(MON, 7), ts(MON, 12, 30))
    assert segs[0][2] == "mv" and segs[-1][2] == "st"
    # tezlik oraliqlari (agent e2e3f9b): 65–75 / 76–90 / 91+ — eng katta tezlik bo'yicha
    assert [texnika.band_of(v) for v in (66, 75.4, 75.6, 90, 91, 140)] == [0, 0, 1, 1, 2, 2]
    t = {"header": ["№", "Кол-во", "Макс. скорость"], "leaves": [{"c": ["1", "1", "70 км/ч"]}, {"c": ["2", "1", "95 км/ч"]},
                                                                 {"c": ["3", "0", "0 км/ч"]}, {"c": ["4", "1", "60 км/ч"]}]}
    assert texnika.bands_from_report(t) == [1, 0, 1]
    assert texnika.bands_from_report({**t, "leaves": [{"c": ["1", "4", "80 км/ч"]}]}) is None  # jamlangan qator — izdan
    assert texnika.bands_from_report({**t, "leaves": None}) is None
    # agent 2acedd6: aynan 65 km/soat ham buzilish (65–75)
    assert texnika.bands_from_report({**t, "leaves": [{"c": ["1", "1", "65 км/ч"]}, {"c": ["2", "1", "64 км/ч"]}]}) == [1, 0, 0]
    trk = [(0, 0, 0, 50), (10, 0, 0, 70), (20, 0, 0, 80), (30, 0, 0, 40), (40, 0, 0, 100), (400, 0, 0, 70), (410, 0, 0, 30)]
    assert texnika.bands_from_track(trk, 0, 1000) == [1, 1, 1]  # 70→80 bir bo'lak (80), 100, uzilishdan (>120 s) keyin 70 — alohida
    loc = lambda h, m: datetime(2026, 3, 9, h, m, tzinfo=TZ)  # noqa: E731
    assert [texnika.due_hour(loc(h, m), "06:05-18:05") for h, m in ((6, 4), (6, 5), (9, 3), (9, 30), (21, 0))] == [None, 6, 8, 9, 18]


async def _setup(admin, sessionmaker, world):
    mock_server.STATE["unit_groups"][7001]["u"] = [9002]  # faqat 60 101 AB (CRM v1) — sinxron boshqa mashina yaratmasin
    a = world["districts"]["a"]
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": a, "unit_group": "Test tumani mashinalari"})
    sid = r.json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"texnika": "Test motochas hisoboti",
                                                                             "tezlik": "Test tezlik hisoboti"}})
    assert await sync_tick(sessionmaker, transport=T) == 1
    async with sessionmaker() as db:  # 60 102 AB — GPS'siz: dushanba jadvalda (yurgan), seshanba yo'q
        await schedule.save_day(db, None, a, MON, [{"vehicle_id": world["vehicles"]["v2"], "service": "legal"},
                                                   {"vehicle_id": world["vehicles"]["v1"], "service": "legal",
                                                    "driver_id": world["users"]["driver"]}])
    mock_server.STATE["messages"][9002] = [{"t": t, "pos": {"x": x, "y": y, "s": s}} for t, x, y, s in drive(MON, 7, 12)]
    return a


async def test_worker_report_and_api(world, client_factory, sessionmaker):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a = await _setup(admin, sessionmaker, world)
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    runner = texnika.Runner(LivePoller(transport=T))
    mock_server.STATE["report_values"] = {"tezlik_qator": [70, 95, 80]}
    async with sessionmaker() as db:
        st = await runner.run_day(db, a, MON, utc(MON, 19))
    assert st == {"vehicles": 2, "went": 2, "errors": 0, "final": False}
    assert "report/cleanup_result" in mock_server.STATE["calls"]
    async with sessionmaker() as db:
        await runner.run_day(db, a, TUE, utc(TUE, 19))
    await runner.poller.close()

    r = (await gps.get("/api/v1/gps/texnika", params={"day": MON.isoformat()})).json()
    rows = {x["plate"]: x for x in r["rows"]}
    x = rows["60 101 AB"]
    assert (x["went"], x["has_gps"], x["shift"]["start"], x["driver"]) == (True, True, "07:00", "Haydovchi A")
    assert (x["v"]["umumiy"], x["v"]["poligon"], x["v"]["probeg"], x["v"]["maxv"], x["v"]["toxtash_vaqt"]) == (28800, 3, 42.5, 95, 2100)
    assert (x["v"]["tezlik_soni"], x["v"]["tezlik_oraliq"], x["v"]["tezlik_manba"]) == (3, [1, 1, 1], "hisobot")
    assert x["trip"] == {"time": 9600, "km": 14.2, "fuel": 4.1}
    assert (rows["60 102 AB"]["went"], rows["60 102 AB"]["has_gps"]) == (True, False)  # GPS'siz — jadval bo'yicha
    assert (r["kpi"]["out"], r["kpi"]["all"], r["kpi"]["km"], r["kpi"]["poligon"], r["kpi"]["speed"], r["kpi"]["bands"]) == (2, 2, 42.5, 3, 3, [1, 1, 1])
    assert r["timeline"][0]["segs"][0][2] == "mv"

    # seshanba: ikkalasi yurmagan — turib qolganlar tepada; GPS'li — dushanbadan keyin (1 kun), GPS'siz — noma'lum
    r = (await gps.get("/api/v1/gps/texnika", params={"day": TUE.isoformat()})).json()
    rows = {x["plate"]: x for x in r["rows"]}
    assert rows["60 101 AB"]["idle"] == {"since": TUE.isoformat(), "days": 1, "unknown": False, "manual": False}
    assert rows["60 102 AB"]["idle"]["since"] == TUE.isoformat()  # dushanba yurgan (jadval) → seshanbadan
    assert (r["kpi"]["out"], r["kpi"]["idle"]) == (0, 2)
    # qo'lda kiritilgan to'xtagan sana — ustun; kelajak sana — rad; boshqa tuman mashinasi — topilmadi
    assert (await gps.put(f"/api/v1/gps/texnika/idle/{v2}", json={"stopped": "2099-01-01"})).status_code == 422
    assert (await gps.put(f"/api/v1/gps/texnika/idle/{world['vehicles']['vb']}", json={"stopped": None})).status_code == 404
    await gps.put(f"/api/v1/gps/texnika/idle/{v2}", json={"stopped": "2026-03-01"})
    rows = {x["plate"]: x for x in (await gps.get("/api/v1/gps/texnika", params={"day": TUE.isoformat()})).json()["rows"]}
    assert rows["60 102 AB"]["idle"]["days"] == 1  # dushanba yurgan — qo'lda kiritilgan eskiroq sanadan ustun

    x = await gps.get("/api/v1/gps/texnika/export", params={"day": TUE.isoformat()})
    assert x.status_code == 200 and x.headers["content-disposition"].endswith('texnika-2026-03.xlsx"')
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["10.03.2026", "09.03.2026", "Жами"]  # agentdagidek: eng yangi kun birinchi
    ws = wb["09.03.2026"]
    assert (ws["W4"].value, ws["X4"].value, ws["Z4"].value, ws["AD3"].value, ws["A5"].value) == ("жами\nсони", "65–75", "91+", "Изох", "Asaka tumani")
    assert ws.max_column == 30 and ws["A1"].value.startswith("BIO TEX EKO — техникалар кунлик ҳисоботи")
    row = next(r for r in range(6, 12) if ws.cell(r, 2).value == "60 101 AB")
    assert ([ws.cell(row, c).value for c in (5, 7, 15, 23, 24, 25, 26)] == ["Haydovchi A", "07:00:00", 3, 3, 1, 1, 1]
            and ws.cell(row, 3).value is None)  # agentda C (biriktirilgan haydovchi) bo'sh
    tot = next(r for r in range(6, 14) if ws.cell(r, 2).value == "Жами")
    assert [ws.cell(tot, c).value for c in (4, 15, 23, 24, 29)] == [2, 3, 3, 1, 0]
    j = wb["Жами"]
    assert j.max_column == 21 and j["R3"].value == "Тезлик 65–75 км/соат: сони" and j["A4"].value == "Asaka tumani"
    jr = next(r for r in range(5, 8) if j.cell(r, 2).value == "60 101 AB")
    assert [j.cell(jr, c).value for c in (3, 17, 18, 19, 20, 21)] == [1, 3, 1, 1, 1, 1]  # oy oxirida (seshanba) 1 kun turgan
    assert (await gps.get("/api/v1/gps/texnika", params={"district_id": world["districts"]["b"]})).status_code == 403


async def test_tick_hourly_and_final(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a = await _setup(admin, sessionmaker, world)
    runner = texnika.Runner(LivePoller(transport=T))
    assert await texnika.tick(sessionmaker, runner, utc(MON, 6, 0)) == 0   # oynadan oldin
    assert await texnika.tick(sessionmaker, runner, utc(MON, 9, 10)) == 1
    assert await texnika.tick(sessionmaker, runner, utc(MON, 9, 40)) == 0  # shu soatda hisoblangan
    assert await texnika.tick(sessionmaker, runner, utc(MON, 10, 6)) == 1
    assert await texnika.tick(sessionmaker, runner, utc(TUE, 9, 0)) == 1   # seshanba 09 (kecha hali yakunlanmaydi)
    assert await texnika.tick(sessionmaker, runner, utc(TUE, 10, 6)) == 2  # dushanba yakuni + seshanba 10
    assert await texnika.tick(sessionmaker, runner, utc(TUE, 10, 30)) == 0
    await runner.poller.close()
    r = await (await client_factory("gps")).get("/api/v1/gps/texnika", params={"day": MON.isoformat()})
    assert r.json()["final"] is True
    # eski versiyada (tezlik oraliqlarisiz) hisoblangan kun — bir marta qayta olinadi
    from sqlalchemy import update
    from app.models import VehicleDay
    async with sessionmaker() as db:
        await db.execute(update(VehicleDay).where(VehicleDay.day == MON, VehicleDay.has_gps.is_(True)).values(report='{"probeg": 1}'))
        await db.commit()
    runner = texnika.Runner(LivePoller(transport=T))
    runner.ran = {(a, TUE): 10}
    assert await texnika.tick(sessionmaker, runner, utc(TUE, 10, 40)) == 1
    assert await texnika.tick(sessionmaker, runner, utc(TUE, 10, 50)) == 0
    await runner.poller.close()
    r = (await (await client_factory("gps")).get("/api/v1/gps/texnika", params={"day": MON.isoformat()})).json()
    assert next(x for x in r["rows"] if x["has_gps"])["v"]["tezlik_oraliq"] == [1, 0, 0] and r["final"] is True


def test_compare_texnika_diff():
    from app.gps.compare import diff_texnika
    agent = {"smena": [1000, 9000, False], "hisobot": {"umumiy": 8000, "probeg": 42.5, "poligon": 3, "maxv": 72}}
    vals = {"umumiy": 8030, "probeg": 42.5, "poligon": 3, "maxv": 72}
    assert diff_texnika(agent, (1010, 9020, False), vals) == []
    vals["probeg"] = 40.0
    assert diff_texnika(agent, (1010, 9500, False), vals) == ["smena: agent [1000, 9000], CRM [1010, 9500]", "probeg: agent 42.5, CRM 40.0"]
    assert diff_texnika({"smena": None}, None, {}) == []


async def test_speed_bands_from_track_and_agent_file(world, client_factory, sessionmaker):
    """Hisobot oraliqlari «Кол-во» ga mos kelmasa — GPS izidan; admin — agent formatidagi umumiy fayl (Statistika › Texnika)."""
    admin = await client_factory("admin")
    a = await _setup(admin, sessionmaker, world)
    mock_server.STATE["report_values"] = {"tezlik_qator": [70], "tezlik_soni": "4"}
    runner = texnika.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(MON, 19))
    await runner.poller.close()
    r = (await admin.get("/api/v1/gps/texnika", params={"day": MON.isoformat(), "district_id": a})).json()
    v = next(x for x in r["rows"] if x["has_gps"])["v"]
    assert v["tezlik_manba"] == "iz" and len(v["tezlik_oraliq"]) == 3
    x = await admin.get("/api/v1/stats/topics/tex/agent-export", params={"period": "range", "from": "2026-03-01", "to": "2026-03-09"})
    assert x.status_code == 200 and x.headers["content-disposition"].endswith('texnika-2026-03.xlsx"')
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["09.03.2026", "Жами"]
    names = [wb["09.03.2026"].cell(r, 1).value for r in range(5, 20)]
    assert "Asaka tumani" in names and "Termiz shahri" in names  # doiradagi barcha tumanlar bloklari
    legal = await client_factory("legal")
    assert (await legal.get("/api/v1/stats/topics/tex/agent-export", params={"period": "month"})).status_code == 403
