"""Hashar — bir kunlik yordam (2026-12-19): qabul qiluvchi tuman so'raydi, egasi beradi; qamrov qatori qabul qiluvchida, texnika va
yo'l varaqasi egasida; rad etish, muddat, nosoz, o'tgan kun — faqat rahbar. Sun'iy ma'lumot."""
import json
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.permissions import apply_template
from app.core.security import hash_password
from app.models import (District, Hashar, Mahalla, Notification, SituationEvent, User, Vehicle, VehicleRepair, Waybill, WorkSchedule)
from app.models.enums import Role
from app.services import schedule
from app.services.gps import hashar
from tests.conftest import PASSWORD
from tests.test_gps_passport import _head

G = "/api/v1/gps"
TODAY = date(2027, 3, 10)
TMR = TODAY + timedelta(days=1)


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr(schedule, "today", lambda: TODAY)


@pytest.fixture
async def hw(world, sessionmaker):
    """Asaka (a) yordam oladi; shu viloyatdagi c tumani texnikasi beriladi; b — boshqa viloyat."""
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        da = await db.get(District, a)
        c = District(name="Test tumani", region_id=da.region_id)
        db.add(c)
        await db.flush()
        vc = Vehicle(plate="60 301 CA", district_id=c.id)
        m = Mahalla(district_id=a, name="Test MFY-1", name_key="t1")
        u = User(username="gpsc", full_name="GPS C", role=Role.gps, district_id=c.id, password_hash=hash_password(PASSWORD))
        apply_template(u)
        db.add_all([vc, m, u])
        await db.commit()
        return {"a": a, "c": c.id, "vc": vc.id, "m": m.id, "b": world["districts"]["b"], "vb": world["vehicles"]["vb"]}


async def test_request_lend_cancel(hw, client_factory, sessionmaker):
    a, c, vc, m = hw["a"], hw["c"], hw["vc"], hw["m"]
    async with sessionmaker() as db:  # egasining ertangi rejasi
        db.add(WorkSchedule(day=TMR, district_id=c, vehicle_id=vc, service="legal"))
        await db.commit()
    gps, gpsc = await client_factory("gps"), await client_factory("gpsc")
    opt = (await gps.get(f"{G}/hashar/options", params={"day": TMR.isoformat()})).json()
    x = next(v for v in opt["vehicles"] if v["id"] == vc)
    assert x["planned"] is True and x["hashar"] is None and hw["vb"] not in [v["id"] for v in opt["vehicles"]]  # boshqa viloyat yo'q
    body = {"day": TMR.isoformat(), "to_district_id": a, "vehicle_id": vc, "mahalla_ids": [m]}
    assert (await gps.post(f"{G}/hashar", json=body | {"vehicle_id": hw["vb"]})).json()["error"]["code"] == "hashar_region"
    assert (await gps.post(f"{G}/hashar", json=body | {"mahalla_ids": []})).json()["error"]["code"] == "hashar_empty"
    assert (await gps.post(f"{G}/hashar", json=body | {"day": (TODAY - timedelta(days=1)).isoformat()})).status_code == 403
    r = await gps.post(f"{G}/hashar", json=body)
    assert r.status_code == 201, r.text
    hid = r.json()["id"]
    assert r.json()["status"] == "requested" and r.json()["mahallas"] == ["Test MFY-1"]
    assert (await gps.post(f"{G}/hashar", json=body)).json()["error"]["code"] == "hashar_busy"
    assert (await gps.post(f"{G}/hashar/{hid}/approve", json={})).status_code == 403  # egasi emas
    inc = (await gpsc.get(f"{G}/hashar")).json()
    assert inc["pending"] == 1 and inc["incoming"][0]["id"] == hid
    async with sessionmaker() as db:
        u = (await db.execute(select(User).where(User.username == "gpsc"))).scalar_one()
        assert (await db.execute(select(Notification).where(Notification.user_id == u.id, Notification.kind == "hashar"))).first()
    r = await gpsc.post(f"{G}/hashar/{hid}/approve", json={})
    assert r.status_code == 200 and r.json()["status"] == "approved", r.text
    async with sessionmaker() as db:
        rows = list((await db.execute(select(WorkSchedule).where(WorkSchedule.vehicle_id == vc, WorkSchedule.day == TMR))).scalars())
        assert [(w.district_id, w.hashar_id, w.service, w.mahalla_ids) for w in rows] == [(a, hid, "individual", [m])]
        assert [w.vehicle_id for w in await schedule.owner_rows(db, c, TMR)] == [vc]  # texnika — egasida
        wb = (await db.execute(select(Waybill).where(Waybill.vehicle_id == vc, Waybill.status == "active"))).scalar_one()
        assert wb.district_id == c and json.loads(wb.data)["hashar"] == "Asaka tumani"
        assert (await db.execute(select(SituationEvent).where(SituationEvent.kind == "hashar"))).scalars().first() is not None
    sa = (await gps.get(f"{G}/schedule", params={"day": TMR.isoformat()})).json()
    assert [r["hashar_id"] for r in sa["rows"]] == [hid] and sa["hashar_from"] == {str(vc): "Test tumani"}
    sc = (await gpsc.get(f"{G}/schedule", params={"day": TMR.isoformat()})).json()
    assert sc["rows"] == [] and sc["lent"][0]["vehicle_id"] == vc
    r = await gpsc.put(f"{G}/schedule", params={"day": TMR.isoformat()}, json={"rows": [{"vehicle_id": vc}]})
    assert r.json()["error"]["code"] == "vehicle_on_hashar"
    r = await gps.put(f"{G}/schedule", params={"day": TMR.isoformat()}, json={"rows": [{"vehicle_id": vc}]})  # UI qaytarib yuborsa ham
    assert r.status_code == 200 and [x["hashar_id"] for x in r.json()] == [hid]  # hashar qatori saqlanib qoladi
    r = await gps.post(f"{G}/hashar/{hid}/cancel", json={})  # ertangi kun — izohsiz
    assert r.json()["status"] == "cancelled"
    async with sessionmaker() as db:
        assert (await db.execute(select(WorkSchedule).where(WorkSchedule.vehicle_id == vc))).first() is None
        assert (await db.execute(select(Waybill).where(Waybill.vehicle_id == vc, Waybill.status == "active"))).first() is None


