"""Statistika S3 «Qamrov» — faqat agent Excel'lari ko'rsatkichlari: MFY haftalik «Жами» (haftalar yig'indisi), «Соатлик»
«Жами (туман)», МСП / konteyner infografikasi; Tuman → MFY / obyekt → kunlar; agent fayllari zip. Faqat sun'iy ma'lumot."""
import io
import zipfile
from datetime import timedelta

from openpyxl import load_workbook

from app.gps import coverage
from app.gps.live import LivePoller
from app.models import GpsVisit, GpsVisitDay
from tests.test_gps_coverage import MON, T, TUE, _setup, _track, fresh_mock, utc  # noqa: F401 — fixture

P = {"period": "range", "from": MON.isoformat(), "to": TUE.isoformat()}


async def _data(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a, mid, msp, _ = await _setup(admin, sessionmaker, world)
    _track()
    runner = coverage.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(TUE, 10, 10))
    async with sessionmaker() as db:
        await runner.run_day(db, a, TUE, utc(TUE + timedelta(days=1), 10, 10))
    await runner.poller.close()
    async with sessionmaker() as db:  # dushanba: rejadagi МСП-1 ga rejadagi mashina 5 daqiqa — Борилди
        db.add_all([GpsVisit(district_id=a, day=MON, kind="msp", zone_name="Test МСП-1", unit_name="60 101 AB", object_id=msp,
                             entered_at=utc(MON, 13, 0), exited_at=utc(MON, 13, 5), dur_s=300),
                    GpsVisitDay(district_id=a, day=MON, final=True, visits=1, computed_at=utc(TUE, 7, 0))])
        await db.commit()
    return admin, a, mid, msp


