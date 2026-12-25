"""Tuman mashinalari = SmartGPS/Wialon akkauntining «Мониторинг» ro'yxati (token egasi ko'radigan obyektlar).

Sinxron (app/gps/sync.py) har safar: CRM mashinasi davlat raqami bo'yicha obyektga bog'lanadi; CRM'da yo'q obyekt —
tumanga yangi mashina (`origin=gps`); ro'yxatdan chiqqan gps-mashina faolsizlanadi (o'chirilmaydi), qaytsa — faollashadi.
Raqam boshqa tumanda band bo'lsa — yaratilmaydi (ogohlantirish).

2026-12-18: moslash avval obyekt ID bo'yicha (avvalgi bog'lanish — raqam butunlay o'zgarsa ham o'sha mashina, tarixi bilan),
keyin raqam bo'yicha. Obyekt nomidan toza davlat raqami chiqsa va CRM'dagidan farq qilsa — `vehicles.plate` yangilanadi (barcha
mashinalarda, `vehicle_events` «plate»); raqam boshqa mashinada band — yangilanmaydi (ogohlantirish), lekin u shu tumanning
faolsiz gps-mashinasi bo'lsa (raqam avvalgisiga qaytarilgan) — obyekt o'sha mashinaga qaytadi; raqamni bog'lanishsiz faolsiz
gps-mashina egallab tursa (eski dublikat) — unga «#id» qo'shiladi va raqam bo'shaydi.

Ko'chirish (2026-12-18, `services/gps/transfers.py`): tumanni CRM belgilaydi. Bitta obyekt bir nechta ulanishda (boshqa tuman,
tumansiz umumiy ulanish) ko'rinishi mumkin — dublikat yaratilmaydi, bog'lanishlar hammasida saqlanadi (ma'lumot shu orqali olinadi).
SmartGPS'da boshqa tuman akkauntiga ko'chirilgan obyekt (mashinaning o'z tumani ulanishi endi ko'rmaydi) — mashina tarixi bilan
yangi tumanga `origin=gps` bo'lib o'tadi; CRM'da qo'lda ko'chirilgan mashina (`origin=crm`) avtomatik qaytarilmaydi.
Ro'yxatdan chiqqan obyekt bog'lanishi o'chirilmaydi — `has_gps=False` (tarixiy): obyekt ID keyin ham taniladi.
Cheklangan rejim (asosiy akkauntdan boshqa akkaunt tokeni — zaxira): faqat bog'lanish / nom / raqam yangilanadi, mashina
yaratilmaydi, faolsizlanmaydi va ko'chirilmaydi.
2026-12-25: SmartGPS'dagi ko'chirish admin qo'shgan (`origin!=gps`) mashinaga ham o'tadi; ikkala akkauntda qolgani (`shared_plates`) va
SmartGPS'dan chiqib, hech qayerda ko'rinmagan admin mashinasi (`left_manual`) — ulanish ogohlantirishida."""
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GpsSource, Vehicle, VehicleEvent, VehicleLink
from app.services.gps.names import match_unit, plate_key

L = "A-ZА-ЯЎҚҒҲЁ"
# «01 123 ABC» (yuridik), «01 A 123 BC» (jismoniy), «01123ABC» — bo'shliqsiz ham
PLATE_RE = re.compile(rf"(?<![0-9{L}])(\d{{2}})\s*([{L}]?)\s*(\d{{3}})\s*([{L}]{{2,3}})(?![0-9{L}])")


def clean_plate(name: str | None) -> str | None:
    """SmartGPS obyekt nomi → namunaga mos davlat raqami («01 123 ABC» / «01 A 123 BC»); topilmasa — None."""
    m = PLATE_RE.search(re.sub(r"\(.*?(\)|$)", " ", str(name or "")).upper())
    return " ".join(x for x in m.groups() if x) if m else None


def unit_plate(name: str | None) -> str | None:
    """SmartGPS obyekt nomi → davlat raqami. Namuna topilmasa — qavssiz nomning o'zi (≤20); raqamsiz nom — None."""
    p = clean_plate(name)
    if p:
        return p
    s = re.sub(r"\(.*?(\)|$)", " ", str(name or "")).upper()
    s = " ".join(s.split())[:20].strip()
    return s if s and re.search(r"\d", s) and plate_key(s) else None


