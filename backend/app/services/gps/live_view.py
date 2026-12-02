"""Jonli xarita (GPS PR-C) — API tomoni, faqat bazadan o'qiydi (SmartGPS'ga chiqmaydi).

- `live` — tuman mashinalari, oxirgi pozitsiya, bugungi haydovchi;
- `map_layers` — tuman mahallalari: chegara (poligon) va tayoqchalar (chiziq);
- `track` — mashinaning bir kunlik izi (Toshkent kuni);
- `Feed` — API jarayonida har 15 soniyada o'zgargan pozitsiyalarni topadi (socket.io `vehicle:positions`).
Hammasi tuman doirasi bo'yicha (access.check_scope): boshqa tuman mashinasi ko'rinmaydi."""
import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid, not_found
from app.models import District, Geozone, Mahalla, MahallaGeozone, User, Vehicle, VehicleLink, VehiclePosition, VehicleTrack
from app.services import access, schedule

STALE = timedelta(minutes=5)  # bundan eski nuqta — «ma'lumot kelmayapti»
TRACK_LIMIT = 5000


def pos_out(p: VehiclePosition | None) -> dict | None:
    if p is None:
        return None
    return {"lat": p.lat, "lng": p.lng, "at": p.at.isoformat() + "Z", "speed": p.speed, "course": p.course, "source": p.source}


async def districts(db: AsyncSession, user: User) -> list[dict]:
    """Foydalanuvchi doirasidagi faol tumanlar (dropdown). Admin — hammasi."""
    q = select(District).where(District.is_active.is_(True)).order_by(District.name)
    s = access.scope(user)
    if s is not None:
        q = q.where(District.id.in_(s or {-1}))
    return [{"id": d.id, "name": d.name} for d in (await db.execute(q)).scalars()]


async def pick_districts(db: AsyncSession, user: User, district_id: int | None, all_districts: bool) -> list[int]:
    """Dispatch oynasidagi tuman tanlovi: bitta tuman (doirada bo'lishi shart) yoki «Barcha tumanlarim» — faqat xodimga
    biriktirilgan tumanlar (admin — barcha faol tumanlar). Bitta tumanli xodim uchun «barchasi» = o'z tumani."""
    if district_id or not all_districts:
        return [pick_district(user, district_id)]
    ids = [d["id"] for d in await districts(db, user)]
    if not ids:
        raise invalid("district_required", "district_id kerak")
    return ids


def pick_district(user: User, district_id: int | None) -> int:
    """So'ralgan tuman (doirada bo'lishi shart) yoki foydalanuvchining asosiy tumani."""
    if district_id:
        access.check_scope(user, district_id)
        return district_id
    d = user.district_id or (user.district_ids[0] if user.district_ids else None)
    if not d:
        raise invalid("district_required", "district_id kerak")
    return d


async def live(db: AsyncSession, user: User, district_ids: list[int]) -> dict:
    vehicles = list((await db.execute(select(Vehicle).where(Vehicle.district_id.in_(district_ids), Vehicle.is_active)
                                      .order_by(Vehicle.plate))).scalars())
    ids = [v.id for v in vehicles] or [-1]
    pos = {p.vehicle_id: p for p in (await db.execute(select(VehiclePosition).where(VehiclePosition.vehicle_id.in_(ids)))).scalars()}
    linked = set((await db.execute(select(VehicleLink.vehicle_id).where(VehicleLink.vehicle_id.in_(ids),
                                                                        VehicleLink.has_gps.is_(True)))).scalars())
    sched = {r.vehicle_id: r for d in district_ids for r in await schedule.day_rows(db, d, schedule.today())}
    out = []
    for v in vehicles:
        s = sched.get(v.id)
        out.append({"id": v.id, "plate": v.plate, "model": v.model, "district_id": v.district_id, "has_gps": v.id in linked, "position": pos_out(pos.get(v.id)),
                    "driver_name": s.driver.full_name if s and s.driver else None,
                    "driver_phone": s.driver.phone if s and s.driver else None,
                    "service": s.service if s else None, "mahallas": s.mahallas if s else None,
                    "mahalla_ids": s.mahalla_ids if s else []})
    return {"district_ids": district_ids, "stale_after_s": int(STALE.total_seconds()), "vehicles": out}


