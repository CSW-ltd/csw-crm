"""Treklar (G2): qaysi tumanlarda to'liq iz yig'iladi (admin yoqadi, standart — hech qayerda) va worker holati (`app_settings`)."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.models import GpsSource
from app.services.gps.archive_cfg import _load, _store

KEY, STATE = "gps_trails", "gps_trails_state"


async def districts(db: AsyncSession) -> list[int]:
    v = (await _load(db, KEY)).get("districts")
    return [int(x) for x in v] if isinstance(v, list) else []


async def put(db: AsyncSession, ids: list[int]) -> None:
    known = set((await db.execute(select(GpsSource.district_id).where(GpsSource.district_id.is_not(None)))).scalars())
    if not set(ids) <= known:
        raise invalid("gps_bad_settings", "Bu tumanda GPS ulanishi yo'q")
    await _store(db, KEY, {"districts": sorted(set(ids))})


async def state(db: AsyncSession) -> dict:
    return await _load(db, STATE)


async def put_state(db: AsyncSession, **kw) -> None:
    await _store(db, STATE, await state(db) | kw)
