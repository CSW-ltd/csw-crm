"""Tuman mashinalari = SmartGPS/Wialon akkauntining «Мониторинг» ro'yxati (token egasi ko'radigan obyektlar).

Sinxron (app/gps/sync.py) har safar: CRM mashinasi davlat raqami bo'yicha obyektga bog'lanadi; CRM'da yo'q obyekt —
tumanga yangi mashina (`origin=gps`); ro'yxatdan chiqqan gps-mashina faolsizlanadi (o'chirilmaydi), qaytsa — faollashadi.
Raqam boshqa tumanda band bo'lsa — yaratilmaydi (ogohlantirish).

2026-12-18: moslash avval obyekt ID bo'yicha (avvalgi bog'lanish — raqam butunlay o'zgarsa ham o'sha mashina, tarixi bilan),
keyin raqam bo'yicha. Obyekt nomidan toza davlat raqami chiqsa va CRM'dagidan farq qilsa — `vehicles.plate` yangilanadi (barcha
mashinalarda, `vehicle_events` «plate»); raqam boshqa mashinada band — yangilanmaydi (ogohlantirish), lekin u shu tumanning
faolsiz gps-mashinasi bo'lsa (raqam avvalgisiga qaytarilgan) — obyekt o'sha mashinaga qaytadi."""
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Vehicle, VehicleEvent, VehicleLink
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


async def sync_vehicles(db: AsyncSession, source_id: int, district_id: int, units: dict[int, str]) -> dict:
    """Obyektlar {unit_id: nom} → tuman mashinalari va bog'lanishlar. Qaytaradi: sonlar + to'qnashgan raqamlar."""
    allv = list((await db.execute(select(Vehicle))).scalars())
    here = [v for v in allv if v.district_id == district_id]
    st = {"units": len(units), "vehicles_created": 0, "vehicles_reactivated": 0, "vehicles_deactivated": 0,
          "vehicles_linked": 0, "vehicles_renamed": 0, "units_skipped": 0, "plate_conflicts": []}
    matched: dict[int, int] = {}  # vehicle_id → unit_id
    used: set[int] = set()
    byid = {v.id: v for v in here}
    links = {lk.ext_unit_id: lk for lk in (await db.execute(select(VehicleLink).where(VehicleLink.source_id == source_id))).scalars()}
    for uid in sorted(units):  # 1) obyekt ID bo'yicha — avvalgi bog'lanish (raqam o'zgargan bo'lsa ham)
        v = byid.get(links[uid].vehicle_id) if uid in links else None
        if v is None or v.id in matched or (not v.is_active and v.origin != "gps"):  # admin o'chirgani qaytarilmaydi
            continue
        if not v.is_active:
            v.is_active = True
            st["vehicles_reactivated"] += 1
        matched[v.id] = uid
        used.add(uid)
    for v in (x for x in here if x.is_active and x.id not in matched):  # 2) faol mashinalar (admin qo'shganlari ham) — raqam bo'yicha
        uid = match_unit({u: n for u, n in units.items() if u not in used}, v.plate)
        if uid is not None:
            matched[v.id] = uid
            used.add(uid)
    by_key = {plate_key(v.plate): v for v in allv}
    for uid, name in sorted(units.items()):
        if uid in used:
            continue
        plate = unit_plate(name)
        if not plate:
            st["units_skipped"] += 1
            continue
        v = by_key.get(plate_key(plate))
        if v is not None:
            if v.district_id != district_id or (not v.is_active and v.origin != "gps"):
                st["plate_conflicts"].append(plate)  # boshqa tumanda yoki admin o'chirib qo'ygan
                continue
            if v.id in matched:
                st["units_skipped"] += 1
                continue
            if not v.is_active:
                v.is_active = True
                st["vehicles_reactivated"] += 1
        else:
            v = Vehicle(plate=plate, district_id=district_id, is_active=True, origin="gps")
            db.add(v)
            await db.flush()
            by_key[plate_key(plate)] = v
            here.append(v)
            byid[v.id] = v
            st["vehicles_created"] += 1
        matched[v.id] = uid
        used.add(uid)
    for vid, uid in sorted(matched.items()):  # 3) davlat raqami SmartGPS nomidan
        v, new = byid[vid], clean_plate(units[uid])
        if not new or new == v.plate:
            continue
        other = by_key.get(plate_key(new))
        if other is not None and other.id != v.id:
            if other.district_id == district_id and not other.is_active and other.origin == "gps" and other.id not in matched:
                other.is_active = True  # raqam avvalgisiga qaytarildi — obyekt o'sha mashinaga (v keyin faolsizlanadi)
                st["vehicles_reactivated"] += 1
                del matched[vid]
                matched[other.id] = uid
            else:
                st["plate_conflicts"].append(new)
            continue
        old = v.plate
        if by_key.get(plate_key(old)) is v:
            del by_key[plate_key(old)]
        v.plate = new
        by_key[plate_key(new)] = v
        db.add(VehicleEvent(vehicle_id=v.id, action="plate", summary=f"SmartGPS sinxroni: davlat raqami «{old}» → «{new}»"))
        st["vehicles_renamed"] += 1
    await db.flush()
    for v in here:
        uid = matched.get(v.id)
        if uid is not None:
            v.gps_name = (units[uid] or "")[:150] or None
            v.no_gps = False  # SmartGPS'da obyekti paydo bo'ldi — endi GPS'li
        elif units and v.origin == "gps" and v.is_active:  # bo'sh javobda (xato) hech narsa faolsizlanmaydi
            v.is_active = False
            st["vehicles_deactivated"] += 1
    vids = {v.id for v in here}
    for lk in list(links.values()):
        if lk.vehicle_id in vids and matched.get(lk.vehicle_id) != lk.ext_unit_id:
            await db.delete(lk)
            links.pop(lk.ext_unit_id)
    await db.flush()  # o'chirish yangi (source, unit) yozuvidan oldin — unique cheklov
    for vid, uid in matched.items():
        lk, nm = links.get(uid), (units[uid] or "")[:150]
        if lk is None:
            db.add(VehicleLink(vehicle_id=vid, source_id=source_id, ext_unit_id=uid, ext_name=nm, has_gps=True))
            st["vehicles_linked"] += 1
        elif lk.vehicle_id != vid or lk.ext_name != nm:
            lk.vehicle_id, lk.ext_name = vid, nm
            st["vehicles_linked"] += 1
    st["plate_conflicts"] = st["plate_conflicts"][:20]
    if st["vehicles_created"] or st["vehicles_reactivated"]:  # ТЕХ СВОДКА'dagi bog'lanmagan qatorlar — yangi mashinaga
        from app.services.gps import unmatched
        st["schedule_linked"] = await unmatched.link(db, district_id)
    return st
