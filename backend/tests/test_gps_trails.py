"""Treklar (G2): to'liq kunlik iz (worker), to'xtash / uzilish / tezlik tahlili, chegaralar va ruxsat. Faqat sun'iy ma'lumot."""
import io
from datetime import date, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.gps import mock_server, texnika, trails
from app.gps.live import LivePoller, purge_tracks
from app.models import Vehicle, VehiclePosition, VehicleTrailDay, VehicleTransfer
from app.scenarios import trails as sc
from app.services.gps import trails as svc
from tests.test_gps_texnika import MON, T, TUE, _setup, fresh_mock, ts, utc  # noqa: F401 — fixture

API, ADM = "/api/v1/gps/trails", "/api/v1/dispatch/trails"
WED = TUE + timedelta(days=1)


def raw(msgs):
    return [{"t": t, "pos": {"x": x, "y": y, "s": s}} for t, x, y, s in msgs]


@pytest.fixture
async def env(world, client_factory, sessionmaker, monkeypatch):
    admin = await client_factory("admin")
    a = await _setup(admin, sessionmaker, world)
    async with sessionmaker() as db:
        vid = (await db.execute(select(Vehicle.id).where(Vehicle.plate == "60 101 AB"))).scalar_one()
    mock_server.STATE["calls"].clear()
    runner = trails.Runner(LivePoller(transport=T), pause=0)
    yield {"admin": admin, "gps": await client_factory("gps"), "a": a, "vid": vid, "runner": runner, "sm": sessionmaker, "cf": client_factory}
    await runner.poller.close()


async def _row(env, day) -> VehicleTrailDay | None:
    async with env["sm"]() as db:
        return await db.get(VehicleTrailDay, (env["vid"], day))


def _loads():
    return mock_server.STATE["calls"].count("messages/load_interval")


@pytest.mark.parametrize("k", [0, 1, 2])
def test_analyse(k):
    n, data, last = trails.merge(None, sc.messages(k, MON), ts(MON, 0), ts(MON, 0) + 86399)
    pts = texnika.unpack_track(data)
    assert n == len(pts) and max(b[0] - a[0] for a, b in zip(pts, pts[1:])) <= (1520 if k == 1 else 360)
    r = svc.analyse(pts, 65, 600)
    assert abs(r["km"] - sum(x["km"] for x in r["trips"])) < 0.06
    if k == 0:  # 25 km + 23.3 km, orasida 40 daqiqa
        assert len(r["trips"]) == 2 and not r["gaps"] and not r["over"] and 47 < r["km"] < 49.5
        assert any(2380 <= s["t1"] - s["t0"] <= 2460 for s in r["stops"]) and len(r["stops"]) == 3
        assert 5300 < r["moving_s"] < 5700
    elif k == 1:  # uzilish: km'ga qo'shilmaydi
        assert len(r["gaps"]) == 1 and 1480 <= r["gaps"][0]["t1"] - r["gaps"][0]["t0"] <= 1540 and r["gaps"][0]["km"] > 2
        assert len(r["trips"]) == 1 and r["trips"][0]["gap"] and 33 < r["km"] < 36
    else:
        assert [o["v"] for o in r["over"]] == [90, 78] and r["vmax"] == 90


def test_silent_parking_is_stop():
    """Treker uxlagan (turgan joyida 3 soat xabar yo'q) — uzilish emas, to'xtash."""
    p = [(0, 40.5, 70.5, 0), (10800, 40.5001, 70.5, 0), (10900, 40.5001, 70.5, 0)]
    r = svc.analyse(p, 65, 600)
    assert not r["gaps"] and not r["trips"] and r["stops"][0]["t1"] == 10900
    assert svc.analyse([], 65, 600)["km"] == 0


