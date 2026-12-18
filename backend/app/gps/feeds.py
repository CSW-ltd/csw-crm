"""Mashina ma'lumoti qaysi ulanish orqali olinadi (2026-12-18). Tumanni CRM belgilaydi: boshqa tumanga ko'chirilgan (SmartGPS'da
akkaunti o'zgarmagan) yoki ikki akkauntda ulashilgan obyekt — o'z tumani ulanishi ko'rmasa, uni ko'radigan istalgan faol
ulanish (boshqa tuman yoki tumansiz umumiy) orqali kuzatiladi. Tartib: o'z tumani → boshqa tuman → umumiy. FAQAT O'QISH."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.gps import tokens
from app.models import GpsSource, Vehicle, VehicleLink


async def links(db: AsyncSession, district_id: int, vids=None) -> dict[int, tuple[GpsSource, int]]:
    """mashina → (ulanish, obyekt). vids berilmasa — tumandagi hozirgi mashinalar."""
    q = (select(VehicleLink, GpsSource).join(GpsSource, GpsSource.id == VehicleLink.source_id)
         .where(VehicleLink.has_gps.is_(True), GpsSource.is_active.is_(True)))
    if vids is None:
        q = q.join(Vehicle, Vehicle.id == VehicleLink.vehicle_id).where(Vehicle.district_id == district_id)
    else:
        q = q.where(VehicleLink.vehicle_id.in_(list(vids) or [-1]))
    rows = [(lk, s) for lk, s in (await db.execute(q)).all() if tokens.candidates(s)]
    rows.sort(key=lambda r: (r[1].district_id != district_id, r[1].district_id is None, r[1].id))
    out: dict[int, tuple[GpsSource, int]] = {}
    for lk, s in rows:
        out.setdefault(lk.vehicle_id, (s, lk.ext_unit_id))
    return out


async def own_source(db: AsyncSession, district_id: int) -> GpsSource | None:
    """Tumanning o'z ulanishi (hisobot shablonlari nomlari shundan)."""
    return next((s for s in (await db.execute(select(GpsSource).where(GpsSource.district_id == district_id, GpsSource.is_active.is_(True))
                                              .order_by(GpsSource.id))).scalars() if tokens.candidates(s)), None)
