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
