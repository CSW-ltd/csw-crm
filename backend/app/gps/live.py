"""Jonli joylashuv (GPS PR-C): SmartGPS/Wialon → `vehicle_positions` (oxirgi nuqta) + `vehicle_tracks` (iz, 6 oy). FAQAT O'QISH.

gps-worker har daqiqada har bir faol manba uchun BITTA so'rov yuboradi: `core/search_items` (avl_unit, oxirgi xabar/pozitsiya
flagi 0x400). Sessiya manba bo'yicha saqlanadi (har daqiqada qayta login qilinmaydi); sessiya eskirsa (xato 1) — qayta ulanadi.
Token tanlash va o'lik tokenni belgilash — sinxronlashdagidek (app/gps/tokens.py).

Faqat `vehicle_links` orqali CRM mashinasiga bog'langan obyektlar yoziladi. Xabar vaqti o'zgarmagan bo'lsa (mashina jim) —
hech narsa yozilmaydi. API jarayoni yangi nuqtalarni bazadan o'qib socket.io orqali tarqatadi (app/services/gps/live_feed.py)."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secretbox
from app.db.base import utcnow
from app.gps import tokens
from app.gps.client import GpsError, WialonClient
from app.models import GpsSource, VehicleLink, VehiclePosition, VehicleDayTrack, VehicleTrack, VehicleTrailDay
from app.services.geo import valid_coords

log = logging.getLogger("gps_worker.live")
F_BASE, F_POS = 0x1, 0x400
POLL_EVERY = timedelta(seconds=60)
KEEP_TRACKS = timedelta(days=183)  # ~6 oy
KEEP_DAY_TRACKS = timedelta(days=396)  # kunlik aniq iz — 13 oy (qaror 2026-12-16)
FUTURE_SLACK = timedelta(minutes=10)  # qurilma soati oldinga ketgan bo'lsa — rad etiladi


def _pos_time(pos: dict) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(pos["t"]), tz=timezone.utc).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


async def store(db: AsyncSession, source_id: int, units: list[dict], now: datetime | None = None) -> int:
    """SmartGPS obyektlarining oxirgi pozitsiyasini yozadi. Qaytaradi: nechta yangi nuqta. Commit chaqiruvchida."""
    now = now or utcnow()
    links = {lk.ext_unit_id: lk.vehicle_id for lk in (await db.execute(
        select(VehicleLink).where(VehicleLink.source_id == source_id, VehicleLink.has_gps.is_(True)))).scalars()}
    if not links:
        return 0
    rows = {p.vehicle_id: p for p in (await db.execute(
        select(VehiclePosition).where(VehiclePosition.vehicle_id.in_(set(links.values()))))).scalars()}
    n = 0
    for u in units:
        try:
            vid = links.get(int(u.get("id")))
        except (TypeError, ValueError):
            continue
        pos = u.get("pos") or None
        if vid is None or not isinstance(pos, dict):
            continue
        at = _pos_time(pos)
        try:
            lat, lng = float(pos["y"]), float(pos["x"])
        except (KeyError, TypeError, ValueError):
            continue
        if at is None or at > now + FUTURE_SLACK or not valid_coords(lat, lng) or (lat == 0 and lng == 0):
            continue
        speed = float(pos["s"]) if isinstance(pos.get("s"), (int, float)) else None
        course = int(pos["c"]) % 360 if isinstance(pos.get("c"), (int, float)) else None
        row = rows.get(vid)
        if row is not None and row.at >= at:
            continue  # yangi xabar yo'q (yoki haydovchi plansheti yangiroq nuqta bergan)
        if row is None:
            row = rows[vid] = VehiclePosition(vehicle_id=vid, lat=lat, lng=lng, at=at, source="gps", speed=speed, course=course)
            db.add(row)
        else:
            row.lat, row.lng, row.at, row.source, row.speed, row.course = lat, lng, at, "gps", speed, course
        db.add(VehicleTrack(vehicle_id=vid, at=at, lat=lat, lng=lng, speed=speed, course=course))
        n += 1
    return n


async def purge_tracks(db: AsyncSession, now: datetime | None = None) -> int:
    res = await db.execute(delete(VehicleTrack).where(VehicleTrack.at < (now or utcnow()) - KEEP_TRACKS))
    await db.execute(delete(VehicleDayTrack).where(VehicleDayTrack.day < ((now or utcnow()) - KEEP_DAY_TRACKS).date()))
    await db.execute(delete(VehicleTrailDay).where(VehicleTrailDay.day < ((now or utcnow()) - KEEP_DAY_TRACKS).date()))
    await db.commit()
    return res.rowcount or 0


class LivePoller:
    """Manba bo'yicha ochiq SmartGPS sessiyalari. Faqat gps-worker ichida ishlatiladi."""

    def __init__(self, *, transport=None):
        self.transport = transport
        self._sessions: dict[int, tuple[str, WialonClient]] = {}  # source_id → (token_enc, klient)

    async def close(self) -> None:
        for _, c in self._sessions.values():
            await c.close()
        self._sessions.clear()

    async def _drop(self, sid: int) -> None:
        s = self._sessions.pop(sid, None)
        if s:
            await s[1].close()

    async def _client(self, db: AsyncSession, src: GpsSource) -> WialonClient:
        """Ochiq sessiya (token o'zgarmagan bo'lsa) yoki yangi login: avval faol token, rad etilsa — ikkinchisi."""
        cached = self._sessions.get(src.id)
        if cached and cached[0] == tokens.enc(src, tokens.active(src)):
            return cached[1]
        await self._drop(src.id)
        slots = tokens.candidates(src)
        if not slots:
            raise GpsError("ishlaydigan token yo'q")
        changed = False
        try:
            for i, slot in enumerate(slots):
                token = secretbox.decrypt(tokens.enc(src, slot) or "")
                c = WialonClient(src.server, transport=self.transport, timeout=60, retry_delay=2)
                try:
                    if not token:
                        raise GpsError("Token ochilmadi (GPS_ENC_KEY o'zgarganmi?) — qayta «Ulash» kerak", 8)
                    await tokens.verify(c, token, tokens.account(src, slot))
                except GpsError as e:
                    await c.close()
                    if not e.auth:
                        raise
                    tokens.mark_dead(src, slot, e)
                    changed = True
                    if i == len(slots) - 1:
                        raise
                    continue
                if tokens.status(src, slot) != "ok":
                    tokens.set_slot(src, slot, status_="ok")
                    changed = True
                self._sessions[src.id] = (tokens.enc(src, slot), c)
                return c
            raise GpsError("ishlaydigan token yo'q")
        finally:
            if changed:
                await tokens.settle(db, src)
                await db.commit()
                cached = self._sessions.get(src.id)
                if cached:  # settle faol slotni o'zgartirgan bo'lishi mumkin — keyingi safar mos kelishi uchun
                    self._sessions[src.id] = (tokens.enc(src, tokens.active(src)), cached[1])

    async def poll(self, db: AsyncSession, src: GpsSource) -> int:
        """Bitta manba: oxirgi pozitsiyalar → bazaga. Qaytaradi: yangi nuqtalar soni. Commit qiladi."""
        for attempt in range(2):
            c = await self._client(db, src)
            try:
                units = await c.search("avl_unit", F_BASE | F_POS)
                break
            except GpsError as e:
                await self._drop(src.id)
                if e.code != 1 or attempt:  # 1 — sessiya eskirgan: bir marta qayta ulanamiz
                    raise
        n = await store(db, src.id, units)
        await db.commit()
        return n
