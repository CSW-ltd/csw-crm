"""Statistika — mavzular (wireframe v3, S1/S1b): Murojaatlar, Tushum, Shartnomalar; doira, drill-down, eksport."""
import io
from datetime import date, timedelta

from openpyxl import load_workbook
from sqlalchemy import select, update

from app.core.security import hash_password
from app.core.permissions import apply_template
from app.db.base import utcnow
import json

from app.models import District, Contract, ContractEvent, Customer, Invoice, Payment, RegistryEntity, Request, User, UserDistrict, VehicleDay, WorkSchedule
from app.models.enums import ContractType, FailReason, RequestStatus, Role
from app.services import stats_topics as st
from tests.conftest import PASSWORD
from tests.test_permissions import _manager_a


def test_window_and_weeks():
    now = utcnow()
    today = st.local(now).date()
    w = st.window("week", now=now)
    assert w.d0.weekday() == 0 and w.d1 == today + timedelta(days=1) and w.prev().d1 == w.d0
    r = st.window("range", date(2026, 3, 1), date(2026, 3, 31))
    assert (r.days, r.prev().d0) == (31, date(2026, 1, 29)) and st._grain(r) == "day"
    assert st._grain(st.window("today", now=now)) == "hour" and st._grain(st.window("range", date(2026, 1, 1), date(2026, 12, 31))) == "month"
    # S6-filtr: tanlangan oy / yil (from); joriysida bugungacha; kelajak — bad_month
    import pytest
    from app.core.errors import AppError
    now2 = st._utc(date(2026, 12, 9)) + timedelta(hours=7)
    m = st.window("month", date(2024, 2, 15), now=now2)
    assert (m.d0, m.d1, m.days) == (date(2024, 2, 1), date(2024, 3, 1), 29)
    assert st.window("month", date(2026, 12, 1), now=now2).d1 == date(2026, 12, 10)
    y = st.window("year", date(2025, 6, 1), now=now2)
    assert (y.d0, y.d1, st._grain(y)) == (date(2025, 1, 1), date(2026, 1, 1), "month")
    assert st.window("year", now=now2).d0 == date(2026, 1, 1)
    with pytest.raises(AppError):
        st.window("month", date(2027, 1, 1), now=now2)
    assert st._week_idx(date(2026, 3, 29), date(2026, 3, 28)) == 7 and st._week_idx(date(2026, 3, 29), date(2026, 3, 22)) == 7
    assert st._week_idx(date(2026, 3, 29), date(2026, 3, 21)) == 6 and st._week_idx(date(2026, 3, 29), date(2026, 2, 1)) == 0 and st._week_idx(date(2026, 3, 29), date(2026, 1, 31)) is None


async def _setup(world, sessionmaker):
    """3 murojaat: bajarilgan (operator qabul qilgan, haydovchi bajargan, 24 soatda), bajarib bo'lmadi, 72 soatdan oshgan (takroriy);
    buxgalter: 2 faktura (eski 1 000 000, joriy 500 000), to'lov 600 000 (import) va bekor qilingan 100 000."""
    now = utcnow()
    today = st.local(now).date()
    u = world["users"]
    r1, r2, r3 = world["requests"]
    cid = world["customer"].id
    async with sessionmaker() as s:
        await s.execute(update(Request).where(Request.id.in_(world["requests"])).values(created_at=now - timedelta(days=2), created_by_id=u["operator"]))
        await s.execute(update(Request).where(Request.id == r1).values(status=RequestStatus.done, driver_id=u["driver"], finished_at=now - timedelta(days=1)))
        await s.execute(update(Request).where(Request.id == r2).values(status=RequestStatus.failed, fail_reason=FailReason.no_waste))
        await s.execute(update(Request).where(Request.id == r3).values(due_at=now - timedelta(hours=1), is_repeat=True, created_by_id=None))
        acc = User(username="buxgalter", password_hash=hash_password(PASSWORD), full_name="Buxgalter", role=Role.accountant)
        apply_template(acc)
        s.add(acc)
        await s.flush()
        s.add_all([UserDistrict(user_id=acc.id, district_id=world["districts"]["a"])])
        old = (today.replace(day=1) - timedelta(days=40)).replace(day=1)
        s.add_all([Invoice(customer_id=cid, period=old, status="sent", total=1_000_000, vat=0, token="t-old"),
                   Invoice(customer_id=cid, period=today.replace(day=1), status="sent", total=500_000, vat=0, token="t-cur"),
                   Invoice(customer_id=cid, period=today.replace(day=1) - timedelta(days=1), status="draft", total=9_999, vat=0, token="t-draft"),
                   Payment(customer_id=cid, paid_on=today - timedelta(days=1), amount=600_000, source="import", created_by_id=acc.id, doc_no="P-1"),
                   Payment(customer_id=cid, paid_on=today - timedelta(days=1), amount=100_000, created_by_id=acc.id, doc_no="P-2",
                           cancelled_at=now, cancelled_by_id=acc.id, cancel_reason="xato")])
        await s.commit()
    return today, acc.id


