"""ТЕХ СВОДКА ↔ GPS mashina moslash (agent mfy_qamrov.plate_key / match_unit aynan) va GPS'siz mashinalar (agent `gps_siz`).
Faqat sun'iy raqamlar."""
import io
from datetime import date, datetime, timedelta, timezone

from openpyxl import Workbook
from sqlalchemy import select

from app.gps import alerts
from app.models import GpsAlert, Vehicle, WorkSchedule
from app.services import schedule
from app.services.gps.names import match_plate, match_unit, plate_key

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_plate_key_classes():
    assert plate_key("75 123 ТАА") == plate_key("75123TAA") == "75123TAA"
    assert plate_key("01 456 ВАА") == plate_key("01/456 vaa".upper()) == "01456BAA"
    assert plate_key("75 123 TAA (eski)") == "75123TAA"  # qavs ichi va boshqa belgilar tashlanadi
    assert plate_key("HOWO 75 123 TAA").endswith("75123TAA")  # marka qoladi — moslash «ichida» / «oxiri bilan»


def test_match_unit_agent_rules():
    assert match_unit({1: "HOWO 75 123 TAA", 2: "75 124 TAA"}, "75 123 ТАА") == 1          # kirill/lotin, oldida marka
    assert match_unit({1: "456 ВАА", 2: "457 ВАА"}, "01 456 VAA") == 1                     # hudud kodisiz qayta urinish
    assert match_unit({1: "75 401 TAA", 2: "75 402 TAA"}, "75/401 TAA") == 1                 # «/» bilan
    w: list = []
    assert match_unit({1: "75 401 TAA", 2: "75 402 TAA"}, "75 401 JBA", w) == 1              # harfi xato, raqami yagona
    assert w == ["«75 401 JBA» harflari mos emas — raqam bo'yicha «75 401 TAA» deb olindi"]
    assert match_unit({1: "75 401 TAA", 2: "HOWO 75 401 TAA"}, "75 401 TAA") is None         # ikki nomzod — moslanmaydi
    assert match_unit({1: "75 401 TAA", 2: "75 401 ТВА"}, "75 401 JJJ") is None              # raqamlari teng ikkita — yo'q
    assert match_unit({1: "75 401 TAA"}, "99 888 ZZZ") is None


def test_match_plate_gps_name_and_gps_less_suffix():
    # CRM raqami boshqacha, SmartGPS nomi bo'yicha topiladi
    assert match_plate({1: "KAMAZ-12", 2: "60 101 AB"}, "75 123 ТАА") is None
    assert match_plate({1: "KAMAZ-12", 2: "60 101 AB"}, "75 123 ТАА", gps_names={1: "KAMAZ-12 75 123 TAA"}) == 1
    assert match_plate({1: "123 TAA", 2: "60 101 AB"}, "75 123 ТАА") == 1          # svodkada kodli, ro'yxatda kodsiz
    assert match_plate({1: "75 111 AAA", 2: "60 101 AB"}, "111 ААА") == 1          # svodkada kodsiz


def _xlsx(day: date, rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = day.strftime("%d.%m.%Y")
    ws.append(["№", "Техника", "Йўналиш", "Ҳайдовчи"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def test_svodka_warnings_and_gps_less(world, client_factory, sessionmaker):
    a = world["districts"]["a"]
    gps, admin = await client_factory("gps"), await client_factory("admin")
    # GPS'siz mashina — GPS xodimi o'z tumanida qo'shadi; boshqa tumanga — yo'q
    r = await gps.post("/api/v1/gps/vehicles", json={"plate": "75 111 AAA", "district_id": a})
    assert r.status_code == 200, r.text
    nogps = r.json()["id"]
    assert (await gps.post("/api/v1/gps/vehicles", json={"plate": "75 222 AAA", "district_id": world["districts"]["b"]})).status_code == 403
    assert (await gps.post("/api/v1/gps/vehicles", json={"plate": "60 101 ab", "district_id": a})).json()["error"]["code"] == "plate_taken"
    lst = (await gps.get("/api/v1/gps/vehicles", params={"status": "nogps"})).json()
    assert [x["plate"] for x in lst["items"]] == ["75 111 AAA"] and lst["items"][0]["no_gps"] is True

    day = schedule.today() - timedelta(days=1)
    content = _xlsx(day, [[1, "111 ААА", "Наряд", ""],            # GPS'siz — kodsiz yozilgan, kalit oxiri bo'yicha
                          [2, "60 101 JJJ", "Наряд", ""],         # harfi xato — raqam bo'yicha 60 101 AB
                          [3, "75 999 ZZZ", "Наряд", ""]])        # topilmadi — boshqalarni to'xtatmaydi
    r = await gps.post("/api/v1/gps/schedule/import/apply", files={"file": ("s.xlsx", content, XLSX)}, data={"days": str(day)})
    assert r.status_code == 200, r.text
    assert r.json()["written"] == [{"day": day.isoformat(), "rows": 2, "unlinked": 1, "warnings": 2}]
    async with sessionmaker() as db:
        planned = set((await db.execute(select(WorkSchedule.vehicle_id).where(WorkSchedule.day == day))).scalars())
        assert planned == {nogps, world["vehicles"]["v1"]}
    al = (await gps.get("/api/v1/gps/alerts", params={"day": day.isoformat(), "district_id": a})).json()["items"]
    got = {(x["kind"], x["note"], x["plate"]) for x in al}
    assert got == {("sv_missing", "75 999 ZZZ", None), ("sv_letters", "60 101 JJJ", "60 101 AB")}
    # qayta import — takrorlanmaydi
    r = await gps.post("/api/v1/gps/schedule/import/apply", files={"file": ("s.xlsx", content, XLSX)},
                       data={"days": str(day), "replace": "true", "reason": "Qayta import sinovi uchun"})
    assert r.json()["written"][0]["warnings"] == 0

    # Grafikdagi bog'lanmagan mashina — «GPS tizimida topilmadi»; GPS'siz belgilisi — yo'q
    today = schedule.today()
    async with sessionmaker() as db:
        await schedule.save_day(db, None, a, today, [{"vehicle_id": nogps, "service": "legal"},
                                                     {"vehicle_id": world["vehicles"]["v2"], "service": "legal"}])
    from app.gps.coverage import at
    now = datetime.fromtimestamp(at(today, 10, 0), tz=timezone.utc).replace(tzinfo=None)
    await alerts.gps_tick(sessionmaker, now)
    async with sessionmaker() as db:
        miss = list((await db.execute(select(GpsAlert).where(GpsAlert.kind == "gps_missing", GpsAlert.day == today))).scalars())
        assert [m.vehicle_id for m in miss] == [world["vehicles"]["v2"]]
    # belgini olib tashlash (qo'lda qo'shilgan) — keyingi aylanishda u ham «topilmadi»; SmartGPS'dan kelgani — o'zgarmaydi
    assert (await gps.patch(f"/api/v1/gps/vehicles/{nogps}", json={"no_gps": False})).json()["no_gps"] is False
    async with sessionmaker() as db:
        db.add(Vehicle(plate="75 333 AAA", district_id=a, origin="gps"))
        await db.commit()
        gid = (await db.execute(select(Vehicle.id).where(Vehicle.plate == "75 333 AAA"))).scalar_one()
    r = await admin.patch(f"/api/v1/gps/vehicles/{gid}", json={"no_gps": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "vehicle_from_gps"