async def test_reject_expire_repair_and_head(hw, client_factory, sessionmaker):
    a, c, vc, m = hw["a"], hw["c"], hw["vc"], hw["m"]
    gps, gpsc = await client_factory("gps"), await client_factory("gpsc")
    body = {"day": TMR.isoformat(), "to_district_id": a, "vehicle_id": vc, "mahalla_ids": [m]}
    hid = (await gps.post(f"{G}/hashar", json=body)).json()["id"]
    assert (await gpsc.post(f"{G}/hashar/{hid}/reject", json={"note": "qisqa"})).json()["error"]["code"] == "hashar_reason"
    assert (await gpsc.post(f"{G}/hashar/{hid}/reject", json={"note": "O'zimizga ham kerak"})).json()["status"] == "rejected"
    hid = (await gps.post(f"{G}/hashar", json=body)).json()["id"]
    async with sessionmaker() as db:  # ertangi ish kuni boshlandi (07:00) — javobsiz so'rov bekor
        assert await hashar.expire(db, now=datetime(2027, 3, 10, 12, 0)) == 0
        assert await hashar.expire(db, now=datetime(2027, 3, 11, 2, 30)) == 1  # 07:30 mahalliy
        assert (await db.get(Hashar, hid)).status == "expired"
        db.add(VehicleRepair(district_id=c, vehicle_id=vc, from_day=TODAY - timedelta(days=1), reason="Dvigatel ta'mirda"))
        await db.commit()
    assert (await gps.post(f"{G}/hashar", json=body)).json()["error"]["code"] == "vehicle_in_repair"
    async with sessionmaker() as db:
        for r in (await db.execute(select(VehicleRepair))).scalars():
            await db.delete(r)
        db.add(WorkSchedule(day=TODAY - timedelta(days=2), district_id=c, vehicle_id=vc, service="legal"))
        await db.commit()
    head = await _head(sessionmaker, client_factory)
    past = body | {"day": (TODAY - timedelta(days=2)).isoformat()}
    assert (await head.post(f"{G}/hashar", json=past)).json()["error"]["code"] == "hashar_reason"  # egasining saqlangan rejasi
    r = await head.post(f"{G}/hashar", json=past | {"reason": "Kecha qo'shni tumanga yordam berildi"})
    assert r.status_code == 201 and r.json()["status"] == "approved", r.text  # rahbar — tasdiqsiz
    async with sessionmaker() as db:
        w = (await db.execute(select(WorkSchedule).where(WorkSchedule.vehicle_id == vc))).scalar_one()
        assert (w.district_id, w.hashar_id) == (a, r.json()["id"])
        from app.models import GpsRecalcJob, ScheduleChange
        assert (await db.execute(select(ScheduleChange).where(ScheduleChange.district_id == c))).scalar_one()
        assert (await db.execute(select(GpsRecalcJob).where(GpsRecalcJob.district_id == a))).scalar_one()
    assert (await gps.post(f"{G}/hashar/{r.json()['id']}/cancel", json={"note": "Xato kiritildi"})).status_code == 403  # o'tgan kun