async def test_access_and_requests_topic(world, client_factory, sessionmaker):
    today, _ = await _setup(world, sessionmaker)
    admin, legal, gps, acc = (await client_factory("admin"), await client_factory("legal"), await client_factory("gps"),
                              await client_factory("buxgalter"))
    assert [t["key"] for t in (await admin.get("/api/v1/stats/topics")).json()["topics"]] == list(st.TOPICS)
    assert [(t["key"], t["ready"]) for t in (await legal.get("/api/v1/stats/topics")).json()["topics"]] == [("ctr", True), ("req", True)]
    assert [t["key"] for t in (await acc.get("/api/v1/stats/topics")).json()["topics"]] == ["pay", "ident"]
    assert (await gps.get("/api/v1/stats/topics")).status_code == 403
    assert (await legal.get("/api/v1/stats/topics/pay")).status_code == 403
    r = await admin.get("/api/v1/stats/topics/xyz")  # S4 dan keyin hamma mavzu tayyor
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_topic"
    assert (await admin.get("/api/v1/stats/topics/req", params={"period": "range", "from": "2026-03-10", "to": "2026-03-01"})).json()["error"]["code"] == "bad_range"

    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    d = (await legal.get("/api/v1/stats/topics/req", params=p)).json()
    k = {x["key"]: x["value"] for x in d["kpis"]}
    assert k == {"received": 3, "repeat": 33.3, "pending": 1, "overdue": 1, "done": 1, "close_days": 1.0}
    assert d["series"]["grain"] == "day" and len(d["series"]["labels"]) == 7 and sum(d["series"]["cur"]) == 3
    a = next(x for x in d["districts"] if x["district_id"] == world["districts"]["a"])
    assert a["values"]["received"] == 3 and a["trend"][-1] == 3
    assert next(x for x in d["charts"]["status"] if x["name"] == a["name"])["parts"] == [1, 0, 1, 1]
    assert {x["key"]: x["value"] for x in d["charts"]["close"]}["h24_48"] == 1 and d["charts"]["fail"] == [{"key": "no_waste", "value": 1}]
    # drill: tuman → xodimlar → yozuvlar
    s = (await admin.get("/api/v1/stats/topics/req/drill", params={**p, "district_id": world["districts"]["a"]})).json()
    by = {x["user_id"]: x for x in s["rows"]}
    assert by[world["users"]["operator"]]["values"] == {"received": 2, "done": 0, "avg_hours": 24.0}
    assert by[world["users"]["driver"]]["values"]["done"] == 1 and by[world["users"]["driver"]]["role"] == "driver"
    rec = (await admin.get("/api/v1/stats/topics/req/drill", params={**p, "district_id": world["districts"]["a"],
                                                                     "staff_id": world["users"]["operator"]})).json()
    assert rec["level"] == "records" and {x["kind"] for x in rec["rows"]} == {"done", "failed"}
    # manager — faqat o'z tumani
    _, mgr = await _manager_a(world, client_factory, admin, ["stats.view"])
    md = (await mgr.get("/api/v1/stats/topics/req", params=p)).json()
    assert [x["district_id"] for x in md["districts"]] == [world["districts"]["a"]]
    assert (await mgr.get("/api/v1/stats/topics/req", params={**p, "district_id": world["districts"]["b"]})).status_code == 403
    assert (await mgr.get("/api/v1/stats/topics/req/drill", params={**p, "district_id": world["districts"]["b"]})).status_code == 403


