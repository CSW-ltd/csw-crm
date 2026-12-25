"""Kunlik sinxronlash (PR-B): SmartGPS/Wialon → CRM. Geozonalar (xesh bilan), geozona guruhlari, mashina ↔ GPS obyekti.
FAQAT O'QISH: client.py faqat o'qish buyruqlarini yuboradi. Mahallalar bu yerda o'zgarmaydi (qamrov bosqichida).

Xavfsizlik:
- token: faol (asosiy/zaxira), rad etilsa ikkinchisi — app/gps/tokens.py;
- token egasi `gps_sources.account` bo'lishi kerak (boshqa akkaunt tokeni rad etiladi);
- token o'zgartirish huquqiga ega bo'lsa — rad etiladi (faqat 0x300);
- SmartGPS'dan geozona kelmasa (huquq yo'q, server xatosi) — CRM'dagi geozonalar o'chirilmaydi;
- boshqa akkaunt tokeni (zaxira) bilan — mashinalar cheklangan rejimda (`fleet.sync_vehicles(limited=True)`);
- tumansiz ulanish (umumiy) — faqat bog'lanish (`fleet.sync_global`), mahalla / obyekt yozilmaydi."""
import hashlib
import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secretbox
from app.db.base import utcnow
from app.gps import mahallas, objects, reports, tokens
from app.gps.client import GpsError, WialonClient
from app.models import Geozone, GeozoneGroup, GpsSource, GpsSyncLog
from app.services import situation
from app.services.gps import fleet
from app.services.gps.importer import Zone, apply_mahallas, upsert_zones, zone_from_wialon
from app.services.gps import zone_tree, zones_gone
from app.services.gps.names import mfy_key

F_BASE, F_ZONES, F_ZGROUPS = 0x1, 0x1000, 0x100000


def _key(s: str | None) -> str:
    return mfy_key(s or "") or (s or "").strip().lower()


async def _upsert_groups(db: AsyncSession, source_id: int, groups: dict[tuple[int, int], tuple[str, list[int]]]) -> dict:
    existing = {(g.ext_resource_id, g.ext_id): g for g in
                (await db.execute(select(GeozoneGroup).where(GeozoneGroup.source_id == source_id))).scalars()}
    n = {"new": 0, "changed": 0, "deactivated": 0}
    for k, (name, zns) in groups.items():
        h = hashlib.sha256(json.dumps([name, zns], ensure_ascii=False).encode()).hexdigest()
        g = existing.get(k)
        if g is None:
            db.add(GeozoneGroup(source_id=source_id, ext_resource_id=k[0], ext_id=k[1], name=name[:200], zone_ids=json.dumps(zns),
                                hash=h, is_active=True))
            n["new"] += 1
        elif g.hash != h or not g.is_active:
            g.name, g.zone_ids, g.hash, g.is_active = name[:200], json.dumps(zns), h, True
            n["changed"] += 1
    for k, g in existing.items():
        if k not in groups and g.is_active:
            g.is_active = False
            n["deactivated"] += 1
    return n


async def _units(c: WialonClient, unit_group: str | None) -> tuple[dict[int, str], bool]:
    """GPS obyektlari {id: nom} — akkauntning «Мониторинг» ro'yxati (token egasi ko'radigan barcha obyektlar).
    unit_group berilsa va topilsa — faqat shu guruh a'zolari; topilmasa — barcha obyektlar. Qaytaradi: (obyektlar, guruh topildimi)."""
    units = {int(u["id"]): str(u.get("nm") or "") for u in await c.search("avl_unit", F_BASE) if u.get("id") is not None}
    if not unit_group:
        return units, True
    want = _key(unit_group)
    grp = next((g for g in await c.search("avl_unit_group", F_BASE) if _key(g.get("nm")) == want), None)
    if not grp:
        return units, False
    members = {int(x) for x in grp.get("u") or []}
    return {i: n for i, n in units.items() if i in members}, True


async def _unit_groups(c: WialonClient) -> list[dict] | None:
    """G3: mashinalar guruhlari (guruh shabloni uchun tanlash). O'qib bo'lmasa — avvalgi ro'yxat qoladi."""
    try:
        gs = await c.search("avl_unit_group", F_BASE)
    except GpsError:
        return None
    return sorted(({"id": int(g["id"]), "name": str(g.get("nm") or f"#{g['id']}")[:150], "count": len(g.get("u") or [])} for g in gs if g.get("id") is not None),
                  key=lambda x: x["name"].casefold())[:300]


