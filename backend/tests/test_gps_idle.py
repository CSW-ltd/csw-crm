"""T1 (2026-12-25): to'xtab qolgan texnika — soxta «yurgan» kunlar, juda eski tarix, «kamida N kun», joyi, rahbar oynasi, ko'chirish kuni."""
import json
from datetime import date, datetime, timedelta

from httpx import ASGITransport
from sqlalchemy import select

from app.gps import mock_server, texnika
from app.gps.live import LivePoller
from app.models import (Geozone, GpsSource, Mahalla, MahallaGeozone, Vehicle, VehicleDay, VehicleEvent, VehicleFirm, VehicleIdle, VehicleLink,
                        VehiclePosition, VehicleTransfer)
from app.services import schedule
from app.services.gps import fleet, transfers
from tests.test_gps_passport import _head
from tests.test_gps_texnika import MON, TUE, T, _setup, drive, fresh_mock, ts, utc  # noqa: F401

G = "/api/v1/gps"


def msgs(points):
    return [{"t": t, "pos": {"x": x, "y": y, "s": s}} for t, x, y, s in points]


async def test_glitch_is_not_a_trip_and_old_history(world, client_factory, sessionmaker):
    """SmartGPS hisobotida km yo'q va bitta «tez» nuqta — yurgan kun emas; oxirgi yurgani 1200 kundan eski bo'lsa ham topiladi."""
    a, v1 = await _setup(await client_factory("admin"), sessionmaker, world), world["vehicles"]["v1"]
    old = date(2021, 5, 3)
    mock_server.STATE["messages"][9002] = msgs(drive(old, 7, 9) + [(ts(MON, 7), 70.5, 40.5, 0), (ts(MON, 7, 1), 70.5001, 40.5, 40), (ts(MON, 7, 2), 70.5, 40.5, 0)])
    mock_server.STATE["report_values"] = {"probeg": "-----"}
    runner = texnika.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(TUE, 11))
        r = (await db.execute(select(VehicleDay).where(VehicleDay.vehicle_id == v1))).scalar_one()
        assert r.went is False and json.loads(r.report)["izkm"] < 1
        # oxirgi xabari 1200 kundan eski — avval umuman qidirilmasdi
        mock_server.STATE["messages"][9002] = msgs(drive(old, 7, 9))
        c = await runner.poller._client(db, (await db.execute(select(GpsSource))).scalar_one())
        assert await texnika.last_move_date(c, 9002, ts(MON, 0), 1.0) == (old, old)
        still = [(ts(old, 7) + 3600 * k, 70.5, 40.5, 0) for k in range(5)]
        mock_server.STATE["messages"][9002] = msgs(still)
        assert await texnika.last_move_date(c, 9002, ts(MON, 0), 1.0) == (None, old)  # yurgani yo'q — kamida shu kundan
    await runner.poller.close()


async def test_refit_old_false_days(world, client_factory, sessionmaker):
    a, v1 = await _setup(await client_factory("admin"), sessionmaker, world), world["vehicles"]["v1"]
    mock_server.STATE["messages"][9002] = msgs([(ts(MON, 7), 70.5, 40.5, 40), (ts(MON, 7, 1), 70.5, 40.5, 0)])
    async with sessionmaker() as db:
        db.add_all([VehicleDay(district_id=a, day=MON, vehicle_id=v1, has_gps=True, went=True, shift_start=utc(MON, 7), shift_end=utc(MON, 8), report="{}",
                               computed_at=utc(MON, 9), final=True),
                    VehicleDay(district_id=a, day=MON - timedelta(days=1), vehicle_id=v1, has_gps=True, went=True, report="{}", computed_at=utc(MON, 9), final=True),
                    VehicleIdle(vehicle_id=v1, last_move=MON, checked=True)])
        await db.commit()
    runner = texnika.Runner(LivePoller(transport=T))
    assert await texnika._no_km_day(sessionmaker, a, TUE, set()) == MON
    async with sessionmaker() as db:
        assert await runner.refit_day(db, a, MON) == 1
        assert await runner.refit_day(db, a, MON - timedelta(days=1)) == 0  # smenasi / tarixi yo'q — o'zgarmaydi
    await runner.poller.close()
    assert await texnika._no_km_day(sessionmaker, a, TUE, set()) is None  # ikkinchi marta olinmaydi
    async with sessionmaker() as db:
        rec = await db.get(VehicleIdle, v1)
        assert (rec.last_move, rec.checked) == (None, False)
        assert {r.day: r.went for r in (await db.execute(select(VehicleDay))).scalars()} == {MON: False, MON - timedelta(days=1): True}


