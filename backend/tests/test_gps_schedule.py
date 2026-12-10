"""GPS PR-D: ish jadvalida mahalla tanlash (work_schedule_mahallas) va ТЕХ СВОДКА Excel importi. Faqat sun'iy ma'lumot."""
import io
from datetime import date, timedelta

import pytest
from openpyxl import Workbook

from app.models import Mahalla, User
from app.models.enums import Role
from app.services.gps.names import mfy_key

D1, D2 = date(2027, 3, 8), date(2027, 3, 9)  # kelajak — G1 izoh qoidasi tushmaydi (alohida test bor)


@pytest.fixture
async def mahallas(world, sessionmaker):
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as db:
        rows = {n: Mahalla(district_id=d, name=n, name_key=mfy_key(n), is_active=act) for n, d, act in (
            ("Тест-1 МФЙ", a, True), ("Тест-2 МФЙ", a, True), ("Дўстлик МФЙ", a, True), ("Эски МФЙ", a, False), ("Б тумани МФЙ", b, True))}
        db.add_all(rows.values())
        db.add(User(username="drv_k", password_hash="x", full_name="Karimov Sardor", role=Role.driver, district_id=a))
        await db.commit()
        return {n: m.id for n, m in rows.items()}


def _row(vid, service="individual", mahalla_ids=(), driver_id=None, note=None):
    return {"vehicle_id": vid, "driver_id": driver_id, "service": service, "mahalla_ids": list(mahalla_ids), "mahallas": note}


