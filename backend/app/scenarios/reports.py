"""Ssenariy `reports` (G3, 2026-12-23): «Hisobotlar» — ochiq shablonlar, bitta tayyor so'rov va SmartGPS bilan farq.

gps-mock tumanida uchta shablon ochiladi (admin o'zi belgilagan bo'lsa — tegilmaydi, `--reset` — qayta), navbatga bitta so'rov qo'yiladi
(worker bajaradi). `trails` ssenariysining TEST TREK 1–3 mashinalariga Texnika km'i yoziladi, shunda farq ko'rinadi — faqat Texnika
allaqachon hisoblangan kunlarga: hisoblanmagan kunga yozilsa, worker o'sha kunni to'ldirilgan deb o'tkazib yuborar edi. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db.base import utcnow
from app.gps import objects, texnika
from app.models import GpsReport, User, Vehicle, VehicleDay, VehicleLink, VehicleTrailDay
from app.scenarios.trails import PLATES
from app.scenarios.zone_pick import _mock_source

TITLE = "Hisobotlar: shablonlar, tayyor so'rov, SmartGPS bilan farq"
TPLS = ["[TEST] Reyslar hisoboti", "Test motochas hisoboti", "Test МСП tashrif"]


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import reports_own
    src = await _mock_source(db)
    if src is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    st, out = objects.settings_of(src), []
    if TPLS[0] not in (st.get("seen_templates") or []) or "unit_groups" not in st:  # worker yangi versiyada hali sinxronlamagan
        from app.gps.sync import sync_source
        await sync_source(db, src, transport=transport)
        await db.refresh(src)
        st = objects.settings_of(src)
    seen = set(st.get("seen_templates") or [])
    names = [n for n in TPLS if n in seen]
    if len(names) < len(TPLS):
        out.append(f"  ! gps-mock'da shablonlar {len(names)}/{len(TPLS)} — gps-mock yangilanganmi?")
    if names and (reset or st.get("report_templates") is None):
        src.settings = json.dumps(st | {"report_templates": names}, ensure_ascii=False)
        out.append("  ochiq shablonlar: " + ", ".join(f"«{n}»" for n in names))
    today = datetime.now(texnika.TZ).date()
    vid = (await db.execute(select(VehicleLink.vehicle_id).join(Vehicle, Vehicle.id == VehicleLink.vehicle_id).where(
        VehicleLink.source_id == src.id, VehicleLink.has_gps.is_(True), Vehicle.district_id == src.district_id).order_by(VehicleLink.vehicle_id).limit(1))).scalar()
    have = (await db.execute(select(GpsReport.id).where(GpsReport.district_id == src.district_id).limit(1))).first()
    if names and names[0] == TPLS[0] and vid and have is None:
        by = (await db.execute(select(User.id).where(User.username == "csw.gps"))).scalar()
        plate = (await db.get(Vehicle, vid)).plate
        t1 = texnika.day_start(today)
        db.add(GpsReport(district_id=src.district_id, template=TPLS[0], target=json.dumps({"vehicles": [vid]}), title=plate, t_from=t1 - 3 * 86400, t_to=t1,
                         status="queued", total=1, requested_by_id=by, created_at=utcnow()))
        out.append(f"  navbatga qo'yildi: «{TPLS[0]}» · {plate} — worker bir daqiqada bajaradi")
    n = 0
    vs = {v.plate: v for v in (await db.execute(select(Vehicle).where(Vehicle.plate.in_(PLATES)))).scalars()}
    ids = [v.id for v in vs.values()]
    for i in (1, 2, 3):
        day = today - timedelta(days=i)
        if (await db.execute(select(VehicleDay.id).where(VehicleDay.day == day, VehicleDay.district_id == src.district_id, VehicleDay.vehicle_id.not_in(ids)).limit(1))).first() is None:
            continue
        for v in vs.values():
            tr = await db.get(VehicleTrailDay, (v.id, day))
            row = (await db.execute(select(VehicleDay).where(VehicleDay.day == day, VehicleDay.vehicle_id == v.id))).scalar_one_or_none()
            if tr is None or not tr.data or (row is not None and not reset and "probeg" in (row.report or "")):
                continue
            t0 = texnika.day_start(day)
            shift = (t0 + 7 * 3600, t0 + 18 * 3600)
            _, own = reports_own._day("trips", texnika.unpack_track(tr.data), None, 65, 600, shift)
            if row is None:
                row = VehicleDay(district_id=src.district_id, day=day, vehicle_id=v.id)
                db.add(row)
            row.shift_start, row.shift_end = (datetime.fromtimestamp(x, timezone.utc).replace(tzinfo=None) for x in shift)
            row.went, row.has_gps, row.final, row.computed_at = True, False, True, utcnow()
            row.report = json.dumps({"probeg": round(own[0] * 0.985, 2), "tezlik_soni": own[1]})
            n += 1
    await db.commit()
    out.append(f"  TEST TREK 1–3: {n} mashina-kunga Texnika km'i yozildi (farq ~1,5%)" if n else "  TEST TREK km'i: yangi yozuv yo'q (borlari o'zgarmadi yoki Texnika bu kunlarni hali hisoblamagan)")
    return [*out, "  ko'rish: dispatch › «Hisobotlar»"]
