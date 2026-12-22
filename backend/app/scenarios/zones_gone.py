"""Ssenariy `zones_gone` (2026-12-22): ommaviy o'chirishdan himoya — SmartGPS'da geozonalar birdan yo'qolgan holat.

gps-mock ulanishidagi 8 ta `[TEST]` geozona (`zone_pick` ssenariysi olib kelgan) «SmartGPS'da yo'q, CRM'da saqlab turilibdi» holatiga
qo'yiladi — xuddi sinxron himoyasi ishlagandek: admin Vaziyat paneli `gps_zones_gone`, adminlar va GPS rahbarlariga bildirishnoma,
Admin › GPS ulanishlarida ogohlantirish va «Tasdiqlash» / «Saqlab turish». gps-mock'da geozonalar aslida bor — keyingi sinxron
(«Sinxronlash» yoki kunlik) belgini o'zi oladi («qaytgan geozona» holati). Qayta ishga tushsa tegmaydi; `--reset` — qayta qo'yadi.
FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import json

from sqlalchemy import func, select

from app.models import Geozone, GpsObject
from app.scenarios.zone_pick import _mock_source

TITLE = "Ommaviy o'chirishdan himoya: SmartGPS'da yo'qolgan geozonalar"
FLAG = "scenario_zones_gone"


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import zones_gone
    src = await _mock_source(db)
    if src is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    st = json.loads(src.settings or "{}")
    if st.get(FLAG) and not reset:
        return ["  allaqachon qo'yilgan — sinovchi holatiga tegilmadi (qayta: `python -m app.scenarios zones_gone --reset`)"]
    zones = list((await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.name.like("[TEST]%")))).scalars())
    if not zones:
        return ["  ! [TEST] geozonalari bazada yo'q — avval `python -m app.scenarios zone_pick`"]
    total = (await db.execute(select(func.count()).where(Geozone.source_id == src.id, Geozone.is_active.is_(True)))).scalar_one()
    for g in zones:  # tasdiqlangandan keyin --reset: qayta faol + belgi
        g.is_active, g.gone_at = True, None
    ids = [g.id for g in zones]
    for o in (await db.execute(select(GpsObject).where(GpsObject.geozone_id.in_(ids)))).scalars():
        o.is_active = True
    await db.flush()
    hold = {(g.ext_resource_id, g.ext_id) for g in zones}
    from app.db.base import utcnow
    now = utcnow()
    for g in zones:
        g.gone_at = now
    await zones_gone.after_sync(db, src, hold, len(hold), True, max(total, len(hold)))
    st = json.loads(src.settings or "{}")
    st[FLAG] = True
    src.settings = json.dumps(st, ensure_ascii=False)
    await db.commit()
    return [f"  {len(zones)} ta [TEST] geozona «SmartGPS'da yo'q, CRM'da saqlab turilibdi» holatida ({src.server})",
            "  kutiladi: Admin › Geozonalar › GPS ulanishlari — sariq ogohlantirish, «Tasdiqlash (o'chirish)» va «Saqlab turish»;",
            "  Vaziyat paneli — «SmartGPS'da geozonalar ommaviy yo'qoldi»; csw.gps rahbari bo'lsa — bildirishnoma;",
            "  «Saqlab turish» — ko'k ogohlantirish; «Tasdiqlash» — [TEST] geozonalar faolsiz (Joylashuvni tasdiqlashda chiqmaydi);",
            "  «Sinxronlash» — gps-mock'da bor bo'lgani uchun belgi o'zi olinadi va geozonalar qaytadi"]