async def _links_on_server(db: AsyncSession, src: GpsSource) -> dict[int, list[tuple[VehicleLink, int | None]]]:
    """Shu serverdagi boshqa ulanishlar bog'lanishlari: obyekt → [(bog'lanish, ulanish tumani)], faollari oldin."""
    rows = (await db.execute(select(VehicleLink, GpsSource.district_id).join(GpsSource, GpsSource.id == VehicleLink.source_id).where(
        GpsSource.server == src.server, GpsSource.id != src.id))).all()
    out: dict[int, list] = {}
    for lk, did in sorted(rows, key=lambda r: (not r[0].has_gps, -r[0].id)):
        out.setdefault(lk.ext_unit_id, []).append((lk, did))
    return out


def _seen_by_own(v: Vehicle, others: list[tuple[VehicleLink, int | None]]) -> bool:
    """Mashinaning o'z tumani ulanishi uni hali ko'ryaptimi (obyekt ikki akkauntda ulashilgan)."""
    return any(lk.has_gps and lk.vehicle_id == v.id and did == v.district_id for lk, did in others)


async def _free_plate(db: AsyncSession, other: Vehicle, by_key: dict, st: dict) -> None:
    """Raqamni egallagan eski dublikat (faolsiz, gps, bog'lanishsiz) — raqamiga «#id» qo'shiladi."""
    old = other.plate
    tag = f" #{other.id}"
    other.plate = old[:20 - len(tag)] + tag
    if by_key.get(plate_key(old)) is other:
        del by_key[plate_key(old)]
    db.add(VehicleEvent(vehicle_id=other.id, action="plate", summary=f"SmartGPS sinxroni: eski dublikat — raqam «{old}» → «{other.plate}»"))
    st["duplicates_freed"] += 1
    await db.flush()  # raqam yagona (unique) — keyingi UPDATE'dan oldin bo'shasin


