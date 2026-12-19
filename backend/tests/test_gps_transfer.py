"""Texnikani boshqa tumanga ko'chirish (2026-12-18): CRM'da (GPS rahbari / admin), SmartGPS'da akkaunt almashsa — sinxron aniqlaydi;
bitta obyekt bir nechta ulanishda — dublikat yo'q; tumansiz umumiy ulanish; zaxira (boshqa akkaunt) token; eski dublikat raqami
bo'shatiladi; yillik hisob tuman bo'yicha. Sun'iy ma'lumot."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.gps import feeds
from app.models import (GpsSource, Notification, SituationEvent, Vehicle, VehicleEvent, VehicleLink, VehicleRepair, VehicleTransfer,
                        WorkSchedule)
from app.services import schedule
from app.services.gps import fleet
from tests.test_gps_passport import _head

G = "/api/v1/gps"
TODAY = date(2027, 3, 10)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr(schedule, "today", lambda: TODAY)


async def _src(db, district_id, account="acc", server="gps.test") -> int:
    s = GpsSource(system="smartgps", server=server, account=account, district_id=district_id, token_enc="x", token_status="ok")
    db.add(s)
    await db.flush()
    return s.id


async def test_crm_transfer(world, client_factory, sessionmaker):
    a, b, v1 = world["districts"]["a"], world["districts"]["b"], world["vehicles"]["v1"]
    async with sessionmaker() as db:
        db.add_all([WorkSchedule(day=TODAY, district_id=a, vehicle_id=v1), WorkSchedule(day=TODAY + timedelta(days=1), district_id=a, vehicle_id=v1),
                    VehicleRepair(district_id=a, vehicle_id=v1, from_day=TODAY - timedelta(days=2), reason="Dvigatel ta'mirda")])
        await db.commit()
    gps, admin = await client_factory("gps"), await client_factory("admin")
    url = f"{G}/vehicles/{v1}/transfer"
    assert (await gps.post(url, json={"district_id": b, "reason": "Boshqa tumanga berildi"})).status_code == 403  # oddiy dispetcher
    assert (await gps.get(f"{G}/vehicles/{v1}/passport")).json()["can_transfer"] is False
    head = await _head(sessionmaker, client_factory)
    assert (await head.post(url, json={"district_id": b, "reason": "qisqa"})).json()["error"]["code"] == "transfer_reason"
    assert (await head.post(url, json={"district_id": a, "reason": "Boshqa tumanga berildi"})).json()["error"]["code"] == "same_district"
    assert (await head.get(f"{G}/vehicles/{v1}/passport")).json()["can_transfer"] is True
    r = await head.post(url, json={"district_id": b, "reason": "Boshqa tumanga berildi"})
    assert r.status_code == 200, r.text
    async with sessionmaker() as db:
        assert (await db.get(Vehicle, v1)).district_id == b
        days = sorted(w.day for w in (await db.execute(select(WorkSchedule).where(WorkSchedule.vehicle_id == v1))).scalars())
        assert days == [TODAY]  # bugungi grafik eski tumanda qoladi, ertangisi olib tashlanadi
        assert (await db.execute(select(VehicleRepair.district_id).where(VehicleRepair.vehicle_id == v1))).scalar() == b
        tr = (await db.execute(select(VehicleTransfer))).scalar_one()
        assert (tr.from_district_id, tr.to_district_id, tr.day, tr.origin) == (a, b, TODAY, "crm")
        assert (await db.execute(select(VehicleEvent).where(VehicleEvent.vehicle_id == v1, VehicleEvent.action == "transfer"))).scalar_one()
        assert (await db.execute(select(SituationEvent).where(SituationEvent.kind == "vehicle_transfer"))).scalar_one().district_id == b
        assert (await db.execute(select(Notification).where(Notification.kind == "vehicle_transfer"))).scalars().first() is not None
    p = (await admin.get(f"{G}/vehicles/{v1}/passport")).json()
    assert p["transfers"][0]["to"] == "Termiz shahri" and p["transfers"][0]["origin"] == "crm"
    assert (await gps.get(f"{G}/vehicles/{v1}/passport")).status_code == 403  # endi boshqa tumanda


async def test_unit_in_two_accounts_and_auto_move(world, sessionmaker):
    """Obyekt ikki tuman akkauntida — dublikat yo'q; eski akkauntdan chiqsa — yangi tumanga avtomatik (gps); CRM'da qaytarilgani ushlanadi."""
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        sa, sb = await _src(db, a), await _src(db, b, account="acc2")
        st = await fleet.sync_vehicles(db, sa, a, {501: "40 500 CA"})
        vid = (await db.execute(select(Vehicle.id).where(Vehicle.plate == "40 500 CA"))).scalar_one()
        assert st["vehicles_created"] == 1
        st = await fleet.sync_vehicles(db, sb, b, {501: "40 500 CA", 777: "75 201 BA"})
        assert (st["vehicles_created"], st["vehicles_moved"], st["vehicles_shared"]) == (0, 0, 1)
        assert (await db.get(Vehicle, vid)).district_id == a
        assert len((await db.execute(select(VehicleLink).where(VehicleLink.ext_unit_id == 501, VehicleLink.has_gps.is_(True)))).scalars().all()) == 2
        assert (await feeds.links(db, a, [vid]))[vid][0].id == sa  # o'z tumani ulanishi birinchi
        st = await fleet.sync_vehicles(db, sa, a, {502: "40 501 CA"})  # SmartGPS'da b akkauntiga ko'chirildi
        v = await db.get(Vehicle, vid)
        assert (st["vehicles_moved"], st["vehicles_deactivated"], v.district_id, v.is_active) == (1, 0, b, True)
        lk = (await db.execute(select(VehicleLink).where(VehicleLink.source_id == sa, VehicleLink.ext_unit_id == 501))).scalar_one()
        assert lk.has_gps is False  # tarixiy bog'lanish o'chirilmaydi
        assert (await db.execute(select(VehicleTransfer.origin).where(VehicleTransfer.vehicle_id == vid))).scalar() == "gps"
        assert (await feeds.links(db, b, [vid]))[vid][0].id == sb
        # CRM'da a tumaniga qaytarildi (SmartGPS akkaunti o'zgarmadi) — b sinxroni qaytarib olmaydi, ma'lumot b ulanishi orqali
        from app.services.gps import transfers
        await transfers.apply(db, v, a, TODAY, origin="crm", reason="Qo'lda qaytarildi", actor=None)
        st = await fleet.sync_vehicles(db, sb, b, {501: "40 500 CA", 777: "75 201 BA"})
        assert (st["vehicles_moved"], (await db.get(Vehicle, vid)).district_id) == (0, a)
        assert (await feeds.links(db, a, [vid]))[vid][0].id == sb


async def test_global_and_limited(world, sessionmaker):
    a, b, v1, vb = world["districts"]["a"], world["districts"]["b"], world["vehicles"]["v1"], world["vehicles"]["vb"]
    async with sessionmaker() as db:
        sg = await _src(db, None, account="umumiy")
        st = await fleet.sync_global(db, sg, {11: "60 101 AB", 12: "99 999 ZZ", 13: "75 201 BA"})
        assert (st["vehicles_linked"], st["units_skipped"]) == (2, 1)
        assert (await db.execute(select(Vehicle).where(Vehicle.plate == "99 999 ZZ"))).first() is None  # yaratilmaydi
        assert (await feeds.links(db, a, [v1]))[v1] == (await db.get(GpsSource, sg), 11)  # o'z ulanishi yo'q — umumiy orqali
        # zaxira token boshqa akkauntniki: yangi mashina qo'shilmaydi, ro'yxatda yo'q gps-mashina faolsizlanmaydi
        sa = await _src(db, a)
        db.add(Vehicle(plate="40 700 CA", district_id=a, origin="gps"))
        await db.flush()
        st = await fleet.sync_vehicles(db, sa, a, {21: "60 101 AB", 22: "40 999 CA", 13: "75 201 BA"}, limited=True)
        assert (st["vehicles_created"], st["vehicles_deactivated"], st["vehicles_moved"]) == (0, 0, 0)
        assert (await db.get(Vehicle, vb)).district_id == b  # b tumanidagi obyekt — ko'chirilmaydi
        assert (await db.execute(select(Vehicle.is_active).where(Vehicle.plate == "40 700 CA"))).scalar() is True


async def test_old_duplicate_plate_freed(world, sessionmaker):
    """Raqamni boshqa tumanning bog'lanishsiz faolsiz gps-dublikati egallagan — unga «#id», raqam to'g'ri mashinaga."""
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        sb = await _src(db, b)
        real = Vehicle(plate="75/972 VAA СЁ", district_id=b, origin="gps")
        junk = Vehicle(plate="75 972 VAA", district_id=a, origin="gps", is_active=False)
        db.add_all([real, junk])
        await db.flush()
        db.add(VehicleLink(vehicle_id=real.id, source_id=sb, ext_unit_id=900, ext_name="75/972 VAA СЁ", has_gps=True))
        await db.flush()
        st = await fleet.sync_vehicles(db, sb, b, {900: "75 972 VAA", 777: "75 201 BA"})
        assert (st["vehicles_renamed"], st["duplicates_freed"], st["plate_conflicts"]) == (1, 1, [])
        assert (real.plate, junk.plate) == ("75 972 VAA", f"75 972 VAA #{junk.id}")


