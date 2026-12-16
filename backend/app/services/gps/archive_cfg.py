"""GPS arxivi sozlamalari va holati (`app_settings`): admin yoqadi / to'xtatadi, worker o'qiydi. Standart — o'chiq."""
import json
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.models import AppSetting
from app.services.gps import cov_settings

KEY, STATE = "gps_archive", "gps_archive_state"
MAX_BACK = 45
DEFAULTS = {"enabled": False, "districts": [], "days_back": 1, "window": "20:00-05:00"}


async def _load(db: AsyncSession, key: str) -> dict:
    row = await db.get(AppSetting, key, populate_existing=True)
    try:
        v = json.loads(row.value) if row else {}
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


async def _store(db: AsyncSession, key: str, data: dict) -> None:
    v = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    row = await db.get(AppSetting, key)
    if row:
        row.value = v
    else:
        db.add(AppSetting(key=key, value=v))


async def get(db: AsyncSession) -> dict:
    return DEFAULTS | {k: v for k, v in (await _load(db, KEY)).items() if k in DEFAULTS}


async def put(db: AsyncSession, data: dict) -> dict:
    cur = await get(db) | data
    try:
        assert isinstance(cur["enabled"], bool) and 1 <= int(cur["days_back"]) <= MAX_BACK
        (h0, m0), (h1, m1) = cov_settings.window(cur["window"])
        assert (h0, m0) != (h1, m1) and re.fullmatch(r"[\d:\s–-]+", cur["window"])
    except (AssertionError, ValueError, TypeError):
        raise invalid("gps_bad_settings", "Arxiv sozlamalari noto'g'ri") from None
    cur["window"], cur["districts"] = f"{h0:02d}:{m0:02d}-{h1:02d}:{m1:02d}", sorted(set(cur["districts"]))
    await _store(db, KEY, cur)
    return cur


async def state(db: AsyncSession) -> dict:
    return await _load(db, STATE)


async def put_state(db: AsyncSession, **kw) -> None:
    await _store(db, STATE, await state(db) | kw)


def in_window(window: str, hm: tuple[int, int]) -> bool:
    """Yarim tundan o'tuvchi oraliq ham («20:00-05:00»)."""
    a, b = cov_settings.window(window)
    return a <= hm < b if a < b else hm >= a or hm < b