async def sync_vehicles(db: AsyncSession, source_id: int, district_id: int, units: dict[int, str], *, limited: bool = False) -> dict:
    """Obyektlar {unit_id: nom} → tuman mashinalari va bog'lanishlar. Qaytaradi: sonlar + to'qnashgan raqamlar.
    limited — boshqa akkaunt tokeni: yaratish, faolsizlantirish va ko'chirish yo'q."""
    from app.services import schedule
    from app.services.gps import transfers
    src = await db.get(GpsSource, source_id)
    allv = list((await db.execute(select(Vehicle))).scalars())
    vall = {v.id: v for v in allv}
    here = [v for v in allv if v.district_id == district_id]
    st = {"units": len(units), "vehicles_created": 0, "vehicles_reactivated": 0, "vehicles_deactivated": 0, "vehicles_moved": 0,
          "vehicles_linked": 0, "vehicles_renamed": 0, "vehicles_shared": 0, "duplicates_freed": 0, "units_skipped": 0,
          "plate_conflicts": [], "shared_plates": [], "left_manual": [], "limited": limited}
    matched: dict[int, int] = {}  # shu tuman mashinasi → obyekt
    foreign: dict[int, int] = {}  # boshqa tumandagi mashina → obyekt (CRM tumani ushlab turadi; ma'lumot shu ulanish orqali ham)
    used: set[int] = set()
    links = {lk.ext_unit_id: lk for lk in (await db.execute(select(VehicleLink).where(VehicleLink.source_id == source_id))).scalars()}
    mine = {lk.vehicle_id for lk in links.values()}  # shu ulanishda obyekti bo'lgan (hozir yoki avval) mashinalar
    others = await _links_on_server(db, src)
    today = schedule.today()

    async def take(v: Vehicle, uid: int) -> None:
        """Obyekt mashinaga: shu tumanda — matched; boshqa tumanda — ko'chirish yoki ulashilgan (foreign)."""
        used.add(uid)
        if v.district_id != district_id:
            held = limited or _seen_by_own(v, others.get(uid, [])) or await transfers.last_origin(db, v.id) == "crm"
            if held or (not v.is_active and v.origin != "gps"):
                foreign[v.id] = uid
                st["vehicles_shared"] += 1
                if _seen_by_own(v, others.get(uid, [])):
                    st["shared_plates"].append(v.plate)
                return
            await transfers.apply(db, v, district_id, today, origin="gps", actor=None,
                                  reason=f"SmartGPS'da boshqa akkauntga ko'chirilgan (obyekt «{units[uid]}»)")
            here.append(v)
            st["vehicles_moved"] += 1
        if not v.is_active:
            if v.origin != "gps" or limited:
                used.discard(uid)
                return
            v.is_active = True
            st["vehicles_reactivated"] += 1
        matched[v.id] = uid

    for uid in sorted(units):  # 1) obyekt ID bo'yicha — shu ulanishdagi, keyin shu serverdagi boshqa ulanishlardagi bog'lanish
        lk = links.get(uid)
        v = vall.get(lk.vehicle_id) if lk else None
        if v is None:
            v = next((vall[o.vehicle_id] for o, _ in others.get(uid, []) if o.vehicle_id in vall), None)
        if v is not None and v.id not in matched and v.id not in foreign:
            await take(v, uid)
    for v in (x for x in here if x.is_active and x.id not in matched):  # 2) faol mashinalar (admin qo'shganlari ham) — raqam bo'yicha
        uid = match_unit({u: n for u, n in units.items() if u not in used}, v.plate)
        if uid is not None:
            matched[v.id] = uid
            used.add(uid)
    by_key = {plate_key(v.plate): v for v in allv}
    gps_linked = {lk.vehicle_id for lk in (await db.execute(select(VehicleLink).where(VehicleLink.has_gps.is_(True)))).scalars()}
    for uid, name in sorted(units.items()):  # 3) qolgan obyektlar — CRM'da yo'q bo'lsa yangi mashina
        if uid in used:
            continue
        plate = unit_plate(name)
        if not plate:
            st["units_skipped"] += 1
            continue
        v = by_key.get(plate_key(plate))
        if v is not None and v.district_id != district_id and not v.is_active and v.origin == "gps" and not limited \
                and v.id not in matched and v.id not in foreign and v.id not in gps_linked and await transfers.last_origin(db, v.id) != "crm":
            await take(v, uid)  # boshqa tumandagi faolsiz gps-mashina (masalan, zaxira token ko'rgan begona obyekt) — shu tumanga
            continue
        if v is not None:
            if v.district_id != district_id or (not v.is_active and v.origin != "gps"):
                st["plate_conflicts"].append(plate)  # boshqa tumanda yoki admin o'chirib qo'ygan
                continue
            if v.id in matched:
                st["units_skipped"] += 1
                continue
            if not v.is_active:
                if limited:
                    continue
                v.is_active = True
                st["vehicles_reactivated"] += 1
        else:
            if limited:
                st["units_skipped"] += 1
                continue
            v = Vehicle(plate=plate, district_id=district_id, is_active=True, origin="gps")
            db.add(v)
            await db.flush()
            by_key[plate_key(plate)] = v
            here.append(v)
            vall[v.id] = v
            st["vehicles_created"] += 1
        matched[v.id] = uid
        used.add(uid)
    active_links = {lk.vehicle_id for lk in (await db.execute(select(VehicleLink).where(VehicleLink.has_gps.is_(True)))).scalars()}
    for vid, uid in sorted(matched.items()):  # 4) davlat raqami SmartGPS nomidan
        v, new = vall[vid], clean_plate(units[uid])
        if not new or new == v.plate:
            continue
        other = by_key.get(plate_key(new))
        if other is not None and other.id != v.id:
            if not other.is_active and other.origin == "gps" and other.id not in matched and other.district_id == district_id \
                    and other.id not in active_links:
                other.is_active = True  # raqam avvalgisiga qaytarildi — obyekt o'sha mashinaga (v keyin faolsizlanadi)
                st["vehicles_reactivated"] += 1
                del matched[vid]
                matched[other.id] = uid
                continue
            if not other.is_active and other.origin == "gps" and other.id not in matched and other.id not in active_links:
                await _free_plate(db, other, by_key, st)  # eski dublikat (masalan, boshqa akkauntdan ko'rilgan) — raqam bo'shaydi
            else:
                where = f"{other.plate} ({'faol' if other.is_active else 'faolsiz'}, tuman #{other.district_id})"
                st["plate_conflicts"].append(where)
                continue
        old = v.plate
        if by_key.get(plate_key(old)) is v:
            del by_key[plate_key(old)]
        v.plate = new
        by_key[plate_key(new)] = v
        db.add(VehicleEvent(vehicle_id=v.id, action="plate", summary=f"SmartGPS sinxroni: davlat raqami «{old}» → «{new}»"))
        st["vehicles_renamed"] += 1
    await db.flush()
    for v in list(here):  # 5) ro'yxatdan chiqqan mashinalar
        uid = matched.get(v.id)
        if uid is not None:
            v.gps_name = (units[uid] or "")[:150] or None
            v.no_gps = False  # SmartGPS'da obyekti paydo bo'ldi — endi GPS'li
        elif units and v.is_active and not limited and (v.origin == "gps" or v.id in mine):  # bo'sh javobda (xato) hech narsa faolsizlanmaydi
            seen = [(lk, did) for lks in others.values() for lk, did in lks
                    if lk.vehicle_id == v.id and lk.has_gps and did is not None and did != district_id]
            if seen:  # boshqa tuman akkaunti ko'radi: SmartGPS'da ko'chirilgan — CRM'da ko'chirilmagan bo'lsa, o'sha tumanga
                if await transfers.last_origin(db, v.id) != "crm":
                    await transfers.apply(db, v, seen[0][1], today, origin="gps", actor=None,
                                          reason="SmartGPS'da boshqa akkauntga ko'chirilgan (eski akkauntda endi yo'q)")
                    st["vehicles_moved"] += 1
                continue
            if v.origin != "gps":  # admin qo'shgani faolsizlantirilmaydi — SmartGPS'dan chiqqani haqida ogohlantirish
                if not v.no_gps:
                    st["left_manual"].append(v.plate)
                continue
            v.is_active = False
            st["vehicles_deactivated"] += 1
    await _relink(db, source_id, links, matched | foreign, units, st)
    st["plate_conflicts"] = st["plate_conflicts"][:20]
    if st["vehicles_created"] or st["vehicles_reactivated"] or st["vehicles_moved"]:  # ТЕХ СВОДКА'dagi bog'lanmagan qatorlar
        from app.services.gps import unmatched
        st["schedule_linked"] = await unmatched.link(db, district_id)
    return st