async def map_layers(db: AsyncSession, district_ids: list[int]) -> dict:
    """Mahalla chegaralari va tayoqchalar. Geometriya [lng, lat] (GeoJSON tartibi), faqat faol geozonalar."""
    mahallas = list((await db.execute(select(Mahalla).where(Mahalla.district_id.in_(district_ids), Mahalla.is_active.is_(True))
                                      .order_by(Mahalla.name))).scalars())
    links = (await db.execute(select(MahallaGeozone, Geozone).join(Geozone, Geozone.id == MahallaGeozone.geozone_id)
                              .where(MahallaGeozone.mahalla_id.in_([m.id for m in mahallas] or [-1]),
                                     Geozone.is_active.is_(True)))).all()
    by_m: dict[int, dict[str, list]] = defaultdict(lambda: {"boundary": [], "stick": []})
    sticks: dict[int, dict] = {}
    for mg, z in links:
        coords = json.loads(z.coords)
        if mg.role == "boundary" and z.kind == "polygon":
            by_m[mg.mahalla_id]["boundary"].append(coords)
        elif mg.role == "stick":
            by_m[mg.mahalla_id]["stick"].append(z.id)
            sticks.setdefault(z.id, {"id": z.id, "name": z.name, "kind": z.kind, "coords": coords, "width_m": z.width_m,
                                     "radius_m": z.radius_m, "mahalla_ids": []})["mahalla_ids"].append(mg.mahalla_id)
    return {"district_ids": district_ids,
            "mahallas": [{"id": m.id, "name": m.name, "district_id": m.district_id, "boundary": by_m[m.id]["boundary"], "stick_ids": by_m[m.id]["stick"]}
                         for m in mahallas],
            "sticks": list(sticks.values())}


async def track(db: AsyncSession, user: User, vehicle_id: int, day: date | None) -> dict:
    v = await db.get(Vehicle, vehicle_id)
    if not v:
        raise not_found("vehicle")
    access.check_scope(user, v.district_id)
    day = day or schedule.today()
    start = datetime.combine(day, time.min) - timedelta(hours=5)  # Toshkent kuni → UTC
    rows = (await db.execute(select(VehicleTrack.at, VehicleTrack.lat, VehicleTrack.lng, VehicleTrack.speed)
                             .where(VehicleTrack.vehicle_id == vehicle_id, VehicleTrack.at >= start,
                                    VehicleTrack.at < start + timedelta(days=1))
                             .order_by(VehicleTrack.at).limit(TRACK_LIMIT))).all()
    return {"vehicle_id": v.id, "plate": v.plate, "day": day.isoformat(),
            "points": [[r.lat, r.lng, r.speed, r.at.isoformat() + "Z"] for r in rows]}


class Feed:
    """O'zgargan pozitsiyalar (har API jarayoni o'z nusxasi bilan — o'z socket mijozlariga yuboradi). Birinchi chaqiriqda
    faqat holatni eslab qoladi, hech narsa qaytarmaydi."""

    def __init__(self) -> None:
        self.seen: dict[int, datetime] | None = None

    async def changes(self, db: AsyncSession) -> dict[int, list[dict]]:
        rows = (await db.execute(select(VehiclePosition, Vehicle.district_id)
                                 .join(Vehicle, Vehicle.id == VehiclePosition.vehicle_id).where(Vehicle.is_active))).all()
        first = self.seen is None
        seen = self.seen or {}
        out: dict[int, list[dict]] = defaultdict(list)
        for p, district_id in rows:
            if seen.get(p.vehicle_id) != p.at and not first:
                out[district_id].append({"vehicle_id": p.vehicle_id, **pos_out(p)})
            seen[p.vehicle_id] = p.at
        self.seen = seen
        return dict(out)