async def _templates(c: WialonClient, resources: list[dict], want: dict[str, str]) -> dict[str, list | None]:
    """МСП / konteyner shablonlari jadvallari: {tur: [(nom, guruhlar, geozonalar)] yoki None (shablon topilmadi)}."""
    out: dict[str, list | None] = {}
    for kind in objects.KINDS:
        if not want.get(kind):
            continue
        ref = objects.find_template(resources, want[kind])
        if ref is None:
            out[kind] = None
            continue
        data = await c.call("report/get_report_data", {"itemId": ref[0], "col": [ref[1]], "flags": 0})
        tpl = (data[0] if isinstance(data, list) and data else data) or {}
        out[kind] = objects.parse_template(tpl if isinstance(tpl, dict) else {}, ref[0])
    return out


async def _fetch(c: WialonClient, unit_group: str | None, want: dict[str, str] | None = None) -> tuple:
    zones: dict[tuple[int, int], Zone] = {}
    groups: dict[tuple[int, int], tuple[str, list[int]]] = {}
    resources = await c.search("avl_resource", F_BASE | F_ZONES | F_ZGROUPS | objects.F_REPORTS)
    for res in resources:
        rid = int(res["id"])
        ids = sorted(int(k) for k in (res.get("zl") or {}))
        for z in await c.zone_data(rid, ids) if ids else []:
            zz = zone_from_wialon(z, rid)
            if zz:
                zones[(zz.res, zz.ext)] = zz
        for g in (res.get("zg") or {}).values():
            if g.get("id") is not None and g.get("n"):
                groups[(rid, int(g["id"]))] = (str(g["n"]).strip(), sorted(int(x) for x in g.get("zns") or []))
    units, group_found = await _units(c, unit_group)
    tpls = await _templates(c, resources, want or {})
    return resources, zones, groups, units, group_found, tpls, await _mahalla_tpl(c, resources, (want or {}).get("mahalla"))


async def _mahalla_tpl(c: WialonClient, resources: list[dict], name: str | None):
    """«mahalla» (MFY) shabloni: (shablon, resurs id) | None — shablon tanlanmagan; False — SmartGPS'da topilmadi."""
    if not name:
        return None
    ref = objects.find_template(resources, name)
    if ref is None:
        return False
    data = await c.call("report/get_report_data", {"itemId": ref[0], "col": [ref[1]], "flags": 0})
    tpl = (data[0] if isinstance(data, list) and data else data) or {}
    return (tpl if isinstance(tpl, dict) else {}), ref[0]


