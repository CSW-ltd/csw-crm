"""Statistika S4: «Ishchilar» (tizimdagi kunlar, smenalar — kech, amallar) va «Abonentlar identifikatsiyasi»
(joylashuv tasdig'i, Platforma ID). Faqat sun'iy ma'lumot."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.db.base import utcnow
from app.models import Contract, ContractEvent, Customer, RequestEvent, Shift, SituationEvent, UserLogin
from app.models.enums import ContractType, LocationStatus, RequestStatus, SituationLevel
from app.services import stats_topics as st

TZ = timezone(timedelta(hours=5))


def _at(day, h, m=0):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=TZ).astimezone(timezone.utc).replace(tzinfo=None)


async def test_logins_recorded(world, client_factory, sessionmaker):
    gps = await client_factory("gps")
    uid = world["users"]["gps"]
    async with sessionmaker() as s:
        row = (await s.execute(select(UserLogin).where(UserLogin.user_id == uid))).scalar_one()
    assert row.logins == 1 and row.day == st.local(utcnow()).date()
    assert (await gps.post("/api/v1/auth/refresh")).status_code == 200
    async with sessionmaker() as s:
        row2 = (await s.execute(select(UserLogin).where(UserLogin.user_id == uid))).scalar_one()
    assert row2.logins == 1 and row2.last_at >= row.last_at  # sessiya yangilanishi — kun belgilanadi, login soni o'zgarmaydi


async def test_workers_topic(world, client_factory, sessionmaker):
    admin, legal = await client_factory("admin"), await client_factory("legal")
    await client_factory("gps")  # GPS xodimi bugun kirdi
    u, a = world["users"], world["districts"]["a"]
    today = st.local(utcnow()).date()
    async with sessionmaker() as s:
        ctid = (await s.execute(select(Contract.id).where(Contract.customer_id == world["customer"].id))).scalar()
        s.add_all([Shift(driver_id=u["driver"], vehicle_id=world["vehicles"]["v1"], district_id=a, opened_by_id=u["gps"], started_at=_at(today, 7, 10)),
                   Shift(driver_id=u["driver"], vehicle_id=world["vehicles"]["v1"], district_id=a, opened_by_id=u["gps"],
                         started_at=_at(today - timedelta(days=1), 9, 0)),  # 07:00 + 30 daqiqadan keyin — kech
                   ContractEvent(contract_id=ctid, actor_id=u["legal"], action="approved"),
                   RequestEvent(request_id=world["requests"][0], status=RequestStatus.done, actor_id=u["driver"]),
                   SituationEvent(level=SituationLevel.info, kind="location_changed", message="test", district_id=a, actor_id=u["gps"])])
        await s.commit()
    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    assert (await legal.get("/api/v1/stats/topics/wrk", params=p)).status_code == 403
    d = (await admin.get("/api/v1/stats/topics/wrk", params={**p, "district_id": a})).json()
    k = {x["key"]: x["value"] for x in d["kpis"]}
    assert (k["shifts"], k["late"], k["actions"]) == (2, 1, 3) and k["staff"] >= 3 and k["logged"] > 0
    assert sum(d["series"]["cur"]) >= 1 and d["roles"][-1] == "driver" and d["charts"]["roles"][0]["parts"][-1] == 2
    row = d["districts"][0]
    assert row["values"]["actions"] == 3 and row["trend"][-1] == 3
    s = (await admin.get("/api/v1/stats/topics/wrk/drill", params={**p, "district_id": a})).json()
    by = {x["user_id"]: x for x in s["rows"]}
    assert by[u["driver"]]["values"] == {"days": 0, "actions": 1, "shifts": 2, "late": 1} and by[u["driver"]]["last"] is None
    assert by[u["gps"]]["values"]["days"] == 1 and by[u["gps"]]["last"] and by[u["gps"]]["role"] == "gps"
    r = (await admin.get("/api/v1/stats/topics/wrk/drill", params={**p, "district_id": a, "staff_id": u["driver"]})).json()
    assert sorted((x["src"], x["action"]) for x in r["rows"]) == [("request", "done"), ("shift", "late"), ("shift", "started")]


async def test_ident_topic(world, client_factory, sessionmaker):
    admin, acc_forbidden = await client_factory("admin"), await client_factory("legal")
    u, a = world["users"], world["districts"]["a"]
    now = utcnow()
    today = st.local(now).date()
    c1 = world["customer"].id
    async with sessionmaker() as s:
        await s.execute(update(Customer).where(Customer.id == c1).values(location_confirmed_by_id=u["gps"], location_confirmed_at=now))
        c2 = Customer(fixed_no="A-0102", stir="300000002", name="Test korxona 2", name_key="test korxona 2", district_id=a, location_status=LocationStatus.pending)
        c3 = Customer(fixed_no="A-0103", stir="300000003", name="Test korxona 3", name_key="test korxona 3", district_id=a)
        s.add_all([c2, c3])
        await s.flush()
        s.add_all([Contract(customer_id=c2.id, number="SH-T/2", type=ContractType.monthly, status="signed", platform_id="PID-1",
                            created_by_id=u["legal"], valid_from=today, valid_to=today + timedelta(days=365)),
                   Contract(customer_id=c3.id, number=None, type=ContractType.monthly, status="draft",
                            valid_from=today, valid_to=today + timedelta(days=365)),  # loyiha — abonent emas
                   SituationEvent(level=SituationLevel.info, kind="location_changed", message="test", district_id=a, actor_id=u["gps"],
                                  ref_type="customer", ref_id=c1)])
        await s.commit()
    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    assert (await acc_forbidden.get("/api/v1/stats/topics/ident", params=p)).status_code == 403  # legal — ctr, req
    d = (await admin.get("/api/v1/stats/topics/ident", params={**p, "district_id": a})).json()
    k = {x["key"]: x["value"] for x in d["kpis"]}
    assert (k["abon"], k["loc_pct"], k["loc_pending"], k["loc_none"], k["loc_confirmed"], k["loc_changed"]) == (2, 50.0, 1, 0, 1, 1)
    assert (k["pid_pct"], k["pid_missing"]) == (50.0, 1)
    assert d["charts"]["loc"][0]["parts"] == [1, 1, 0] and d["charts"]["pid"][0]["parts"] == [1, 1]
    assert sum(d["series"]["cur"]) == 1
    s = (await admin.get("/api/v1/stats/topics/ident/drill", params={**p, "district_id": a})).json()
    by = {x["user_id"]: x["values"] for x in s["rows"]}
    assert by[u["gps"]] == {"confirmed": 1, "changed": 1, "pid": 0} and by[u["legal"]] == {"confirmed": 0, "changed": 0, "pid": 1}
    r = (await admin.get("/api/v1/stats/topics/ident/drill", params={**p, "district_id": a, "staff_id": u["gps"]})).json()
    assert sorted(x["as"] for x in r["rows"]) == ["changed", "confirmed"] and r["rows"][0]["number"] == "SH-2026/0001"
    r = (await admin.get("/api/v1/stats/topics/ident/drill", params={**p, "district_id": a, "staff_id": u["legal"]})).json()
    assert [(x["as"], x["platform_id"], x["loc"]) for x in r["rows"]] == [("pid", "PID-1", "pending")]
    x = await admin.get("/api/v1/stats/topics/ident/export", params=p)
    assert x.status_code == 200
