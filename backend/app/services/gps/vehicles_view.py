"""«Mening mashinalarim»: tuman mashinalari (SmartGPS «Мониторинг» ro'yxatidan sinxron, `services/gps/fleet.py`) — faqat o'qish.

Doira: GPS xodimi va manager — o'z tumanlari; GPS rol rahbari va admin — hammasi (viloyat → tuman filtri).
Holat: faolsiz (Monitoring ro'yxatidan chiqqan yoki admin o'chirgan) / bog'lanmagan (GPS obyekti yo'q) /
onlayn (oxirgi signal `alert_nogps_min` ichida) / signal yo'q."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden
from app.db.base import utcnow
from app.models import District, GpsSource, Region, User, Vehicle, VehicleLink, VehiclePosition, WorkSchedule
from app.models.enums import Role
from app.services import access, schedule
from app.services.gps import cov_settings
from app.services.gps.names import plate_key

ROLES = (Role.gps, Role.admin, Role.manager)
STATUSES = ("online", "nosignal", "unlinked", "inactive")
PAGE = 10


def _iso(d: datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


async def listing(db: AsyncSession, user: User, *, region_id: int | None = None, district_id: int | None = None,
                  q: str | None = None, status: str | None = None, page: int = 1, now: datetime | None = None) -> dict:
    if user.role not in ROLES:
        raise forbidden("Mashinalar ro'yxati sizga ochiq emas")
    if district_id is not None:
        access.check_scope(user, district_id)
    scope = access.scope(user)
    now = now or utcnow()
    dists = {d.id: d for d in (await db.execute(select(District).where(District.is_active.is_(True)))).scalars()
             if scope is None or d.id in scope}
    regions = {r.id: r.name for r in (await db.execute(select(Region))).scalars()}
    vs = [v for v in (await db.execute(select(Vehicle).where(Vehicle.district_id.in_(list(dists) or [-1]))
                                       .order_by(Vehicle.plate))).scalars()]
    ids = [v.id for v in vs] or [-1]
    servers = {s.id: s.server for s in (await db.execute(select(GpsSource))).scalars()}
    links = {lk.vehicle_id: lk for lk in (await db.execute(select(VehicleLink).where(
        VehicleLink.vehicle_id.in_(ids), VehicleLink.has_gps.is_(True)))).scalars()}
    pos = {p.vehicle_id: p for p in (await db.execute(select(VehiclePosition).where(VehiclePosition.vehicle_id.in_(ids)))).scalars()}
    planned = set((await db.execute(select(WorkSchedule.vehicle_id).where(WorkSchedule.day == schedule.today(),
                                                                          WorkSchedule.vehicle_id.in_(ids)))).scalars())
    fresh = timedelta(minutes=int((await cov_settings.get(db))["alert_nogps_min"]))

    def state(v: Vehicle) -> str:
        if not v.is_active:
            return "inactive"
        if v.id not in links:
            return "unlinked"
        p = pos.get(v.id)
        return "online" if p and now - p.at <= fresh else "nosignal"

    rows = []
    for v in vs:
        d = dists[v.district_id]
        lk, p = links.get(v.id), pos.get(v.id)
        rows.append({"id": v.id, "plate": v.plate, "model": v.model, "gps_name": v.gps_name or (lk.ext_name if lk else None),
                     "origin": v.origin, "is_active": v.is_active, "district_id": d.id, "district": d.name,
                     "region_id": d.region_id, "region": regions.get(d.region_id), "server": servers.get(lk.source_id) if lk else None,
                     "last_at": _iso(p.at if p else None), "speed": p.speed if p else None, "in_schedule": v.id in planned,
                     "status": state(v)})
    sel = [r for r in rows if (region_id is None or r["region_id"] == region_id) and (district_id is None or r["district_id"] == district_id)]
    if q and q.strip():
        k, low = plate_key(q), q.strip().lower()
        sel = [r for r in sel if (k and k in plate_key(r["plate"])) or low in r["plate"].lower() or low in (r["gps_name"] or "").lower()]
    counts = {"all": len(sel), **{s: sum(1 for r in sel if r["status"] == s) for s in STATUSES}}
    if status in STATUSES:
        sel = [r for r in sel if r["status"] == status]
    page = max(1, page)
    return {"items": sel[(page - 1) * PAGE: page * PAGE], "total": len(sel), "page": page, "page_size": PAGE, "counts": counts,
            "regions": sorted(({"id": i, "name": regions.get(i)} for i in {d.region_id for d in dists.values()}), key=lambda x: x["name"] or ""),
            "districts": sorted(({"id": d.id, "name": d.name, "region_id": d.region_id} for d in dists.values()), key=lambda x: x["name"]),
            "nogps_min": int(fresh.total_seconds() // 60)}
