"""Ssenariy `geozones` (2026-12-22): dispatch «Geozonalar» — guruh daraxti.

gps-mock ulanishli tumanda: Respublika › Viloyat › Tuman (avtomatik), SmartGPS guruhlari avto papka bo'lib (jumladan
«[TEST] YURIDIKLAR»), va qo'lda tuzilgan 7 bo'g'inli `[TEST]` zanjir: Tuman › [TEST] Yuridiklar › [TEST] Bozorlar ›
[TEST] Markaziy bozor › [TEST] Qator A. «[TEST] Bog'bon Savdo» ikki guruhda (bir nechta guruh). G1b-1: «[TEST] Markaziy bozor»
guruhining o'z chizmasi — «[TEST] Katta Bozor» (320 nuqtali poligon); mahallalar (Test MFY-…) — avto papkalar (chegara — chizma,
tayoqchalar ichida); «Joylashtirish» — Test МСП / konteynerlar «Test MFY-1» ichiga taklif qilinadi. Qayta ishga tushsa tegmaydi; `--reset` — faqat shu tumandagi qo'lda yaratilgan `[TEST]` guruhlarni qayta tuzadi.
FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

from sqlalchemy import delete, select

from app.models import Geozone, GeozoneFolder, GeozoneFolderItem
from app.scenarios.zone_pick import _mock_source

TITLE = "Geozonalar sahifasi: cheksiz guruh daraxti"
CHAIN = ["[TEST] Yuridiklar", "[TEST] Bozorlar", "[TEST] Markaziy bozor", "[TEST] Qator A"]
ITEMS = {"[TEST] Yuridiklar": [201, 208], "[TEST] Qator A": [201, 202]}
SHAPE = ("[TEST] Markaziy bozor", 206)


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services.gps import zone_tree
    src = await _mock_source(db)
    if src is None:
        return ["  ! gps-mock'ga ulangan GPS ulanishi yo'q — o'tkazib yuborildi (avval zone_pick ssenariysi)"]
    dists = await zone_tree.ensure_skeleton(db)
    await zone_tree.sync_groups(db, src)
    df = dists[src.district_id]
    mine = list((await db.execute(select(GeozoneFolder).where(GeozoneFolder.district_id == src.district_id, GeozoneFolder.auto.is_(False),
                                                              GeozoneFolder.level == "group", GeozoneFolder.name.like("[TEST]%")))).scalars())
    if mine and not reset:
        await db.commit()
        return ["  allaqachon bor — sinovchi holatiga tegilmadi (qayta: `python -m app.scenarios geozones --reset`)"]
    if mine:
        ids = [f.id for f in mine]
        await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id.in_(ids)))
        for f in sorted(mine, key=lambda f: -f.id):  # bolalardan boshlab
            for c in (await db.execute(select(GeozoneFolder).where(GeozoneFolder.parent_id == f.id))).scalars():
                if c.id not in ids:
                    c.parent_id = df.id
            await db.flush()
            await db.delete(f)
            await db.flush()
    zones = {g.ext_id: g.id for g in (await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.name.like("[TEST]%")))).scalars()}
    parent, made = df.id, {}
    for name in CHAIN:
        f = GeozoneFolder(parent_id=parent, name=name, level="group", district_id=src.district_id, region_id=df.region_id)
        db.add(f)
        await db.flush()
        made[name], parent = f.id, f.id
    n = 0
    for name, exts in ITEMS.items():
        for e in exts:
            if e in zones:
                db.add(GeozoneFolderItem(folder_id=made[name], geozone_id=zones[e]))
                n += 1
    if SHAPE[1] in zones and (await db.execute(select(GeozoneFolder).where(GeozoneFolder.geozone_id == zones[SHAPE[1]]))).scalar_one_or_none() is None:
        (await db.get(GeozoneFolder, made[SHAPE[0]])).geozone_id = zones[SHAPE[1]]
    await db.commit()
    out = [f"  {len(CHAIN)} ta [TEST] guruh (tuman «{df.name}» ostida, 7 bo'g'in), {n} ta geozona biriktirildi"]
    if n < 4:
        out.append("  ! [TEST] geozonalari to'liq emas — avval `python -m app.scenarios zone_pick`")
    out += ["  kutiladi: dispatch › Geozonalar — O'zbekiston Respublikasi › viloyat › tuman › [TEST] Yuridiklar › … › [TEST] Qator A;",
            "  «[TEST] YURIDIKLAR» — SmartGPS avto papkasi (nomi / tarkibi o'zgarmaydi, ko'chiriladi);",
            "  «[TEST] Bog'bon Savdo» kartasida ikki guruh yo'li; «[TEST] Markaziy bozor» chizmasi — «[TEST] Katta Bozor» (320 nuqta);",
            "  mahallalar «Test MFY-…» — chegarasi bilan papka; «Joylashtirish» — МСП / konteynerlar → «Test MFY-1»"]
    return out
