"""Ssenariy `geozone_requests` (G1b-3, 2026-12-23): geozona tahriri va tasdig'i — `geozones` ssenariysidan keyin.

«[TEST] Tahrir» papkasi va undagi CRM geozonalari (SmartGPS'da yo'q, ext_id -1001…): «[TEST] Tahrir poligon», «[TEST] Tahrir doira»,
«[TEST] Tahrir chiziq» — erkin sinash uchun; «[TEST] So'rovli poligon» (o'zgartirish so'rovi), «[TEST] O'chiriladigan» (o'chirish so'rovi);
yaratish so'rovi — «[TEST] Yangi nuqta» (doira). Hammasi csw.gps nomidan. «Test MFY-1» — csw.gps'ga «Bir marta» ruxsati.
Qayta ishga tushsa tegmaydi; `--reset` — shu geozonalar va so'rovlar boshlang'ich holatga. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

from sqlalchemy import delete, select

from app.models import Geozone, GeozoneFolder, GeozoneFolderItem, GeozoneGrant, GeozoneRequest
from app.scenarios.zone_pick import _center, _mock_source, _user

TITLE = "Geozona tahriri: so'rovlar, tasdiq, «Bir marta»"
FOLDER = "[TEST] Tahrir"


def _sq(lat: float, lng: float, d: float) -> list:
    p = [[round(lng + x * d * 1.3, 6), round(lat + y * d, 6)] for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return [*p, p[0]]


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import zone_requests as zr, zone_tree
    from app.services.gps.importer import _versions
    src = await _mock_source(db)
    gps = await _user(db, "csw.gps")
    if src is None or gps is None:
        return ["  ! gps-mock ulanishi yoki csw.gps yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    did = src.district_id
    df = (await zone_tree.ensure_skeleton(db))[did]
    f = (await db.execute(select(GeozoneFolder).where(GeozoneFolder.district_id == did, GeozoneFolder.name == FOLDER).limit(1))).scalar_one_or_none()
    if f is not None and not reset:
        return ["  allaqachon bor — sinovchi holatiga tegilmadi (qayta: `python -m app.scenarios geozone_requests --reset`)"]
    if f is None:
        f = GeozoneFolder(parent_id=df.id, name=FOLDER, level="group", district_id=did, region_id=df.region_id)
        db.add(f)
        await db.flush()
    la, ln = _center()
    la -= 0.012
    shapes = {
        -1001: ("[TEST] Tahrir poligon", "polygon", _sq(la, ln, 0.0012), None, None),
        -1002: ("[TEST] Tahrir doira", "circle", [round(ln + 0.006, 6), round(la, 6)], 120.0, None),
        -1003: ("[TEST] Tahrir chiziq", "line", [[round(ln + 0.01, 6), round(la - 0.001, 6)], [round(ln + 0.012, 6), round(la, 6)],
                                                 [round(ln + 0.014, 6), round(la + 0.001, 6)]], None, 20.0),
        -1004: ("[TEST] So'rovli poligon", "polygon", _sq(la - 0.005, ln, 0.001), None, None),
        -1005: ("[TEST] O'chiriladigan", "polygon", _sq(la - 0.005, ln + 0.006, 0.0008), None, None),
    }
    have = {g.ext_id: g for g in (await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.ext_resource_id == 0,
                                                                         Geozone.ext_id.in_(list(shapes))))).scalars()}
    await db.execute(delete(GeozoneRequest).where(GeozoneRequest.district_id == did, GeozoneRequest.name.like("[TEST]%")
                                                  | GeozoneRequest.geozone_id.in_([g.id for g in have.values()] or [-1])))
    zones, fresh = {}, set()
    for ext, (name, kind, coords, radius, width) in shapes.items():
        g = have.get(ext)
        if g is None:
            g = Geozone(source_id=src.id, ext_resource_id=0, ext_id=ext, color=zr.NEW_COLOR)
            fresh.add(id(g))
        g.is_active, g.crm_state, g.gone_at = True, "new", None
        zr._put(g, {"name": name, "kind": kind, "coords": coords, "radius": radius, "width": width})
        db.add(g)
        zones[ext] = g
    await db.flush()
    await _versions(db, list(zones.values()), fresh, False)
    items = set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == f.id))).scalars())
    db.add_all([GeozoneFolderItem(folder_id=f.id, geozone_id=g.id) for g in zones.values() if g.id not in items])

    def req(kind: str, name: str, g: Geozone | None, new: dict | None, note: str) -> None:
        db.add(GeozoneRequest(kind=kind, state="pending", via="approval", open_key=f"g{g.id}" if g else None, district_id=did,
                              geozone_id=g.id if g else None, folder_id=None if g else f.id, name=name, old_shape=zr._dump(zr.shape_of(g)) if g else None,
                              new_shape=zr._dump(new), base_hash=g.hash if g else None, note=note, created_by_id=gps.id))

    big = _sq(la - 0.005, ln + 0.0004, 0.0015)
    req("update", "[TEST] So'rovli poligon", zones[-1004], {**zr.shape_of(zones[-1004]), "coords": big}, "Obyekt kengaygan, chegarasi yangilandi")
    req("delete", "[TEST] O'chiriladigan", zones[-1005], None, "Obyekt yopilgan, geozona endi kerak emas")
    req("create", "[TEST] Yangi nuqta", None, {"name": "[TEST] Yangi nuqta", "kind": "circle", "coords": [round(ln + 0.012, 6), round(la - 0.005, 6)],
                                               "radius": 80.0, "width": None}, "")
    m1 = (await db.execute(select(GeozoneFolder).where(GeozoneFolder.district_id == did, GeozoneFolder.name == "Test MFY-1",
                                                       GeozoneFolder.mahalla_id.is_not(None)).limit(1))).scalar_one_or_none()
    if m1 is not None:
        await db.execute(delete(GeozoneGrant).where(GeozoneGrant.folder_id == m1.id, GeozoneGrant.used_at.is_(None)))
        db.add(GeozoneGrant(folder_id=m1.id, user_id=gps.id, granted_by_id=gps.id))
    await db.commit()
    return ["  5 ta geozona, 3 ta so'rov (o'zgartirish, o'chirish, yaratish)" + (", «Test MFY-1» — «Bir marta» ruxsati" if m1 else ""),
            "  kutiladi (csw.gps): «[TEST] O'chiriladigan» ko'rinmaydi; «So'rovlar»da 3 ta; GPS rahbari › «Geozona so'rovlari» — 1 / 1 / 1"]
