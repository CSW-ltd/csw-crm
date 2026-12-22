"""Ssenariy `zone_pick` (2026-12-22): «Joylashuvni tasdiqlash» — SmartGPS geozonasidan tanlash va «Avto-moslash».

gps-mock'dagi «[TEST] YURIDIKLAR» guruhi (`mock_server.scenario_zones`, GPS_MOCK_SCENARIOS=1) va shu tumanda 8 ta `[TEST]`
korxona + imzolangan shartnoma (TS-ZP-0001…0008). Tuman — gps-mock'ga ulangan GPS ulanishiniki (yo'q bo'lsa csw.gps tumani);
csw.gps va csw.yurist'ga shu tuman biriktiriladi. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import os
from datetime import date, timedelta

from sqlalchemy import or_, select

from app.gps import mock_server
from app.models import Contract, Customer, CustomerZone, District, Geozone, GpsSource, User, UserDistrict
from app.models.enums import ContractType, LocationStatus, Role
from app.services.normalize import key

TITLE = "Joylashuvni SmartGPS geozonasidan tanlash va avto-moslash"
CODE = "TS-ZP-"
DEFAULT_CENTER = (40.6415, 72.2390)  # deploy/test/compose.yml dagi GPS_MOCK_CENTER sukuti bilan bir xil

# (raqam, nomi, legal nuqtasi: (geozona, dlat, dlng) | (None, dlat, dlng) — maydon markazidan | None, kutiladigan natija)
SPECS = [
    (1, "[TEST] Bog'bon Savdo MChJ", (201, 0.0002, 0.0002),
     "«SmartGPS geozonasidan»: «[TEST] Bog'bon Savdo» birinchi, «Taklif · Nomi mos · Legal nuqtasi ichida»; izoh so'ralmaydi; "
     "yaqinda «[TEST] Band Obyekt» — «Band: [TEST] Band Obyekt MChJ»; avto-moslashda bor"),
    (2, "[TEST] Doira Servis MChJ", (202, 0.0, 0.0004),
     "doira «[TEST] Doira Servis»: nuqta markazga ko'chadi — izoh majburiy; avto-moslashda bor (izoh avtomatik)"),
    (3, "[TEST] Ikki Nom MChJ", (203, 0.0001, 0.0001),
     "ro'yxatda ikkita «[TEST] Ikki Nom»; avto-moslashda YO'Q (nomdosh ikki geozona)"),
    (4, "[TEST] Uzoq Ombor MChJ", (None, 0.0, 0.008),
     "«[TEST] Uzoq Ombor» — ~4 km uzoqda, taklif emas; avto-moslashda YO'Q (nuqta geozonadan tashqarida)"),
    (5, "[TEST] Katta Bozor MChJ", None,
     "legal nuqtasi yo'q («To'ldirish kerak»); «[TEST] Katta Bozor» — 320 nuqtali poligon; avto-moslashda bor (nuqtasiz)"),
    (6, "[TEST] Band Obyekt MChJ", "linked",
     "navbatda yo'q — tasdiqlangan va «[TEST] Band Obyekt»ga bog'langan; «SmartGPS geozonalari»da «Bog'langan», «Bog'lanishni uzish»"),
    (7, "[TEST] Yashil Choyxona Markazi", (208, 0.0001, -0.0001),
     "«[TEST] Yashil Choyxona» — «Nomi qisman mos»; avto-moslashda bor (qisman mos + nuqta ichida)"),
    (8, "[TEST] Yangi Do'kon MChJ", (None, -0.006, 0.006),
     "mos geozona yo'q — «Chizish» rejimida nuqta / radius / poligon bilan tasdiqlanadi"),
]


def _center() -> tuple[float, float]:
    try:
        lat, lng = (float(x) for x in os.environ.get("GPS_MOCK_CENTER", "").split(","))
        return lat, lng
    except ValueError:
        return DEFAULT_CENTER


def _point(spec, zones: dict) -> tuple[float, float] | None:
    if not isinstance(spec, tuple):
        return None
    zid, dlat, dlng = spec
    if zid is None:
        lat, lng = _center()
        return round(lat + 0.02 + dlat, 6), round(lng + 0.02 + dlng, 6)
    p = zones[zid]["p"]
    lat, lng = sum(q["y"] for q in p) / len(p), sum(q["x"] for q in p) / len(p)
    return round(lat + dlat, 6), round(lng + dlng, 6)


async def _user(db, username: str) -> User | None:
    return (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()


async def _grant(db, u: User | None, district_id: int, out: list[str]) -> None:
    if u is None:
        return
    if u.district_id == district_id or (await db.get(UserDistrict, (u.id, district_id))):
        return
    db.add(UserDistrict(user_id=u.id, district_id=district_id))
    out.append(f"  {u.username}ga tuman biriktirildi")


async def _mock_source(db) -> GpsSource | None:
    q = (select(GpsSource).where(GpsSource.district_id.is_not(None), GpsSource.is_active.is_(True),
                                 or_(GpsSource.server.like("%gps-mock%"), GpsSource.account == mock_server.MOCK_USER))
         .order_by(GpsSource.id).limit(1))
    return (await db.execute(q)).scalar_one_or_none()


async def _zones_in_db(db, src: GpsSource) -> dict[int, Geozone]:
    rows = (await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.is_active.is_(True),
                                                   Geozone.ext_id.in_(list(mock_server.scenario_zones()))))).scalars()
    return {g.ext_id: g for g in rows}


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    from app.services import locations
    from app.services.gps import zone_pick
    out: list[str] = []
    zones = mock_server.scenario_zones(_center())
    gps, legal = await _user(db, "csw.gps"), await _user(db, "csw.yurist")
    admin = await _user(db, "csw.admin") or (await db.execute(select(User).where(User.role == Role.admin, User.is_active.is_(True))
                                                             .order_by(User.id).limit(1))).scalar_one_or_none()
    src = await _mock_source(db)
    if src is not None:
        district_id = src.district_id
        if len(await _zones_in_db(db, src)) < len(zones):  # worker hali sinxronlamagan — hozir olinadi
            from app.gps.sync import sync_source
            try:
                log = await sync_source(db, src, transport=transport)
                out.append("  gps-mock sinxronlandi" if log.ok else f"  ! gps-mock sinxroni xato: {log.error}")
            except Exception as e:  # noqa: BLE001 — ssenariy davom etadi, geozonalar keyingi sinxronda keladi
                await db.rollback()
                out.append(f"  ! gps-mock sinxroni xato: {e}")
        gz = await _zones_in_db(db, src)
        if len(gz) < len(zones):
            out.append(f"  ! gps-mock'da [TEST] geozonalari {len(gz)}/{len(zones)} — gps-mock konteynerida GPS_MOCK_SCENARIOS=1 bormi?")
    else:
        if gps is None or not gps.district_id:
            raise RuntimeError("gps-mock ulanishi ham, csw.gps tumani ham yo'q — avval seed / GPS ulanishi")
        district_id, gz = gps.district_id, {}
        out.append("  ! gps-mock'ga ulangan GPS ulanishi yo'q — Admin › Geozonalar › «Ulanish qo'shish» (http://gps-mock:8765, "
                   "test_akkaunt), keyin `python -m app.scenarios zone_pick --reset`. Hozircha faqat «Chizish» sinaladi")
    district = await db.get(District, district_id)
    out.append(f"  tuman: {district.name if district else district_id}")
    await _grant(db, gps, district_id, out)
    await _grant(db, legal, district_id, out)

    created = restored = 0
    linked_spec = None
    for no, name, spec, _ in SPECS:
        fixed = f"{CODE}{no:02d}"
        c = (await db.execute(select(Customer).where(Customer.fixed_no == fixed))).scalar_one_or_none()
        if c is not None and not reset:
            continue
        pt = _point(spec, zones)
        if c is None:
            c = Customer(fixed_no=fixed, name=name, name_key=key(name), district_id=district_id, activity_type="Savdo",
                         legal_address=f"{district.name if district else ''}, sinov ko'chasi, {no}-uy", phone="+998 00 000-00-00",
                         source="manual")
            db.add(c)
            await db.flush()
            db.add(Contract(customer_id=c.id, number=f"TS-ZP-{no:04d}", type=ContractType.monthly, status="signed", source="manual",
                            signed_on=date.today() - timedelta(days=no), valid_from=date.today() - timedelta(days=30),
                            valid_to=date.today() + timedelta(days=335), price=100_000, place="sinov",
                            created_by_id=legal.id if legal else None))
            created += 1
        else:
            restored += 1
            row = (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == c.id))).scalar_one_or_none()
            if row is not None:
                await db.delete(row)
        c.district_id = district_id
        c.lat, c.lng = pt if pt else (None, None)
        c.geofence, c.cadastre = None, None
        c.location_status = LocationStatus.pending if pt else LocationStatus.none
        c.location_source = "legal" if pt else None
        c.location_confirmed_by_id = c.location_confirmed_at = None
        if spec == "linked":
            linked_spec = c
    await db.flush()
    if linked_spec is not None:
        g = gz.get(207)
        if g is None:
            out.append("  ! «[TEST] Band Obyekt» geozonasi bazada yo'q — 6-korxona bog'lanmadi (gps-mock sinxronidan keyin --reset)")
        else:
            sh = zone_pick.shape_for(g, linked_spec)
            linked_spec.lat, linked_spec.lng = sh["lat"], sh["lng"]
            await locations._save(db, admin or gps, linked_spec, sh["lat"], sh["lng"], sh["geofence"], None, None, zone_name=g.name)
            await zone_pick.link(db, admin or gps, linked_spec, g)
    await db.commit()
    out.insert(0, f"  korxonalar: yangi {created}, tiklangan {restored}, o'zgarmagan {len(SPECS) - created - restored}")
    out.append("  Kutiladigan natijalar (csw.gps › Joylashuvni tasdiqlash):")
    out += [f"    TS-ZP-{no:04d} {name}: {exp}" for no, name, _, exp in SPECS]
    return out
