"""Geozonalar guruh daraxti (G1a, qaror 2026-12-22) — dispatch «Geozonalar» sahifasi.

- Daraxt faqat CRM'da, chuqurlik cheklanmagan (SmartGPS guruhlari tekis): Respublika › Viloyat › Tuman (faol GPS ulanishli tumanlar,
  `ensure_skeleton`) › guruhlar › … . Respublika / viloyat / tuman papkalari avtomatik; ularning ostida guruh yaratish, ko'chirish,
  o'chirish — doira bo'yicha: tuman ichida — tuman GPS xodimi, rahbar, admin; respublika / viloyat ostida — faqat rahbar va admin.
- Tuman ostida har SmartGPS geozona guruhi — avto papka (`auto`, `geozone_group_id`): nomi va tarkibi har sinxronda SmartGPS'dan
  (`sync_groups`, gps-worker sinxronidan keyin), xodim uni boshqa guruh ichiga ko'chira oladi, lekin nomi / tarkibi qo'lda
  o'zgarmaydi (`folder_auto`); SmartGPS'da guruh o'chsa — oddiy guruhga aylanadi, tarkibi qoladi. Ommaviy o'chirish himoyasida
  saqlab turilgan geozona (gone_at) avto papkadan chiqmaydi.
- Bitta geozona bir nechta guruhda bo'la oladi; son — o'zida va ichidagilar bilan (takrorsiz). Hech bir guruhda bo'lmagan tuman
  geozonalari — tuman papkasida «Guruhsiz» (virtual).
- Guruh o'chirilsa (izoh ≥15) ichidagi guruh va geozonalar ota guruhga o'tadi; geozonaning o'zi o'chmaydi.
- G1b-1: tugun = papka + ixtiyoriy o'z chizmasi (`geozone_id`): respublika / viloyat / tuman chegarasi mavjud SmartGPS geozonasidan
  tanlanadi (`set_shape`), istalgan geozona «papkaga aylantiriladi» (`make_node`) — ichiga boshqa geozonalar qo'yiladi, cheksiz.
  Har mahalla — tuman ostida avto papka (`mahalla_id`): nomi va chizmasi (chegara) sinxrondan, tayoqchalar — avto tarkib (`auto`
  a'zolik, qo'lda olinmaydi), qo'lda qo'shilgan geozonalar (МСП, konteyner …) erkin. «Joylashtirish» (`placement` / `place`):
  hali tasniflanmagan geozona markazini o'z ichiga oladigan eng chuqur chizmali tugun taklif qilinadi, xodim ommaviy tasdiqlaydi.
- G1b-2: huquqlar (`zone_rules`) — ko'rinish va papka amallari rahbar qoidalari bo'yicha; yashirilgani API'dan ham chiqmaydi.
- SmartGPS'ga hech narsa yozilmaydi (geozona tahriri, tasdiq, «Tiklash» — G1b-3/4)."""
from __future__ import annotations

import json
import math
from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, forbidden, invalid, not_found
from app.models import (Customer, CustomerZone, District, Geozone, GeozoneFolder, GeozoneFolderItem, GeozoneGroup, GeozoneVersion,
                        GeozoneRule, GpsObject, GpsSource, Mahalla, MahallaGeozone, Region, User)
from app.services import access, situation
from app.services.gps import zone_rules

ROOT_NAME = "O'zbekiston Respublikasi"
NOTE_MIN = 15
SHAPES_MAX = 8000
KIND_UZ = {"polygon": "Poligon", "line": "Chiziq", "circle": "Doira"}


def _items_locked(f: GeozoneFolder) -> bool:
    """SmartGPS guruhi avto papkasi — tarkibi to'liq sinxrondan (mahalla papkasida faqat avto a'zoliklar qulflangan)."""
    return f.auto and f.geozone_group_id is not None


def _kind(f: GeozoneFolder) -> str:
    if f.auto and f.geozone_group_id is not None:
        return "sgroup"
    if f.auto and f.mahalla_id is not None:
        return "mahalla"
    return f.level


def _clean(name: str | None) -> str:
    n = " ".join((name or "").split())
    if not n:
        raise invalid("folder_name", "Guruh nomi bo'sh")
    return n[:200]


# --- daraxt skeleti va SmartGPS guruhlari --------------------------------------------------------------------------------------

async def ensure_skeleton(db: AsyncSession) -> dict[int, GeozoneFolder]:
    """Respublika › Viloyat › Tuman papkalari (faol GPS ulanishli tumanlar). Qaytaradi: {tuman id: tuman papkasi}."""
    folders = list((await db.execute(select(GeozoneFolder).where(GeozoneFolder.level.in_(["republic", "region", "district"])))).scalars())
    root = next((f for f in folders if f.level == "republic"), None)
    if root is None:
        root = GeozoneFolder(name=ROOT_NAME, level="republic", sort=0)
        db.add(root)
        await db.flush()
    regions = {f.region_id: f for f in folders if f.level == "region"}
    dists = {f.district_id: f for f in folders if f.level == "district"}
    dids = set((await db.execute(select(GpsSource.district_id).where(GpsSource.district_id.is_not(None),
                                                                     GpsSource.is_active.is_(True)))).scalars())
    missing = dids - set(dists)
    if missing:
        for d in (await db.execute(select(District).where(District.id.in_(missing)).order_by(District.name))).scalars():
            rf = regions.get(d.region_id)
            if rf is None:
                r = await db.get(Region, d.region_id)
                rf = GeozoneFolder(parent_id=root.id, name=r.name if r else f"Viloyat #{d.region_id}", level="region", region_id=d.region_id)
                db.add(rf)
                await db.flush()
                regions[d.region_id] = rf
            df = GeozoneFolder(parent_id=rf.id, name=d.name, level="district", region_id=d.region_id, district_id=d.id)
            db.add(df)
            dists[d.id] = df
        await db.flush()
    return dists