async def test_schedule_mahalla_ids(world, client_factory, mahallas):
    gps = await client_factory("gps")
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    m1, m2, dus = mahallas["Тест-1 МФЙ"], mahallas["Тест-2 МФЙ"], mahallas["Дўстлик МФЙ"]
    day = D1.isoformat()
    g = (await gps.get("/api/v1/gps/schedule", params={"day": day})).json()
    assert [m["name"] for m in g["mahallas"]] == ["Дўстлик МФЙ", "Тест-1 МФЙ", "Тест-2 МФЙ"]  # faol, shu tuman
    r = await gps.put("/api/v1/gps/schedule", params={"day": day},
                      json={"rows": [_row(v1, mahalla_ids=[m1, dus, m1], note="Qo'shimcha izoh"), _row(v2, mahalla_ids=[m2])]})
    assert r.status_code == 200, r.text
    rows = {x["vehicle_id"]: x for x in r.json()}
    assert rows[v1]["mahalla_ids"] == sorted([m1, dus]) and rows[v1]["mahallas"] == "Qo'shimcha izoh"
    assert set(rows[v1]["mahalla_names"]) == {"Тест-1 МФЙ", "Дўстлик МФЙ"}
    # bitta mahalla ikki mashinada ham bo'lishi mumkin
    assert (await gps.put("/api/v1/gps/schedule", params={"day": day},
                          json={"rows": [_row(v1, mahalla_ids=[m1]), _row(v2, mahalla_ids=[m1])]})).status_code == 200
    # boshqa tuman / faolsiz mahalla, yuridik xizmatga mahalla — rad
    for bad in (mahallas["Б тумани МФЙ"], mahallas["Эски МФЙ"]):
        r = await gps.put("/api/v1/gps/schedule", params={"day": day}, json={"rows": [_row(v1, mahalla_ids=[bad])]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "bad_mahalla"
    r = await gps.put("/api/v1/gps/schedule", params={"day": day}, json={"rows": [_row(v1, "legal", [m1])]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "mahalla_for_legal"
    # «Kechagidan nusxa» mahallalarni ham ko'chiradi; qayta saqlash eski bog'lanishni qoldirmaydi
    await gps.put("/api/v1/gps/schedule", params={"day": day}, json={"rows": [_row(v1, mahalla_ids=[m2, dus])]})
    c = await gps.post("/api/v1/gps/schedule/copy", params={"from_day": day, "day": D2.isoformat()})
    assert c.status_code == 200 and c.json()[0]["mahalla_ids"] == sorted([m2, dus])
    g = (await gps.get("/api/v1/gps/schedule", params={"day": day})).json()
    assert [x["mahalla_ids"] for x in g["rows"]] == [sorted([m2, dus])]


def _xlsx(sheets: list[tuple[str, list[list]]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets:
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


HDR = ["№", "Техника", "Йўналиш", "Ҳайдовчи"]
FILE = _xlsx([
    (D1.strftime("%d.%m.%Y"), [["ТЕХ СВОДКА"], HDR,
                               [1, "ISUZU 60 101 АВ", "Тест-1 МФЙ, Достлик МФЙ ва Номаълум МФЙ", "Каримов Сардор"],
                               [2, "60 102 AB", "Юридик", ""],
                               [3, "99 999 ZZZ", "Тест-2 МФЙ", "Бошқа Ҳайдовчи"],
                               [4, "60 101 AB", "Тест-2 МФЙ", ""]]),  # o'sha mashina ikkinchi qatorda — birlashadi
    ("Лист2", [[D2.strftime("%d.%m.%Y")], HDR, [1, "60 102 AB", "Сарой МФЙ\nНаряд", "Номаълум Одам"]]),
])


async def test_svodka_import(world, client_factory, mahallas):
    gps = await client_factory("gps")
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    files = lambda: {"file": ("svodka.xlsx", FILE, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}  # noqa: E731
    r = await gps.post("/api/v1/gps/schedule/import/preview", files=files())
    assert r.status_code == 200, r.text
    d1, d2 = r.json()["days"]
    assert (d1["day"], d1["exists"], d2["day"]) == (D1.isoformat(), False, D2.isoformat())
    rows = {x["vehicle_id"]: x for x in d1["rows"]}
    assert set(rows[v1]["mahalla_names"]) == {"Тест-1 МФЙ", "Дўстлик МФЙ", "Тест-2 МФЙ"} and rows[v1]["service"] == "individual"
    assert rows[v1]["driver_name"] == "Karimov Sardor" and rows[v1]["mahallas"] == "Номаълум МФЙ"
    assert rows[v2]["service"] == "legal" and rows[v2]["mahalla_ids"] == []
    assert d1["unknown_vehicles"] == ["99 999 ZZZ"] and d1["unmatched_mahallas"] == ["Номаълум МФЙ"]
    assert d2["rows"][0]["mahallas"] == "Сарой МФЙ" and d2["unknown_drivers"] == ["Номаълум Одам"]  # «Наряд» — mahalla emas

    r = await gps.post("/api/v1/gps/schedule/import/apply", files=files(), data={"days": f"{D1},{D2}"})
    assert r.status_code == 200, r.text
    assert [w["rows"] for w in r.json()["written"]] == [2, 1]
    sch = (await gps.get("/api/v1/gps/schedule", params={"day": D1.isoformat()})).json()["rows"]
    assert {x["plate"]: x["service"] for x in sch} == {"60 101 AB": "individual", "60 102 AB": "legal"}

    # Jadvali bor kun — belgisiz almashtirilmaydi, belgi bilan — almashtiriladi (natija bir xil)
    assert (await gps.post("/api/v1/gps/schedule/import/preview", files=files())).json()["days"][0]["exists"] is True
    r = await gps.post("/api/v1/gps/schedule/import/apply", files=files(), data={"days": str(D1)})
    assert r.json() == {"written": [], "skipped_existing": [D1.isoformat()]}
    r = await gps.post("/api/v1/gps/schedule/import/apply", files=files(), data={"days": str(D1), "replace": "true"})
    assert r.json()["written"] == [{"day": D1.isoformat(), "rows": 2, "unlinked": 1, "warnings": 0}]  # «99 999 ZZZ» ogohlantirishi birinchi importda yozilgan
    key = lambda rs: sorted((x["plate"], x["service"], x["driver_id"], tuple(x["mahalla_ids"]), x["mahallas"]) for x in rs)  # noqa: E731
    assert key((await gps.get("/api/v1/gps/schedule", params={"day": D1.isoformat()})).json()["rows"]) == key(sch)


async def test_svodka_bad_input_and_scope(world, client_factory, mahallas):
    gps, legal = await client_factory("gps"), await client_factory("legal")
    f = lambda c: {"file": ("x.xlsx", c, "application/octet-stream")}  # noqa: E731
    r = await gps.post("/api/v1/gps/schedule/import/preview", files=f(b"not excel"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "svodka_bad_file"
    r = await gps.post("/api/v1/gps/schedule/import/preview", files=f(_xlsx([("Лист1", [["Ном", "Сони"], ["a", 1]])])))
    assert r.json()["error"]["code"] == "svodka_empty"
    r = await gps.post("/api/v1/gps/schedule/import/preview", files=f(FILE), params={"district_id": world["districts"]["b"]})
    assert r.status_code == 403
    assert (await legal.post("/api/v1/gps/schedule/import/preview", files=f(FILE))).status_code == 403
    r = await gps.post("/api/v1/gps/schedule/import/apply", files=f(FILE), data={"days": "2099-01-01"})
    assert r.json()["error"]["code"] == "svodka_no_days"


async def test_text_resolves_to_mahallas(world, sessionmaker, mahallas):
    """Tashqi integratsiya / eski jadval matni → mahallalar (topilmagani izohda)."""
    from app.services import schedule
    async with sessionmaker() as db:
        rows = await schedule.save_day(db, None, world["districts"]["a"], date.today() + timedelta(days=3), [
            {"vehicle_id": world["vehicles"]["v1"], "service": "individual", "mahallas": "Тест-1 МФЙ, Йўқ МФЙ"},
            {"vehicle_id": world["vehicles"]["v2"], "service": "individual", "mahallas": "Bog'bon, Navbahor"}])
        by = {r.vehicle_id: r for r in rows}
        assert by[world["vehicles"]["v1"]].mahalla_ids == [mahallas["Тест-1 МФЙ"]] and by[world["vehicles"]["v1"]].mahallas == "Йўқ МФЙ"
        assert by[world["vehicles"]["v2"]].mahalla_ids == [] and by[world["vehicles"]["v2"]].mahallas == "Bog'bon, Navbahor"


async def test_grafik_day_off_week_and_facts(world, client_factory, sessionmaker, mahallas):
    """W3a: «Chiqmaydi» (sabab majburiy), faqat GPS xodimi tahrirlaydi, hafta lentasi, «Kecha fakt» (yuridik — yopilgan arizalar)."""
    from datetime import datetime

    from app.models import Request
    from app.models.enums import RequestStatus
    gps, admin = await client_factory("gps"), await client_factory("admin")
    a = world["districts"]["a"]
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    url, day = "/api/v1/gps/schedule", D2.isoformat()
    r = await gps.put(url, params={"day": day}, json={"rows": [_row(v1, "legal")], "off": [{"vehicle_id": v2, "reason": "  "}]})
    assert r.json()["error"]["code"] == "off_reason_required"
    r = await gps.put(url, params={"day": day}, json={"rows": [_row(v1, "legal")], "off": [{"vehicle_id": v1, "reason": "ta'mir"}]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "vehicle_off_and_row"
    r = await gps.put(url, params={"day": day}, json={"rows": [_row(v1, "legal")], "off": [{"vehicle_id": v2, "reason": " ta'mirda "}]})
    assert r.status_code == 200, r.text
    g = (await gps.get(url, params={"day": day})).json()
    assert g["off"] == [{"vehicle_id": v2, "reason": "ta'mirda"}] and g["can_edit"] is True
    # off berilmasa (ТЕХ СВОДКА) ro'yxat saqlanadi; ishga qo'yilgan mashina ro'yxatdan chiqadi
    await gps.put(url, params={"day": day}, json={"rows": [_row(v1, "legal")]})
    assert (await gps.get(url, params={"day": day})).json()["off"] == [{"vehicle_id": v2, "reason": "ta'mirda"}]
    await gps.put(url, params={"day": day}, json={"rows": [_row(v1, "legal"), _row(v2, "legal")]})
    assert (await gps.get(url, params={"day": day})).json()["off"] == []
    await gps.put(url, params={"day": day}, json={"rows": [_row(v1, "legal")], "off": [{"vehicle_id": v2, "reason": "ta'mirda"}]})
    # «Kechagidan nusxa» «Chiqmaydi»ni ham ko'chiradi
    D3 = (D2 + timedelta(days=1)).isoformat()
    assert (await gps.post(f"{url}/copy", params={"from_day": day, "day": D3})).status_code == 200
    assert (await gps.get(url, params={"day": D3})).json()["off"] == [{"vehicle_id": v2, "reason": "ta'mirda"}]
    # admin — faqat ko'radi
    ga = (await admin.get(url, params={"day": day, "district_id": a})).json()
    assert ga["can_edit"] is False and ga["off"] == g["off"]
    assert (await admin.put(url, params={"day": day, "district_id": a}, json={"rows": []})).status_code == 403
    assert (await admin.post(f"{url}/copy", params={"from_day": day, "day": D3, "district_id": a})).status_code == 403
    assert (await admin.post("/api/v1/gps/mahalla-groups", params={"district_id": a},
                             json={"name": "x", "mahalla_ids": []})).status_code == 403
    # hafta lentasi
    w = (await admin.get(f"{url}/week", params={"from": D3, "district_id": a})).json()
    assert [x["day"] for x in w][0] == (D2 - timedelta(days=D2.weekday())).isoformat() and len(w) == 7
    by = {x["day"]: x for x in w}
    assert (by[day]["rows"], by[day]["off"], by[day]["pct"]) == (1, 1, None) and by[D3]["rows"] == 1
    # «Kecha fakt»: D2 da v1 yuridik — shu kuni (Toshkent) yopilgan arizalar
    async with sessionmaker() as db:
        req = await db.get(Request, world["requests"][0])
        req.vehicle_id, req.status, req.finished_at = v1, RequestStatus.done, datetime(D2.year, D2.month, D2.day, 6, 0)
        await db.commit()
    f = (await gps.get(url, params={"day": D3})).json()["facts"]
    assert f == {str(v1): {"service": "legal", "mfy": None, "obj": None, "req": 1, "gps": None}}


async def test_locked_day_change_needs_reason_and_alerts(world, client_factory, sessionmaker, mahallas):
    """G1: bugungi saqlangan grafikni o'zgartirish — izoh majburiy; tarix, Vaziyat paneli, manager / GPS rahbari / admin'ga bildirishnoma."""
    from sqlalchemy import select

    from app.models import Notification, SituationEvent
    from app.services.schedule import today
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        boss = User(username="gps.boss", password_hash="x", full_name="GPS rahbari", role=Role.gps, is_head=True)
        db.add(boss)
        await db.commit()
        boss_id = boss.id
    gps = await client_factory("gps")
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    m1 = mahallas["Тест-1 МФЙ"]
    url, day = "/api/v1/gps/schedule", today().isoformat()
    first = {"rows": [_row(v1, mahalla_ids=[m1]), _row(v2, "legal")]}
    assert (await gps.put(url, params={"day": day}, json=first)).status_code == 200  # birinchi saqlash — izohsiz
    g = (await gps.get(url, params={"day": day})).json()
    assert g["locked"] is True and g["changes"] == []
    assert (await gps.put(url, params={"day": day}, json=first)).status_code == 200  # o'zgarishsiz qayta saqlash — izohsiz
    changed = {"rows": [_row(v1, mahalla_ids=[m1, mahallas["Тест-2 МФЙ"]])], "off": [{"vehicle_id": v2, "reason": "ta'mirda"}]}
    r = await gps.put(url, params={"day": day}, json=changed)
    assert r.status_code == 422 and r.json()["error"]["code"] == "schedule_change_reason"
    r = await gps.put(url, params={"day": day}, json={**changed, "reason": "qisqa"})
    assert r.json()["error"]["code"] == "schedule_change_reason"
    r = await gps.put(url, params={"day": day}, json={**changed, "reason": "Mashina buzildi, yo'lda qoldi"})
    assert r.status_code == 200, r.text
    ch = (await gps.get(url, params={"day": day})).json()["changes"]
    assert len(ch) == 1 and ch[0]["reason"] == "Mashina buzildi, yo'lda qoldi" and ch[0]["by"]
    assert "+Тест-2 МФЙ" in ch[0]["summary"] and "chiqmaydi (ta'mirda)" in ch[0]["summary"]
    async with sessionmaker() as db:
        ev = (await db.execute(select(SituationEvent).where(SituationEvent.kind == "schedule_changed"))).scalars().all()
        assert len(ev) == 1 and ev[0].district_id == a
        to = {n.user_id for n in (await db.execute(select(Notification).where(Notification.kind == "schedule_changed"))).scalars()}
    assert to == {world["users"]["manager"], world["users"]["admin"], boss_id}  # o'zgartirgan GPS xodimining o'ziga emas
    # ertangi kun — izohsiz erkin
    tm = (today() + timedelta(days=1)).isoformat()
    assert (await gps.put(url, params={"day": tm}, json=first)).status_code == 200
    assert (await gps.put(url, params={"day": tm}, json=changed)).status_code == 200
    assert (await gps.get(url, params={"day": tm})).json()["locked"] is False
