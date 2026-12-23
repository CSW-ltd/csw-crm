"""Tarixsiz faolsiz gps-mashinalarni tozalash (2026-12-19).

Cheklangan rejimdan (zaxira token boshqa akkauntniki) oldin sinxron zaxira token ko'rgan begona obyektlardan ham mashina yaratgan,
keyin ularni faolsizlantirgan. Ular ro'yxatlarda ko'rinadi va boshqa tumanlar raqamlarini egallaydi. Faqat gps-worker konteynerida:
    python -m app.gps.purge_junk --dry-run     # nima o'chishini ko'rsatadi, bazaga tegmaydi
    python -m app.gps.purge_junk               # o'chiradi

O'chiriladi: faolsiz, `origin=gps`, firmasiz mashina, agar unga hech qaysi jadval bog'lanmagan bo'lsa (grafik, texnika, qamrov,
tashrif, yo'l varaqasi, nosozlik, ko'chirish, pasport, fayl, haydovchi, ogohlantirish, arxiv ...). Mashina bilan birga faqat
`vehicle_events`, faol bo'lmagan `vehicle_links` (has_gps=False) va jonli kuzatuv qoldig'i (`vehicle_positions`, `vehicle_tracks`,
`vehicle_trail_days`) o'chadi. Bog'lanish jadvallari metadata'dan olinadi — yangi jadval qo'shilsa avtomatik «tarix» hisoblanadi."""
import argparse
import asyncio
from collections import Counter

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import Base
from app.models import District, Vehicle, VehicleLink

FREE = ("vehicle_events", "vehicle_links", "vehicle_positions", "vehicle_tracks", "vehicle_trail_days")  # mashina bilan birga o'chadi


def _refs():
    """(jadval, ustun) — vehicles.id ga bog'langan barcha ustunlar."""
    return [(t, fk.parent) for t in Base.metadata.sorted_tables for fk in t.foreign_keys
            if fk.column.table.name == "vehicles" and t.name != "vehicles"]


async def scan(db: AsyncSession) -> dict:
    """Qaytaradi: {'purge': [Vehicle], 'kept': {vehicle_id: [jadval]}}."""
    cand = {v.id: v for v in (await db.execute(select(Vehicle).where(
        Vehicle.is_active.is_(False), Vehicle.origin == "gps", Vehicle.firm_id.is_(None)))).scalars()}
    kept: dict[int, list[str]] = {}
    if cand:
        ids = list(cand)
        for t, col in _refs():
            q = select(col).where(col.in_(ids)).distinct()
            if t.name == "vehicle_links":
                q = q.where(VehicleLink.has_gps.is_(True))
            elif t.name in FREE:
                continue
            for vid in (await db.execute(q)).scalars():
                kept.setdefault(vid, []).append(t.name)
    return {"purge": [v for i, v in sorted(cand.items()) if i not in kept], "kept": kept}


async def purge(db: AsyncSession, dry_run: bool = True) -> dict:
    res = await scan(db)
    names = dict((await db.execute(select(District.id, District.name))).all())
    by_dist = Counter(names.get(v.district_id, f"#{v.district_id}") for v in res["purge"])
    why = Counter(t for ts in res["kept"].values() for t in ts)
    if not dry_run and res["purge"]:
        ids = [v.id for v in res["purge"]]
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for t, col in _refs():
                if t.name in FREE:
                    await db.execute(delete(t).where(col.in_(part)))
            await db.execute(delete(Vehicle).where(Vehicle.id.in_(part)))
        await db.commit()
    return {"purged": len(res["purge"]), "by_district": dict(by_dist), "kept": len(res["kept"]), "kept_by_table": dict(why),
            "sample": [v.plate for v in res["purge"][:10]], "dry_run": dry_run}


async def _main() -> None:
    ap = argparse.ArgumentParser(description="Tarixsiz faolsiz gps-mashinalarni o'chirish")
    ap.add_argument("--dry-run", action="store_true", help="faqat ko'rsatadi, o'chirmaydi")
    a = ap.parse_args()
    from app.db.session import SessionLocal, engine
    try:
        async with SessionLocal() as db:
            r = await purge(db, a.dry_run)
    finally:
        await engine.dispose()
    print(("SINOV — hech narsa o'chirilmadi. " if r["dry_run"] else "O'chirildi. ") + f"Mashina: {r['purged']}")
    for d, n in sorted(r["by_district"].items()):
        print(f"   {d}: {n}")
    if r["sample"]:
        print("   masalan: " + ", ".join(r["sample"]))
    print(f"Tarixi bor — qoldirildi: {r['kept']}" + (" (" + ", ".join(f"{t} {n}" for t, n in sorted(r["kept_by_table"].items())) + ")"
                                                   if r["kept_by_table"] else ""))


if __name__ == "__main__":
    asyncio.run(_main())