async def sync_groups(db: AsyncSession, src: GpsSource) -> dict:
    """SmartGPS geozona guruhlari → tuman ostidagi avto papkalar (nomi va tarkibi SmartGPS'dan). gps-worker sinxronidan keyin."""
    n = {"folders_new": 0, "folders_items": 0}
    if not src.district_id:
        return n
    dists = await ensure_skeleton(db)
    df = dists.get(src.district_id)
    if df is None:
        return n
    zmap = {(g.ext_resource_id, g.ext_id): g for g in (await db.execute(select(Geozone).where(Geozone.source_id == src.id))).scalars()}
    held = {g.id for g in zmap.values() if g.is_active and g.gone_at is not None}
    groups = list((await db.execute(select(GeozoneGroup).where(GeozoneGroup.source_id == src.id))).scalars())
    existing = {f.geozone_group_id: f for f in (await db.execute(select(GeozoneFolder).where(
        GeozoneFolder.geozone_group_id.in_([g.id for g in groups] or [-1])))).scalars()}
    for g in groups:
        f = existing.get(g.id)
        if not g.is_active:
            if f is not None and f.auto:
                f.auto = False  # SmartGPS'da guruh yo'q — CRM guruhi bo'lib qoladi, tarkibi saqlanadi
            continue
        if f is None:
            f = GeozoneFolder(parent_id=df.id, name=(g.name or f"#{g.ext_id}")[:200], level="group", district_id=src.district_id,
                              region_id=df.region_id, geozone_group_id=g.id, auto=True)
            db.add(f)
            await db.flush()
            n["folders_new"] += 1
        else:
            f.auto = True
            if f.name != g.name and g.name:
                f.name = g.name[:200]
        try:
            ext_ids = [int(x) for x in json.loads(g.zone_ids or "[]")]
        except (ValueError, TypeError):
            ext_ids = []
        want = {zmap[(g.ext_resource_id, e)].id for e in ext_ids if (g.ext_resource_id, e) in zmap}
        have = set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == f.id))).scalars())
        want |= have & held  # himoyada saqlab turilgani chiqmaydi
        if want != have:
            if have - want:
                await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.id,
                                                                 GeozoneFolderItem.geozone_id.in_(have - want)))
            db.add_all([GeozoneFolderItem(folder_id=f.id, geozone_id=z) for z in sorted(want - have)])
            n["folders_items"] += 1
    n.update(await _sync_mahallas(db, src.district_id, df, held))
    return n


