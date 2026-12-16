"""Texnika KPI'lari (kun / «Жами»), poligon qatnovlari va tezlik buzilishlari vaqti — faqat sun'iy ma'lumot."""
import json
from datetime import date, datetime, timedelta, timezone

from app.gps.texnika import bands_from_track, speed_events
from app.services.gps.tex_kpi import trips_of


def test_speed_events_match_bands():
    # (t, lon, lat, km/soat): 3 ta buzilish — 70 (65–75), 88 (76–90), 95 (91+); 120 s dan uzun uzilish — yangi buzilish
    msgs = [(0, 0, 0, 40), (10, 0, 0, 70), (20, 0, 0, 68), (30, 0, 0, 50), (40, 0, 0, 80), (50, 69.5, 41.25, 88), (400, 0, 0, 95), (410, 0, 0, 30)]
    ev = speed_events(msgs, 0, 1000)
    assert ev == [[10, 70, 10, 0, 0], [40, 88, 50, 41.25, 69.5], [400, 95, 400, 0, 0]]  # nuqta — eng katta tezlik joyi
    assert bands_from_track(msgs, 0, 1000) == [1, 1, 1]


def test_trips_of_segments():
    segs = [[0, 100, "in"], [100, 200, "out"], [200, 300, "pol"], [300, 350, "no"], [350, 400, "pol"],  # uzilish — bitta qatnov
            [400, 500, "out"], [500, 600, "in"], [600, 700, "out"], [700, 800, "pol"]]
    assert trips_of(segs) == [[100, 200, 400, 150], [600, 700, 800, 100]]  # uzilish (50 s) poligonda vaqtiga kirmaydi
    assert trips_of([[0, 50, "out"], [50, 90, "pol"]]) == [[50, 50, 90, 40]]  # mahallasiz — poligon boshidan
    assert trips_of([[10, 50, "out"], [50, 90, "pol"]], 10) == [[10, 50, 90, 40]]  # smena boshidan


async def test_tex_kpi_day_and_period(world, client_factory, sessionmaker):
    from app.models import CoverageDay, CoverageVehicle, Mahalla, User, Vehicle, VehicleDay, VehicleTrack, WorkSchedule, WorkScheduleMahalla
    from app.db.base import utcnow
    a, b, v1, v2 = world["districts"]["a"], world["districts"]["b"], world["vehicles"]["v1"], world["vehicles"]["v2"]
    now = utcnow()
    day = date(2026, 11, 10)
    d0 = int(datetime(2026, 11, 10, 3, 0, tzinfo=timezone.utc).timestamp())  # 08:00 Toshkent
    rep = {"probeg": 120.5, "poligon": 2, "tezlik_soni": 2, "tezlik_oraliq": [1, 0, 1], "tezlik_list": [[d0 + 600, 70], [d0 + 3600, 96]]}
    async with sessionmaker() as s:
        m = Mahalla(name="Test MFY-1", name_key="testmfy1", district_id=a)
        s.add(m)
        await s.flush()
        drv = await s.get(User, world["users"]["driver"])
        drv.phone = "+998900000001"
        (await s.get(User, world["users"]["gps"])).phone = "+998900000002"
        s.add(Vehicle(plate="60 103 AB", district_id=a, no_gps=True))
        s.add_all([
            WorkSchedule(district_id=a, day=day, vehicle_id=v1, driver_id=drv.id, service="individual",
                         mahalla_rows=[WorkScheduleMahalla(mahalla_id=m.id)]),
            VehicleDay(district_id=a, day=day, vehicle_id=v1, has_gps=True, went=True, report=json.dumps(rep), computed_at=now, final=True),
            VehicleDay(district_id=a, day=day, vehicle_id=v2, has_gps=True, went=False, report="{}", computed_at=now, final=True),
            CoverageDay(district_id=a, day=day, mahalla_id=m.id, total=10, n_ok=7, sticks="{}", computed_at=now, final=True),
            CoverageVehicle(district_id=a, day=day, vehicle_id=v1, has_gps=True, computed_at=now,
                            segments=json.dumps([[d0, d0 + 600, "in"], [d0 + 600, d0 + 1200, "out"], [d0 + 1200, d0 + 1800, "pol"],
                                                 [d0 + 1800, d0 + 2400, "in"], [d0 + 2400, d0 + 3000, "pol"]])),
        ])
        for k in range(0, 3000, 300):
            s.add(VehicleTrack(vehicle_id=v1, at=datetime.fromtimestamp(d0 + k, timezone.utc).replace(tzinfo=None), lat=41.0 + k / 1e5, lng=69.0))
        await s.commit()
    gps, legal = await client_factory("gps"), await client_factory("legal")
    x = (await gps.get(f"/api/v1/gps/book/{a}/tex/kpi", params={"day": day.isoformat()})).json()
    assert x["mode"] == "day" and x["fleet"] == 3 and x["nogps"] == 1
    w = {r["plate"]: r for r in x["went"]}
    assert set(w) == {"60 101 AB"} and w["60 101 AB"]["driver"] == {"name": "Haydovchi A", "phone": "+998900000001"}
    assert w["60 101 AB"]["km"] == 120.5 and w["60 101 AB"]["mahallas"] == [{"name": "Test MFY-1", "pct": 70.0}]
    assert {r["plate"] for r in x["not_went"]} == {"60 102 AB", "60 103 AB"}
    assert x["km_total"] == 120.5 and x["poligon"] == [{"vehicle_id": v1, "plate": "60 101 AB", "model": None, "n": 2}]
    sp = x["speed"]
    assert sp["bands"] == [1, 0, 1] and not sp["no_times"]
    assert [(e["t"], e["v"], e["band"]) for e in sp["events"]] == [("08:10", 70, 0), ("09:00", 96, 2)]
    assert sp["events"][0]["driver"]["phone"] == "+998900000001"
    assert x["dispatchers"] == [{"name": "GPS", "phone": "+998900000002"}]
    # poligon qatnovlari — 2 ta, jonli iz nuqtalari bilan
    p = (await gps.get(f"/api/v1/gps/book/{a}/tex/{v1}/poligon", params={"day": day.isoformat()})).json()
    assert p["report_n"] == 2 and [(t["n"], t["from"], t["to"]) for t in p["trips"]] == [(1, "08:10", "08:30"), (2, "08:40", "08:50")]
    assert all(t["points"] for t in p["trips"])
    # «Жами» — davr
    y = (await gps.get(f"/api/v1/gps/book/{a}/tex/kpi", params={"period": "range", "from": "2026-11-01", "to": "2026-11-30"})).json()
    assert y["mode"] == "period" and y["went"][0]["days"] == 1 and y["went_avg"] == 1.0
    assert y["speed"]["events"][0]["t"] == "10.11 08:10" and y["poligon_total"] == 2 and y["long_idle_on"] == day.isoformat()
    # ruxsat
    assert (await gps.get(f"/api/v1/gps/book/{b}/tex/kpi", params={"day": day.isoformat()})).status_code == 403
    assert (await legal.get(f"/api/v1/gps/book/{a}/tex/kpi", params={"day": day.isoformat()})).status_code == 403
    assert (await gps.get(f"/api/v1/gps/book/{a}/tex/{world['vehicles']['vb']}/poligon", params={"day": day.isoformat()})).status_code == 404