async def test_payments_topic_and_export(world, client_factory, sessionmaker):
    today, acc_id = await _setup(world, sessionmaker)
    acc = await client_factory("buxgalter")
    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    d = (await acc.get("/api/v1/stats/topics/pay", params=p)).json()
    k = {x["key"]: x["value"] for x in d["kpis"]}
    assert (k["paid"], k["count"], k["avg"], k["cancelled"], k["debt"]) == (600_000, 1, 600_000, 1, 900_000)
    assert [x["district_id"] for x in d["districts"]] == [world["districts"]["a"]]  # buxgalter — o'z tumani
    assert sum(next(x for x in d["charts"]["aging"])["parts"]) == 900_000
    assert d["charts"]["top_debtors"][0]["value"] == 900_000 and d["charts"]["source"] == [{"key": "import", "value": 600_000, "count": 1}]
    s = (await acc.get("/api/v1/stats/topics/pay/drill", params={**p, "district_id": world["districts"]["a"]})).json()
    assert s["rows"][0]["values"] == {"count": 1, "sum": 600_000, "imported": 1, "cancelled": 1}
    rec = (await acc.get("/api/v1/stats/topics/pay/drill", params={**p, "district_id": world["districts"]["a"], "staff_id": acc_id})).json()
    assert sorted((x["doc_no"], x["cancelled"]) for x in rec["rows"]) == [("P-1", False), ("P-2", True)]
    r = await acc.get("/api/v1/stats/topics/pay/export", params=p)
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Ko'rsatkichlar", "Viloyatlar", "Tumanlar"] and wb["Ko'rsatkichlar"]["B4"].value == 600_000