async def _sync_mahallas(db: AsyncSession, district_id: int, df: GeozoneFolder, held: set[int]) -> dict:
    """Tuman mahallalari → avto papkalar: nomi, chizmasi (chegara), avto tarkib (tayoqchalar). Faolsiz mahalla — oddiy guruh."""
    n = {"mahalla_new": 0}
    mahs = list((await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars())
    if not mahs:
        return n
    folders = {f.mahalla_id: f for f in (await db.execute(select(GeozoneFolder).where(
        GeozoneFolder.mahalla_id.in_([m.id for m in mahs])))).scalars()}
    links: dict[int, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    act = set((await db.execute(select(Geozone.id).join(MahallaGeozone, MahallaGeozone.geozone_id == Geozone.id)
                                .where(MahallaGeozone.mahalla_id.in_([m.id for m in mahs]), Geozone.is_active.is_(True)))).scalars())
    for mid, gid, role in (await db.execute(select(MahallaGeozone.mahalla_id, MahallaGeozone.geozone_id, MahallaGeozone.role)
                                            .where(MahallaGeozone.mahalla_id.in_([m.id for m in mahs])))).all():
        if gid in act:
            links[mid][role].append(gid)
    shaped = dict((await db.execute(select(GeozoneFolder.geozone_id, GeozoneFolder.id).where(GeozoneFolder.geozone_id.is_not(None)))).all())
    for m in sorted(mahs, key=lambda m: m.name):
        f = folders.get(m.id)
        if not m.is_active:
            if f is not None and f.auto:
                f.auto = False
                await db.execute(GeozoneFolderItem.__table__.update().where(GeozoneFolderItem.folder_id == f.id).values(auto=False))
            continue
        if f is None:
            f = GeozoneFolder(parent_id=df.id, name=m.name[:200], level="group", district_id=district_id, region_id=df.region_id,
                              mahalla_id=m.id, auto=True)
            db.add(f)
            await db.flush()
            n["mahalla_new"] += 1
        else:
            f.auto, f.name = True, m.name[:200]
        bnd = sorted(links[m.id].get("boundary", []))
        if bnd and f.geozone_id not in bnd:
            free = [g for g in bnd if shaped.get(g) in (None, f.id)]
            if free:  # boshqa tugunning chizmasi bo'lgan chegara olinmaydi
                shaped.pop(f.geozone_id, None)
                f.geozone_id = free[0]
                shaped[free[0]] = f.id
        want = set(links[m.id].get("stick", [])) - {f.geozone_id}
        rows = {i.geozone_id: i for i in (await db.execute(select(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.id))).scalars()}
        for gid, it in rows.items():
            if it.auto and gid not in want and gid not in held:
                await db.delete(it)
            elif gid in want and not it.auto:
                it.auto = True
        db.add_all([GeozoneFolderItem(folder_id=f.id, geozone_id=g, auto=True) for g in sorted(want - set(rows))])
    await db.flush()
    return n


# --- o'qish ---------------------------------------------------------------------------------------------------------------------

async def _zone_districts(db: AsyncSession, dids: set[int] | None) -> dict[int, int]:
    """{geozone id: tuman id} — faol geozonalar (tumanli ulanishlar), doira bo'yicha."""
    q = (select(Geozone.id, GpsSource.district_id).join(GpsSource, GpsSource.id == Geozone.source_id)
         .where(Geozone.is_active.is_(True), GpsSource.district_id.is_not(None)))
    if dids is not None:
        q = q.where(GpsSource.district_id.in_(dids or {-1}))
    return dict((await db.execute(q)).all())


def _can_manage(user: User, f: GeozoneFolder) -> bool:
    """Guruh yaratish (shu papka ichida): tuman doirasidagi papka — GPS xodimi / rahbar / admin; respublika / viloyat — rahbar, admin."""
    if f.district_id is None:
        return access.scope(user) is None
    return access.in_scope(user, f.district_id)


def _can_edit(user: User, f: GeozoneFolder) -> bool:
    """Nomini o'zgartirish / ko'chirish / o'chirish / tarkib: faqat oddiy guruh, avto emas."""
    return f.level == "group" and _can_manage(user, f)


async def _visible(db: AsyncSession, user: User, district_id: int | None) -> tuple[list[GeozoneFolder], set[int] | None]:
    sc = access.scope(user)
    if district_id is not None:
        access.check_scope(user, district_id)
        sc = {district_id}
    folders = list((await db.execute(select(GeozoneFolder).order_by(GeozoneFolder.sort, GeozoneFolder.name, GeozoneFolder.id))).scalars())
    if sc is None:
        return folders, None
    by_id = {f.id: f for f in folders}
    keep: set[int] = set()
    for f in folders:
        if f.district_id in sc:
            keep.add(f.id)
            p = f.parent_id
            while p is not None and p not in keep:  # yo'lidagi viloyat / respublika — faqat ko'rinadi
                keep.add(p)
                p = by_id[p].parent_id if p in by_id else None
    return [f for f in folders if f.id in keep], sc


async def tree(db: AsyncSession, user: User, district_id: int | None = None) -> dict:
    await ensure_skeleton(db)
    # yangi o'rnatish: sinxron hali avto papkalarni tuzmagan bo'lsa — hozir (keyin har sinxronda worker)
    lack = set((await db.execute(select(GeozoneGroup.source_id).join(GpsSource, GpsSource.id == GeozoneGroup.source_id)
                                 .outerjoin(GeozoneFolder, GeozoneFolder.geozone_group_id == GeozoneGroup.id)
                                 .where(GeozoneGroup.is_active.is_(True), GpsSource.district_id.is_not(None),
                                        GpsSource.is_active.is_(True), GeozoneFolder.id.is_(None)))).scalars())
    # mahalla papkasi yo'q faol mahallalar (G1b-1 dan oldingi sinxron)
    lack_d = set((await db.execute(select(Mahalla.district_id).outerjoin(GeozoneFolder, GeozoneFolder.mahalla_id == Mahalla.id)
                                   .where(Mahalla.is_active.is_(True), GeozoneFolder.id.is_(None)))).scalars())
    if lack_d:
        lack |= set((await db.execute(select(GpsSource.id).where(GpsSource.district_id.in_(lack_d), GpsSource.is_active.is_(True)))).scalars())
    for sid in sorted(lack):
        await sync_groups(db, await db.get(GpsSource, sid))
    await db.commit()
    folders, sc = await _visible(db, user, district_id)
    ids = {f.id for f in folders}
    R = await zone_rules.load(db, user)
    zd = R.visible(await _zone_districts(db, sc))
    items: dict[int, set[int]] = defaultdict(set)
    for fid, gid in (await db.execute(select(GeozoneFolderItem.folder_id, GeozoneFolderItem.geozone_id))).all():
        if fid in ids and gid in zd:
            items[fid].add(gid)
    if not R.free:  # ko'rish yopiq papka — faqat ichida ko'rinadigani bo'lsa yo'l sifatida qoladi
        par = {f.id: f.parent_id for f in folders}
        keep: set[int] = set()
        for f in folders:
            if (f.district_id is not None and R.folder(f.id, "view")) or items.get(f.id) or f.geozone_id in zd:
                p = f.id
                while p is not None and p in par and p not in keep:
                    keep.add(p)
                    p = par[p]
        folders = [f for f in folders if f.id in keep]
        ids = keep
    kids: dict[int | None, list[GeozoneFolder]] = defaultdict(list)
    for f in folders:
        kids[f.parent_id if f.parent_id in ids else None].append(f)
    total: dict[int, set[int]] = {}

    def walk(f: GeozoneFolder) -> set[int]:
        s = set(items.get(f.id, ()))
        for c in kids.get(f.id, []):
            s |= walk(c)
            if c.geozone_id in zd:
                s.add(c.geozone_id)
        s.discard(f.geozone_id)
        total[f.id] = s
        return s

    for f in kids[None]:
        walk(f)
    by_d: dict[int, set[int]] = defaultdict(set)
    for gid, did in zd.items():
        by_d[did].add(gid)
    held = set((await db.execute(select(Geozone.id).where(Geozone.is_active.is_(True), Geozone.gone_at.is_not(None)))).scalars())
    shape_ids = {f.geozone_id for f in folders if f.geozone_id}
    sk = dict((await db.execute(select(Geozone.id, Geozone.kind).where(Geozone.id.in_(shape_ids or {-1}), Geozone.is_active.is_(True)))).all())
    ruled: dict[int, int] = defaultdict(int)
    if R.free:
        for fid in (await db.execute(select(GeozoneRule.folder_id).where(GeozoneRule.folder_id.is_not(None)))).scalars():
            ruled[fid] += 1
    nodes = []
    for f in folders:
        man, ed = _can_manage(user, f), _can_edit(user, f)
        node = {"id": f.id, "parent_id": f.parent_id if f.parent_id in ids else None, "name": f.name, "level": f.level, "auto": f.auto,
                "kind": _kind(f), "district_id": f.district_id, "own": len(items.get(f.id, ())), "total": len(total.get(f.id, ())),
                "gone": len(total.get(f.id, set()) & held), "can_add": man and R.folder(f.id, "create"),
                "can_edit": ed and not f.auto and R.folder(f.id, "edit"), "can_delete": ed and not f.auto and R.folder(f.id, "delete"),
                "can_move": ed and R.folder(f.id, "edit"),
                "can_items": man and not _items_locked(f) and f.level not in ("republic", "region") and R.items(f.id),
                "can_shape": man and _kind(f) != "mahalla" and R.folder(f.id, "edit"), "rules": ruled.get(f.id, 0),
                "geozone_id": f.geozone_id if f.geozone_id in sk and (R.free or f.geozone_id in zd) else None,
                "shape_kind": sk.get(f.geozone_id) if R.free or f.geozone_id in zd else None}
        if f.level == "district":
            node["ungrouped"] = len(by_d.get(f.district_id, set()) - total.get(f.id, set()) - {f.geozone_id})
            node["total"] = len(by_d.get(f.district_id, set()))
        nodes.append(node)
    return {"nodes": nodes, "note_min": NOTE_MIN, "zones": len(zd), "can_rules": R.free}


async def _subtree(db: AsyncSession, root_ids: set[int]) -> set[int]:
    pairs = (await db.execute(select(GeozoneFolder.id, GeozoneFolder.parent_id))).all()
    kids: dict[int, list[int]] = defaultdict(list)
    for i, p in pairs:
        if p is not None:
            kids[p].append(i)
    out, stack = set(), list(root_ids)
    while stack:
        i = stack.pop()
        if i not in out:
            out.add(i)
            stack.extend(kids.get(i, []))
    return out


async def _layers(db: AsyncSession, gids: set[int]) -> dict[int, str]:
    """Geozona turi (xarita qatlamlari): boundary | stick | msp | kon | contract | poligon | other."""
    out: dict[int, str] = {}
    if not gids:
        return out
    from app.services.gps.connections import poligon_of
    for s in (await db.execute(select(GpsSource).where(GpsSource.district_id.is_not(None)))).scalars():
        for i in poligon_of(s):
            if i in gids:
                out[i] = "poligon"
    for gid, src, res, ext in (await db.execute(select(Geozone.id, Geozone.source_id, Geozone.ext_resource_id, Geozone.ext_id)
                                                .join(CustomerZone, (CustomerZone.source_id == Geozone.source_id)
                                                      & (CustomerZone.ext_zone_id == Geozone.ext_id))
                                                .where(Geozone.id.in_(gids), CustomerZone.state != "deleted"))).all():
        out.setdefault(gid, "contract")
    for gid, kind in (await db.execute(select(GpsObject.geozone_id, GpsObject.kind).where(GpsObject.geozone_id.in_(gids),
                                                                                          GpsObject.is_active.is_(True)))).all():
        out.setdefault(gid, kind)
    for gid, role in (await db.execute(select(MahallaGeozone.geozone_id, MahallaGeozone.role).where(MahallaGeozone.geozone_id.in_(gids)))).all():
        out.setdefault(gid, "boundary" if role == "boundary" else "stick")
    for gid, tp in (await db.execute(select(Geozone.id, Geozone.crm_type).where(Geozone.id.in_(gids), Geozone.crm_type.in_(["msp", "kon"])))).all():
        out.setdefault(gid, tp)  # CRM'da yaratilgan, SmartGPS hisobotida hali yo'q
    return out


async def shapes(db: AsyncSession, user: User, folder_ids: list[int], ungrouped: list[int]) -> dict:
    """Xarita uchun: tanlangan guruhlar (ichidagilar bilan) va tumanlarning «Guruhsiz» geozonalari."""
    sc = access.scope(user)
    for did in ungrouped:
        access.check_scope(user, did)
    zd = (await zone_rules.load(db, user)).visible(await _zone_districts(db, sc))
    want: set[int] = set()
    node_of = dict((await db.execute(select(GeozoneFolder.geozone_id, GeozoneFolder.id).where(GeozoneFolder.geozone_id.is_not(None)))).all())
    if folder_ids:
        sub = await _subtree(db, set(folder_ids))
        want |= {g for g in (await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id.in_(sub)))).scalars()
                 if g in zd}
        want |= {g for g, fid in node_of.items() if fid in sub and g in zd}  # tugunlarning o'z chizmasi
    if ungrouped:
        dfs = {f.district_id: f.id for f in (await db.execute(select(GeozoneFolder).where(GeozoneFolder.level == "district",
                                                                                          GeozoneFolder.district_id.in_(ungrouped)))).scalars()}
        dsub = await _subtree(db, set(dfs.values()))
        filed = set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id.in_(dsub or {-1})))).scalars())
        filed |= {g for g, fid in node_of.items() if fid in dsub}
        want |= {g for g, d in zd.items() if d in ungrouped and g not in filed}
    ids = sorted(want)[:SHAPES_MAX]
    layer = await _layers(db, set(ids))
    rows = []
    for i in range(0, len(ids), 900):
        for g in (await db.execute(select(Geozone).where(Geozone.id.in_(ids[i:i + 900])))).scalars():
            rows.append({"id": g.id, "name": g.name, "kind": g.kind, "coords": json.loads(g.coords), "radius": g.radius_m, "width": g.width_m,
                         "color": g.color, "layer": layer.get(g.id, "other"), "gone": g.gone_at is not None, "district_id": zd.get(g.id),
                         "node": node_of.get(g.id)})
    return {"zones": rows, "truncated": len(want) > SHAPES_MAX}