async def test_inactive_gps_vehicle_in_other_district_taken(world, sessionmaker):
    """2026-12-19: raqam boshqa tumandagi faolsiz gps-mashinada (zaxira token ko'rgan begona obyektdan) — «band» emas, shu tumanga
    ko'chiriladi va faollashadi; faol yoki CRM yaratgan mashina — avvalgidek band."""
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        sb = await _src(db, b)
        junk = Vehicle(plate="70 958 NA", district_id=a, origin="gps", is_active=False)
        busy = Vehicle(plate="70 957 NA", district_id=a, origin="gps", is_active=True)
        crm = Vehicle(plate="70 956 NA", district_id=a, origin="crm", is_active=False)
        db.add_all([junk, busy, crm])
        await db.flush()
        st = await fleet.sync_vehicles(db, sb, b, {1: "70 958 NA", 2: "70 957 NA", 3: "70 956 NA"})
        assert (junk.district_id, junk.is_active, st["vehicles_moved"], st["vehicles_created"]) == (b, True, 1, 0)
        assert sorted(st["plate_conflicts"]) == ["70 956 NA", "70 957 NA"]
        assert (busy.district_id, crm.district_id) == (a, a)
        tr = (await db.execute(select(VehicleTransfer).where(VehicleTransfer.vehicle_id == junk.id))).scalar_one()
        assert (tr.from_district_id, tr.to_district_id, tr.origin) == (a, b, "gps")
        assert (await db.execute(select(VehicleLink.has_gps).where(VehicleLink.vehicle_id == junk.id))).scalar() is True


