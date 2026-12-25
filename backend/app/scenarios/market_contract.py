"""Ssenariy `market_contract` (T1c, 2026-12-25): bozor shartnomasi va ichidagi tashkilotlar.

gps-mock tumanida (yo'q bo'lsa csw.gps tumani): «[TEST] Sinov bozori MChJ» — shartnomasi TS-BZ-0001, bozor deb belgilangan, joylashuvi
GPS tasdig'ini kutmoqda; ichida 4 ta tashkilot: 1 — o'z shartnomasi TS-BZ-0002 bilan, 2 va 3 — shartnomasiz (bozor shartnomasi ichida),
4 — nuqtasi ~3 km uzoqda (GPS xodimi chiqarib yuborishi uchun). «[TEST] Bozorga nomzod» — keyin biriktirish uchun. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.models import Contract, Customer, Site
from app.models.enums import ContractType, LocationStatus
from app.scenarios.zone_pick import _center, _grant, _mock_source, _user
from app.services.normalize import key
from app.services.sites import NO_SHAPE

TITLE = "Bozor shartnomasi: tarkibi bilan joylashuv tasdig'i"
MARKET = "[TEST] Sinov bozori MChJ"
# (nomi, shartnoma raqami, nuqtasi — bozor markazidan siljish, bozor ichida)
SPECS = [(MARKET, "TS-BZ-0001", (0.0, 0.0), True), ("[TEST] Bozor do'koni 1", "TS-BZ-0002", (0.0002, 0.0002), True),
         ("[TEST] Bozor do'koni 2", None, None, True), ("[TEST] Bozor do'koni 3", None, None, True),
         ("[TEST] Uzoqdagi do'kon 4", None, (0.027, 0.0), True), ("[TEST] Bozorga nomzod 5", "TS-BZ-0003", None, False)]


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    gps, legal = await _user(db, "csw.gps"), await _user(db, "csw.yurist")
    src = await _mock_source(db)
    did = src.district_id if src else gps.district_id if gps else None
    if did is None:
        return ["  ! gps-mock ulanishi ham, csw.gps ham yo'q — o'tkazib yuborildi"]
    out: list[str] = []
    for u in (gps, legal):
        await _grant(db, u, did, out)
    names = {s[0]: s for s in SPECS}
    have = {c.name: c for c in (await db.execute(select(Customer).where(Customer.district_id == did, Customer.name.in_(list(names))))).scalars()}
    if len(have) == len(SPECS) and not reset:
        return [*out, "  allaqachon bor — tegilmadi"]
    lat0, lng0 = _center()
    lat0, lng0, today = lat0 - 0.012, lng0 - 0.012, date.today()
    for i, (name, number, d, _) in enumerate(SPECS, 1):
        c = have.get(name)
        if c is None:
            c = have[name] = Customer(fixed_no=f"TS-BZ-{i}", name=name, name_key=key(name), district_id=did, source="manual")
            db.add(c)
        c.lat, c.lng = (round(lat0 + d[0], 6), round(lng0 + d[1], 6)) if d else (None, None)
        c.geofence = c.location_confirmed_by_id = c.location_confirmed_at = c.site_id = None
        c.location_status, c.location_source = (LocationStatus.pending, "legal") if d else (LocationStatus.none, None)
        await db.flush()
        if number and (await db.execute(select(Contract.id).where(Contract.number == number))).first() is None:
            db.add(Contract(customer_id=c.id, number=number, type=ContractType.by_volume, status="signed", is_active=True, source="manual",
                            price=80000, annual_volume=60, signed_on=today, valid_from=today - timedelta(days=5),
                            valid_to=today + timedelta(days=360), created_by_id=legal.id if legal else None))
    owner = have[MARKET]
    site = (await db.execute(select(Site).where(Site.customer_id == owner.id))).scalar_one_or_none()
    if site is None:
        site = Site(district_id=did, customer_id=owner.id, name="[TEST] Sinov bozori")
        db.add(site)
    site.name, site.status, site.lat, site.lng, site.geofence = "[TEST] Sinov bozori", "pending", owner.lat, owner.lng, NO_SHAPE
    site.created_by_id, site.confirmed_by_id, site.confirmed_at = legal.id if legal else None, None, None
    await db.flush()
    for name, _, _, inside in SPECS:
        have[name].site_id = site.id if inside else None
    await db.commit()
    return [*out, "  «[TEST] Sinov bozori» — tasdiq kutmoqda, ichida 4 ta tashkilot (4-si ~3 km uzoqda)",
            "  ko'rish: dispatch › «Joylashuvni tasdiqlash» › «Bozorlar»; legal › «Bozorlar» yoki shartnoma TS-BZ-0001"]
