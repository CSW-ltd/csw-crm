"""Statistika S5 «Xodimlar bo'yicha ko'rish»: Dispatch (GPS), Legal, Call-center, Buxgalter, Umumiy — Tuman → Xodim → Yozuv. Sun'iy ma'lumot."""
from datetime import timedelta

from sqlalchemy import select, update

from app.db.base import utcnow
from app.models import Contract, ContractEvent, GpsAlert, OrderForm, RequestEvent, WorkSchedule
from app.models.enums import RequestStatus
from app.services import stats_topics as st
from tests.test_stats_topics import _setup


async def _data(world, sessionmaker):
    today, acc = await _setup(world, sessionmaker)  # 3 murojaat (operator: 2), buxgalter to'lovlari (600 000 import, 100 000 bekor)
    now = utcnow()
    u, a = world["users"], world["districts"]["a"]
    r1 = world["requests"][0]
    async with sessionmaker() as s:
        ct = (await s.execute(select(Contract).where(Contract.customer_id == world["customer"].id))).scalar_one()
        await s.execute(update(Contract).where(Contract.id == ct.id).values(created_by_id=u["legal"], platform_id="PID-9",
                                                                              signed_at=now - timedelta(days=3)))
        s.add_all([RequestEvent(request_id=r1, status=RequestStatus.assigned, actor_id=u["gps"], created_at=now - timedelta(days=2) + timedelta(hours=1)),
                   OrderForm(request_id=r1, number="V-1", printed_at=now - timedelta(days=1), printed_by_id=u["gps"]),
                   GpsAlert(district_id=a, day=today, kind="no_gps", key="t1", started_at=now, acked_by=u["gps"], acked_at=now),
                   WorkSchedule(day=today, district_id=a, vehicle_id=world["vehicles"]["v1"], created_by_id=u["gps"]),
                   WorkSchedule(day=today, district_id=a, vehicle_id=world["vehicles"]["v2"], created_by_id=u["gps"]),  # bir kun
                   ContractEvent(contract_id=ct.id, actor_id=u["legal"], action="created", created_at=now - timedelta(days=4)),
                   ContractEvent(contract_id=ct.id, actor_id=acc, action="approved", created_at=now - timedelta(days=1))])
        # B2: tekshiruv → oldindan qaytarildi → qayta tekshiruv → ruxsat (0.5 soat) → Didox → imzolandi (avtomatik)
        d4 = now - timedelta(days=4)
        ev = lambda who, a, h: ContractEvent(contract_id=ct.id, actor_id=who, action=a, created_at=d4 + timedelta(hours=h))  # noqa: E731
        s.add_all([ev(u["legal"], "review", 1), ev(acc, "returned", 2), ev(u["legal"], "review", 2.5), ev(acc, "review_ok", 3),
                   ev(u["legal"], "sent", 12), ev(None, "didox_signed", 24)])
        await s.commit()
    return today, acc


async def test_role_views(world, client_factory, sessionmaker):
    today, acc = await _data(world, sessionmaker)
    admin, legal = await client_factory("admin"), await client_factory("legal")
    u, a = world["users"], world["districts"]["a"]
    p = {"period": "range", "from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}
    assert [(x["key"], x["ready"]) for x in (await admin.get("/api/v1/stats/topics")).json()["roles"]][-2:] == [("r_billing", False), ("r_hr", False)]
    assert [x["key"] for x in (await legal.get("/api/v1/stats/topics")).json()["roles"]] == ["r_legal"]
    assert (await legal.get("/api/v1/stats/topics/r_gps", params=p)).status_code == 403
    assert (await admin.get("/api/v1/stats/topics/r_hr", params=p)).json()["error"]["code"] == "topic_not_ready"

    k = lambda d: {x["key"]: x["value"] for x in d["kpis"]}  # noqa: E731
    g = (await admin.get("/api/v1/stats/topics/r_gps", params=p)).json()
    assert k(g) == {"g_assigned": 1, "g_printed": 1, "g_closed72": 100.0, "g_acked": 1, "g_sched_days": 1, "g_loc": 0}
    assert g["cols"][0] == "g_assigned" and sum(g["series"]["cur"]) == 1
    lg = (await admin.get("/api/v1/stats/topics/r_legal", params=p)).json()
    assert k(lg) == {"l_created": 1, "l_review": 2, "l_sent": 1, "l_approved": 1, "l_returned": 1, "l_paper": 0, "l_days": 3.0, "l_deleted": 0}
    o = (await admin.get("/api/v1/stats/topics/r_operator", params=p)).json()
    assert k(o) == {"o_received": 2, "o_repeat": 0, "o_overdue": 0, "o_done": 1, "o_new_company": 0}
    ac = (await admin.get("/api/v1/stats/topics/r_accountant", params=p)).json()
    assert k(ac) == {"a_payments": 1, "a_imported": 1, "a_sum": 600000.0, "a_review_ok": 1, "a_review_ret": 1, "a_review_hours": 0.5,
                     "a_approved": 1, "a_pid": 1, "a_returned": 0}
    al = k((await admin.get("/api/v1/stats/topics/r_all", params=p)).json())
    assert (al["g_assigned"], al["l_created"], al["o_received"], al["a_payments"]) == (1, 1, 2, 1) and al["staff"] >= 3 and al["logged"] > 0
    assert k((await legal.get("/api/v1/stats/topics/r_legal", params=p)).json())["l_created"] == 1

    # Tuman → xodimlar (shu roldagilar) → yozuvlar
    s = (await admin.get("/api/v1/stats/topics/r_gps/drill", params={**p, "district_id": a})).json()
    assert [(x["user_id"], x["values"]["g_assigned"], x["values"]["g_closed72"]) for x in s["rows"]] == [(u["gps"], 1, 100.0)]
    r = (await admin.get("/api/v1/stats/topics/r_gps/drill", params={**p, "district_id": a, "staff_id": u["gps"]})).json()
    assert sorted(x["m"] for x in r["rows"]) == ["g_acked", "g_assigned", "g_closed72", "g_printed", "g_sched_days"]
    assert next(x for x in r["rows"] if x["m"] == "g_printed")["ref"] == "V-1"
    s = (await admin.get("/api/v1/stats/topics/r_all/drill", params={**p, "district_id": a})).json()
    roles = {x["role"] for x in s["rows"]}
    assert {"gps", "legal", "operator", "accountant"} <= roles and "admin" not in roles
    r = (await admin.get("/api/v1/stats/topics/r_accountant/drill", params={**p, "district_id": a, "staff_id": acc})).json()
    assert sorted(x["m"] for x in r["rows"]) == ["a_approved", "a_imported", "a_payments", "a_pid", "a_review_ok", "a_review_ret"]
    x = await admin.get("/api/v1/stats/topics/r_gps/export", params=p)
    assert x.status_code == 200
    assert st.TOPICS == ("cov", "pay", "ctr", "tex", "wrk", "ident", "req")