async def test_purge_junk(world, sessionmaker):
    from app.gps import purge_junk
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        s = await _src(db, a)
        junk = Vehicle(plate="01 614 AL", district_id=a, origin="gps", is_active=False)
        used = Vehicle(plate="01 672 YK", district_id=a, origin="gps", is_active=False)
        crm = Vehicle(plate="01 675 YK", district_id=a, origin="crm", is_active=False)
        live = Vehicle(plate="01 679 YK", district_id=a, origin="gps", is_active=True)
        db.add_all([junk, used, crm, live])
        await db.flush()
        db.add_all([VehicleLink(vehicle_id=junk.id, source_id=s, ext_unit_id=1, ext_name="ISUZU 01 614 AL", has_gps=False),
                    VehicleEvent(vehicle_id=junk.id, action="plate", summary="x"),
                    WorkSchedule(day=TODAY, district_id=a, vehicle_id=used.id)])
        await db.commit()
        jid, uid = junk.id, used.id
        r = await purge_junk.purge(db, dry_run=True)
        assert (r["purged"], r["kept"], r["kept_by_table"]) == (1, 1, {"work_schedule": 1})
        assert await db.get(Vehicle, jid) is not None  # sinovda hech narsa o'chmaydi
        r = await purge_junk.purge(db, dry_run=False)
        assert r["purged"] == 1
    async with sessionmaker() as db:
        assert await db.get(Vehicle, jid) is None and await db.get(Vehicle, uid) is not None
        assert (await db.execute(select(VehicleLink).where(VehicleLink.vehicle_id == jid))).first() is None
        assert (await db.execute(select(Vehicle).where(Vehicle.plate.in_(["01 675 YK", "01 679 YK"])))).scalars().all().__len__() == 2