async def test_contracts_topic(world, client_factory, sessionmaker):
    """Shartnomalar: tuzilgan / tasdiqlangan / kutilmoqda / qaytarilgan / muddati tugayotgan; debet-kredit; yillik reja vs fakt."""
    now = utcnow()
    today = st.local(now).date()
    u, a = world["users"], world["districts"]["a"]
    async with sessionmaker() as s:
        # mavjud shartnoma: bir martalik 200 000 (debet), 10 kunda tugaydi
        await s.execute(update(Contract).where(Contract.customer_id == world["customer"].id).values(
            type=ContractType.one_off, price=200_000, signed_on=today, valid_from=today - timedelta(days=30), valid_to=today + timedelta(days=10)))
        c2 = Customer(fixed_no="A-0102", stir="305000002", name="Sinov MChJ", name_key="sinov mchj", district_id=a)
        s.add(c2)
        await s.flush()
        base = {"customer_id": c2.id, "created_by_id": u["legal"], "valid_to": today + timedelta(days=300)}
        s.add_all([
            Contract(number="SH-T/2", type=ContractType.by_volume, annual_volume=120, status="approved", signed_on=today - timedelta(days=2),
                     signed_at=now - timedelta(days=2), approved_at=now - timedelta(days=1), valid_from=today - timedelta(days=72), **base),
            Contract(number="SH-T/3", type=ContractType.per_trip, status="signed", signed_on=today - timedelta(days=1), valid_from=today, **base),
            Contract(number="SH-T/4", type=ContractType.monthly, status="returned", signed_on=today - timedelta(days=3), valid_from=today, **base),
            Contract(number=None, type=ContractType.monthly, status="draft", valid_from=today, **base),
            Contract(number="SH-T/5", type=ContractType.monthly, status="sent", platform="didox", platform_id="DX-5", valid_from=today, **base),
            Payment(customer_id=c2.id, paid_on=today - timedelta(days=1), amount=50_000)])
        await s.flush()
        ids = {n: i for n, i in (await s.execute(select(Contract.number, Contract.id).where(Contract.number.like("SH-T/%")))).all()}
        ev = lambda n, a, d: ContractEvent(contract_id=ids[n], action=a, actor_id=u["legal"], created_at=now - timedelta(days=d))  # noqa: E731
        # B3: bosqichlar — T2 to'liq yo'l (tekshiruv 1 kun, kontragent 2 kun, tasdiq 1 kun, jami 4 kun); T4 tekshiruvda qaytdi; T5 yuborilgan
        s.add_all([ev("SH-T/2", "review", 5), ev("SH-T/2", "review_ok", 4), ev("SH-T/2", "sent", 4), ev("SH-T/2", "didox_signed", 2),
                   ev("SH-T/2", "approved", 1), ev("SH-T/4", "review", 3), ev("SH-T/4", "returned", 2),
                   ev("SH-T/5", "created", 1), ev("SH-T/5", "review", 1), ev("SH-T/5", "review_ok", 1), ev("SH-T/5", "sent", 0.5)])
        await s.commit()
    admin, legal = await client_factory("admin"), await client_factory("legal")
    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    d = (await legal.get("/api/v1/stats/topics/ctr", params=p)).json()
    k = {x["key"]: x["value"] for x in d["kpis"]}
    assert k == {"signed": 3, "created": 1, "review": 3, "review_ok": 2, "sent": 2, "approved": 1, "returned": 1, "in_process": 1, "awaiting": 1,
                 "d_total": 4.0, "expiring": 1, "debit": 200_000, "credit": 50_000, "plan_pct": 0.0, "coverage": None}
    prev = {x["key"]: x["prev"] for x in d["kpis"]}
    assert (prev["signed"], prev["review"], prev["debit"], prev["credit"], prev["awaiting"]) == (0, 0, 200_000, 0, None)
    row = next(x for x in d["districts"] if x["district_id"] == a)
    assert row["values"]["signed"] == 3 and row["trend"][-1] == 3 and row["values"]["returned_acc"] == 1
    assert next(x for x in d["charts"]["status"] if x["name"] == row["name"])["parts"] == [2, 1, 1, 0, 0, 1, 1]
    assert next(x for x in d["charts"]["funnel"] if x["name"] == row["name"])["parts"] == [3, 2, 2, 3, 1]
    assert d["charts"]["durations"] == [{"key": "d_review", "value": 0.5}, {"key": "d_counterparty", "value": 2.0},
                                        {"key": "d_approve", "value": 1.0}, {"key": "d_total", "value": 4.0}]
    assert next(x for x in d["charts"]["plan"] if x["name"] == row["name"])["parts"] == [0, 0, 1]
    assert next(x for x in d["charts"]["balance"] if x["name"] == row["name"])["parts"] == [200_000, 50_000]
    assert sum(x["value"] for x in d["charts"]["type"]) == 3 and d["charts"]["oked"] is None
    assert sum(x["value"] for x in d["charts"]["sign"]) == 3
    s = (await admin.get("/api/v1/stats/topics/ctr/drill", params={**p, "district_id": a})).json()
    assert s["rows"] == [{"user_id": u["legal"], "name": "Yurist", "role": "legal",
                          "values": {"created": 1, "review": 3, "review_ok": 2, "sent": 2, "signed": 2, "approved": 1, "returned": 1,
                                     "in_process": 1, "approve_days": 4.0}}]
    rec = (await admin.get("/api/v1/stats/topics/ctr/drill", params={**p, "district_id": a, "staff_id": u["legal"]})).json()
    assert {x["number"] for x in rec["rows"]} == {"SH-T/2", "SH-T/3", "SH-T/4", "DX-5"}  # yuborilgan — Didox ID bilan
    t2 = next(x for x in rec["rows"] if x["number"] == "SH-T/2")
    assert t2["stages"] == ["review", "review_ok", "sent", "signed", "approved"] and t2["days"] == 4.0
    # buxgalter va GPS xodimiga Shartnomalar ochiq emas
    acc = User(username="bux2", password_hash=hash_password(PASSWORD), full_name="B", role=Role.accountant)
    async with sessionmaker() as s:
        apply_template(acc)
        s.add(acc)
        await s.commit()
    assert (await (await client_factory("bux2")).get("/api/v1/stats/topics/ctr", params=p)).status_code == 403
    r = await admin.get("/api/v1/stats/topics/ctr/export", params=p)
    assert r.status_code == 200 and load_workbook(io.BytesIO(r.content))["Ko'rsatkichlar"]["A4"].value == "Tuzilgan shartnomalar"