async def test_head_window_and_place(world, client_factory, sessionmaker, monkeypatch):
    monkeypatch.setattr(schedule, "today", lambda: TUE)
    a, v1, v2, vb = world["districts"]["a"], world["vehicles"]["v1"], world["vehicles"]["v2"], world["vehicles"]["vb"]
    async with sessionmaker() as db:
        src = GpsSource(system="smartgps", server="x", account="x", district_id=a)
        f = VehicleFirm(name="Test firma", stir="300000001")
        db.add_all([src, f])
        await db.flush()
        z = Geozone(source_id=src.id, ext_resource_id=1, ext_id=1, kind="polygon", name="ch", coords=json.dumps([[70, 40], [71, 40], [71, 41], [70, 41]]),
                    min_lat=40, max_lat=41, min_lng=70, max_lng=71, hash="h")
        m = Mahalla(district_id=a, name="Test joy MFY", name_key="test joy")
        db.add_all([z, m])
        await db.flush()
        db.add_all([MahallaGeozone(mahalla_id=m.id, geozone_id=z.id, role="boundary"),
                    VehiclePosition(vehicle_id=v1, lat=40.5, lng=70.5, at=utc(TUE - timedelta(days=5), 9), source="gps"),
                    VehicleIdle(vehicle_id=v1, min_since=date(2025, 1, 1), checked=True),
                    VehicleDay(district_id=a, day=TUE, vehicle_id=v1, has_gps=True, went=False, computed_at=utc(TUE, 9)),
                    VehicleDay(district_id=a, day=TUE, vehicle_id=v2, has_gps=True, went=True, report='{"probeg": 20}', computed_at=utc(TUE, 9))])
        (await db.get(Vehicle, v1)).firm_id = f.id
        await db.commit()
    gps, head = await client_factory("gps"), await _head(sessionmaker, client_factory)
    assert (await gps.get(f"{G}/idle")).status_code == 403 and (await gps.put(f"{G}/idle/{v1}", json={"stopped": "2020-01-01"})).status_code == 403
    r = (await head.get(f"{G}/idle")).json()
    rows = {x["vehicle_id"]: x for x in r["rows"]}
    x = rows[v1]
    assert (x["since"], x["unknown"], x["days"]) == ("2025-01-01", True, (TUE - date(2025, 1, 1)).days + 1)
    assert (x["place"]["mahalla"], x["place"]["no_signal"], x["place"]["away"], x["place"]["firm"]) == ("Test joy MFY", 5, False, "Test firma")
    assert v2 not in rows and vb in rows and rows[vb]["days"] is None  # yurgani yo'q ro'yxatda; hisoblanmagani — sanasi noma'lum
    # dispetcher jadvalda joyini ko'radi, firmani — yo'q
    d = next(i for i in (await gps.get(f"{G}/texnika", params={"day": TUE.isoformat()})).json()["rows"] if i["vehicle_id"] == v1)
    assert d["place"]["mahalla"] == "Test joy MFY" and "firm" not in d["place"]
    # qo'lda kiritish
    assert (await head.put(f"{G}/idle/{v2}", json={"stopped": "2020-01-01"})).json()["error"]["code"] == "idle_moving"
    assert (await head.put(f"{G}/idle/{v1}", json={"stopped": "2019-06-01", "place": " Garaj "})).status_code == 200
    x = next(i for i in (await head.get(f"{G}/idle")).json()["rows"] if i["vehicle_id"] == v1)
    assert (x["since"], x["manual"], x["unknown"], x["place"]["note"]) == ("2019-06-01", True, False, "Garaj")
    j = (await head.get(f"{G}/book/{a}/tex", params={"period": "month", "from": "2026-03-01"})).json()
    jr = {i["vehicle_id"]: i for i in j["rows"]}
    assert jr[v1]["values"]["stuck"] == x["days"] and jr[v1]["place"]["firm"] == "Test firma" and jr[v2]["values"]["stuck"] == 0
    assert (await head.put(f"{G}/idle/{v1}", json={"stopped": None})).status_code == 200
    async with sessionmaker() as db:
        rec = await db.get(VehicleIdle, v1)
        assert (rec.manual_date, rec.manual_place, rec.manual_set) == (None, None, None)
        assert len((await db.execute(select(VehicleEvent).where(VehicleEvent.vehicle_id == v1, VehicleEvent.action == "idle"))).all()) == 2


