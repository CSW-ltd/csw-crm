"""Ssenariy `geozone_rules` (G1b-2, 2026-12-23): geozona huquqlari — `geozones` ssenariysining [TEST] papkalarida tayyor qoidalar.

- «[TEST] Bozorlar»: barcha dispetcherlar — O'chirish TAQIQ (o'zi va ichidagilar); «[TEST] Qator A»: csw.gps — O'chirish RUXSAT;
- «[TEST] Yuridiklar»: csw.gps — O'zgartirish TAQIQ (faqat o'zi);
- «[TEST] Yopiq papka» (yangi): barcha dispetcherlar — Ko'rish TAQIQ; ichida «[TEST] Uzoq Ombor» (yashirin) va «[TEST] Band Obyekt»
  (csw.gps — Ko'rish RUXSAT, geozonaning o'zida);
- «Test MFY-2» mahallasi: csw.gps — Yaratish RUXSAT (boshqa mahallalarda sukut — yopiq).
Qayta ishga tushsa tegmaydi; `--reset` — faqat [TEST] / Test MFY nishonlaridagi qoidalar va «[TEST] Yopiq papka». SUN'IY MA'LUMOT."""
from __future__ import annotations

from sqlalchemy import delete, select

from app.models import Geozone, GeozoneFolder, GeozoneFolderItem, GeozoneRule
from app.scenarios.zone_pick import _mock_source, _user

TITLE = "Geozona huquqlari: papka / geozona × xodim × amal"
CLOSED = "[TEST] Yopiq papka"


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import zone_tree
    src = await _mock_source(db)
    if src is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    did = src.district_id
    df = (await zone_tree.ensure_skeleton(db))[did]
    folders = {f.name: f for f in (await db.execute(select(GeozoneFolder).where(
        GeozoneFolder.district_id == did, GeozoneFolder.geozone_group_id.is_(None),
        GeozoneFolder.name.like("[TEST]%") | GeozoneFolder.name.like("Test MFY%")))).scalars()}
    zones = {g.ext_id: g.id for g in (await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.name.like("[TEST]%")))).scalars()}
    if CLOSED in folders and not reset:
        return ["  allaqachon bor — sinovchi holatiga tegilmadi (qayta: `python -m app.scenarios geozone_rules --reset`)"]
    if "[TEST] Qator A" not in folders or not {205, 207} <= set(zones):
        return ["  ! [TEST] papkalari yoki geozonalari yo'q — avval `python -m app.scenarios zone_pick` va `geozones --reset`"]
    await db.execute(delete(GeozoneRule).where(GeozoneRule.folder_id.in_([f.id for f in folders.values()])
                                               | GeozoneRule.geozone_id.in_(list(zones.values()))))
    f = folders.get(CLOSED)
    if f is None:
        f = GeozoneFolder(parent_id=df.id, name=CLOSED, level="group", district_id=did, region_id=df.region_id)
        db.add(f)
        await db.flush()
        folders[CLOSED] = f
    await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.id))
    db.add_all([GeozoneFolderItem(folder_id=f.id, geozone_id=zones[e]) for e in (205, 207)])
    gps = await _user(db, "csw.gps")

    def rule(action: str, allow: bool, *, folder: str | None = None, ext: int | None = None, me: bool = False, scope: str = "both") -> None:
        if (me and gps is None) or (folder is not None and folder not in folders):
            return
        tid = folders[folder].id if folder else zones[ext]
        uid = gps.id if me else None
        db.add(GeozoneRule(rule_key=f"{'f' if folder else 'g'}{tid}:{uid or 'all'}:{action}", folder_id=tid if folder else None,
                           geozone_id=None if folder else tid, user_id=uid, action=action, allow=allow, scope=scope if folder else "self"))

    rule("delete", False, folder="[TEST] Bozorlar")
    rule("delete", True, folder="[TEST] Qator A", me=True)
    rule("edit", False, folder="[TEST] Yuridiklar", me=True, scope="self")
    rule("view", False, folder=CLOSED)
    rule("view", True, ext=207, me=True)
    rule("create", True, folder="Test MFY-2", me=True)
    await db.commit()
    return ["  6 ta qoida qo'yildi" if gps else "  ! csw.gps yo'q — faqat umumiy qoidalar",
            "  kutiladi (csw.gps › Geozonalar): «[TEST] Yuridiklar» — nomini o'zgartirish yo'q; «[TEST] Bozorlar» va «[TEST] Markaziy bozor» —",
            "  o'chirish yo'q, «[TEST] Qator A» — o'chirish bor; «[TEST] Yopiq papka»da faqat «[TEST] Band Obyekt», «[TEST] Uzoq Ombor»",
            "  qidiruvda ham chiqmaydi; «Test MFY-2»da yangi ichki guruh ochiladi, «Test MFY-1»da — yo'q;",
            "  «[TEST] Markaziy bozor»ni «[TEST] Bozorlar»dan tashqariga ko'chirish — «cheklovni chetlab o'tadi» xatosi"]