def _paths(folders: dict[int, GeozoneFolder], fids: list[int]) -> list[dict]:
    out = []
    for fid in fids:
        names, p = [], fid
        while p is not None and p in folders:
            names.append(folders[p].name)
            p = folders[p].parent_id
        f = folders.get(fid)
        out.append({"id": fid, "path": list(reversed(names)), "auto": bool(f and f.auto)})
    return sorted(out, key=lambda x: x["path"])


def _metrics(g: Geozone) -> tuple[float | None, float | None]:
    """(maydon m², perimetr / uzunlik m) — taxminiy (mahalliy tekis proyeksiya)."""
    try:
        c = json.loads(g.coords)
    except ValueError:
        return None, None
    if g.kind == "circle":
        r = g.radius_m or g.width_m or 0
        return math.pi * r * r, 2 * math.pi * r
    pts = [(float(p[1]), float(p[0])) for p in c if isinstance(p, (list, tuple)) and len(p) >= 2]
    if len(pts) < 2:
        return None, None
    lat0 = sum(p[0] for p in pts) / len(pts)
    kx, ky = 111_320 * math.cos(math.radians(lat0)), 110_540
    xy = [(p[1] * kx, p[0] * ky) for p in pts]
    length = sum(math.dist(xy[i], xy[i + 1]) for i in range(len(xy) - 1))
    if g.kind == "line":
        return None, length
    if xy[0] != xy[-1]:
        length += math.dist(xy[-1], xy[0])
    area = abs(sum(xy[i][0] * xy[(i + 1) % len(xy)][1] - xy[(i + 1) % len(xy)][0] * xy[i][1] for i in range(len(xy)))) / 2
    return area, length