async def test_worker_incremental_and_final(env):
    sm, run, vid = env["sm"], env["runner"], env["vid"]
    assert await run.tick(sm, utc(TUE, 10)) == 0 and _loads() == 0  # standart — o'chiq
    assert (await env["gps"].get(ADM)).status_code == 403
    assert (await env["admin"].put(ADM, json={"districts": [999]})).status_code == 422
    assert (await env["admin"].put(ADM, json={"districts": [env["a"]]})).json()["rows"][0]["on"]
    day = sc.messages(0, TUE)
    mock_server.STATE["messages"][9002] = raw([m for m in day if m[0] <= ts(TUE, 9)])
    await run.today(sm, [env["a"]], utc(TUE, 9))
    r = await _row(env, TUE)
    assert r.status == "ok" and not r.final and r.last_ts > ts(TUE, 8, 59) - 60
    n = _loads()
    async with sm() as db:
        db.add(VehiclePosition(vehicle_id=vid, lat=40.5, lng=70.5, at=utc(TUE, 8), source="gps"))
        await db.commit()
    await run.today(sm, [env["a"]], utc(TUE, 9, 5))
    assert _loads() == n  # yangi xabar yo'q — so'rov yo'q
    async with sm() as db:
        (await db.get(VehiclePosition, vid)).at = utc(TUE, 10)
        await db.commit()
    mock_server.STATE["messages"][9002] = raw([m for m in day if m[0] <= ts(TUE, 10)])
    await run.today(sm, [env["a"]], utc(TUE, 10))
    r = await _row(env, TUE)
    want = trails.merge(None, [m for m in day if m[0] <= ts(TUE, 10)], ts(TUE, 0), ts(TUE, 0) + 86399)
    assert (r.n, r.last_ts) == (want[0], want[2]) and _loads() == n + 1  # bo'laklab yig'ilgani butunicha olinganga teng
    st = (await env["admin"].get(ADM)).json()["rows"][0]
    assert st["load"]["asked"] == 1 and st["load"]["requests"] == 4 and st["ok"] == 1
    # ertasi 02:00 dan keyin — to'liq qayta olinadi (kechikkan xabarlar ham); kunduzi eskisi olinmaydi
    mock_server.STATE["messages"][9002] = raw(day)
    assert await run.back(sm, [env["a"]], utc(WED, 1), None) > 0  # tunda: kechagidan eskisi (kecha hali emas)
    assert not (await _row(env, TUE)).final
    assert (await _row(env, MON)).status == "empty"  # SmartGPS tarixida yo'q
    await run.back(sm, [env["a"]], utc(WED, 10), None)
    r = await _row(env, TUE)
    assert r.final and r.last_ts > ts(TUE, 23, 50)
    assert await run.back(sm, [env["a"]], utc(WED, 10), None) == 0


async def test_errors_and_halt(env):
    sm, run = env["sm"], env["runner"]
    await env["admin"].put(ADM, json={"districts": [env["a"]]})

    async def boom(*a, **k):
        raise RuntimeError("uzildi")
    run.fetch = boom
    assert await run.back(sm, [env["a"]], utc(WED, 21), None) == 0
    async with sm() as db:
        rows = list((await db.execute(select(VehicleTrailDay))).scalars())
    assert len(rows) == 5 and all(r.status == "error" and "uzildi" in r.error for r in rows)
    assert run.fails == 0
    async with sm() as db:
        st = await svc.trails_cfg.state(db)
    assert st["halted_until"] > utc(WED, 21).isoformat() and await run.back(sm, [env["a"]], utc(WED, 21, 30), None) == 0


