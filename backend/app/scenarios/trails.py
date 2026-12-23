"""Ssenariy `trails` (G2, 2026-12-23): «Treklar» — to'xtash, signal uzilishi va tezlik buzilishi bor sun'iy izlar.

gps-mock tumanida to'liq iz yig'ish yoqiladi (soxta mashinalarning izini worker o'zi oladi) va uchta GPS ulanmagan `[TEST]` mashina
qo'shiladi: «TEST TREK 1» — ikki qatnov, orasida 40 daqiqa to'xtash; «TEST TREK 2» — 25 daqiqa signal yo'q, mashina ~3 km siljigan;
«TEST TREK 3» — 90 km/soatgacha tezlik (2 marta). Izlar — kecha va undan oldingi ikki kun; yo'q kuni qo'shiladi, borlariga
tegilmaydi, `--reset` — qayta yozadi. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import math
from datetime import datetime, timedelta

from sqlalchemy import select

from app.gps import texnika, trails
from app.models import Vehicle, VehicleTrailDay
from app.scenarios.zone_pick import _center, _mock_source

TITLE = "Treklar: to'xtash, uzilish, tezlik buzilishi"
PLATES = ["TEST TREK 1", "TEST TREK 2", "TEST TREK 3"]
STEP = 20  # har 20 soniyada nuqta


def _plan(k: int) -> list[tuple[str, int, int]]:
    """[(run | stop | lost, soniya, km/soat)] — 08:00 dan."""
    return [
        [("run", 3000, 30), ("stop", 2400, 0), ("run", 2400, 35), ("stop", 1200, 0)],
        [("run", 2400, 30), ("lost", 1500, 8), ("run", 1800, 30), ("stop", 900, 0)],
        [("run", 1500, 45), ("run", 160, 90), ("run", 1200, 40), ("run", 100, 78), ("run", 900, 35), ("stop", 1200, 0)],
    ][k]


def messages(k: int, day) -> list[tuple]:
    """Aylana bo'ylab yurish (radius ~2 km), mashinalar markazi har xil."""
    la0, ln0 = _center()
    la0, ln0, R = la0 + (k - 1) * 0.012, ln0 - 0.01 + k * 0.01, 2000.0
    t = texnika.day_start(day)
    out, ang = [], k * 2.0

    def put(at: int, v: int) -> None:
        out.append((at, round(ln0 + R * math.cos(ang) / (111320 * math.cos(math.radians(la0))), 6), round(la0 + R * math.sin(ang) / 111320, 6), v))

    for at in range(t, t + 8 * 3600, 120):  # tunda joyida
        put(at, 0)
    t += 8 * 3600
    for what, sec, v in _plan(k):
        for at in range(t, t + sec, STEP):
            if what != "stop":
                ang += v / 3.6 * STEP / R
            if what != "lost":
                put(at, v)
        t += sec
    for at in range(t, texnika.day_start(day) + 86400, 120):
        put(at, 0)
    return out


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import trails_cfg
    src = await _mock_source(db)
    if src is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    did, out = src.district_id, []
    on = await trails_cfg.districts(db)
    if did not in on:
        await trails_cfg.put(db, [*on, did])
        out.append("  tumanda to'liq iz yig'ish yoqildi — soxta mashinalar izi 5 daqiqada paydo bo'ladi")
    today, n = datetime.now(texnika.TZ).date(), 0
    for k, plate in enumerate(PLATES):
        v = (await db.execute(select(Vehicle).where(Vehicle.plate == plate))).scalar_one_or_none()
        if v is None:
            v = Vehicle(plate=plate, model="[TEST] trek", district_id=did, no_gps=True)
            db.add(v)
            await db.flush()
        for i in range(1, 4):
            day = today - timedelta(days=i)
            row = await db.get(VehicleTrailDay, (v.id, day))
            if row is not None and not reset:
                continue
            if row is None:
                row = VehicleTrailDay(vehicle_id=v.id, day=day)
                db.add(row)
            t0 = texnika.day_start(day)
            row.n, row.data, row.last_ts = trails.merge(None, messages(k, day), t0, t0 + 86399)
            row.district_id, row.status, row.final, row.tries, row.error = v.district_id, "ok", True, 0, None
            n += 1
    await db.commit()
    return [*out, f"  «{PLATES[0]}» (to'xtash 40 daq), «{PLATES[1]}» (uzilish 25 daq), «{PLATES[2]}» (90 va 78 km/soat): {n} kunlik iz yozildi",
            "  ko'rish: dispatch › «Treklar» › mashinalar › «Kecha»"]