async def zone(db: AsyncSession, user: User, geozone_id: int) -> dict:
    g = await db.get(Geozone, geozone_id)
    src = await db.get(GpsSource, g.source_id) if g else None
    if g is None or src is None or src.district_id is None:
        raise not_found("Geozona")
    access.check_scope(user, src.district_id)
    R = await zone_rules.load(db, user)
    if not R.zone(g.id, src.district_id, "view"):
        raise not_found("Geozona")
    layer = (await _layers(db, {g.id})).get(g.id, "other")
    from app.services.gps import zone_requests
    rights = {a: R.zone(g.id, src.district_id, a, layer) for a in zone_rules.ACTIONS}
    if not R.free and any(f.geozone_id == g.id and f.level != "group" for f in (await db.execute(select(GeozoneFolder).where(
            GeozoneFolder.geozone_id == g.id))).scalars()):  # tuman / viloyat chegarasi — faqat rahbar / admin
        rights["edit"] = rights["delete"] = False
    nrules = len((await db.execute(select(GeozoneRule.id).where(GeozoneRule.geozone_id == g.id))).all()) if R.free else 0
    folders = {f.id: f for f in (await db.execute(select(GeozoneFolder))).scalars()}
    irows = (await db.execute(select(GeozoneFolderItem.folder_id, GeozoneFolderItem.auto).where(GeozoneFolderItem.geozone_id == g.id))).all()
    fids = [fid for fid, _ in irows]
    locked = {fid for fid, au in irows if au or (fid in folders and _items_locked(folders[fid]))}
    area, per = _metrics(g)
    mq = (select(Mahalla.name, MahallaGeozone.role).join(MahallaGeozone, MahallaGeozone.mahalla_id == Mahalla.id)
          .where(MahallaGeozone.geozone_id == g.id))
    mah = [{"name": n, "role": r} for n, r in (await db.execute(mq)).all()]
    cust = (await db.execute(select(Customer.id, Customer.name, CustomerZone.linked, CustomerZone.id, Customer.lat, Customer.lng).join(CustomerZone, CustomerZone.customer_id == Customer.id)
                             .where(CustomerZone.source_id == g.source_id, CustomerZone.ext_zone_id == g.ext_id,
                                    CustomerZone.state != "deleted"))).first()
    vers = [{"from": v.valid_from.isoformat(), "to": v.valid_to.isoformat() if v.valid_to else None, "reason": v.reason, "name": v.name}
            for v in (await db.execute(select(GeozoneVersion).where(GeozoneVersion.geozone_id == g.id)
                                       .order_by(GeozoneVersion.valid_from.desc()).limit(20))).scalars()]
    d = await db.get(District, src.district_id)
    return {"id": g.id, "name": g.name, "kind": g.kind, "kind_uz": KIND_UZ.get(g.kind, g.kind), "color": g.color, "is_active": g.is_active,
            "gone_at": g.gone_at.isoformat() if g.gone_at else None, "ext_id": g.ext_id, "district_id": src.district_id,
            "district": d.name if d else None, "layer": layer, "rules": nrules,
            "rights": rights, **await zone_requests.extras(db, user, g, layer, rights),
            "area_m2": round(area) if area else None, "perimeter_m": round(per) if per else None, "radius_m": g.radius_m, "width_m": g.width_m,
            "folders": [{**p, "locked": p["id"] in locked} for p in _paths(folders, fids)], "mahallas": mah,
            "customer": {"id": cust[0], "name": cust[1], "linked": bool(cust[2]), "zone_id": cust[3], "lat": cust[4], "lng": cust[5]} if cust else None,
            "versions": vers, "updated_at": g.updated_at.isoformat() if g.updated_at else None, "coords": json.loads(g.coords),
            "node": next(({"id": f.id, "name": f.name, "path": _paths(folders, [f.id])[0]["path"]} for f in folders.values()
                          if f.geozone_id == g.id), None)}


async def search(db: AsyncSession, user: User, q: str, district_id: int | None = None) -> list[dict]:
    q = (q or "").strip()
    if len(q) < 2:
        return []
    sc = access.scope(user)
    if district_id is not None:
        access.check_scope(user, district_id)
        sc = {district_id}
    stmt = (select(Geozone, GpsSource.district_id).join(GpsSource, GpsSource.id == Geozone.source_id)
            .where(Geozone.is_active.is_(True), GpsSource.district_id.is_not(None), Geozone.name.ilike(f"%{q}%")))
    if sc is not None:
        stmt = stmt.where(GpsSource.district_id.in_(sc or {-1}))
    R = await zone_rules.load(db, user)
    rows = (await db.execute(stmt.order_by(Geozone.name).limit(50 if R.free or not R.rules else 5000))).all()
    rows = [x for x in rows if R.zone(x[0].id, x[1], "view")][:50]
    folders = {f.id: f for f in (await db.execute(select(GeozoneFolder))).scalars()}
    fmap: dict[int, list[int]] = defaultdict(list)
    for fid, gid in (await db.execute(select(GeozoneFolderItem.folder_id, GeozoneFolderItem.geozone_id).where(
            GeozoneFolderItem.geozone_id.in_([g.id for g, _ in rows] or [-1])))).all():
        fmap[gid].append(fid)
    return [{"id": g.id, "name": g.name, "kind": g.kind, "district_id": did, "folders": _paths(folders, fmap.get(g.id, []))} for g, did in rows]


