"""Reestrni serverdagi papkadan bazaga yuklash (R1, qaror 2026-12-12): admin panelida Excel yuklash shart emas.

    python -m app.registry_load /reestr --dry-run            # hech narsa yozilmaydi — faqat sonlar
    python -m app.registry_load /reestr                       # yozish (merge — takroriy ishga tushirish xavfsiz)
    python -m app.registry_load /reestr --map map.json        # tuman / ustunlarni qo'lda moslash
    python -m app.registry_load --from-customers              # bazadagi STIR'li korxonalar → reestr (0059 ham qiladi)

Prod'da (api rasmi, papka faqat o'qish uchun ulanadi):
    ../dc run --rm -v /opt/csw/reestr:/reestr:ro api python -m app.registry_load /reestr --dry-run

Har fayl / varaq — `registry_import.parse` (admin panelidagi bilan bir xil); tuman — varaq yoki fayl nomidan
(`_suggest`), topilmasa `--map`. Natija — faqat agregat (nom va STIR chiqarilmaydi). Haqiqiy fayllar repoda saqlanmaydi.

map.json: {"fayl.xlsx": {"0": {"district": "Tuman nomi yoki id", "mapping": {"header_row": 2, "cols": {"stir": 1, "name": 2, "oked": 5}}},
                          "1": {"skip": true}}}   # varaq indeksi 0 dan; skip — yig'ma / keraksiz varaq
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import District, User
from app.models.enums import Role
from app.services import registry_import as svc
from app.services import registry_sync

EXT = {".xlsx", ".xls", ".csv", ".xlsm"}


def _district(v, ds: list[District]) -> int | None:
    if v is None:
        return None
    if isinstance(v, int) or str(v).isdigit():
        return int(v) if any(d.id == int(v) for d in ds) else None
    key = svc._key(str(v))
    hits = [d for d in ds if svc._key(d.name) == key]
    return hits[0].id if len(hits) == 1 else None


async def run(folder: str | None, dry: bool, map_file: str | None, as_user: str | None, mode: str, from_customers: bool, out=print,
              maker=None) -> int:
    """0 — muvaffaqiyat; 1 — tanilmagan / tumansiz varaq bor (yozishda bunday varaqlar o'tkazib yuboriladi)."""
    rc = 0
    mp: dict = json.loads(Path(map_file).read_text(encoding="utf-8")) if map_file else {}
    async with (maker or SessionLocal)() as db:
        ds = await svc.districts(db)
        names = {d.id: d.name for d in ds}
        actor = None
        if not dry and folder:
            q = select(User).where(User.role == Role.admin, User.is_active.is_(True))
            if as_user:
                q = select(User).where(User.username == as_user)
            actor = (await db.execute(q.order_by(User.id))).scalars().first()
            if actor is None:
                out("XATO: admin foydalanuvchi topilmadi (--as login)")
                return 2
        files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in EXT and not p.name.startswith("~$")) if folder else []
        tot = {"files": 0, "sheets": 0, "valid": 0, "idle": 0, "with_oked": 0, "added": 0, "updated": 0, "removed": 0, "skipped": 0}
        seen: dict[int, str] = {}
        for p in files:
            fm = mp.get(p.name, {})
            mapping = {k: v["mapping"] for k, v in fm.items() if isinstance(v, dict) and v.get("mapping")}
            try:
                sheets = svc.parse(p.name, p.read_bytes(), mapping or None)
            except Exception as e:  # noqa: BLE001 — bitta buzuq fayl qolganini to'xtatmaydi
                out(f"[{p.name}] o'qib bo'lmadi: {type(e).__name__}")
                rc, tot["skipped"] = 1, tot["skipped"] + 1
                continue
            tot["files"] += 1
            for sh in sheets:
                if fm.get(str(sh.index), {}).get("skip"):  # yig'ma / keraksiz varaq — ongli ravishda o'tkaziladi
                    continue
                if sh.layout is None and not sh.total:
                    if sh.head and any(any(c for c in r) for r in sh.head):
                        out(f"[{p.name} #{sh.index} «{sh.title}»] TANILMADI (STIR ustuni yo'q) — --map bilan ustunlarni bering")
                        rc, tot["skipped"] = 1, tot["skipped"] + 1
                    continue
                did = _district(fm.get(str(sh.index), {}).get("district"), ds) or svc._suggest(sh.title, p.name, ds)
                idle = sum(x["status"] == "idle" for x in sh.rows)
                oked = sum(bool(x["oked"]) for x in sh.rows)
                line = (f"[{p.name} #{sh.index} «{sh.title}»] → {names.get(did, 'TUMAN ANIQLANMADI')}: qator {sh.total}, to'g'ri {len(sh.rows)} "
                        f"(faoliyatsiz {idle}), OKED bilan {oked}, xato {sh.errors}, takror {sh.duplicates}, tugatilgan {len(sh.liquidated)}")
                if did is None:
                    out(line + " — --map bilan tumanni bering")
                    rc, tot["skipped"] = 1, tot["skipped"] + 1
                    continue
                if did in seen:
                    out(line + f" — DIQQAT: bu tuman «{seen[did]}» da ham bor (merge — qo'shiladi)")
                seen[did] = f"{p.name} #{sh.index}"
                tot["sheets"] += 1
                tot["valid"] += len(sh.rows)
                tot["idle"] += idle
                tot["with_oked"] += oked
                if dry:
                    out(line)
                    continue
                b = await svc.apply(db, actor, p.name, sh, did, mode)
                await db.commit()
                tot["added"] += b.added
                tot["updated"] += b.updated
                tot["removed"] += b.removed
                out(line + f" — yozildi: +{b.added}, yangilandi {b.updated}, o'chirildi {b.removed}")
        if from_customers and not dry:
            r = await db.run_sync(lambda s: registry_sync.backfill(s.connection()))
            await db.commit()
            out(f"Korxonalardan: qo'shildi {r['added']}, yangilandi {r['updated']}, reestrda bor {r['kept']}")
        if folder:
            out(("SINOV (yozilmadi): " if dry else "JAMI: ") + ", ".join(f"{k} {v}" for k, v in tot.items()))
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.registry_load", description="Reestr fayllari papkasi → registry_entities")
    ap.add_argument("folder", nargs="?", help="reestr fayllari papkasi (.xlsx / .xls / .csv)")
    ap.add_argument("--dry-run", action="store_true", help="yozmaydi, faqat sonlar")
    ap.add_argument("--map", help="JSON: fayl → varaq → tuman / ustunlar")
    ap.add_argument("--as", dest="as_user", help="yuklovchi admin logini (standart — birinchi faol admin)")
    ap.add_argument("--mode", choices=("merge", "replace"), default="merge")
    ap.add_argument("--from-customers", action="store_true", help="bazadagi STIR'li korxonalarni ham reestrga qo'shish")
    a = ap.parse_args(argv)
    if not a.folder and not a.from_customers:
        ap.error("papka yoki --from-customers kerak")
    if a.folder and not Path(a.folder).is_dir():
        ap.error(f"papka topilmadi: {a.folder}")
    return asyncio.run(run(a.folder, a.dry_run, a.map, a.as_user, a.mode, a.from_customers))


if __name__ == "__main__":
    sys.exit(main())