async def test_contracts_registry_coverage(world, client_factory, sessionmaker):
    """Reestr qamrovi: faol subyektlar (faoliyatsiz — maxrajda emas) vs shartnomasi bor STIR; shartnomasizlar ro'yxati."""
    a = world["districts"]["a"]
    async with sessionmaker() as s:
        s.add_all([RegistryEntity(district_id=a, stir=world["customer"].stir, name="Namuna A", oked="47190", sector=4),
                   RegistryEntity(district_id=a, stir="300000077", name="Namuna B", oked="01110", sector=1, phone="901112233"),
                   RegistryEntity(district_id=a, stir="300000078", name="Namuna C", oked=None, sector=None),
                   RegistryEntity(district_id=a, stir="300000079", name="Namuna D", oked="47110", sector=4, status="idle")])
        await s.commit()
    legal, gps = await client_factory("legal"), await client_factory("gps")
    d = (await legal.get("/api/v1/stats/topics/ctr", params={"period": "month"})).json()
    o = d["charts"]["oked"]
    assert (o["total"], o["contracted"], o["idle"], o["pct"]) == (3, 1, 1, 33.3)
    assert o["sectors"] == [{"key": 1, "total": 1, "contracted": 0, "in_process": 0}, {"key": 4, "total": 1, "contracted": 1, "in_process": 0},
                            {"key": 0, "total": 1, "contracted": 0, "in_process": 0}]
    assert o["sections"] == [{"key": "?", "total": 1, "contracted": 0, "in_process": 0}, {"key": "A", "total": 1, "contracted": 0, "in_process": 0},
                             {"key": "G", "total": 1, "contracted": 1, "in_process": 0}]
    assert {x["key"]: x["value"] for x in d["kpis"]}["coverage"] == 33.3
    row = next(x for x in d["districts"] if x["district_id"] == a)
    assert (row["values"]["coverage"], row["values"]["uncovered"]) == (33.3, 2)
    assert next(x for x in d["districts"] if x["district_id"] == world["districts"]["b"])["values"]["coverage"] is None
    u = (await legal.get("/api/v1/stats/topics/ctr/uncovered")).json()
    assert u["total"] == 2 and {x["name"] for x in u["rows"]} == {"Namuna B", "Namuna C"}
    assert (await legal.get("/api/v1/stats/topics/ctr/uncovered", params={"sector": 1})).json()["rows"][0]["phone"] == "901112233"
    assert (await legal.get("/api/v1/stats/topics/ctr/uncovered", params={"sector": 0})).json()["total"] == 1
    assert (await legal.get("/api/v1/stats/topics/ctr/uncovered", params={"section": "G"})).json()["total"] == 0
    assert (await gps.get("/api/v1/stats/topics/ctr/uncovered")).status_code == 403