# --- o'zgartirish ---------------------------------------------------------------------------------------------------------------

async def _folder(db: AsyncSession, folder_id: int) -> GeozoneFolder:
    f = await db.get(GeozoneFolder, folder_id)
    if f is None:
        raise not_found("Guruh")
    return f


def _log(db: AsyncSession, actor: User, f: GeozoneFolder, msg: str, what: str) -> None:
    situation.activity(db, "act_geozone_folder", msg, params={"folder": f.name, "what": what, "by": actor.full_name},
                       district_id=f.district_id, actor_id=actor.id)


async def create(db: AsyncSession, actor: User, parent_id: int, name: str) -> dict:
    parent = await _folder(db, parent_id)
    R = await zone_rules.load(db, actor)
    if not _can_manage(actor, parent) or not R.folder(parent.id, "create"):
        raise forbidden("Bu guruh ichida yangi guruh ochish huquqi yo'q")
    f = GeozoneFolder(parent_id=parent.id, name=_clean(name), level="group", district_id=parent.district_id, region_id=parent.region_id,
                      created_by_id=actor.id)
    db.add(f)
    await db.flush()
    _log(db, actor, f, f"Geozona guruhi yaratildi: «{f.name}» — {actor.full_name}", "create")
    await db.commit()
    return {"id": f.id}


async def update(db: AsyncSession, actor: User, folder_id: int, name: str | None, parent_id: int | None) -> dict:
    f = await _folder(db, folder_id)
    R = await zone_rules.load(db, actor)
    if not _can_edit(actor, f) or not R.folder(f.id, "edit"):
        raise forbidden("Bu guruhni o'zgartirish huquqi yo'q")
    if name is not None and _clean(name) != f.name:
        if f.auto:
            raise invalid("folder_auto", "SmartGPS guruhi — nomi va tarkibi SmartGPS'dan keladi")
        old, f.name = f.name, _clean(name)
        _log(db, actor, f, f"Geozona guruhi nomi o'zgardi: «{old}» → «{f.name}» — {actor.full_name}", "rename")
    if parent_id is not None and parent_id != f.parent_id:
        p = await _folder(db, parent_id)
        if p.id in await _subtree(db, {f.id}):
            raise invalid("folder_cycle", "Guruhni o'zining ichiga ko'chirib bo'lmaydi")
        if p.district_id != f.district_id or not _can_manage(actor, p):
            raise invalid("folder_scope", "Guruh faqat o'z tumani ichida ko'chiriladi")
        if not R.folder(p.id, "create"):
            raise forbidden("Bu guruh ichiga ko'chirish huquqi yo'q")
        f.parent_id = p.id
        await zone_rules.guard(db, actor, R)
        _log(db, actor, f, f"Geozona guruhi ko'chirildi: «{f.name}» → «{p.name}» ichiga — {actor.full_name}", "move")
    await db.commit()
    return {"id": f.id}


async def remove(db: AsyncSession, actor: User, folder_id: int, note: str) -> dict:
    f = await _folder(db, folder_id)
    R = await zone_rules.load(db, actor)
    if not _can_edit(actor, f) or not R.folder(f.id, "delete"):
        raise forbidden("Bu guruhni o'chirish huquqi yo'q")
    if f.auto:
        raise invalid("folder_auto", "SmartGPS guruhi — SmartGPS'da o'chirilsa, CRM'da oddiy guruhga aylanadi")
    text = (note or "").strip()
    if len(text) < NOTE_MIN:
        raise invalid("folder_note", f"Izoh kamida {NOTE_MIN} belgi")
    kids = list((await db.execute(select(GeozoneFolder).where(GeozoneFolder.parent_id == f.id))).scalars())
    for c in kids:
        c.parent_id = f.parent_id
    mine = set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == f.id))).scalars())
    if f.geozone_id:  # tugun chizmasi oddiy geozona bo'lib ota guruhga
        mine.add(f.geozone_id)
        f.geozone_id = None
    parent_has = set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == f.parent_id))).scalars())
    db.add_all([GeozoneFolderItem(folder_id=f.parent_id, geozone_id=g, added_by_id=actor.id) for g in sorted(mine - parent_has)])
    await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.id))
    await db.flush()
    _log(db, actor, f, f"Geozona guruhi o'chirildi: «{f.name}» ({len(kids)} ta ichki guruh va {len(mine)} ta geozona ota guruhga o'tdi) — "
                       f"{actor.full_name}. Izoh: {text}", "delete")
    await zone_rules.drop_folder(db, f.id)
    await db.delete(f)
    await zone_rules.guard(db, actor, R)
    await db.commit()
    return {"moved_folders": len(kids), "moved_zones": len(mine)}