async def _relink(db: AsyncSession, source_id: int, links: dict[int, VehicleLink], mapping: dict[int, int], units: dict[int, str],
                  st: dict) -> None:
    """Shu ulanish bog'lanishlari: moslangan obyekt — mashinaga (faol); boshqalari — tarixiy (has_gps=False), o'chirilmaydi."""
    by_unit = {uid: vid for vid, uid in mapping.items()}
    for uid, lk in links.items():
        vid = by_unit.get(uid)
        if vid is None:
            lk.has_gps = False
            continue
        nm = (units[uid] or "")[:150]
        if lk.vehicle_id != vid or lk.ext_name != nm or not lk.has_gps:
            lk.vehicle_id, lk.ext_name, lk.has_gps = vid, nm, True
            st["vehicles_linked"] += 1
    for uid, vid in by_unit.items():
        if uid not in links:
            db.add(VehicleLink(vehicle_id=vid, source_id=source_id, ext_unit_id=uid, ext_name=(units[uid] or "")[:150], has_gps=True))
            st["vehicles_linked"] += 1


async def sync_global(db: AsyncSession, source_id: int, units: dict[int, str]) -> dict:
    """Tumansiz umumiy ulanish (masalan, barcha tumanlarni ko'radigan akkaunt): mashina yaratmaydi, faolsizlantirmaydi va
    ko'chirmaydi — faqat bog'laydi (obyekt ID bo'yicha, bo'lmasa yagona raqam bo'yicha), shunda o'z ulanishi ko'rmaydigan
    mashina ham kuzatiladi."""
    src = await db.get(GpsSource, source_id)
    vall = {v.id: v for v in (await db.execute(select(Vehicle))).scalars()}
    links = {lk.ext_unit_id: lk for lk in (await db.execute(select(VehicleLink).where(VehicleLink.source_id == source_id))).scalars()}
    others = await _links_on_server(db, src)
    keys: dict[str, list[Vehicle]] = {}
    for v in vall.values():
        if v.is_active:
            keys.setdefault(plate_key(v.plate), []).append(v)
    st = {"units": len(units), "vehicles_linked": 0, "units_skipped": 0, "global": True}
    mapping: dict[int, int] = {}
    for uid, name in sorted(units.items()):
        lk = links.get(uid)
        vid = lk.vehicle_id if lk and lk.vehicle_id in vall else next((o.vehicle_id for o, _ in others.get(uid, []) if o.vehicle_id in vall), None)
        if vid is None:
            plate = clean_plate(name) or unit_plate(name)
            hits = keys.get(plate_key(plate), []) if plate else []
            vid = hits[0].id if len(hits) == 1 else None
        if vid is None or vid in mapping:
            st["units_skipped"] += 1
            continue
        mapping[vid] = uid
    await _relink(db, source_id, links, mapping, units, st)
    return st
