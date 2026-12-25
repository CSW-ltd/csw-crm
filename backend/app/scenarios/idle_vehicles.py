"""Ssenariy `idle_vehicles` (T1, 2026-12-25): to'xtab qolgan texnika va ko'chirilgan mashina.

gps-mock tumanida TEST TURIB 1–3 (GPS obyektisiz, worker ularni «yurmagan» deb yozadi): 1 — 400 kundan beri, signali 380 kun yo'q, joyi va
firmasi bor; 2 — tarix boshidan beri («≥ 900»); 3 — sanasi noma'lum (rahbar kiritadi). TEST TURIB 4 — ikkinchi tumanga (two_districts) bugun
ko'chirilgan, eski tumanda shu oyda bitta ish kuni bor (faqat Texnika allaqachon hisoblangan kunga yoziladi). TEST TURIB 5 —
GPS o'rnatilmagan (SmartGPS'da yo'q), joyi yozilgan, sanasi noma'lum. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import func, select

from app.db.base import utcnow
from app.models import GpsSource, Vehicle, VehicleDay, VehicleFirm, VehicleIdle, VehiclePosition, VehicleTransfer
from app.scenarios.two_districts import ACCOUNT
from app.scenarios.zone_pick import _center, _mock_source
from app.services import schedule

TITLE = "To'xtab qolgan texnika: necha kun, joyi, firmasi, ko'chirilgan"
PLATES = [f"TEST TURIB {i}" for i in (1, 2, 3, 4, 5)]


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    src = await _mock_source(db)
    if src is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    did, today, out = src.district_id, schedule.today(), []
    vs = {v.plate: v for v in (await db.execute(select(Vehicle).where(Vehicle.plate.in_(PLATES)))).scalars()}
    if len(vs) == len(PLATES) and not reset:
        return ["  allaqachon bor — tegilmadi"]
    for p in PLATES:
        if p not in vs:
            vs[p] = Vehicle(plate=p, model="Sinov", district_id=did, is_active=True)
            db.add(vs[p])
    firm = (await db.execute(select(VehicleFirm).where(VehicleFirm.stir == "300999001"))).scalar_one_or_none()
    if firm is None:
        firm = VehicleFirm(name="[TEST] Turib qolgan texnika MChJ", stir="300999001")
        db.add(firm)
    await db.flush()
    v1, v2, v3, v4, v5 = (vs[p] for p in PLATES)
    v1.firm_id = v5.firm_id = firm.id
    v5.no_gps = v5.is_active = True
    for v, last, since in ((v1, today - timedelta(days=400), None), (v2, None, today - timedelta(days=899)), (v3, None, None), (v5, None, None)):
        rec = await db.get(VehicleIdle, v.id)
        if rec is None:
            rec = VehicleIdle(vehicle_id=v.id)
            db.add(rec)
        rec.last_move, rec.min_since, rec.checked = last, since, True
        rec.manual_date = rec.manual_set = None
        rec.manual_place = "[TEST] Tuman garaji" if v is v5 else None
    lat, lng = _center()
    for v, dy, ago in ((v1, 0.004, 380), (v2, -0.004, 0)):
        pos = await db.get(VehiclePosition, v.id)
        if pos is None:
            pos = VehiclePosition(vehicle_id=v.id, lat=0, lng=0, at=utcnow())
            db.add(pos)
        pos.lat, pos.lng, pos.at, pos.source, pos.speed = lat + dy, lng, utcnow() - timedelta(days=ago), "gps", 0
    other = (await db.execute(select(GpsSource.district_id).where(GpsSource.account == ACCOUNT))).scalar()
    if other and (await db.execute(select(VehicleTransfer.id).where(VehicleTransfer.vehicle_id == v4.id))).first() is None:
        day = (await db.execute(select(func.max(VehicleDay.day)).where(VehicleDay.district_id == did, VehicleDay.day < today,
                                                                       VehicleDay.day >= today.replace(day=1)))).scalar()
        if day:
            db.add(VehicleDay(district_id=did, day=day, vehicle_id=v4.id, went=True, has_gps=True, final=True, computed_at=utcnow(),
                              report=json.dumps({"probeg": 31.5, "umumiy": 21600, "tezlik_oraliq": [0, 0, 0], "iz": 0})))
        db.add(VehicleTransfer(vehicle_id=v4.id, from_district_id=did, to_district_id=other, day=today, origin="gps",
                               reason="[TEST] SmartGPS'da boshqa akkauntga ko'chirilgan"))
        v4.district_id = other
        out.append("  TEST TURIB 4: ikkinchi tumanga ko'chirildi" + ("" if day else " (shu oyda hisoblangan kun yo'q — eski tuman «Жами»sida ko'rinmaydi)"))
    await db.commit()
    return [*out, "  TEST TURIB 1 — 400 kun; 2 — ≥ 900 kun; 3 — sanasi noma'lum; 5 — GPS o'rnatilmagan",
            "  ko'rish: dispatch › «Texnika» (keyingi soatlik hisobdan keyin) va GPS rahbari › «Mening mashinalarim» › «To'xtab qolgan» (darhol)"]