async def set_items(db: AsyncSession, actor: User, folder_id: int, add: list[int], remove_: list[int]) -> dict:
    f = await _folder(db, folder_id)
    R = await zone_rules.load(db, actor)
    if not _can_manage(actor, f) or not R.items(f.id):
        raise forbidden("Bu guruh tarkibini o'zgartirish huquqi yo'q")
    if _items_locked(f):
        raise invalid("folder_auto", "SmartGPS guruhi — nomi va tarkibi SmartGPS'dan keladi")
    if f.level in ("republic", "region"):
        raise invalid("folder_level", "Geozona respublika / viloyat papkasiga emas, uning ichidagi guruhga qo'shiladi")
    zd = await _zone_districts(db, None)
    if not R.free and any(g in zd and not R.zone(g, zd[g], "view") for g in [*add, *remove_]):
        raise not_found("Geozona")
    bad = [g for g in add if g not in zd or (f.district_id is not None and zd[g] != f.district_id)]
    if bad:
        raise invalid("folder_zone_scope", "Geozona boshqa tumanniki yoki faol emas")
    have = set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == f.id))).scalars())
    new = sorted(set(add) - have)
    db.add_all([GeozoneFolderItem(folder_id=f.id, geozone_id=g, added_by_id=actor.id) for g in new])
    gone = set(remove_) & have
    if gone & set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == f.id,
                                                                               GeozoneFolderItem.auto.is_(True)))).scalars()):
        raise invalid("folder_item_auto", "Mahalla tayoqchasi — tarkibi SmartGPS mahalla shablonidan keladi")
    if f.geozone_id in add:
        raise invalid("folder_shape_self", "Bu geozona — shu guruhning o'z chizmasi")
    if gone:
        await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.id, GeozoneFolderItem.geozone_id.in_(gone)))
    await zone_rules.guard(db, actor, R)
    if new or gone:
        _log(db, actor, f, f"Geozona guruhi tarkibi: «{f.name}» — qo'shildi {len(new)}, olindi {len(gone)} — {actor.full_name}", "items")
    await db.commit()
    return {"added": len(new), "removed": len(gone)}


# --- G1b-1: tugun chizmasi, papkaga aylantirish, joylashtirish -----------------------------------------------------------------

async def _taken(db: AsyncSession, geozone_id: int, except_id: int | None = None) -> None:
    other = (await db.execute(select(GeozoneFolder).where(GeozoneFolder.geozone_id == geozone_id))).scalar_one_or_none()
    if other is not None and other.id != except_id:
        raise AppError(422, "folder_shape_taken", f"Bu geozona allaqachon «{other.name}» guruhining chizmasi", {"folder": other.name})


async def make_node(db: AsyncSession, actor: User, geozone_id: int, parent_id: int) -> dict:
    """«Papkaga aylantirish»: geozona tugunga aylanadi (nomi — geozona nomi), ichiga boshqa geozonalar qo'yiladi."""
    parent = await _folder(db, parent_id)
    R = await zone_rules.load(db, actor)
    if not _can_manage(actor, parent) or not R.folder(parent.id, "create"):
        raise forbidden("Bu guruh ichida yangi guruh ochish huquqi yo'q")
    zd = await _zone_districts(db, None)
    if geozone_id not in zd or parent.district_id is None or zd[geozone_id] != parent.district_id:
        raise invalid("folder_zone_scope", "Geozona boshqa tumanniki yoki faol emas")
    if not R.zone(geozone_id, zd[geozone_id], "view"):
        raise not_found("Geozona")
    await _taken(db, geozone_id)
    g = await db.get(Geozone, geozone_id)
    f = GeozoneFolder(parent_id=parent.id, name=_clean(g.name or f"#{g.ext_id}"), level="group", district_id=parent.district_id,
                      region_id=parent.region_id, geozone_id=g.id, created_by_id=actor.id)
    db.add(f)
    await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == parent.id, GeozoneFolderItem.geozone_id == g.id,
                                                     GeozoneFolderItem.auto.is_(False)))
    await zone_rules.guard(db, actor, R)
    await db.flush()
    _log(db, actor, f, f"Geozona papkaga aylantirildi: «{f.name}» («{parent.name}» ichida) — {actor.full_name}", "node")
    await db.commit()
    return {"id": f.id}


async def set_shape(db: AsyncSession, actor: User, folder_id: int, geozone_id: int | None) -> dict:
    """Tugunning o'z chizmasi — mavjud SmartGPS geozonasi (respublika / viloyat / tuman chegarasi va h.k.) yoki olib tashlash."""
    f = await _folder(db, folder_id)
    if _can_manage(actor, f) and _kind(f) == "mahalla":
        raise invalid("folder_auto", "Mahalla chegarasi — SmartGPS mahalla shablonidan keladi")
    R = await zone_rules.load(db, actor)
    if not _can_manage(actor, f) or not R.folder(f.id, "edit"):
        raise forbidden("Bu guruh chizmasini o'zgartirish huquqi yo'q")
    if geozone_id is not None:
        zd = R.visible(await _zone_districts(db, access.scope(actor)))
        did = zd.get(geozone_id)
        if did is None:
            raise invalid("folder_zone_scope", "Geozona boshqa tumanniki yoki faol emas")
        if f.district_id is not None and did != f.district_id:
            raise invalid("folder_zone_scope", "Geozona boshqa tumanniki yoki faol emas")
        if f.level == "region" and (await db.get(District, did)).region_id != f.region_id:
            raise invalid("folder_zone_scope", "Geozona boshqa viloyatniki")
        await _taken(db, geozone_id, f.id)
        await db.execute(delete(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.id, GeozoneFolderItem.geozone_id == geozone_id))
    old, f.geozone_id = f.geozone_id, geozone_id
    if old and old != geozone_id and f.parent_id and f.level == "group":  # eski chizma yo'qolmasin — ota guruhga
        has = (await db.execute(select(GeozoneFolderItem).where(GeozoneFolderItem.folder_id == f.parent_id,
                                                                GeozoneFolderItem.geozone_id == old))).scalar_one_or_none()
        if has is None:
            db.add(GeozoneFolderItem(folder_id=f.parent_id, geozone_id=old, added_by_id=actor.id))
    if f.level != "group":
        from app.services.gps import zone_writes
        await zone_writes.area_changed(db, geozone_id, old, actor.id)
    await zone_rules.guard(db, actor, R)
    g = await db.get(Geozone, geozone_id) if geozone_id else None
    _log(db, actor, f, f"Guruh chizmasi: «{f.name}» — {('«' + (g.name or '#') + '»') if g else 'olib tashlandi'} — {actor.full_name}",
         "shape")
    await db.commit()
    return {"id": f.id, "geozone_id": geozone_id}