async def sync_source(db: AsyncSession, src: GpsSource, *, transport=None) -> GpsSyncLog:
    """Bitta manbani sinxronlaydi. Natija gps_sync_log'ga va manbaning holatiga yoziladi (commit qilinadi).
    Token: avval faol, u rad etilsa — ikkinchisi (shu aylanishning o'zida); o'ligi belgilanadi va adminlar ogohlantiriladi."""
    log = GpsSyncLog(source_id=src.id, started_at=utcnow())
    db.add(log)
    stats: dict = {}
    unit_groups: list[dict] | None = None
    try:
        slots = tokens.candidates(src)
        if not slots:
            raise GpsError("Ishlaydigan token yo'q — admin «Ulash» qilsin" + (f" ({src.last_error})" if src.last_error else ""))
        fetched, limited = None, False
        for i, slot in enumerate(slots):
            token = secretbox.decrypt(tokens.enc(src, slot) or "")
            authed = False
            try:
                if not token:
                    raise GpsError("Token ochilmadi (GPS_ENC_KEY o'zgarganmi?) — qayta «Ulash» kerak", 8)
                async with WialonClient(src.server, transport=transport) as c:
                    user = await tokens.verify(c, token, tokens.account(src, slot))
                    tokens.set_slot(src, slot, status_="ok", **({"user": user} if user else {}))
                    authed = True
                    # boshqa akkaunt tokeni (zaxira) — u boshqa tumanlarning obyektlarini ham ko'rishi mumkin: mashinalar faqat yangilanadi
                    limited = bool(user) and user.strip().lower() != (src.account or "").strip().lower()
                    fetched = await _fetch(c, src.unit_group, objects.templates_of(src))
                    unit_groups = [] if limited else await _unit_groups(c)  # zaxira token boshqa tuman guruhlarini ham ko'rishi mumkin
                break
            except GpsError as e:  # tarmoq xatosida token o'zgarmaydi — keyingi safar qayta uriniladi
                if authed or not e.auth:
                    raise
                tokens.mark_dead(src, slot, e)
                if i == len(slots) - 1:
                    raise
        resources, zones, groups, units, group_found, tpls, mtpl = fetched
        active = (await db.execute(select(func.count()).where(Geozone.source_id == src.id, Geozone.is_active.is_(True)))).scalar_one()
        if not src.district_id:  # umumiy ulanish — faqat obyektlar (barcha tumanlar geozonalari nusxalanmaydi)
            zones, groups, tpls, mtpl = [], [], {}, None
        elif not zones and active:
            raise GpsError("SmartGPS'dan birorta geozona kelmadi — CRM'dagi geozonalar o'zgartirilmadi")
        missing: list[str] = []
        warn_m: list[str] = []
        hold, lost_new, guard = set(), 0, False
        if src.district_id:  # ommaviy o'chirish himoyasi (services/gps/zones_gone.py)
            cur = {(g.ext_resource_id, g.ext_id): g for g in (await db.execute(select(Geozone).where(
                Geozone.source_id == src.id, Geozone.is_active.is_(True)))).scalars() if g.crm_state is None}  # CRM boshqaradiganlari — alohida (zone_writes)
            hold, lost_new, guard = zones_gone.plan(cur, set(zones))
        zn, zid = await upsert_zones(db, src.id, zones, hold=hold)
        await zones_gone.after_sync(db, src, hold, lost_new, guard, active)
        gn = await _upsert_groups(db, src.id, groups)
        fl = (await fleet.sync_vehicles(db, src.id, src.district_id, units, limited=limited) if src.district_id
              else await fleet.sync_global(db, src.id, units))
        await db.flush()  # yangi geozonalar id oladi — obyektlar ularga bog'lanadi
        if src.district_id:  # G1a: SmartGPS guruhlari → tuman ostidagi avto papkalar (nomi va tarkibi)
            await zone_tree.sync_groups(db, src)
        mst: dict = {}
        if mtpl is False:
            missing.append(objects.templates_of(src)["mahalla"])
        elif mtpl and src.district_id:  # mahallalar «mahalla» shablonidan (agent load_structure) — obyektlardan oldin
            built = mahallas.structure(mtpl[0], mtpl[1], groups, zones)
            mst = await apply_mahallas(db, src.id, src.district_id, built, zid) if built else {}
            mst["mahallas"] = len(built)
            no_stick = [m["name"] for m in built if not m["sticks"]]
            no_bound = [m["name"] for m in built if m["sticks"] and not m["boundary"]]
            mst["mahallas_no_sticks"], mst["mahallas_no_boundary"] = len(no_stick), len(no_bound)
            if not built:
                warn_m.append(f"«{objects.templates_of(src)['mahalla']}» shablonida mahalla jadvali topilmadi")
            if no_stick:
                warn_m.append(f"Tayoqchasi yo'q mahallalar: {len(no_stick)} ({', '.join(no_stick[:5])})")
            if no_bound:
                warn_m.append(f"Chegarasi aniqlanmagan mahallalar: {len(no_bound)} ({', '.join(no_bound[:5])})")
            await db.flush()
        await db.refresh(src, attribute_names=["settings"], with_for_update=True)  # shu orada admin / API o'zgartirgan bo'lishi mumkin
        sett = objects.settings_of(src)
        sett["seen_templates"] = objects.seen_templates(resources)
        sett["report_types"] = reports.template_types(resources)  # G3: shablon turi (obyekt / obyektlar guruhi)
        if unit_groups is not None:
            sett["unit_groups"] = unit_groups
        src.settings = json.dumps(sett, ensure_ascii=False)
        obj_stats = {}
        for kind, tables in tpls.items():
            if tables is None:
                missing.append(objects.templates_of(src)[kind])
                continue
            if src.district_id:
                found = objects.resolve(tables, groups, objects.templates_of(src)[kind])
                for k, v in (await objects.upsert(db, src, kind, found)).items():
                    obj_stats[f"{kind}_{k}"] = v
        stats = {"resources": len(resources), "zones": len(zones), **{f"zones_{k}": v for k, v in zn.items()},
                 "groups": len(groups), **{f"groups_{k}": v for k, v in gn.items()},
                 **{k: v for k, v in fl.items() if k not in ("plate_conflicts", "shared_plates", "left_manual")}, "unit_group_found": group_found, **mst, **obj_stats,
                 **({"templates_missing": missing} if missing else {})}
        log.ok = True
        warn = [] if group_found else [f"Mashinalar guruhi «{src.unit_group}» SmartGPS'da topilmadi — akkauntning barcha obyektlari olindi"]
        if fl.get("plate_conflicts"):
            warn.append(f"Raqami boshqa mashinada band (boshqa tumanda, faol yoki admin o'chirgan): {len(fl['plate_conflicts'])} ta "
                        f"({', '.join(fl['plate_conflicts'][:5])})")
        if fl.get("shared_plates"):
            warn.append(f"Ikki tuman akkauntida ko'rinadi, CRM'da eski tumanida qoldi — SmartGPS'da eski akkaunt ruxsatini oling: "
                        f"{len(fl['shared_plates'])} ta ({', '.join(fl['shared_plates'][:5])})")
        if fl.get("left_manual"):
            warn.append(f"SmartGPS'da bu akkauntdan chiqqan, boshqa ulanishda ham yo'q (qo'lda qo'shilgan mashina): {len(fl['left_manual'])} ta "
                        f"({', '.join(fl['left_manual'][:5])})")
        if limited:
            warn.append("Zaxira token boshqa akkauntniki — mashinalar faqat yangilandi (yangisi qo'shilmadi, hech biri faolsizlanmadi)")
        if fl.get("vehicles_moved"):
            warn.append(f"SmartGPS'da boshqa akkauntga ko'chirilgan texnika shu tumanga o'tkazildi: {fl['vehicles_moved']} ta")
        warn += [f"Hisobot shabloni «{m}» SmartGPS'da topilmadi" for m in missing]
        warn += warn_m
        if hold:
            warn.append(f"SmartGPS'da {len(hold)} ta geozona yo'q — ommaviy o'chirish himoyasi: admin tasdig'igacha CRM'da saqlanmoqda")
        src.last_error = "; ".join(warn)[:500] or None
    except GpsError as e:  # bazaga yozish faqat barcha ma'lumot olingandan keyin — bu yerda yarim yozilgan narsa yo'q
        log.error = str(e)[:500]
        src.last_error = log.error
    log.finished_at = src.last_sync_at = utcnow()
    src.sync_requested_at = None
    log.stats = json.dumps(stats, ensure_ascii=False) if stats else None
    situation.activity(db, "act_gps_sync", (f"GPS sinxronlandi: {src.server} — geozona {stats.get('zones', 0)} (yangi {stats.get('zones_new', 0)}, "
                                            f"o'zgargan {stats.get('zones_changed', 0)}, o'chgan {stats.get('zones_deactivated', 0)}), "
                                            f"mashinalar {stats.get('units', 0)} (yangi {stats.get('vehicles_created', 0)}, faolsizlangan {stats.get('vehicles_deactivated', 0)}), "
                                            f"bog'lanish {stats.get('vehicles_linked', 0)}") if log.ok
                       else f"GPS sinxronlash xatosi: {src.server} — {log.error}",
                       params={"server": src.server, "ok": log.ok, **stats}, district_id=src.district_id)
    await tokens.settle(db, src)
    await db.commit()
    return log


def local_now(now: datetime | None = None) -> datetime:
    """Toshkent vaqti (UTC+5, yozgi vaqt yo'q), naive."""
    from datetime import timedelta
    return (now or utcnow()) + timedelta(hours=5)


def due(src: GpsSource, now: datetime, sync_time: str) -> bool:
    """Sinxronlash kerakmi: so'ralgan, yangi token, yoki bugungi kunlik vaqt o'tgan va bugun hali sinxronlanmagan."""
    if not src.is_active or not tokens.has_any(src):
        return False
    if src.sync_requested_at is not None or tokens.any_status(src, "pending"):
        return True
    if not tokens.any_status(src, "ok"):
        return False
    loc = local_now(now)
    try:
        h, m = (int(x) for x in sync_time.split(":"))
    except ValueError:
        h, m = 5, 30
    if (loc.hour, loc.minute) < (h, m):
        return False
    return src.last_sync_at is None or local_now(src.last_sync_at).date() < loc.date()
