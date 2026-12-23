"""Ssenariy `two_districts` (M2, 2026-12-23): bir nechta tumanli dispetcher — csw.gps'ga ikkinchi, sun'iy mahallali tuman.

Ikkinchi tuman — gps-mock tumani bilan bir viloyatdagi, GPS ulanishi yo'q birinchi tuman. Unga FAOLSIZ sun'iy ulanish («[TEST] ikkinchi
tuman» — worker unga chiqmaydi) va uch qo'shni mahalla chegarasi («[TEST] Qo'shni MFY-1…3») yaratiladi; tuman chizmasi ataylab yo'q —
xarita chegarasi mahallalardan olinadi. Joyi — birinchi tuman markazidan ~16 km sharqda. Qayta ishga tushsa tegmaydi; `--reset` —
mahallalar va chegaralar faol holatga qaytadi. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select

from app.models import District, Geozone, GpsSource, Mahalla, MahallaGeozone
from app.scenarios.zone_pick import _center, _grant, _mock_source, _user

TITLE = "Bir nechta hudud: ikkinchi tuman chegarasi mahallalardan"
ACCOUNT = "[TEST] ikkinchi tuman"
D = 0.022


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    main = await _mock_source(db)
    if main is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    out: list[str] = []
    src = (await db.execute(select(GpsSource).where(GpsSource.account == ACCOUNT))).scalar_one_or_none()
    if src is None:
        first = await db.get(District, main.district_id)
        busy = select(GpsSource.district_id).where(GpsSource.district_id.is_not(None))
        d = (await db.execute(select(District).where(District.region_id == first.region_id, District.is_active.is_(True),
                                                     District.id.not_in(busy)).order_by(District.id).limit(1))).scalar_one_or_none()
        if d is None:
            return ["  ! shu viloyatda GPS ulanishsiz ikkinchi tuman yo'q — o'tkazib yuborildi"]
        src = GpsSource(system="smartgps", server="http://gps-mock:8765", account=ACCOUNT, district_id=d.id, is_active=False)
        db.add(src)
        await db.flush()
        reset = True
    district = await db.get(District, src.district_id)
    await _grant(db, await _user(db, "csw.gps"), district.id, out)
    if reset:
        lat, lng = _center()
        lng += 0.19
        for k in range(3):
            name = f"[TEST] Qo'shni MFY-{k + 1}"
            w, s = lng + (k - 1.5) * D * 1.3, lat - D + (k % 2) * 0.008
            ring = [[round(x, 6), round(y, 6)] for x, y in ((w, s), (w + D * 1.3, s), (w + D * 1.3, s + 2 * D), (w, s + 2 * D))]
            coords = json.dumps(ring)
            g = (await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.ext_id == k + 1))).scalar_one_or_none()
            if g is None:
                g = Geozone(source_id=src.id, ext_resource_id=1, ext_id=k + 1, kind="polygon", name=name, coords=coords,
                            min_lat=ring[0][1], max_lat=ring[2][1], min_lng=ring[0][0], max_lng=ring[1][0],
                            hash=hashlib.sha256(coords.encode()).hexdigest())
                db.add(g)
            g.is_active = True
            m = (await db.execute(select(Mahalla).where(Mahalla.district_id == district.id, Mahalla.name == name))).scalar_one_or_none()
            if m is None:
                m = Mahalla(district_id=district.id, name=name, name_key=f"test qoshni {k + 1}", source_id=src.id)
                db.add(m)
            m.is_active = True
            await db.flush()
            if await db.get(MahallaGeozone, (m.id, g.id, "boundary")) is None:
                db.add(MahallaGeozone(mahalla_id=m.id, geozone_id=g.id, role="boundary"))
        out.append(f"  «{district.name}»: 3 ta sun'iy mahalla chegarasi")
    else:
        out.append("  allaqachon bor — tegilmadi")
    await db.commit()
    return [*out, f"  kutiladi (csw.gps): tuman tanlovida «{district.name}» ham bor; «Barcha tumanlarim»da xaritada faqat ikki hudud, "
                  "nomlari bilan, orasi och fon"]