def _rep_point(g: Geozone) -> tuple[float, float] | None:
    """Geozonaning vakil nuqtasi (lat, lng): doira — markaz, poligon — uchlar o'rtachasi, chiziq — o'rta uchi."""
    try:
        c = json.loads(g.coords)
    except ValueError:
        return None
    if g.kind == "circle":
        return (float(c[1]), float(c[0])) if isinstance(c, list) and len(c) >= 2 and not isinstance(c[0], list) else None
    pts = [p for p in c if isinstance(p, (list, tuple)) and len(p) >= 2]
    if not pts:
        return None
    if g.kind == "line":
        p = pts[len(pts) // 2]
        return float(p[1]), float(p[0])
    if len(pts) > 3 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return sum(float(p[1]) for p in pts) / len(pts), sum(float(p[0]) for p in pts) / len(pts)


async def placement(db: AsyncSession, user: User, district_id: int) -> dict:
    """«Joylashtirish» takliflari: hali tasniflanmagan (hech bir CRM / mahalla guruhida emas — faqat SmartGPS guruhida yoki
    guruhsiz) geozona uchun — vakil nuqtasini o'z ichiga oladigan ENG CHUQUR chizmali tugun (teng bo'lsa — kichigi)."""
    from app.services.gps.zone_pick import contains
    access.check_scope(user, district_id)
    dists = await ensure_skeleton(db)
    df = dists.get(district_id)
    if df is None:
        return {"items": [], "unplaced": 0, "candidates": 0}
    folders = {f.id: f for f in (await db.execute(select(GeozoneFolder))).scalars()}
    sub = await _subtree(db, {df.id})
    depth = {}
    for fid in sub:
        d, p = 0, fid
        while p is not None and p in folders:
            d, p = d + 1, folders[p].parent_id
        depth[fid] = d
    R = await zone_rules.load(db, user)
    zd = R.visible(await _zone_districts(db, {district_id}))
    zones = {g.id: g for g in (await db.execute(select(Geozone).where(Geozone.id.in_(list(zd) or [-1])))).scalars()}
    targets = [(folders[fid], zones[folders[fid].geozone_id]) for fid in sub
               if fid != df.id and folders[fid].geozone_id in zones and zones[folders[fid].geozone_id].kind in ("polygon", "circle")
               and not _items_locked(folders[fid]) and _can_manage(user, folders[fid]) and R.items(fid)]
    area = {f.id: (_metrics(g)[0] or 0) for f, g in targets}
    classified = {g for fid, g in (await db.execute(select(GeozoneFolderItem.folder_id, GeozoneFolderItem.geozone_id))).all()
                  if fid in sub and fid != df.id and not _items_locked(folders[fid])}
    classified |= {f.geozone_id for f in folders.values() if f.geozone_id}
    cand = [g for gid, g in zones.items() if gid not in classified]
    layer = await _layers(db, {g.id for g in cand})
    items, unplaced = [], 0
    for g in sorted(cand, key=lambda g: (g.name or "", g.id)):
        pt = _rep_point(g)
        best = None
        if pt:
            for f, sg in targets:
                if sg.id == g.id or not contains(sg, pt[0], pt[1]):
                    continue
                key = (depth[f.id], -area[f.id])
                if best is None or key > best[0]:
                    best = (key, f)
        if best is None:
            unplaced += 1
            continue
        f = best[1]
        items.append({"zone_id": g.id, "name": g.name, "kind": g.kind, "layer": layer.get(g.id, "other"), "folder_id": f.id,
                      "path": _paths(folders, [f.id])[0]["path"][3:]})
    return {"items": items, "unplaced": unplaced, "candidates": len(cand)}


async def place(db: AsyncSession, actor: User, pairs: list[tuple[int, int]]) -> dict:
    """Takliflarni ommaviy tasdiqlash: [(geozona, guruh)] — har guruh huquq / tuman bo'yicha tekshiriladi."""
    by_f: dict[int, set[int]] = defaultdict(set)
    for gid, fid in pairs:
        by_f[fid].add(gid)
    zd = await _zone_districts(db, None)
    n, dist = 0, None
    R = await zone_rules.load(db, actor)
    for fid, gids in by_f.items():
        f = await _folder(db, fid)
        if not _can_manage(actor, f) or not R.items(f.id):
            raise forbidden("Bu guruh tarkibini o'zgartirish huquqi yo'q")
        if _items_locked(f) or f.level in ("republic", "region", "district"):
            raise invalid("folder_level", "Geozona bu papkaga joylashtirilmaydi")
        if any(zd.get(g) != f.district_id for g in gids):
            raise invalid("folder_zone_scope", "Geozona boshqa tumanniki yoki faol emas")
        if any(not R.zone(g, zd[g], "view") for g in gids):
            raise not_found("Geozona")
        have = set((await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == f.id))).scalars())
        new = sorted(gids - have - {f.geozone_id})
        db.add_all([GeozoneFolderItem(folder_id=f.id, geozone_id=g, added_by_id=actor.id) for g in new])
        n += len(new)
        dist = dist or f.district_id
    await zone_rules.guard(db, actor, R)
    if n:
        d = await db.get(District, dist)
        situation.activity(db, "act_geozone_folder", f"Geozonalar joylashtirildi: {n} ta, {len(by_f)} ta guruhga — {actor.full_name}",
                           params={"folder": d.name if d else "", "what": "place", "by": actor.full_name}, district_id=dist, actor_id=actor.id)
    await db.commit()
    return {"placed": n, "folders": len(by_f)}