async def test_cov_topic_drill_and_zip(world, client_factory, sessionmaker):
    admin, a, mid, msp = await _data(world, client_factory, sessionmaker)
    legal = await client_factory("legal")
    assert (await legal.get("/api/v1/stats/topics/cov", params=P)).status_code == 403
    assert {x["key"]: x["ready"] for x in (await admin.get("/api/v1/stats/topics")).json()["topics"]}["cov"] is True

    d = (await admin.get("/api/v1/stats/topics/cov", params=P)).json()
    k = {x["key"]: x["value"] for x in d["kpis"]}
    # haftalik «Жами»: 2 tayoqcha, ikkalasi o'tildi (dushanba 1, seshanba 2)
    assert (k["c_pct"], k["c_sticks"], k["c_passed"], k["c_left"], k["c_fast"]) == (100.0, 2, 2, 0, 0)
    # «Соатлик» «Жами (туман)»: kunlik 1/2 va 2/2 → 75%; kechagi yakun 0 va 1 → 25%; 09:00 — 0+1, 10:00 — 1+1 (seshanba 10:15 da) → 25%, 50%
    assert (k["c_day"], k["c_y"], k["cp1"], k["cp2"]) == (75.0, 25.0, 25.0, 50.0)
    assert k["c_in"] > 0 and k["c_out"] is not None
    assert (k["msp_plan"], k["msp_done"], k["msp_other"], k["msp_missed"], k["msp_extra"], k["msp_pct"]) == (1, 1, 0, 0, 0, 100.0)
    assert (k["kon_plan"], k["kon_pct"]) == (0, None)
    assert [x["key"] for x in d["kpis"]][:6] == ["c_pct", "c_sticks", "c_passed", "c_left", "c_fast", "c_y"]
    assert d["checkpoints"] == ["09:00", "10:00", "12:00", "15:00", "18:00"]
    assert d["series"]["labels"] == ["09.03", "10.03"] and d["series"]["cur"] == [50.0, 100.0]
    row = next(x for x in d["districts"] if x["district_id"] == a)
    assert row["values"]["c_passed"] == 2 and row["trend"][-1] == 2
    assert d["regions"][0]["values"]["c_pct"] == 100.0

    # tuman → MFY'lar
    s = (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": a})).json()
    assert s["level"] == "staff" and s["sub"] == "mfy"
    m = s["rows"][0]
    assert (m["user_id"], m["name"], m["values"]["c_sticks"], m["values"]["c_pct"], m["values"]["c_day"]) == (mid, "Test MFY-1", 2, 100.0, 75.0)
    assert m["left_ids"] == "" and m["week"] == MON.isoformat()
    # MFY → «Соатлик» qatorlari (eng yangi birinchi)
    r = (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": a, "staff_id": mid})).json()
    assert [(x["day"], x["vehicle"], x["c_day"], x["c_y"]) for x in r["rows"]] == [
        (TUE.isoformat(), "60 101 AB", 100.0, 50.0), (MON.isoformat(), "60 101 AB", 50.0, 0.0)]
    assert r["rows"][1]["first_in"] == "09:30" and r["rows"][1]["cps"][:2] == [0.0, 50.0]
    # МСП → obyektlar → kunlar
    s = (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": a, "sub": "msp"})).json()
    o = next(x for x in s["rows"] if x["user_id"] == msp)
    assert o["values"] == {"plan": 1, "done": 1, "other": 0, "missed": 0, "extra": 0, "pct": 100.0}
    r = (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": a, "sub": "msp", "staff_id": msp})).json()
    assert [(x["day"], x["status"], x["served"]) for x in r["rows"]] == [(MON.isoformat(), "bordi", 1)]
    assert r["rows"][0]["visits"][0]["in"] == "13:00"
    assert (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": world["districts"]["b"],
                                                                       "staff_id": mid})).status_code == 404
    assert (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": a, "sub": "x"})).status_code == 422

    # Excel (umumiy) — agent sarlavhalari bilan
    x = await admin.get("/api/v1/stats/topics/cov/export", params=P)
    ws = load_workbook(io.BytesIO(x.content))["Ko'rsatkichlar"]
    assert ws["A4"].value == "МФЙ: Қамров даражаси %" and ws["A10"].value == "Қамров 09:00 гача %"
    # agent fayllari zip: MFY va МСП (konteyner ro'yxati yo'q tumanda — faqat obyekt turlari bo'yicha)
    z = await admin.get("/api/v1/stats/topics/cov/agent-export", params=P)
    assert z.status_code == 200 and z.headers["content-disposition"].endswith('qamrov-2026-03.zip"')
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert any(n.endswith("қамрови.xlsx") and "МСП" not in n for n in names) and any("МСП қамрови" in n for n in names)
    assert (await legal.get("/api/v1/stats/topics/cov/agent-export", params=P)).status_code == 403


async def test_cov_levels_prev_and_kpi_prefs(world, client_factory, sessionmaker):
    """Qamrov ierarxiyasi: viloyat / tuman / MFY / obyekt qatorlarida prev (o'tgan davr) — KPI kartalari o'zgarishi uchun;
    agent jadvallarida mahalla id; KPI tanlovi — har foydalanuvchiga, har tabga alohida."""
    admin, a, mid, msp = await _data(world, client_factory, sessionmaker)
    nxt = {"period": "range", "from": (TUE + timedelta(days=1)).isoformat(), "to": (TUE + timedelta(days=2)).isoformat()}
    d = (await admin.get("/api/v1/stats/topics/cov", params=nxt)).json()  # o'tgan davr — MON..TUE
    row = next(x for x in d["districts"] if x["district_id"] == a)
    assert row["prev"]["c_passed"] == 2 and row["prev"]["msp_done"] == 1
    assert d["regions"][0]["prev"]["c_pct"] == 100.0
    s = (await admin.get("/api/v1/stats/topics/cov/drill", params={**nxt, "district_id": a})).json()
    assert all("prev" in r for r in s["rows"])
    s = (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": a})).json()
    m = next(r for r in s["rows"] if r["user_id"] == mid)
    assert m["values"]["cp2"] is not None and m["prev"]["c_passed"] in (0, None)
    o = next(r for r in (await admin.get("/api/v1/stats/topics/cov/drill", params={**P, "district_id": a, "sub": "msp"})).json()["rows"]
             if r["user_id"] == msp)
    assert set(o["prev"]) == set(o["values"])
    # agent jadvallari: mahalla id (mahalla tanlansa KPI shu mahallaga o'tadi)
    g = (await admin.get("/api/v1/stats/topics/cov/agent/mfy", params={"district_id": a, "month": MON.strftime("%Y-%m")})).json()
    assert any(r["mahalla"] and r["mahalla"]["id"] == mid for b in g["hourly"] for r in b["rows"])
    w = (await admin.get("/api/v1/stats/topics/cov/agent/mfy", params={"district_id": a, "month": MON.strftime("%Y-%m"),
                                                                       "sheet": g["sheets"][1]["key"]})).json()
    assert w["week"]["rows"][0]["id"] == mid

    # KPI tanlovi
    assert (await admin.get("/api/v1/stats/topics")).json()["cov_kpis"] == {}
    r = await admin.put("/api/v1/stats/topics/kpis", json={"sub": "mfy", "keys": ["c_pct", "cp2", "c_out"]})
    assert r.status_code == 200, r.text
    r = await admin.put("/api/v1/stats/topics/kpis", json={"sub": "msp", "keys": ["msp_pct"]})
    assert r.json()["cov_kpis"] == {"mfy": ["c_pct", "cp2", "c_out"], "msp": ["msp_pct"]}
    for bad in ({"sub": "mfy", "keys": ["msp_pct"]}, {"sub": "msp", "keys": ["kon_pct"]}, {"sub": "kon", "keys": ["kon_pct", "kon_pct"]},
                {"sub": "mfy", "keys": ["cp9"]}):
        assert (await admin.put("/api/v1/stats/topics/kpis", json=bad)).status_code == 422, bad
    assert (await admin.put("/api/v1/stats/topics/kpis", json={"sub": "x", "keys": []})).status_code == 422
    other = await client_factory("manager")
    assert (await other.get("/api/v1/stats/topics")).json()["cov_kpis"] == {}
    legal = await client_factory("legal")
    assert (await legal.put("/api/v1/stats/topics/kpis", json={"sub": "mfy", "keys": []})).status_code == 403


async def test_book_matrix_same_source_scope_and_pins(world, client_factory, sessionmaker):
    """W1: matritsa — stats_cov / stats_tex bilan bitta manba; GPS xodimi o'z tumanlarini ko'radi, legal — 403; KPI tanlovi."""
    admin, a, _, _ = await _data(world, client_factory, sessionmaker)
    gps, legal, manager = await client_factory("gps"), await client_factory("legal"), await client_factory("manager")
    m = (await admin.get("/api/v1/gps/book/matrix", params=P)).json()
    c = (await admin.get("/api/v1/stats/topics/cov", params=P)).json()
    t = (await admin.get("/api/v1/stats/topics/tex", params=P)).json()
    row = next(x for x in m["districts"] if x["district_id"] == a)
    crow = next(x for x in c["districts"] if x["district_id"] == a)
    trow = next(x for x in t["districts"] if x["district_id"] == a)
    for k in ("c_pct", "c_day", "c_left", "msp_pct", "kon_pct"):
        assert row["values"][k] == crow["values"][k], k
    assert row["values"]["went_avg"] == trow["values"]["went_avg"] and row["values"]["stuck"] == trow["values"]["stuck"]
    w, i = trow["values"]["went_avg"], trow["values"]["idle_avg"]
    assert row["values"]["fleet"] == (None if w is None and i is None else round((w or 0) + (i or 0), 1))
    assert row["values"]["c_pct"] == 100.0 and row["trend"] == crow["trend"] and "prev" in row
    assert [k["key"] for k in m["kpis"]] == [x["key"] for x in m["cols"]] and m["pinned"] == []
    assert next(k for k in m["kpis"] if k["key"] == "c_pct")["value"] == 100.0
    assert m["regions"][0]["values"]["c_pct"] == 100.0 and m["series"]["cur"] == c["series"]["cur"]
    assert "prev" in t["districts"][0] and "prev" in t["regions"][0]
    # o'tgan davr: keyingi 2 kun so'ralsa, prev = MON..TUE
    nxt = {"period": "range", "from": (TUE + timedelta(days=1)).isoformat(), "to": (TUE + timedelta(days=2)).isoformat()}
    m2 = (await admin.get("/api/v1/gps/book/matrix", params=nxt)).json()
    assert next(x for x in m2["districts"] if x["district_id"] == a)["prev"]["c_pct"] == 100.0
    # doira
    g = (await gps.get("/api/v1/gps/book/matrix", params=P)).json()
    assert [x["district_id"] for x in g["districts"]] == [world["districts"]["a"]]
    assert (await gps.get("/api/v1/gps/book/matrix", params={**P, "district_id": world["districts"]["b"]})).status_code == 403
    assert (await legal.get("/api/v1/gps/book/matrix", params=P)).status_code == 403
    assert (await manager.get("/api/v1/gps/book/matrix", params=P)).status_code == 200
    z = await gps.get("/api/v1/gps/book/agent-export", params=P)
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    # KPI tanlovi — har foydalanuvchiga
    r = await gps.put("/api/v1/gps/book/kpis", json={"keys": ["c_pct", "went_avg"]})
    assert r.status_code == 200 and r.json()["pinned"] == ["c_pct", "went_avg"]
    assert (await gps.get("/api/v1/gps/book/matrix", params=P)).json()["pinned"] == ["c_pct", "went_avg"]
    assert (await admin.get("/api/v1/gps/book/matrix", params=P)).json()["pinned"] == []
    assert (await gps.put("/api/v1/gps/book/kpis", json={"keys": ["c_y"]})).status_code == 422
    assert (await legal.put("/api/v1/gps/book/kpis", json={"keys": []})).status_code == 403
    # standart davr — hafta
    assert (await admin.get("/api/v1/gps/book/matrix")).json()["period"] == "week"


async def test_book_district_mfy_objects_mahalla(world, client_factory, sessionmaker):
    """W2a: tuman kitobi — agent MFY varag'i Statistika bilan bir xil, obyekt × kun, mahalla paneli; GPS xodimi o'z doirasida."""
    admin, a, mid, msp = await _data(world, client_factory, sessionmaker)
    gps, legal = await client_factory("gps"), await client_factory("legal")
    month = MON.strftime("%Y-%m")
    q = {"month": month, "sheet": MON.isoformat()}
    s = (await admin.get("/api/v1/stats/topics/cov/agent/mfy", params={**q, "district_id": a})).json()
    b = (await gps.get(f"/api/v1/gps/book/{a}/agent-mfy", params=q))
    assert b.status_code == 200 and b.json()["week"] == s["week"]
    mo = (await gps.get(f"/api/v1/gps/book/{a}/agent-mfy", params={"month": month, "sheet": "month"})).json()
    assert [w["key"] for w in mo["weeks_all"]] == [x["key"] for x in mo["sheets"] if x["key"] != "hourly"] and mo["weeks_all"][0]["rows"]
    ls = (await gps.get(f"/api/v1/gps/book/{a}/agent-mfy", params={"month": month, "sheet": "weeks"})).json()
    assert MON.isoformat() in [x["key"] for x in ls["sheets"]] and "week" not in ls and "hourly" not in ls
    assert (await legal.get(f"/api/v1/gps/book/{a}/agent-mfy", params=q)).status_code == 403
    assert (await gps.get(f"/api/v1/gps/book/{world['districts']['b']}/agent-mfy", params=q)).status_code == 403
    # МСП: obyekt × kun — dushanba Борилди, seshanba hisoblanmagan
    o = (await gps.get(f"/api/v1/gps/book/{a}/objects", params={**P, "kind": "msp"})).json()
    assert [d["date"] for d in o["days"]] == [MON.isoformat(), TUE.isoformat()]
    r = next(x for x in o["rows"] if x["id"] == msp)
    assert r["cells"][0]["s"] == "bordi" and r["cells"][0]["v"][0]["unit"] == "60 101 AB" and r["cells"][1] is None
    assert (r["plan"], r["done"], r["pct"]) == (1, 1, 100.0) and r["plan_units"] == ["60 101 AB"]
    assert o["total"]["pct"] == 100.0 and o["day_total"][0]["computed"] and not o["day_total"][1]["computed"]
    m = (await gps.get("/api/v1/gps/book/matrix", params={**P, "district_id": a})).json()
    assert m["districts"][0]["values"]["msp_pct"] == o["total"]["pct"]
    k = (await gps.get(f"/api/v1/gps/book/{a}/objects", params={**P, "kind": "kon"})).json()
    assert k["total"]["plan"] == 0 and k["total"]["pct"] is None
    assert (await gps.get(f"/api/v1/gps/book/{a}/objects", params={**P, "kind": "x"})).status_code == 422
    # mahalla paneli: 14 kunlik tarix, koordinatalarsiz
    h = (await gps.get(f"/api/v1/gps/book/{a}/mahallas/{mid}", params={"day": TUE.isoformat()})).json()
    assert len(h["history"]) == 14 and h["history"][-1]["pct"] == 100.0 and h["total"] == 2
    assert "coords" in h["sticks"][0] and "vehicle_refs" in h


async def test_book_tex_and_groups(world, client_factory, sessionmaker):
    """W2b: Texnika mashina × kun (matritsa bilan bitta manba), mashina kuni paneli, «Гуруҳлар текшируви»."""
    import json
    from app.models import VehicleDay
    from app.services import stats_topics as st
    from app.db.base import utcnow
    now = utcnow()
    today = st.local(now).date()
    a, v1, v2 = world["districts"]["a"], world["vehicles"]["v1"], world["vehicles"]["v2"]
    r1 = {"probeg": 100, "poligon": 4, "yoqilgi": 40, "umumiy": 36000, "tezlik_oraliq": [1, 1, 0]}
    d1, d2 = today - timedelta(days=2), today - timedelta(days=1)
    async with sessionmaker() as s:
        s.add_all([VehicleDay(district_id=a, day=d1, vehicle_id=v1, has_gps=True, went=True, report=json.dumps(r1), computed_at=now, final=True,
                              shift_start=now - timedelta(days=2, hours=9), shift_end=now - timedelta(days=2)),
                   VehicleDay(district_id=a, day=d1, vehicle_id=v2, has_gps=True, went=False, report="{}", computed_at=now, final=True),
                   VehicleDay(district_id=a, day=d2, vehicle_id=v2, has_gps=False, went=False, report="{}", computed_at=now, final=True)])
        await s.commit()
    gps, legal, admin = await client_factory("gps"), await client_factory("legal"), await client_factory("admin")
    p = {"period": "range", "from": d1.isoformat(), "to": d2.isoformat()}
    x = (await gps.get(f"/api/v1/gps/book/{a}/tex", params=p)).json()
    assert [d["date"] for d in x["days"]] == [d1.isoformat(), d2.isoformat()]
    r = {y["vehicle_id"]: y for y in x["rows"]}
    assert r[v1]["cells"][0] == {"s": "go", "km": 100} and r[v1]["cells"][1] is None
    assert r[v2]["cells"][0]["s"] == "idle" and r[v2]["cells"][1] == {"s": "nogps"}
    assert r[v1]["values"]["km"] == 100 and r[v1]["values"]["poligon"] == 4
    assert x["day_total"][0] == {"km": 100, "went": 1, "computed": True, "final": True}
    # Texnika bo'limi — boshlang'ich oy: hisoblangan oxirgi kun (tuman va xodim doirasi), begona tuman — 403
    assert (await gps.get("/api/v1/gps/book/tex/last-day", params={"district_id": a})).json() == {"day": d2.isoformat()}
    assert (await gps.get("/api/v1/gps/book/tex/last-day")).json() == {"day": d2.isoformat()}
    assert (await admin.get("/api/v1/gps/book/tex/last-day", params={"district_id": world["districts"]["b"]})).json() == {"day": None}
    assert (await gps.get("/api/v1/gps/book/tex/last-day", params={"district_id": world["districts"]["b"]})).status_code == 403
    assert (await legal.get("/api/v1/gps/book/tex/last-day")).status_code == 403
    m = (await gps.get("/api/v1/gps/book/matrix", params={**p, "district_id": a})).json()["districts"][0]["values"]
    assert x["kpi"]["went_avg"] == m["went_avg"] and x["kpi"]["stuck"] == m["stuck"] and x["kpi"]["km"] == 100 == m["km"]
    assert m["poligon"] == 4 and m["nogps"] == x["kpi"]["nogps"]
    t = (await admin.get(f"/api/v1/gps/book/{a}/tex/{v1}", params={"day": d1.isoformat()})).json()
    assert t["row"]["plate"] == "60 101 AB" and t["row"]["went"] and t["row"]["v"]["probeg"] == 100
    assert (await legal.get(f"/api/v1/gps/book/{a}/tex", params=p)).status_code == 403
    assert (await gps.get(f"/api/v1/gps/book/{world['districts']['b']}/tex", params=p)).status_code == 403


async def test_book_groups(world, client_factory, sessionmaker):
    admin, a, mid, msp = await _data(world, client_factory, sessionmaker)
    gps = await client_factory("gps")
    g = (await gps.get(f"/api/v1/gps/book/{a}/groups", params={**P, "kind": "msp"})).json()
    assert [d["date"] for d in g["days"]] == [MON.isoformat(), TUE.isoformat()]
    assert sum(r["total"] for r in g["rows"]) >= 1
    row = next(r for r in g["rows"] if "Test МСП-1" in r["members"])
    assert row["cells"][0] == 1 and row["cells"][1] is None and row["visited"] == 1 and "Test МСП-1" not in row["missed"]
    assert (await gps.get(f"/api/v1/gps/book/{a}/groups", params={**P, "kind": "z"})).status_code == 422


async def test_book_week_kpi(world, client_factory, sessionmaker, monkeypatch):
    """Qamrov KPI — joriy hafta (davrdan mustaqil): MFY % = haftalik varaq «Жами»; ichida / tashqarida; borilmagan rejadagi obyektlar."""
    from sqlalchemy import delete

    from app.services.gps import week_kpi
    admin, a, mid, msp = await _data(world, client_factory, sessionmaker)
    gps, legal = await client_factory("gps"), await client_factory("legal")
    monkeypatch.setattr(week_kpi, "window", lambda: (MON, TUE))
    r = (await admin.get("/api/v1/gps/book/week-kpi", params={"district_id": a})).json()
    t = r["total"]
    assert (r["from"], r["to"]) == (MON.isoformat(), TUE.isoformat())
    assert (t["mfy_pct"], t["mfy_sticks"], t["mfy_passed"]) == (100.0, 2, 2)  # haftalik varaq «Жами» bilan bir xil (yuqoridagi test)
    assert (t["msp_plan"], t["msp_missed"], t["kon_missed"]) == (1, 0, 0) and t["t_in"] > 0
    # davr parametri ta'sir qilmaydi
    assert (await admin.get("/api/v1/gps/book/week-kpi", params={"district_id": a, **P})).json()["total"] == t
    m = (await admin.get("/api/v1/gps/book/week-kpi/mfy", params={"district_id": a})).json()["rows"]
    assert [(x["id"], x["pct"], x["sticks"]) for x in m] == [(mid, 100.0, 2)]
    tm = (await admin.get("/api/v1/gps/book/week-kpi/time", params={"district_id": a})).json()["rows"]
    assert sum(x["inside"] for x in tm) == t["t_in"] and sum(x["outside"] for x in tm) == t["t_out"]
    assert tm[0]["name"] == "60 101 AB" and tm[0]["mahallas"] == "Test MFY-1"
    # tashrif bo'lmasa — rejadagi МСП «borilmagan», joylashuvi bilan
    async with sessionmaker() as db:
        await db.execute(delete(GpsVisit).where(GpsVisit.object_id == msp))
        await db.commit()
    assert (await admin.get("/api/v1/gps/book/week-kpi", params={"district_id": a})).json()["total"]["msp_missed"] == 1
    o = (await admin.get("/api/v1/gps/book/week-kpi/msp", params={"district_id": a})).json()["rows"]
    assert o[0]["id"] == msp and o[0]["lat"] and o[0]["lng"]
    # doira
    g = (await gps.get("/api/v1/gps/book/week-kpi")).json()
    assert [x["district_id"] for x in g["districts"]] == [world["districts"]["a"]]
    assert (await gps.get("/api/v1/gps/book/week-kpi/mfy", params={"district_id": world["districts"]["b"]})).status_code == 403
    assert (await legal.get("/api/v1/gps/book/week-kpi")).status_code == 403
    assert (await admin.get("/api/v1/gps/book/week-kpi/xx", params={"district_id": a})).json()["error"]["code"] == "bad_kpi"
    # 2026-12-14: maxraj — tumanning barcha faol mahallalari (grafikka biriktirilmagani ham, 0% bilan)
    import json as _json

    from sqlalchemy import select as _select

    from app.models import Geozone, GpsSource, Mahalla, MahallaGeozone
    async with sessionmaker() as db:
        src = (await db.execute(_select(GpsSource).where(GpsSource.district_id == a))).scalars().first()
        m2 = Mahalla(district_id=a, name="Test MFY-2", name_key="test mfy 2", is_active=True)
        z = [Geozone(source_id=src.id, ext_resource_id=1, ext_id=9000 + i, kind="line", name=f"s{i}", width_m=30,
                     coords=_json.dumps([[70.0, 40.0], [70.001, 40.001]]), min_lat=40, max_lat=40.001, min_lng=70, max_lng=70.001,
                     hash=f"x{i}", is_active=True) for i in range(2)]
        db.add_all([m2, *z]); await db.flush()
        db.add_all([MahallaGeozone(mahalla_id=m2.id, geozone_id=g.id, role="stick") for g in z])
        await db.commit()
    t2 = (await admin.get("/api/v1/gps/book/week-kpi", params={"district_id": a})).json()["total"]
    assert (t2["mfy_sticks"], t2["mfy_passed"], t2["mfy_pct"], t2["mfy_mahallas"], t2["mfy_visited"]) == (4, 2, 50.0, 2, 1)
    m = (await admin.get("/api/v1/gps/book/week-kpi/mfy", params={"district_id": a})).json()["rows"]
    assert [(x["name"], x["pct"], x["visited"]) for x in m] == [("Test MFY-2", 0.0, False), ("Test MFY-1", 100.0, True)]