async def test_texnika_topic(world, client_factory, sessionmaker):
    """Texnika — agent Excel'i ko'rsatkichlari: v1 ikki kun ishladi (GPS bilan), v2 ishlamadi (2-kuni GPS yo'q)."""
    now = utcnow()
    today = st.local(now).date()
    a, v1, v2 = world["districts"]["a"], world["vehicles"]["v1"], world["vehicles"]["v2"]
    r1 = {"probeg": 100, "poligon": 4, "gaz": 1, "yoqilgi": 40, "umumiy": 36000, "turish": 3600, "motor": 30000, "harakat": 20000,
          "xolostoy": 10000, "toxtash_soni": 3, "toxtash_vaqt": 1800, "tezlik_soni": 2, "maxv": 72, "tezlik_oraliq": [1, 1, 0]}
    r2 = {"probeg": 50, "poligon": 1, "yoqilgi": 10, "umumiy": 7200, "maxv": 80, "tezlik_oraliq": [0, 0, 1]}
    d1, d2 = today - timedelta(days=2), today - timedelta(days=1)
    async with sessionmaker() as s:
        s.add_all([VehicleDay(district_id=a, day=d1, vehicle_id=v1, has_gps=True, went=True, report=json.dumps(r1), computed_at=now, final=True,
                              shift_start=now - timedelta(days=2, hours=9), shift_end=now - timedelta(days=2)),
                   VehicleDay(district_id=a, day=d1, vehicle_id=v2, has_gps=True, went=False, report="{}", computed_at=now, final=True),
                   VehicleDay(district_id=a, day=d2, vehicle_id=v1, has_gps=True, went=True, report=json.dumps(r2), computed_at=now, final=True),
                   VehicleDay(district_id=a, day=d2, vehicle_id=v2, has_gps=False, went=False, report="{}", computed_at=now, final=True),
                   WorkSchedule(day=d1, district_id=a, vehicle_id=v1, driver_id=world["users"]["driver"], service="individual")])
        await s.commit()
    admin, legal = await client_factory("admin"), await client_factory("legal")
    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    assert (await legal.get("/api/v1/stats/topics/tex", params=p)).status_code == 403
    d = (await admin.get("/api/v1/stats/topics/tex", params=p)).json()
    k = {x["key"]: x["value"] for x in d["kpis"]}
    assert (k["went_avg"], k["idle_avg"], k["days"], k["km"], k["poligon"], k["gaz"], k["fuel"]) == (1.0, 1.0, 2, 150, 5, 1, 50)
    assert (k["t_total"], k["t_stop"], k["t_motor"], k["trip_time"], k["trip_km"], k["trip_fuel"]) == (43200, 3600, 30000, 8640, 30.0, 10.0)
    assert (k["stop_n"], k["stop_t"], k["speed_n"], k["sp1"], k["sp2"], k["sp3"], k["stuck"], k["nogps"]) == (3, 1800, 2, 1, 1, 1, 1, 1)
    assert "maxv" not in k  # agent e2e3f9b'da «Энг катта тезлик» yo'q
    assert d["series"]["grain"] == "day" and sum(d["series"]["cur"]) == 2
    row = next(x for x in d["districts"] if x["district_id"] == a)
    assert row["values"]["poligon"] == 5 and row["trend"][-1] == 2
    assert d["charts"]["top"] == [{"key": "60 101 AB", "value": 5, "km": 150}]
    # tuman → mashinalar («Жами»)
    s = (await admin.get("/api/v1/stats/topics/tex/drill", params={**p, "district_id": a})).json()
    by = {x["name"]: x["values"] for x in s["rows"]}
    assert by["60 101 AB"]["days"] == 2 and by["60 101 AB"]["trip_km"] == 30.0 and by["60 102 AB"]["days"] == 0 and by["60 102 AB"]["stuck"] is None
    assert "60 102 AB" in by and list(by["60 101 AB"]) == ["days", "km", "poligon", "gaz", "t_total", "t_motor", "t_move", "t_idle", "fuel",
                                                           "trip_time", "trip_km", "trip_fuel", "stop_n", "stop_t", "speed_n", "sp1", "sp2", "sp3", "stuck"]
    # mashina → kunlar (kunlik varaq)
    r = (await admin.get("/api/v1/stats/topics/tex/drill", params={**p, "district_id": a, "staff_id": v1})).json()
    assert [x["day"] for x in r["rows"]] == [d2.isoformat(), d1.isoformat()]
    assert r["rows"][1]["driver"] == "Haydovchi A" and r["rows"][1]["poligon"] == 4 and r["rows"][1]["trip_km"] == 25.0
    r = (await admin.get("/api/v1/stats/topics/tex/drill", params={**p, "district_id": a, "staff_id": v2})).json()
    assert r["rows"][0]["has_gps"] is False and r["rows"][0]["stuck"] == {"since": None, "days": None} and r["rows"][0]["km"] is None
    assert (await admin.get("/api/v1/stats/topics/tex/drill", params={**p, "district_id": world["districts"]["b"],
                                                                       "staff_id": v1})).status_code == 404
    x = await admin.get("/api/v1/stats/topics/tex/export", params=p)
    assert x.status_code == 200 and load_workbook(io.BytesIO(x.content))["Ko'rsatkichlar"]["A4"].value == "Ишлаган техника (кунига ўртача)"