async def test_transfer_day_and_reports(world, client_factory, sessionmaker, monkeypatch):
    """Ko'chirish kuni ertalab eski tumanda yozilgan qator yangi tuman hisobini yiqitmaydi; o'tgan kunlar eski tumanda, «Жами»da belgisi bilan."""
    a, b, v1 = await _setup(await client_factory("admin"), sessionmaker, world), world["districts"]["b"], world["vehicles"]["v1"]
    monkeypatch.setattr(schedule, "today", lambda: TUE)
    runner = texnika.Runner(LivePoller(transport=T))
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(MON, 19))
        await runner.run_day(db, a, TUE, utc(TUE, 7))
        await transfers.apply(db, await db.get(Vehicle, v1), b, TUE, origin="gps", reason="test", actor=None)
        await db.commit()
        await runner.run_day(db, b, TUE, utc(TUE, 9))
        await runner.run_day(db, a, MON, utc(TUE, 11))  # kechagi yakun — hali eski tumanda
        got = {r.day: (r.district_id, r.final) for r in (await db.execute(select(VehicleDay).where(VehicleDay.vehicle_id == v1))).scalars()}
        assert got == {MON: (a, True), TUE: (b, False)}
    await runner.poller.close()
    head = await _head(sessionmaker, client_factory)

    async def ids(did, day):
        return {x["vehicle_id"] for x in (await head.get(f"{G}/texnika", params={"day": day.isoformat(), "district_id": did})).json()["rows"]}
    assert (v1 in await ids(a, MON), v1 in await ids(b, MON), v1 in await ids(a, TUE), v1 in await ids(b, TUE)) == (True, False, False, True)
    q = {"period": "month", "from": "2026-03-01"}
    row = next(x for x in (await head.get(f"{G}/book/{a}/tex", params=q)).json()["rows"] if x["vehicle_id"] == v1)
    assert row["moved"] == {"to": "Termiz shahri", "day": TUE.isoformat()} and row["values"]["stuck"] is None and row["values"]["days"] == 1
    assert next(x for x in (await head.get(f"{G}/book/{b}/tex", params=q)).json()["rows"] if x["vehicle_id"] == v1)["moved"] is None
    assert (await head.get(f"{G}/texnika/export", params={"day": TUE.isoformat(), "district_id": a})).status_code == 200


async def test_smartgps_move_of_manual_vehicle(world, sessionmaker):
    """Admin qo'shgan mashina ham SmartGPS'da boshqa akkauntga o'tsa ko'chadi; ikkala akkauntda qolsa / hech qayerda bo'lmasa — ogohlantirish."""
    a, b, v1, v2 = world["districts"]["a"], world["districts"]["b"], world["vehicles"]["v1"], world["vehicles"]["v2"]
    async with sessionmaker() as db:
        s1, s2 = (GpsSource(system="smartgps", server="s", account=x, district_id=d, token_enc="x", token_status="ok") for x, d in (("a", a), ("b", b)))
        db.add_all([s1, s2])
        await db.flush()
        assert (await db.get(Vehicle, v1)).origin != "gps"
        await fleet.sync_vehicles(db, s1.id, a, {1: "60 101 AB", 2: "60 102 AB"})
        st = await fleet.sync_vehicles(db, s2.id, b, {1: "60 101 AB"})
        assert st["shared_plates"] == ["60 101 AB"] and st["vehicles_moved"] == 0
        st = await fleet.sync_vehicles(db, s1.id, a, {3: "40 555 CA"})
        assert (st["vehicles_moved"], st["left_manual"]) == (1, ["60 102 AB"])
        assert (await db.get(Vehicle, v1)).district_id == b and (await db.get(Vehicle, v2)).is_active
        assert (await db.execute(select(VehicleTransfer.origin))).scalars().all() == ["gps"]
        assert (await db.execute(select(VehicleLink.has_gps).where(VehicleLink.source_id == s1.id, VehicleLink.vehicle_id == v1))).scalar() is False


async def test_scenario(world, client_factory, sessionmaker):
    from app.core.security import hash_password
    from app.models import District, User
    from app.models.enums import Role
    from app.scenarios import idle_vehicles as sc
    from app.scenarios import two_districts
    from tests import test_zone_tree
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        assert "!" in (await sc.apply(db))[0]  # gps-mock ulanmagan
    await test_zone_tree._setup(world, client_factory, sessionmaker)
    async with sessionmaker() as db:
        db.add(User(username="csw.gps", password_hash=hash_password("Secret123!"), full_name="Demo GPS", role=Role.gps, district_id=a))
        db.add(District(name="Ikkinchi tuman", region_id=(await db.get(District, a)).region_id))
        await db.commit()
        await two_districts.apply(db)
    async with sessionmaker() as db:
        assert "ko'chirildi" in "\n".join(await sc.apply(db))
    async with sessionmaker() as db:
        assert "allaqachon" in (await sc.apply(db))[0]
        await sc.apply(db, reset=True)
        assert len((await db.execute(select(VehicleTransfer))).all()) == 1
    rows = {x["plate"]: x for x in (await (await _head(sessionmaker, client_factory)).get(f"{G}/idle")).json()["rows"]}
    got = [(rows[p]["days"], rows[p]["unknown"], bool(rows[p]["place"]["no_signal"])) for p in sc.PLATES[:3]]
    assert rows[sc.PLATES[4]]["no_gps"] and rows[sc.PLATES[4]]["place"]["note"]
    assert got == [(400, False, True), (900, True, False), (None, True, False)] and "TEST" in rows[sc.PLATES[0]]["place"]["firm"]