async def test_delete_source(world, client_factory, sessionmaker):
    a, v1 = world["districts"]["a"], world["vehicles"]["v1"]
    async with sessionmaker() as db:
        s1 = await _src(db, a, server="dispatch.example")  # tokeni bor
        s2 = GpsSource(system="smartgps", server="bad.example", account="x", district_id=a)
        s3 = GpsSource(system="smartgps", server="old.example", account="y", district_id=a)
        db.add_all([s2, s3])
        await db.flush()
        db.add(VehicleLink(vehicle_id=v1, source_id=s3.id, ext_unit_id=5, ext_name="x", has_gps=False))
        await db.commit()
        i2, i3 = s2.id, s3.id
    admin, gps = await client_factory("admin"), await client_factory("gps")
    url = "/api/v1/dispatch/sources/{}"
    assert (await gps.delete(url.format(i2))).status_code == 403
    assert (await admin.delete(url.format(s1))).json()["error"]["code"] == "source_has_token"
    r = (await admin.delete(url.format(i3))).json()["error"]
    assert r["code"] == "source_in_use" and r["details"]["tables"] == ["vehicle_links"]
    assert (await admin.delete(url.format(i2))).status_code == 200
    async with sessionmaker() as db:
        assert await db.get(GpsSource, i2) is None and await db.get(GpsSource, i3) is not None
        assert (await db.execute(select(SituationEvent).where(SituationEvent.kind == "act_gps_connect"))).scalars().first() is not None


async def test_firms_account_column(world, client_factory, sessionmaker):
    """2026-12-19: «Firmalar»da SmartGPS akkaunti — ustun, filtr va «Filtrdagi hammasi» (ids); ikki ulanishda — o'z tumani akkaunti."""
    a, b, v1, v2, vb = (world["districts"]["a"], world["districts"]["b"], world["vehicles"]["v1"], world["vehicles"]["v2"],
                        world["vehicles"]["vb"])
    async with sessionmaker() as db:
        sb, sa = await _src(db, b, account="Tuman_B"), await _src(db, a, account="Tuman_A")
        db.add_all([VehicleLink(vehicle_id=v1, source_id=sb, ext_unit_id=1, ext_name="x", has_gps=True),  # boshqa tuman akkaunti ham ko'radi
                    VehicleLink(vehicle_id=v1, source_id=sa, ext_unit_id=1, ext_name="x", has_gps=True),
                    VehicleLink(vehicle_id=vb, source_id=sb, ext_unit_id=2, ext_name="y", has_gps=True)])
        await db.commit()
    head, gps = await _head(sessionmaker, client_factory), await client_factory("gps")
    r = (await head.get(f"{G}/vehicles", params={"page_size": 50})).json()
    acc = {i["id"]: i["account"] for i in r["items"]}
    assert (acc[v1], acc[vb], acc[v2]) == ("Tuman_A", "Tuman_B", None)
    names = [x["name"] for x in r["accounts"]]
    assert names[:2] == ["Tuman_A", "Tuman_B"] and names[-1] == "-"
    r = (await head.get(f"{G}/vehicles", params={"account": "Tuman_B", "ids": True, "page_size": 1})).json()
    assert (r["total"], r["ids"]) == (1, [vb])
    assert r["firm_counts"] == {"0": 1}  # chap ro'yxat — akkaunt tanlovi ichida
    assert {x["name"] for x in r["accounts"]} >= {"Tuman_A", "Tuman_B"}  # akkauntlar soni akkaunt tanlovidan oldin
    assert v2 in (await head.get(f"{G}/vehicles", params={"account": "-", "ids": True})).json()["ids"]
    assert (await head.get(f"{G}/vehicles", params={"sort": "account"})).status_code == 200
    for p in ({"account": "Tuman_A"}, {"ids": True}, {"sort": "account"}):
        assert (await gps.get(f"{G}/vehicles", params=p)).status_code in (403, 422)
    assert "account" not in (await gps.get(f"{G}/vehicles")).json()["items"][0]