async def test_regions_level(world, client_factory, sessionmaker):
    """Viloyat qatori — o'z tumanlari ma'lumotidan qayta hisoblanadi: Andijon = Asaka (3 murojaat, 1 takroriy) + yangi tuman (1 murojaat)."""
    today, _ = await _setup(world, sessionmaker)
    a = world["districts"]["a"]
    async with sessionmaker() as s:
        da = await s.get(District, a)
        dc = District(name="Baliqchi tumani", region_id=da.region_id)
        s.add(dc)
        await s.flush()
        src = await s.get(Request, world["requests"][0])
        s.add(Request(district_id=dc.id, customer_id=src.customer_id, source=src.source, status=RequestStatus.new, created_at=utcnow() - timedelta(days=1)))
        await s.commit()
        c, ra = dc.id, da.region_id
    admin = await client_factory("admin")
    _, mgr = await _manager_a(world, client_factory, admin, ["stats.view"])
    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    d = (await admin.get("/api/v1/stats/topics/req", params=p)).json()
    assert [r["name"] for r in d["regions"]] == ["Andijon viloyati", "Surxondaryo viloyati"]
    an = d["regions"][0]
    assert an["region_id"] == ra and an["districts"] == 2 and "parts" not in an
    assert (an["values"]["received"], an["values"]["repeat"], an["trend"][-1]) == (4, 25.0, 4)
    assert {r["district_id"]: r["region_id"] for r in d["districts"]}[c] == ra
    for key in ("pay", "ctr", "tex"):
        x = (await admin.get(f"/api/v1/stats/topics/{key}", params=p)).json()
        assert len(x["regions"]) == 2 and set(x["regions"][0]["values"]) == set(x["districts"][0]["values"])
    m = (await mgr.get("/api/v1/stats/topics/req", params=p)).json()  # manager — faqat o'z viloyati / tumani
    assert [(r["name"], r["districts"]) for r in m["regions"]] == [("Andijon viloyati", 1)]
    x = await admin.get("/api/v1/stats/topics/req/export", params=p)
    wb = load_workbook(io.BytesIO(x.content))
    assert wb["Viloyatlar"]["A2"].value == "Andijon viloyati" and wb["Viloyatlar"]["B2"].value == 2 and wb["Tumanlar"]["A1"].value == "Viloyat"


async def test_contracts_live_feed_and_in_process(world, client_factory, sessionmaker):
    """B3: shartnoma tarixiga yangi hodisa — o'sha tuman `stats:changed`; jarayondagi shartnoma qamrovga kirmaydi, alohida ko'rinadi."""
    from app.services.stats_live import Feed
    a = world["districts"]["a"]
    feed = Feed()
    async with sessionmaker() as s:
        assert await feed.changes(s) == set()  # boshlang'ich nuqta
        ct = (await s.execute(select(Contract).where(Contract.customer_id == world["customer"].id))).scalar_one()
        s.add(ContractEvent(contract_id=ct.id, action="review"))
        await s.commit()
        assert await feed.changes(s) == {a}
        assert await feed.changes(s) == set()
        await s.execute(update(Contract).where(Contract.id == ct.id).values(status="sent"))
        s.add(RegistryEntity(district_id=a, stir=world["customer"].stir, name="Namuna A", oked="47190", sector=4))
        await s.commit()
    legal = await client_factory("legal")
    o = (await legal.get("/api/v1/stats/topics/ctr", params={"period": "month"})).json()["charts"]["oked"]
    assert (o["total"], o["contracted"], o["in_process"]) == (1, 0, 1)
    u = (await legal.get("/api/v1/stats/topics/ctr/uncovered")).json()
    assert u["total"] == 1 and u["rows"][0]["in_process"] is True