async def test_vehicle_not_in_smartgps(world, client_factory, sessionmaker, monkeypatch):
    """T1b: SmartGPS'da yo'q texnika — nofaol qilib qo'shiladi, jadvallarda ko'rinadi, dublikat bo'lmaydi, olib tashlansa tarixi bilan qaytadi."""
    monkeypatch.setattr(schedule, "today", lambda: TUE)
    a, b, v1 = world["districts"]["a"], world["districts"]["b"], world["vehicles"]["v1"]
    async with sessionmaker() as db:
        f = VehicleFirm(name="Test firma", stir="300000001")
        db.add(f)
        await db.commit()
        fid = f.id
    gps, head = await client_factory("gps"), await _head(sessionmaker, client_factory)
    body = {"plate": "60 777 XYZ", "district_id": a, "model": "Traktor", "firm_id": fid, "place": "Garaj"}
    assert (await gps.post(f"{G}/idle", json=body)).status_code == 403
    assert (await head.post(f"{G}/idle", json=body | {"place": " "})).json()["error"]["code"] == "idle_place_required"
    r = await head.post(f"{G}/idle", json=body)
    assert r.status_code == 201, r.text
    vid = r.json()["id"]

    async def row():
        return next((x for x in (await head.get(f"{G}/idle")).json()["rows"] if x["vehicle_id"] == vid), None)
    x = await row()
    assert (x["no_gps"], x["days"], x["place"]["note"], x["place"]["firm"], x["place"]["no_gps"]) == (True, None, "Garaj", "Test firma", True)
    # hali hech narsa hisoblanmagan tumanda ham: kun varag'i, «Жами», Excel
    q = {"district_id": a, "day": TUE.isoformat()}
    d = next(i for i in (await gps.get(f"{G}/texnika", params=q)).json()["rows"] if i["vehicle_id"] == vid)
    assert d["idle"]["days"] is None and d["place"]["note"] == "Garaj" and "firm" not in d["place"]
    jami = {i["vehicle_id"]: i for i in (await gps.get(f"{G}/book/{a}/tex", params={"period": "month", "from": "2026-03-01"})).json()["rows"]}
    assert jami[vid]["idle"]["unknown"] is True and jami[v1]["idle"] is None
    assert (await head.get(f"{G}/texnika/export", params=q)).status_code == 200
    # sana keyin; joysiz bo'lmaydi
    assert (await head.put(f"{G}/idle/{vid}", json={"stopped": "2020-01-01"})).status_code == 422
    assert (await head.put(f"{G}/idle/{vid}", json={"stopped": "2020-01-01", "place": "Garaj"})).status_code == 200
    assert (await row())["since"] == "2020-01-01"
    # CRM'da bor raqam — dublikat emas
    e = (await head.post(f"{G}/idle", json=body | {"plate": "60777xyz", "district_id": b})).json()["error"]
    assert e["code"] == "idle_plate_exists" and e["details"]["vehicle_id"] == vid and e["details"]["active"] is True
    # olib tashlash
    assert (await head.post(f"{G}/idle/{v1}/remove", json={"note": "hisobdan chiqarildi"})).json()["error"]["code"] == "idle_has_gps"
    assert (await head.post(f"{G}/idle/{vid}/remove", json={"note": "qisqa"})).json()["error"]["code"] == "idle_note_required"
    assert (await head.post(f"{G}/idle/{vid}/remove", json={"note": "hisobdan chiqarildi"})).status_code == 200
    assert await row() is None
    # qayta kiritilsa — o'sha mashina, boshqa tumanda ham
    r = (await head.post(f"{G}/idle", json=body | {"district_id": b, "stopped": "2021-05-01"})).json()
    assert (r["id"], r["restored"]) == (vid, True) and (await row())["district_id"] == b


