"""Ssenariy `geozone_writes` (G1b-4, 2026-12-23): geozonalarni SmartGPS'ga yozish — `geozone_requests` ssenariysidan keyin.

gps-mock ulanishiga yozish tokeni va turlar bo'yicha guruhlar avtomatik qo'yiladi (haqiqiy ulanishga tegilmaydi). «[TEST] Yozish»
papkasida: «[TEST] Farqli» — SmartGPS'da qo'lda o'zgargan (farq), «[TEST] Xatoli» — 5 urinishdan keyin xato («Qayta yuborish» yozadi),
«[TEST] Tiklanadigan» — o'chirilgan, Tarixdan tiklanadi. Qayta ishga tushsa tegmaydi; `--reset` — boshlang'ich holatga.
FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import delete, select

from app.db.base import utcnow
from app.gps import mock_server
from app.models import Geozone, GeozoneFolder, GeozoneFolderItem, GeozoneRequest, GeozoneWrite
from app.scenarios.geozone_requests import _sq
from app.scenarios.zone_pick import _center, _mock_source, _user

TITLE = "SmartGPS'ga yozish: farq, xato, «Tiklash»"
FOLDER = "[TEST] Yozish"
GROUPS = {"msp": 1, "kon": 2, "poligon": mock_server.SCENARIO_GROUP, "other": mock_server.SCENARIO_GROUP}


def _connect(src) -> str:
    """Mock yozish tokeni — worker keyingi aylanishda tekshirib, resurs va guruhlar ro'yxatini o'qiydi."""
    from app.core import secretbox
    from app.gps import tokens
    from app.gps.objects import settings_of
    s = settings_of(src)
    s.setdefault("zone_groups", GROUPS)
    s.setdefault("default_group_id", mock_server.SCENARIO_GROUP)
    src.settings = json.dumps(s, ensure_ascii=False)
    if tokens.enc(src, "write") and src.write_token_status == "ok":
        return "  yozish tokeni ulangan"
    if not secretbox.available():
        return "  ! GPS_ENC_KEY yo'q — yozish tokeni qo'yilmadi (o'zgarishlar CRM'da kutib turadi)"
    tokens.set_slot(src, "write", token_enc=secretbox.encrypt(mock_server.MOCK_WRITE_TOKEN), status_="pending", set_at=utcnow())
    return "  gps-mock yozish tokeni qo'yildi — worker 1 daqiqa ichida ulaydi"


async def _drift_zone(db, src, transport) -> Geozone | None:
    q = select(Geozone).where(Geozone.source_id == src.id, Geozone.ext_resource_id != 0, Geozone.ext_id == mock_server.DRIFT_ZONE, Geozone.is_active.is_(True))
    g = (await db.execute(q)).scalar_one_or_none()
    if g is None:  # worker hali sinxronlamagan
        from app.gps.sync import sync_source
        await db.commit()
        await sync_source(db, src, transport=transport)
        g = (await db.execute(q)).scalar_one_or_none()
    return g


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import zone_requests as zr, zone_tree, zone_writes as zw
    from app.services.gps.importer import _versions
    src = await _mock_source(db)
    gps = await _user(db, "csw.gps")
    if src is None or gps is None:
        return ["  ! gps-mock ulanishi yoki csw.gps yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    out = [_connect(src)]
    did = src.district_id
    df = (await zone_tree.ensure_skeleton(db))[did]
    f = (await db.execute(select(GeozoneFolder).where(GeozoneFolder.district_id == did, GeozoneFolder.name == FOLDER).limit(1))).scalar_one_or_none()
    if f is not None and not reset:
        await db.commit()
        return [*out, "  allaqachon bor — sinovchi holatiga tegilmadi (qayta: `python -m app.scenarios geozone_writes --reset`)"]
    if f is None:
        f = GeozoneFolder(parent_id=df.id, name=FOLDER, level="group", district_id=did, region_id=df.region_id)
        db.add(f)
        await db.flush()
    la, ln = _center()
    la, ln = la - 0.024, ln
    names = ["[TEST] Xatoli", "[TEST] Tiklanadigan"]
    # --reset: avvalgilari chetga (SmartGPS'dagisi bo'lsa — navbat orqali o'chiriladi)
    old = list((await db.execute(select(Geozone).join(GeozoneFolderItem, GeozoneFolderItem.geozone_id == Geozone.id)
                                 .where(GeozoneFolderItem.folder_id == f.id, Geozone.name.in_(names)))).scalars())
    for g in old:
        await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.id, GeozoneFolderItem.geozone_id == g.id))
        await db.execute(delete(GeozoneRequest).where(GeozoneRequest.geozone_id == g.id))
        w = await zw.row_of(db, g.id)
        if w is not None and w.state == "drift":
            w.state = "pending"
        if g.is_active:
            g.is_active, g.crm_state = False, "deleted"
            await zw.enqueue(db, g, gps.id)
    await _versions(db, old, set(), False) if old else None
    zones = {}
    for i, (name, state) in enumerate(zip(names, ("new", "deleted"))):
        g = Geozone(source_id=src.id, ext_resource_id=0, ext_id=await zw.next_new_id(db, src.id), color=zr.NEW_COLOR, crm_type="other",
                    crm_state=state, is_active=state != "deleted")
        zr._put(g, {"name": name, "kind": "polygon", "coords": _sq(la, ln + 0.006 * (i + 1), 0.001), "radius": None, "width": None})
        db.add(g)
        await db.flush()
        await _versions(db, [g], {id(g)}, False)
        db.add(GeozoneFolderItem(folder_id=f.id, geozone_id=g.id))
        zones[name] = g
    now = utcnow()
    b, c = (zones[n] for n in names)
    a = await _drift_zone(db, src, transport)
    if a is None:
        out.append(f"  ! gps-mock'da «[TEST] Farqli» ({mock_server.DRIFT_ZONE}) yo'q — GPS_MOCK_SCENARIOS=1 bormi? Farq sinovi o'tkazib yuborildi")
    else:  # SmartGPS'dagi hozirgi shakli — «qo'lda o'zgargan», CRM'dagisi — boshqa kvadrat
        remote = zr.shape_of(a) | {"color": a.color}
        a.ext_hash, a.crm_state = a.hash, "edited"
        crm = next(x for x in (_sq(la, ln + 0.0006, 0.0015), _sq(la, ln - 0.0006, 0.0013)) if x != remote["coords"])
        zr._put(a, zr.shape_of(a) | {"coords": crm})
        await _versions(db, [a], set(), False)
        await db.execute(delete(GeozoneWrite).where(GeozoneWrite.geozone_id == a.id))
        db.add(GeozoneWrite(geozone_id=a.id, op="update", state="drift", remote_shape=json.dumps(remote, ensure_ascii=False),
                            requested_by_id=gps.id, requested_at=now, last_error="SmartGPS'da qo'lda o'zgartirilgan"))
        if await db.get(GeozoneFolderItem, (f.id, a.id)) is None:
            db.add(GeozoneFolderItem(folder_id=f.id, geozone_id=a.id))
    db.add(GeozoneWrite(geozone_id=b.id, op="create", state="error", attempts=5, requested_by_id=gps.id, requested_at=now,
                        last_error="tarmoq xatosi: ReadTimeout (sinov)"))
    db.add(GeozoneWrite(geozone_id=c.id, op="delete", state="ok", requested_by_id=gps.id, requested_at=now, written_at=now))
    db.add(GeozoneRequest(kind="delete", state="applied", via="approval", district_id=did, geozone_id=c.id, name=c.name, old_shape=zr._dump(zr.shape_of(c)),
                          note="Obyekt yopilgan deb o'ylangan", created_by_id=gps.id, created_at=now - timedelta(hours=1), decided_by_id=gps.id, decided_at=now))
    await db.commit()
    return [*out, "  «[TEST] Farqli» (farq), «[TEST] Xatoli» (xato), «[TEST] Tiklanadigan» (o'chirilgan)",
            "  kutiladi (GPS rahbari › «Geozona so'rovlari» › «SmartGPS»): farq 1, xato 1; Tarix — «[TEST] Tiklanadigan» › «Tiklash»"]
