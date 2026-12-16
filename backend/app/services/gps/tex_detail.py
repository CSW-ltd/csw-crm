"""Texnika jadvalidagi son bosilganda (3-bosqich, 2026-12-16): tezlik buzilishlari, poligon reyslari, masofa — ro'yxat va xarita.

Soni — SmartGPS hisobotidan (jadvaldagi raqam), ro'yxat — GPS izidan (worker, vehicle_days.report: tezlik_list, reyslar);
farq qilsa oynada ikkalasi ham ko'rsatiladi. Iz — vehicle_day_tracks (aniq xabarlar), u bo'lmasa jonli kuzatuv (daqiqada bitta nuqta)."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.gps import texnika
from app.gps.coverage import poligon_areas
from app.models import Vehicle, VehicleDay, VehicleDayTrack, VehicleTrack
from app.services.gps import tex_kpi

TZ = tex_kpi.TZ


def clock(ts: int, day: date) -> str:
    """Toshkent vaqti; tungi smenada ertasi kun — «01:20 (+1)»."""
    d = datetime.fromtimestamp(ts, TZ)
    k = (d.date() - day).days
    return d.strftime("%H:%M") + (f" (+{k})" if k > 0 else "")


async def detail(db: AsyncSession, district_id: int, kind: str, d0: date, d1: date, vehicle_id: int | None = None,
                 band: int | None = None) -> dict:
    """kind: speed | poligon | km; [d0, d1) kunlar; vehicle_id yo'q — tumanning barcha mashinalari («Жами» qatori)."""
    q = (select(VehicleDay, Vehicle.plate).join(Vehicle, Vehicle.id == VehicleDay.vehicle_id)
         .where(VehicleDay.district_id == district_id, VehicleDay.day >= d0, VehicleDay.day < d1, VehicleDay.went.is_(True),
                VehicleDay.has_gps.is_(True)).order_by(VehicleDay.day, Vehicle.plate))
    if vehicle_id is not None:
        q = q.where(VehicleDay.vehicle_id == vehicle_id)
    rows = (await db.execute(q)).all()
    drivers = await tex_kpi._drivers(db, district_id, d0, d1)
    total, items, pending, gone = 0, [], 0, 0
    fill_from = datetime.now(TZ).date() - timedelta(days=texnika.CATCHUP_DAYS)  # bundan eskisi avtomatik to'ldirilmaydi
    for r, plate in rows:
        v = tex_kpi._vals(r)
        base = {"vehicle_id": r.vehicle_id, "plate": plate, "day": r.day.isoformat(), "driver": drivers.get((r.vehicle_id, r.day))}
        if kind == "km":
            km = round(v.get("probeg") or 0, 1)
            total += km
            if km:
                items.append(base | {"km": km})
            continue
        if kind == "poligon":
            n = int(round(v.get("poligon") or 0))
            trips = v.get("reyslar")
            for i, (start, enter, left, inside) in enumerate(trips or [], 1):
                items.append(base | {"n": i, "from": start, "to": left, "start": clock(start, r.day), "enter": clock(enter, r.day),
                                     "left": clock(left, r.day), "travel_s": enter - start, "inside_s": inside})
            miss = bool(n) and trips is None
        else:
            bands = (v.get("tezlik_oraliq") or [0, 0, 0])[:3]
            n = int(round(v.get("tezlik_soni") or 0)) if band is None else bands[band]
            ev = v.get("tezlik_list")
            for e in ev or []:
                b = texnika.band_of(e[1])
                if band is not None and b != band:
                    continue
                at = e[2] if len(e) > 4 else e[0]
                items.append(base | {"at": at, "t": clock(at, r.day), "v": e[1], "band": b,
                                     "lat": e[3] if len(e) > 4 else None, "lng": e[4] if len(e) > 4 else None})
            miss = bool(n) and (ev is None or any(len(e) < 5 for e in ev))
        total += n
        if miss:  # iz: 0 — SmartGPS tarixida xabar yo'q
            dead = v.get("iz") == 0 or r.day < fill_from
            gone, pending = gone + dead, pending + (not dead)
    return {"kind": kind, "from": d0.isoformat(), "to": (d1 - timedelta(days=1)).isoformat(), "total": round(total, 1), "items": items,
            "pending": pending, "gone": gone, "poligon_set": bool(await poligon_areas(db, district_id)) if kind == "poligon" else True}


async def track(db: AsyncSession, district_id: int, vehicle_id: int, day: date, t0: int | None = None, t1: int | None = None) -> dict:
    """Kun izi yoki uning [t0, t1] bo'lagi (bitta reys): [[lat, lng, tezlik, epoch]]; exact — aniq GPS xabarlari."""
    r = (await db.execute(select(VehicleDay, Vehicle.plate).join(Vehicle, Vehicle.id == VehicleDay.vehicle_id).where(
        VehicleDay.district_id == district_id, VehicleDay.vehicle_id == vehicle_id, VehicleDay.day == day))).first()
    if r is None:
        raise not_found("vehicle_day")
    vd, plate = r
    tr = await db.get(VehicleDayTrack, (vehicle_id, day))
    if tr is not None:
        pts = [[lat, lng, v, t] for t, lat, lng, v in texnika.unpack_track(tr.data) if (t0 is None or t >= t0) and (t1 is None or t <= t1)]
    else:
        utc = lambda t: datetime.fromtimestamp(t, timezone.utc).replace(tzinfo=None)  # noqa: E731
        a = utc(t0) if t0 is not None else vd.shift_start
        b = utc(t1) if t1 is not None else vd.shift_end
        live = [] if a is None or b is None else (await db.execute(select(VehicleTrack.at, VehicleTrack.lat, VehicleTrack.lng, VehicleTrack.speed).where(
            VehicleTrack.vehicle_id == vehicle_id, VehicleTrack.at >= a, VehicleTrack.at <= b).order_by(VehicleTrack.at))).all()
        pts = [[p.lat, p.lng, p.speed, int(p.at.replace(tzinfo=timezone.utc).timestamp())] for p in live]
    return {"vehicle_id": vehicle_id, "plate": plate, "day": day.isoformat(), "exact": tr is not None, "points": pts,
            "start": clock(pts[0][3], day) if pts else None, "end": clock(pts[-1][3], day) if pts else None}
