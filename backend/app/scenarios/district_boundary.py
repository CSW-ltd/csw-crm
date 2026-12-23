"""Ssenariy `district_boundary` (M, 2026-12-23): xarita faqat hudud ichida — gps-mock tumaniga sun'iy tuman chegarasi.

gps-mock'dagi «[TEST] Tuman chegarasi» (ko'pburchak, markaz atrofida ~6 km) «Geozonalar» daraxtida tuman papkasining chizmasi qilib
belgilanadi — barcha xaritalarda chegaradan (500 m zaxira bilan) tashqarisi yuklanmaydi. Tumanda boshqa chizma bo'lsa — tegilmaydi;
`--reset` — shu chizmani qayta belgilaydi. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

from sqlalchemy import select

from app.gps import mock_server
from app.models import Geozone, GeozoneFolder
from app.scenarios.zone_pick import _mock_source

TITLE = "Xarita faqat hudud ichida: tuman chegarasi"


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import zone_tree
    src = await _mock_source(db)
    if src is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]

    async def zone() -> Geozone | None:
        return (await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.ext_id == mock_server.BOUNDARY_ZONE,
                                                       Geozone.is_active.is_(True)))).scalars().first()

    out = []
    g = await zone()
    if g is None:  # worker hali sinxronlamagan — hozir olinadi
        from app.gps.sync import sync_source
        try:
            log = await sync_source(db, src, transport=transport)
            if not log.ok:
                out.append(f"  ! gps-mock sinxroni xato: {log.error}")
        except Exception as e:  # noqa: BLE001
            await db.rollback()
            return [f"  ! gps-mock sinxroni xato: {e}"]
        g = await zone()
    if g is None:
        return [*out, "  ! gps-mock'da «[TEST] Tuman chegarasi» yo'q — GPS_MOCK_SCENARIOS=1 bormi, gps-mock yangilanganmi?"]
    df = (await zone_tree.ensure_skeleton(db))[src.district_id]
    if df.geozone_id == g.id:
        await db.commit()
        return ["  allaqachon belgilangan"]
    if df.geozone_id is not None and not reset:
        await db.commit()
        return [f"  «{df.name}»da boshqa chizma belgilangan — tegilmadi (qayta: `python -m app.scenarios district_boundary --reset`)"]
    other = (await db.execute(select(GeozoneFolder).where(GeozoneFolder.geozone_id == g.id))).scalar_one_or_none()
    if other is not None:
        other.geozone_id = None
        await db.flush()
    df.geozone_id = g.id
    await db.commit()
    return [*out, f"  «{df.name}» chegarasi belgilandi: «{g.name}»",
            "  kutiladi: shu tuman tanlangan har xaritada chegaradan tashqarisi bo'sh; «Test MFY-1» atrofida (chegaradan uzoqda) xarita yo'q"]
