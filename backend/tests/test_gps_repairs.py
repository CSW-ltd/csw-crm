"""G2: grafikda «Nosoz», 15 kunlik oyna va admin ochishi, to'ldirilmagan grafik ogohlantirishi, «15 kunni qayta hisoblash»,
texnikada «!» belgisi. Faqat sun'iy ma'lumot."""
import json
from datetime import timedelta

from sqlalchemy import func, select

from app.db.base import utcnow
from app.models import GpsRecalcJob, Notification, SituationEvent, User, VehicleDay
from app.models.enums import Role
from app.services import schedule
from app.services.gps import repairs, texnika_view

URL = "/api/v1/gps/schedule"


def _row(vid, service="legal"):
    return {"vehicle_id": vid, "driver_id": None, "service": service, "mahalla_ids": [], "mahallas": None}


async def _count(sessionmaker, model, *where):
    async with sessionmaker() as db:
        return (await db.execute(select(func.count()).select_from(model).where(*where))).scalar()


async def test_repair_persists_and_needs_reasons(world, client_factory, sessionmaker):
    gps = await client_factory("gps")
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    t = schedule.today() + timedelta(days=30)  # kelajak — G1 izoh qoidasi tushmaydi
    d = lambda n: (t + timedelta(days=n)).isoformat()  # noqa: E731
    r = await gps.put(URL, params={"day": d(0)}, json={"rows": [_row(v2)], "repairs": [{"vehicle_id": v1, "reason": "qisqa"}]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "repair_reason"
    r = await gps.put(URL, params={"day": d(0)}, json={"rows": [_row(v2)], "repairs": [{"vehicle_id": v1, "reason": "Dvigatel ta'mirda"}]})
    assert r.status_code == 200, r.text
    # keyingi kunlarda ham avtomatik nosoz; biriktirib bo'lmaydi
    for n in (1, 5):
        g = (await gps.get(URL, params={"day": d(n)})).json()
        assert [x["vehicle_id"] for x in g["repairs"]] == [v1] and g["repairs"][0]["reason"] == "Dvigatel ta'mirda"
    r = await gps.put(URL, params={"day": d(1)}, json={"rows": [_row(v1)], "repairs": [{"vehicle_id": v1, "reason": ""}]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "vehicle_in_repair"
    # ТЕХ СВОДКА / nusxa (repairs berilmaydi) — nosoz mashina qatori tashlanadi
    r = await gps.put(URL, params={"day": d(1)}, json={"rows": [_row(v1), _row(v2)]})
    assert r.status_code == 200 and [x["vehicle_id"] for x in r.json()] == [v2]
    # chiqarish — izoh majburiy; shu kundan ishlaydi, oldingi kunlar nosoz qoladi
    r = await gps.put(URL, params={"day": d(3)}, json={"rows": [_row(v1)], "repairs": []})
    assert r.status_code == 422 and r.json()["error"]["code"] == "repair_close_reason"
    r = await gps.put(URL, params={"day": d(3)}, json={"rows": [_row(v1)], "repairs": [],
                                                       "repair_close": [{"vehicle_id": v1, "reason": "Ta'mirdan chiqdi, ishlaydi"}]})
    assert r.status_code == 200, r.text
    assert (await gps.get(URL, params={"day": d(3)})).json()["repairs"] == []
    assert [x["vehicle_id"] for x in (await gps.get(URL, params={"day": d(2)})).json()["repairs"]] == [v1]
    w = (await gps.get(URL + "/week", params={"from": d(0)})).json()
    assert sum(x["repair"] for x in w) >= 1
    # admin xabardor (Vaziyat + bildirishnoma), ikki hodisa: qo'yildi va chiqdi
    assert await _count(sessionmaker, SituationEvent, SituationEvent.kind == "vehicle_repair") == 2
    async with sessionmaker() as db:
        admin = (await db.execute(select(User).where(User.role == Role.admin))).scalars().first()
    assert await _count(sessionmaker, Notification, Notification.kind.in_(["vehicle_repair", "vehicle_repair_done"]),
                        Notification.user_id == admin.id) == 2


async def test_window_unlock_missed_and_recalc(world, client_factory, sessionmaker):
    gps, admin = await client_factory("gps"), await client_factory("admin")
    a, v1, v2 = world["districts"]["a"], world["vehicles"]["v1"], world["vehicles"]["v2"]
    today = schedule.today()
    old = today - timedelta(days=repairs.WINDOW_DAYS + 3)
    g = (await gps.get(URL, params={"day": old.isoformat()})).json()
    assert g["too_old"] is True and g["can_unlock"] is False
    r = await gps.put(URL, params={"day": old.isoformat()}, json={"rows": [_row(v1)]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "schedule_too_old"
    # ish kuni (mashina GPS bo'yicha chiqqan), grafik bo'sh → bir marta ogohlantirish
    async with sessionmaker() as db:
        db.add(VehicleDay(district_id=a, day=old, vehicle_id=v2, went=True, has_gps=True, computed_at=utcnow(), final=True))
        db.add(VehicleDay(district_id=a, day=today - timedelta(days=3), vehicle_id=v2, went=True, has_gps=True,
                          computed_at=utcnow(), final=True))
        await db.commit()
        assert await repairs.check_missed(db) == 1
        assert await repairs.check_missed(db) == 0
    assert await _count(sessionmaker, SituationEvent, SituationEvent.kind == "schedule_missed") == 1
    assert await _count(sessionmaker, Notification, Notification.kind == "schedule_missed") >= 1
    w = (await gps.get(URL + "/week", params={"from": old.isoformat()})).json()
    assert next(x for x in w if x["day"] == old.isoformat())["missed"] is True
    # admin ochadi → xodim to'ldiradi
    assert (await gps.post(URL + "/unlock", params={"day": old.isoformat()})).status_code == 403
    assert (await admin.post(URL + "/unlock", params={"day": old.isoformat(), "district_id": a})).status_code == 200
    assert (await gps.get(URL, params={"day": old.isoformat()})).json()["too_old"] is False
    assert (await gps.put(URL, params={"day": old.isoformat()}, json={"rows": [_row(v1)]})).status_code == 200
    # texnika: grafikda holati yo'q, lekin yurgan → «unplanned»
    async with sessionmaker() as db:
        rep = await texnika_view.report(db, a, today - timedelta(days=3))
    assert {x["vehicle_id"]: x["flag"] for x in rep["rows"]}[v2] == "unplanned"
    # «15 kunni qayta hisoblash»: grafigi bor, qamrovi yo'q kunlar (+ admin ochgan eski kun)
    day3 = (today - timedelta(days=3)).isoformat()
    await gps.put(URL, params={"day": day3}, json={"rows": [_row(v2)], "reason": "Kech to'ldirildi, tekshirildi"})
    st = (await gps.get(URL + "/recalc")).json()
    assert day3 in st["candidates"] and old.isoformat() in st["candidates"] and st["job"] is None
    r = await gps.post(URL + "/recalc")
    assert r.status_code == 200 and r.json()["job"]["status"] == "queued"
    r = await gps.post(URL + "/recalc")
    assert r.status_code == 409 and r.json()["error"]["code"] == "recalc_running"

    class Fake:
        def __init__(self):
            self.days = []
            self.poller = self

        async def run_day(self, db, did, day, now):
            self.days.append(day)
            return {"final": True}

        async def close(self):
            pass
    from app.gps import recalc
    fake = {"coverage": Fake(), "texnika": Fake(), "visits": Fake()}
    assert await recalc.tick(sessionmaker, fake) == len(st["candidates"])
    assert [x.isoformat() for x in fake["coverage"].days] == st["candidates"]
    async with sessionmaker() as db:
        job = (await db.execute(select(GpsRecalcJob))).scalar_one()
    assert job.status == "done" and json.loads(job.result)["errors"] == 0
    assert await _count(sessionmaker, Notification, Notification.kind == "recalc_done") == 1
    assert await recalc.tick(sessionmaker, fake) == 0
