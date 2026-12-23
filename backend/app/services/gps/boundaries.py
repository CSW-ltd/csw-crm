"""Tuman chegaralari xaritalar uchun (M, qaror 2026-12-23): xarita bo'laklari (OSM / sun'iy yo'ldosh) faqat hudud ichida yuklanadi.

Manba — «Geozonalar» daraxtida tuman papkasining o'z chizmasi (`geozone_folders.level='district'`, `geozone_id`: poligon yoki doira).
Chizmasi yo'q tuman (M2) — mahallalari chegaralari (`source: mahalla`); mahallasi ham yo'q — `missing`: xarita qolgan tumanlar bo'yicha
kesiladi, birorta ham chegara bo'lmasagina to'liq ko'rinadi (components/map/BaseMap)."""
from __future__ import annotations

import math

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import District, Geozone, GeozoneFolder, GpsSource, Mahalla, MahallaGeozone, User
from app.services import access
from app.services.gps.zone_pick import circle_of, polygon_points

CIRCLE_POINTS = 72


def ring_of(g: Geozone) -> list[list[float]]:
    """[[lat, lng], ...]; chiziq yoki buzuq shakl — bo'sh."""
    if g.kind == "circle":
        c = circle_of(g)
        if not c:
            return []
        lat, lng, r = c
        dy = r / 111320
        dx = dy / max(0.1, math.cos(math.radians(lat)))
        return [[round(lat + dy * math.sin(a), 6), round(lng + dx * math.cos(a), 6)]
                for a in (2 * math.pi * k / CIRCLE_POINTS for k in range(CIRCLE_POINTS))]
    if g.kind != "polygon":
        return []
    pts = [[round(p[0], 6), round(p[1], 6)] for p in polygon_points(g)]
    return pts if len(pts) >= 3 else []


async def boundaries(db: AsyncSession, user: User, district_ids: list[int] | None) -> dict:
    """district_ids bo'sh — xodimning barcha tumanlari (rahbar / admin — GPS ulangan tumanlar)."""
    if district_ids:
        for d in district_ids:
            access.check_scope(user, d)
        ids = set(district_ids)
    else:
        sc = access.scope(user)
        ids = sc if sc is not None else set((await db.execute(select(GpsSource.district_id).where(
            GpsSource.district_id.is_not(None), GpsSource.is_active.is_(True)))).scalars())
    names = dict((await db.execute(select(District.id, District.name).where(District.id.in_(ids or {-1})))).all())
    items = []
    for did, g in (await db.execute(select(GeozoneFolder.district_id, Geozone).join(Geozone, Geozone.id == GeozoneFolder.geozone_id)
                                    .where(GeozoneFolder.level == "district", GeozoneFolder.district_id.in_(ids or {-1}),
                                           Geozone.is_active.is_(True)))).all():
        ring = ring_of(g)
        if ring:
            items.append({"district_id": did, "name": names.get(did), "source": "shape", "rings": [ring]})
    lack = ids - {i["district_id"] for i in items}
    by_d: dict[int, list] = {}
    for did, g in (await db.execute(select(Mahalla.district_id, Geozone).join(MahallaGeozone, MahallaGeozone.mahalla_id == Mahalla.id)
                                    .join(Geozone, Geozone.id == MahallaGeozone.geozone_id)
                                    .where(Mahalla.district_id.in_(lack or {-1}), Mahalla.is_active.is_(True), Geozone.is_active.is_(True),
                                           MahallaGeozone.role == "boundary").order_by(Geozone.id))).all():
        if ring := ring_of(g):
            by_d.setdefault(did, []).append(ring)
    items += [{"district_id": did, "name": names.get(did), "source": "mahalla", "rings": rings} for did, rings in by_d.items()]
    have = {i["district_id"] for i in items}
    return {"items": items, "missing": [{"id": i, "name": n} for i, n in sorted(names.items(), key=lambda x: x[1]) if i not in have]}