async def test_api_scope_limit_export(env):
    gps, vid, sm = env["gps"], env["vid"], env["sm"]
    async with sm() as db:
        for d in (MON, TUE):
            n, data, last = trails.merge(None, sc.messages(1, d), ts(d, 0), ts(d, 0) + 86399)
            db.add(VehicleTrailDay(vehicle_id=vid, day=d, district_id=env["a"], status="ok", n=n, data=data, last_ts=last, final=True))
        await db.commit()
    q = {"vehicles": str(vid), "t_from": f"{MON}T00:00", "t_to": f"{WED}T00:00"}
    r = await gps.get(API, params=q)
    assert r.status_code == 200, r.text
    r = r.json()
    assert [(x["day"], x["status"]) for x in r["traces"]] == [(MON.isoformat(), "full"), (TUE.isoformat(), "full")]
    p = r["traces"][0]["points"][0]
    assert 39 < p[0] < 42 and p[3] == ts(MON, 0)
    r = (await gps.get(API, params=q | {"t_from": f"{MON}T08:10", "t_to": f"{MON}T08:20"})).json()["traces"][0]
    assert r["points"][0][3] >= ts(MON, 8, 10) and r["points"][-1][3] <= ts(MON, 8, 20) and len(r["trips"]) == 1
    for bad in ({"t_to": f"{MON + timedelta(days=11)}T00:00"}, {"t_to": f"{MON}T00:00"}, {"t_from": "2026-13-01T00:00"}):
        assert (await gps.get(API, params=q | bad)).status_code == 422
    assert (await gps.get(API, params=q | {"t_to": f"{MON + timedelta(days=10)}T00:00"})).status_code == 200  # aynan 10 kun
    assert (await gps.get(API, params=q | {"vehicles": "1,x"})).status_code == 422
    v = (await gps.get(f"{API}/vehicles")).json()
    assert vid in [i["id"] for i in v["items"]] and v["max"] == 10
    x = await gps.get(f"{API}/export", params=q)
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames[0] == "Jami" and wb["Jami"].max_row == 3 and wb["Signal uzilishlari"].max_row == 3
    # faqat smena izi / daqiqalik kuzatuv — eski ma'lumot ham ko'rinadi, yo'q kun — none
    assert (await gps.get(API, params=q | {"t_from": f"{MON - timedelta(days=1)}T00:00", "t_to": f"{MON}T00:00"})).json()["traces"][0]["status"] == "none"
    # tuman yoqilgan, kun hali olinmagan — pending; GPS'siz mashinada — none
    from datetime import datetime
    yd = datetime.now(texnika.TZ).date() - timedelta(days=1)
    await env["admin"].put(ADM, json={"districts": [env["a"]]})
    async with sm() as db:
        db.add(Vehicle(plate="TEST NOGPS", district_id=env["a"], no_gps=True))
        await db.commit()
        ng = (await db.execute(select(Vehicle.id).where(Vehicle.plate == "TEST NOGPS"))).scalar_one()
    r = await gps.get(API, params={"vehicles": f"{vid},{ng}", "t_from": f"{yd}T00:00", "t_to": f"{yd}T23:59"})
    assert [x["status"] for x in r.json()["traces"]] == ["pending", "none"]
    # ko'chirilgan mashina: eski kunlari eski tumanda qoladi — yangi tuman xodimi ularni ko'rmaydi
    other = next(d for k, d in (await _districts(sm)).items() if d != env["a"])
    async with sm() as db:
        (await db.get(Vehicle, vid)).district_id = other
        db.add(VehicleTransfer(vehicle_id=vid, from_district_id=env["a"], to_district_id=other, day=TUE, origin="crm", reason="sinov"))
        (await db.get(VehicleTrailDay, (vid, TUE))).district_id = other
        await db.commit()
    r = (await gps.get(API, params=q)).json()["traces"]
    assert [x["status"] for x in r] == ["full", "other"] and r[1]["points"] == []
    assert (await gps.get(API, params=q | {"t_from": f"{TUE}T00:00"})).status_code == 403
    async with sm() as db:
        await purge_tracks(db, utc(date(2027, 5, 1), 0))
        assert (await db.execute(select(VehicleTrailDay))).first() is None


async def _districts(sm):
    from app.models import District
    async with sm() as db:
        return {d.name: d.id for d in (await db.execute(select(District))).scalars()}


async def test_scenario(env):
    async with env["sm"]() as db:
        assert "9 kunlik" in "\n".join(await sc.apply(db)) and " 0 kunlik" in "\n".join(await sc.apply(db))
        assert "9 kunlik" in "\n".join(await sc.apply(db, True))
    names = {i["plate"]: i for i in (await env["gps"].get(f"{API}/vehicles")).json()["items"]}
    assert set(sc.PLATES) <= set(names) and names["TEST TREK 1"]["full"]
