"""Hisobotlar (G3): SmartGPS shablonlari navbati (worker) va bazadan hisoblanadigan hisobotlar. Faqat sun'iy ma'lumot."""
import io
import json
from datetime import timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.gps import mock_server, reports, texnika, trails
from app.gps.live import LivePoller
from app.models import Geozone, GpsReport, GpsSource, Vehicle, VehicleDay, VehicleTrailDay
from app.scenarios import trails as sc
from app.services.gps import reports_own as own
from tests.test_gps_texnika import MON, T, TUE, _setup, fresh_mock, ts, utc  # noqa: F401 — fixture

API = "/api/v1/gps/reports"
TRIPS, VISITS = "[TEST] Reyslar hisoboti", "Test МСП tashrif"
WED = TUE + timedelta(days=1)


@pytest.fixture
async def env(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a = await _setup(admin, sessionmaker, world)
    async with sessionmaker() as db:
        src = (await db.execute(select(GpsSource))).scalars().first()
        vid = (await db.execute(select(Vehicle.id).where(Vehicle.plate == "60 101 AB"))).scalar_one()
        sid = src.id
    run = reports.Runner(LivePoller(transport=T))
    yield {"admin": admin, "gps": await client_factory("gps"), "a": a, "vid": vid, "sid": sid, "run": run, "sm": sessionmaker, "b": world}
    await run.poller.close()


async def _allow(env, *names):
    r = await env["admin"].patch(f"/api/v1/dispatch/sources/{env['sid']}", json={"report_templates": list(names)})
    assert r.status_code == 200, r.text


def _body(env, **kw):
    return {"district_id": env["a"], "template": TRIPS, "vehicle_ids": [env["vid"]], "t_from": ts(MON, 0), "t_to": ts(WED, 0)} | kw


async def test_queue(env):
    gps, run, sm = env["gps"], env["run"], env["sm"]
    o = (await gps.get(f"{API}/options", params={"district_id": env["a"]})).json()
    assert o["connected"] and o["templates"] == [] and o["groups"][0]["id"] == 7001  # sukut — hech biri ochiq emas
    assert (await gps.post(API, json=_body(env))).status_code == 422
    r = await env["admin"].patch(f"/api/v1/dispatch/sources/{env['sid']}", json={"report_templates": ["Yo'q shablon"]})
    assert r.status_code == 422
    await _allow(env, TRIPS, VISITS)
    o = (await gps.get(f"{API}/options", params={"district_id": env["a"]})).json()
    assert o["templates"] == [{"name": TRIPS, "group": False}, {"name": VISITS, "group": True}]
    for bad in ({"t_to": ts(MON, 0) + 32 * 86400}, {"t_to": ts(MON, 0)}, {"vehicle_ids": []}, {"vehicle_ids": [99999]}, {"template": VISITS}, {"template": VISITS, "group_id": 5}):
        assert (await gps.post(API, json=_body(env, **bad))).status_code == 422, bad
    r = await gps.post(API, json=_body(env))
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert (await gps.get(f"{API}/{rid}/export")).status_code == 422
    calls = mock_server.STATE["calls"]
    calls.clear()
    assert await run.tick(sm) == 1 and await run.tick(sm) == 0
    assert calls.count("report/exec_report") == 1 and calls.count("report/cleanup_result") == 1
    d = (await gps.get(f"{API}/{rid}")).json()
    assert d["status"] == "done" and (d["done"], d["total"], d["rows"]) == (1, 1, 6)
    t = d["result"]["tables"][0]
    assert t["label"] == "Поездки" and len(t["rows"]) == 2 and len(t["rows"][0]["r"]) == 2 and t["rows"][0]["v"] == "60 101 AB" and len(t["totals"]) == 1
    x = await gps.get(f"{API}/{rid}/export")
    ws = load_workbook(io.BytesIO(x.content)).worksheets[0]
    assert ws.title == "Поездки" and ws.max_row == 8 and ws["A2"].value == "60 101 AB"
    # guruh shabloni
    g = (await gps.post(API, json=_body(env, template=VISITS, vehicle_ids=[], group_id=7001))).json()
    await run.tick(sm)
    assert (await gps.get(f"{API}/{g['id']}")).json()["status"] == "done"
    lst = (await gps.get(API, params={"district_id": env["a"]})).json()["items"]
    assert [i["id"] for i in lst] == [g["id"], rid] and lst[0]["mine"] and "result" not in lst[0]


async def test_limits_cancel_errors(env):
    gps, run, sm = env["gps"], env["run"], env["sm"]
    await _allow(env, TRIPS)
    ids = [(await gps.post(API, json=_body(env))).json()["id"] for _ in range(3)]
    r = await gps.post(API, json=_body(env))
    assert r.status_code == 409 and r.json()["error"]["code"] == "report_busy"
    assert (await gps.delete(f"{API}/{ids[0]}")).status_code == 204
    other = await env["admin"].post(API, json=_body(env))
    assert (await gps.delete(f"{API}/{other.json()['id']}")).status_code == 403  # birovniki
    assert (await gps.post(API, json=_body(env, district_id=99999))).status_code == 403
    # shablon SmartGPS'da o'chirilgan
    mock_server.STATE["reports"].pop(8)
    await run.tick(sm)
    d = (await gps.get(f"{API}/{ids[1]}")).json()
    assert d["status"] == "error" and d["error"] == "no_template" and d["result"] is None
    # worker qayta ishga tushsa: bir marta qayta navbatga, ikkinchisida — xato
    async with sm() as db:
        j = await db.get(GpsReport, ids[2])
        j.status, j.attempts = "running", 1
        await db.commit()
    await reports.reset_running(sm)
    async with sm() as db:
        j = await db.get(GpsReport, ids[2])
        assert j.status == "queued"
        j.status, j.attempts = "running", 2
        await db.commit()
    await reports.reset_running(sm)
    assert (await gps.get(f"{API}/{ids[2]}")).json()["error"] == "worker_restart"
    # 30 kundan keyin o'chadi
    run.purged = None
    await run.tick(sm, utc(MON, 0) + timedelta(days=4000))
    async with sm() as db:
        assert (await db.execute(select(GpsReport))).first() is None


async def test_cancel_while_running(env):
    await _allow(env, TRIPS)
    rid = (await env["gps"].post(API, json=_body(env))).json()["id"]
    orig = env["run"]._exec

    async def ex(*a):
        assert (await env["gps"].delete(f"{API}/{rid}")).status_code == 204
        return await orig(*a)
    env["run"]._exec = ex
    assert await env["run"].tick(env["sm"]) == 1
    assert (await env["gps"].get(f"{API}/{rid}")).status_code == 404


def _zone(i, kind, coords, **kw):
    pts = [coords] if kind == "circle" else coords
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    r = kw.get("radius_m", 0) / 80000
    return Geozone(id=i, kind=kind, coords=json.dumps(coords), min_lng=min(xs) - r, max_lng=max(xs) + r, min_lat=min(ys) - r, max_lat=max(ys) + r, **kw)


def test_visits_geometry():
    """Sharqqa 36 km/soat: ~10 m/s, 30 soniyada bir nuqta (300 m) — nuqtalar orasidagi 15 m doira ham topiladi."""
    kx = own.KY * 0.7604  # cos(40.5°)
    pts = [(i * 30, 40.5, 70.5 + i * 300 / kx, 36) for i in range(11)]
    zs = [_zone(1, "circle", [70.5 + 450 / kx, 40.5], radius_m=30), _zone(2, "line", [[70.5 + 1000 / kx, 40.499], [70.5 + 1000 / kx, 40.501]], width_m=30),
          _zone(3, "polygon", [[70.5 + 2000 / kx, 40.49], [70.55, 40.49], [70.55, 40.51], [70.5 + 2000 / kx, 40.51]]), _zone(4, "circle", [70.4, 40.4], radius_m=50)]
    v = {x[0]: x for x in own.visits(pts, own.ZoneIndex(zs), 600)}
    assert set(v) == {1, 2, 3} and 40 <= v[1][1] <= 48 and 3 <= v[1][2] - v[1][1] <= 9
    assert 195 <= v[3][1] <= 203 and v[3][2] == 300 and 900 < v[3][3] < 1010
    # signal uzilgan: ichida — davom etadi, tashqarida tiklansa — oxirgi ma'lum vaqtda chiqadi
    c = own.ZoneIndex([_zone(1, "circle", [70.5, 40.5], radius_m=50)])
    assert own.visits([(0, 40.5, 70.5, 0), (5000, 40.5, 70.5, 0)], c, 600) == [(1, 0, 5000, 0.0)]
    assert own.visits([(0, 40.5, 70.5, 0), (100, 40.5, 70.5, 0), (5000, 40.6, 70.5, 0)], c, 600)[0][2] == 100


async def test_own(env):
    gps, vid, sm = env["gps"], env["vid"], env["sm"]
    async with sm() as db:
        for d, k in ((MON, 0), (TUE, 2)):
            n, data, last = trails.merge(None, sc.messages(k, d), ts(d, 0), ts(d, 0) + 86399)
            db.add(VehicleTrailDay(vehicle_id=vid, day=d, district_id=env["a"], status="ok", n=n, data=data, last_ts=last, final=True))
        db.add(VehicleDay(district_id=env["a"], day=MON, vehicle_id=vid, has_gps=True, went=True, shift_start=utc(MON, 7), shift_end=utc(MON, 18),
                          report=json.dumps({"probeg": 50.0, "tezlik_soni": 0}), computed_at=utc(MON, 19)))
        await db.commit()
    q = {"district_id": env["a"], "t_from": f"{MON}T00:00", "t_to": f"{WED}T00:00"}
    r = (await gps.get(f"{API}/own/trips", params=q)).json()
    assert len(r["rows"]) == 3 and r["days"]["full"] == 2 and r["vehicles"][str(vid)] == "60 101 AB"
    assert r["diff"]["smart"] == 50 and 0 < r["diff"]["pct"] < 6 and r["diff"]["days"] == 1
    r = (await gps.get(f"{API}/own/speed", params=q)).json()
    assert [(x["v"], x["band"]) for x in r["rows"]] == [(90, 1), (78, 1)]
    a, b = (await gps.get(f"{API}/own/stops", params=q)).json(), (await gps.get(f"{API}/own/stops", params=q | {"min_s": 3600})).json()
    assert len(a["rows"]) == 5 and len(b["rows"]) == 4
    assert (await gps.get(f"{API}/own/geo", params=q)).status_code == 422  # guruh tanlanmagan
    tree = (await gps.get("/api/v1/gps/geozones/tree", params={"district_id": env["a"]})).json()
    fid = next(n["id"] for n in tree["nodes"] if n["level"] == "district")
    g = (await gps.get(f"{API}/own/geo", params=q | {"folder": fid})).json()
    assert g["zones_total"] > 5 and len(g["missed"]) == g["zones_total"] - len({x["z"] for x in g["rows"]})
    for k in own.KINDS:
        x = await gps.get(f"{API}/own/{k}/export", params=q | {"folder": fid})
        assert x.status_code == 200 and load_workbook(io.BytesIO(x.content)).worksheets[0].max_row >= 1
    assert (await gps.get(f"{API}/own/trips", params=q | {"t_to": f"{MON + timedelta(days=40)}T00:00"})).status_code == 422
    assert (await gps.get(f"{API}/own/bad", params=q)).status_code == 422
    assert (await gps.get(f"{API}/own/trips", params=q | {"district_id": 99999})).status_code == 403


async def test_scenario(env):
    from datetime import datetime
    from app.scenarios import reports as rs
    today = datetime.now(texnika.TZ).date()
    async with env["sm"]() as db:
        await sc.apply(db)
        out = "\n".join(await rs.apply(db, transport=T))
        assert "ochiq shablonlar" in out and "navbatga" in out and "yangi yozuv yo'q" in out  # Texnika hisoblanmagan kunga yozilmaydi
        db.add(VehicleDay(district_id=env["a"], day=today - timedelta(days=2), vehicle_id=env["vid"], computed_at=utc(MON, 19)))
        await db.commit()
        out = "\n".join(await rs.apply(db, transport=T))
        assert "3 mashina-kunga" in out and "navbatga" not in out and "ochiq shablonlar" not in out
        assert "3 mashina-kunga" not in "\n".join(await rs.apply(db, transport=T))
    assert await env["run"].tick(env["sm"]) == 1
    i = (await env["gps"].get(API, params={"district_id": env["a"]})).json()["items"]
    assert len(i) == 1 and i[0]["status"] == "done"
    q = {"district_id": env["a"], "t_from": f"{today - timedelta(days=3)}T00:00", "t_to": f"{today}T00:00"}
    d = (await env["gps"].get(f"{API}/own/trips", params=q)).json()["diff"]
    assert d["days"] == 3 and 1 < d["pct"] < 2