async def test_oked_district_table(world, client_factory, sessionmaker):
    """B4: Tuman × OKED bo'limi — katak [reestrda, imzolangan, jarayonda]; viloyat va jami qatorlari; viloyat bo'yicha shartnomasizlar; Excel."""
    from app.models import District
    a, b = world["districts"]["a"], world["districts"]["b"]
    async with sessionmaker() as s:
        s.add_all([RegistryEntity(district_id=a, stir=world["customer"].stir, name="Namuna A", oked="47190", sector=4),
                   RegistryEntity(district_id=a, stir="300000077", name="Namuna B", oked="47110", sector=4),
                   RegistryEntity(district_id=a, stir="300000078", name="Namuna C", oked="01110", sector=1),
                   RegistryEntity(district_id=a, stir="300000079", name="Namuna D", oked=None, sector=None, status="idle")])
        ra = (await s.get(District, a)).region_id
        await s.commit()
    admin = await client_factory("admin")
    p = {"period": "month"}
    t = (await admin.get("/api/v1/stats/topics/ctr", params=p)).json()["oked_table"]
    assert t["cols"][0] == "A" and t["cols"][-2:] == ["U", "?"]
    da = next(x for x in t["districts"] if x["id"] == a)
    assert da["has_reg"] and da["cells"] == {"G": [2, 1, 0], "A": [1, 0, 0], "total": [3, 1, 0]}
    assert next(x for x in t["districts"] if x["id"] == b)["has_reg"] is False
    assert next(x for x in t["regions"] if x["id"] == ra)["cells"]["total"] == [3, 1, 0]
    assert t["total"]["cells"]["G"] == [2, 1, 0]
    u = (await admin.get("/api/v1/stats/topics/ctr/uncovered", params={"region_id": ra, "section": "G"})).json()
    assert [x["name"] for x in u["rows"]] == ["Namuna B"]
    assert (await admin.get("/api/v1/stats/topics/ctr/uncovered", params={"region_id": ra + 999})).json()["total"] == 0
    r = await admin.get("/api/v1/stats/topics/ctr/export", params=p)
    ws = load_workbook(io.BytesIO(r.content))["OKED"]
    assert ws["C1"].value == "A" and ws["D2"].value == "Imzolangan"
    rows = {(x[0].value, x[1].value or ""): x for x in ws.iter_rows(min_row=3)}
    g = 2 + 6 * 4  # G — 7-bo'lim: reestrda / imzolangan / % / jarayonda
    assert [c.value for c in rows[("Jami", "")][g:g + 4]] == [2, 1, 50.0, 0]


async def test_island_order_per_user(world, client_factory):
    """S7: orolcha tartibi — har foydalanuvchiga o'zi uchun, noma'lum / begona mavzu rad etiladi, yangi mavzular oxirida."""
    admin, legal = await client_factory("admin"), await client_factory("legal")
    r = await admin.put("/api/v1/stats/topics/order", json={"kind": "topics", "keys": ["tex", "cov", "ctr"]})
    assert r.status_code == 200, r.text
    keys = [t["key"] for t in r.json()["topics"]]
    assert keys[:3] == ["tex", "cov", "ctr"] and sorted(keys) == sorted(st.TOPICS)
    assert [t["key"] for t in (await admin.get("/api/v1/stats/topics")).json()["topics"]] == keys
    # boshqa foydalanuvchiga ta'sir qilmaydi; begona mavzu — 422
    assert [t["key"] for t in (await legal.get("/api/v1/stats/topics")).json()["topics"]] == ["ctr", "req"]
    assert (await legal.put("/api/v1/stats/topics/order", json={"kind": "topics", "keys": ["pay"]})).status_code == 422
    assert (await legal.put("/api/v1/stats/topics/order", json={"kind": "topics", "keys": ["req", "req"]})).status_code == 422
    r = await legal.put("/api/v1/stats/topics/order", json={"kind": "topics", "keys": ["req", "ctr"]})
    assert [t["key"] for t in r.json()["topics"]] == ["req", "ctr"]
    assert st._ordered(["a", "b", "c"], ["c", "x", "a"]) == ["c", "a", "b"]
