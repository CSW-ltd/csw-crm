"""ТЕХ СВОДКА: CRM'da topilmagan mashina qatori tashlanmaydi (agentdagidek), «GPS'siz qo'shish» bilan o'tgan kunlar ham bog'lanadi;
maxsus topshiriq («Наряд» / «Нарят») — mahalla emas. Faqat sun'iy raqam va ismlar."""
import io
from datetime import timedelta

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.models import GpsAlert, Mahalla, User, Vehicle, WorkSchedule, WorkScheduleUnmatched
from app.models.enums import Role
from app.services import schedule
from app.services.gps import texnika_view
from app.services.gps.names import mfy_key

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HDR = ["№", "Техника", "Йўналиш", "Ҳайдовчи"]


def _xlsx(days: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for day, rows in days.items():
        ws = wb.create_sheet(day.strftime("%d.%m.%Y"))
        ws.append(HDR)
        for i, r in enumerate(rows, 1):
            ws.append([i, *r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
async def prep(world, sessionmaker):
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        m = Mahalla(district_id=a, name="Тест-1 МФЙ", name_key=mfy_key("Тест-1 МФЙ"), is_active=True)
        db.add(m)
        # ikki nomzod: ikkalasi ham «75 401 TAA» bilan tugaydi
        db.add_all([Vehicle(plate="01 75 401 TAA", district_id=a), Vehicle(plate="02 75 401 TAA", district_id=a)])
        db.add(User(username="drv_t", password_hash="x", full_name="Testov Bobur", role=Role.driver, district_id=a))
        await db.commit()
        return {"m": m.id}


async def test_unmatched_saved_and_linked(world, client_factory, sessionmaker, prep):
    a = world["districts"]["a"]
    gps = await client_factory("gps")
    d1, d2 = schedule.today() - timedelta(days=3), schedule.today() - timedelta(days=2)
    rows = [["75 777 ТАА", "Тест-1 МФЙ", "Номаълум Одам"],          # CRM'da yo'q
            ["60 101 АВ", "Нарят", "Testov Bobur"],                  # kirill «АВ» ↔ lotin «AB»; maxsus topshiriq (xato yozilgan)
            ["75 401 ТАА", "Тест-1 МФЙ", ""]]                        # ikki nomzod — bog'lanmaydi
    content = _xlsx({d1: rows, d2: rows[:1]})
    f = lambda: {"file": ("s.xlsx", content, XLSX)}  # noqa: E731

    p = (await gps.post("/api/v1/gps/schedule/import/preview", files=f())).json()["days"][0]
    assert p["unmatched_mahallas"] == []                              # «Нарят» — mahalla ogohlantirishi yo'q
    assert [(x["raw_plate"], x["driver_text"], x["mahalla_names"]) for x in p["unlinked"]] == [
        ("75 777 ТАА", "Номаълум Одам", ["Тест-1 МФЙ"]), ("75 401 ТАА", None, ["Тест-1 МФЙ"])]
    r1 = p["rows"][0]
    assert (r1["vehicle_id"], r1["task"], r1["driver_name"]) == (world["vehicles"]["v1"], "Нарят", "Testov Bobur")

    r = await gps.post("/api/v1/gps/schedule/import/apply", files=f(), data={"days": f"{d1},{d2}"})
    assert r.status_code == 200, r.text
    assert [(w["rows"], w["unlinked"]) for w in r.json()["written"]] == [(1, 2), (0, 1)]
    async with sessionmaker() as db:
        un = list((await db.execute(select(WorkScheduleUnmatched).order_by(WorkScheduleUnmatched.day))).scalars())
        assert sorted((u.day, u.raw_plate) for u in un) == sorted([(d1, "75 777 ТАА"), (d1, "75 401 ТАА"), (d2, "75 777 ТАА")])
        assert all(u.ids == [prep["m"]] for u in un)
    g = (await gps.get("/api/v1/gps/schedule", params={"day": d1.isoformat()})).json()
    assert [x["raw_plate"] for x in g["unlinked"]] == ["75 401 ТАА", "75 777 ТАА"] and g["rows"][0]["task"] == "Нарят"

    # UI'dan grafikni saqlash bog'lanmagan qatorlarni o'chirmaydi, svodka matni (task) saqlanadi
    r = await gps.put("/api/v1/gps/schedule", params={"day": d1.isoformat()}, json={
        "rows": [{"vehicle_id": world["vehicles"]["v1"], "service": "legal", "mahalla_ids": []}], "reason": "Haydovchi kasal bo'ldi"})
    assert r.status_code == 200, r.text
    g = (await gps.get("/api/v1/gps/schedule", params={"day": d1.isoformat()})).json()
    assert len(g["unlinked"]) == 2 and g["rows"][0]["task"] == "Нарят"

    # «GPS'siz mashina sifatida qo'shish» — o'tgan ikki kun ham bog'lanadi
    r = await gps.post("/api/v1/gps/schedule/unmatched/add-vehicle", params={"district_id": a}, json={"raw_plate": "75 777 ТАА"})
    assert r.status_code == 200, r.text
    assert (r.json()["created"], r.json()["linked"]) == (True, 2)
    nv = r.json()["vehicle_id"]
    async with sessionmaker() as db:
        v = await db.get(Vehicle, nv)
        assert v.no_gps and v.origin == "manual"
        ws = list((await db.execute(select(WorkSchedule).where(WorkSchedule.vehicle_id == nv).order_by(WorkSchedule.day))).scalars())
        assert [(w.day, w.mahalla_ids, w.driver_text, w.service) for w in ws] == [
            (d1, [prep["m"]], "Номаълум Одам", "individual"), (d2, [prep["m"]], "Номаълум Одам", "individual")]
        left = list((await db.execute(select(WorkScheduleUnmatched.raw_plate))).scalars())
        assert left == ["75 401 ТАА"]                                 # ikki nomzodli — bog'lanmagan qoldi
        al = (await db.execute(select(GpsAlert).where(GpsAlert.key == "sv_missing:75777TAA", GpsAlert.day == d1))).scalar_one()
        assert al.ended_at is not None
        # texnika: GPS'siz, worker hisoblamagan o'tgan kun — grafikda bor → «yurgan»
        rep = await texnika_view.report(db, a, d1)
        x = next(x for x in rep["rows"] if x["vehicle_id"] == nv)
        assert (x["went"], x["has_gps"], x["driver"]) == (True, False, "Номаълум Одам")
        rep = await texnika_view.report(db, a, d1 - timedelta(days=1))
        assert next(x for x in rep["rows"] if x["vehicle_id"] == nv)["went"] is False

    # endi importda «topilmadi» deb chiqmaydi
    p = (await gps.post("/api/v1/gps/schedule/import/preview", files=f())).json()["days"][0]
    assert p["unknown_vehicles"] == ["75 401 ТАА"] and nv in [x["vehicle_id"] for x in p["rows"]]


async def test_special_prefixes_configurable(world, client_factory, sessionmaker, prep):
    gps = await client_factory("gps")
    day = schedule.today() + timedelta(days=5)
    content = _xlsx({day: [["60 101 AB", "Тадбир навбатчилиги", ""]]})
    f = lambda: {"file": ("s.xlsx", content, XLSX)}  # noqa: E731
    p = (await gps.post("/api/v1/gps/schedule/import/preview", files=f())).json()["days"][0]
    assert p["unmatched_mahallas"] == ["Тадбир навбатчилиги"] and p["rows"][0]["task"] is None
    admin = await client_factory("admin")
    r = await admin.put("/api/v1/dispatch/coverage-settings", json={"special_prefixes": ["Наряд", "Tadbir"]})
    assert r.status_code == 200 and r.json()["special_prefixes"] == ["НАРЯД", "ТАДБИР"]
    assert (await admin.put("/api/v1/dispatch/coverage-settings", json={"special_prefixes": [""]})).status_code == 422
    p = (await gps.post("/api/v1/gps/schedule/import/preview", files=f())).json()["days"][0]
    assert p["unmatched_mahallas"] == [] and p["rows"][0]["task"] == "Тадбир навбатчилиги"