async def test_no_gps_survives_sync(world, client_factory, sessionmaker):
    """SmartGPS'dan chiqib faolsizlangan mashina GPS'siz qilib kiritilsa — sinxron uni qayta faolsizlantirmaydi; obyekti qaytsa GPS'li bo'ladi."""
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        s1 = GpsSource(system="smartgps", server="s", account="a", district_id=a, token_enc="x", token_status="ok")
        db.add(s1)
        await db.flush()
        sid = s1.id
        await fleet.sync_vehicles(db, sid, a, {1: "60 101 AB", 5: "40 555 CA"})
        await fleet.sync_vehicles(db, sid, a, {1: "60 101 AB"})
        v = (await db.execute(select(Vehicle).where(Vehicle.plate.like("%555%")))).scalar_one()
        assert (v.origin, v.is_active) == ("gps", False)
        await db.commit()
        vid, plate = v.id, v.plate
    head = await _head(sessionmaker, client_factory)
    r = await head.post(f"{G}/idle", json={"plate": plate, "district_id": a, "place": "Garaj"})
    assert r.status_code == 201 and r.json() == {"id": vid, "plate": plate, "restored": True}
    async with sessionmaker() as db:
        st = await fleet.sync_vehicles(db, sid, a, {1: "60 101 AB"})
        v = await db.get(Vehicle, vid)
        assert v.is_active and v.no_gps and plate not in st["left_manual"]
        await fleet.sync_vehicles(db, sid, a, {1: "60 101 AB", 5: "40 555 CA"})
        await db.flush()
        assert v.is_active and not v.no_gps


async def test_t1c_idle_rules(world, client_factory, sessionmaker, monkeypatch):
    """Kiritilgan kundagi yurish hisobga olinadi; rahbar kiritganini dispetcher o'zgartirmaydi; dispetcher kiritgani tarixda."""
    from app.services.gps.texnika_view import idle_since
    a, v1 = world["districts"]["a"], world["vehicles"]["v1"]
    today = schedule.today()
    async with sessionmaker() as db:
        db.add(VehicleIdle(vehicle_id=v1, manual_date=today - timedelta(days=50), manual_set=today - timedelta(days=3), last_move=today - timedelta(days=4), checked=True))
        await db.commit()
        assert (await idle_since(db, [v1], today))[v1] == (today - timedelta(days=50), False, True)
        (await db.get(VehicleIdle, v1)).last_move = today - timedelta(days=3)  # kiritilgan kuni yurgan
        await db.commit()
        assert (await idle_since(db, [v1], today))[v1] == (today - timedelta(days=2), False, False)
    gps, url = await client_factory("gps"), f"{G}/texnika/idle/{v1}"
    day = str(today - timedelta(days=10))
    assert (await gps.put(url, json={"stopped": day}, params={"district_id": a})).status_code == 200
    async with sessionmaker() as db:
        assert [e.action for e in (await db.execute(select(VehicleEvent).where(VehicleEvent.vehicle_id == v1))).scalars()] == ["idle"]
        await db.commit()
    admin = await client_factory("admin")
    assert (await admin.put(f"{G}/idle/{v1}", json={"stopped": day, "place": "Garaj"})).status_code == 200
    r = await gps.put(url, json={"stopped": None}, params={"district_id": a})
    assert r.status_code == 403 and r.json()["error"]["code"] == "idle_head_only"


async def test_idle_search_is_split(world, client_factory, sessionmaker, monkeypatch):
    """Oxirgi harakat qidiruvi run_day'dan alohida: bir chaqiruvda ko'pi `limit` mashina, xato bergani shu kuni qayta so'ralmaydi."""
    a, v1 = await _setup(await client_factory("admin"), sessionmaker, world), world["vehicles"]["v1"]
    mock_server.STATE["messages"][9002] = msgs(drive(date(2025, 1, 6), 7, 9))
    runner, calls = texnika.Runner(LivePoller(transport=T)), []
    real = texnika.last_move_date

    async def spy(c, uid, *x):
        calls.append(uid)
        return await real(c, uid, *x)
    monkeypatch.setattr(texnika, "last_move_date", spy)
    async with sessionmaker() as db:
        await runner.run_day(db, a, MON, utc(MON, 19))
        assert calls == []  # hisob paytida tarix so'ralmaydi
        assert await runner.find_idle(db, a, utc(MON, 19), limit=0) == 0
        assert await runner.find_idle(db, a, utc(MON, 19)) >= 1
        rec = await db.get(VehicleIdle, v1, populate_existing=True)
        assert (rec.last_move, rec.checked) == (date(2025, 1, 6), True)
        n = len(calls)
        while await runner.find_idle(db, a, utc(MON, 20)):
            pass
        assert len(calls) == len(set(calls)) >= n
    await runner.poller.close()
