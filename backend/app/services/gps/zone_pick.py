"""Shartnoma joylashuvini SmartGPS'dagi MAVJUD geozonadan tanlash (2026-12-22).

- Manba — worker sinxronlagan `geozones` (korxona tumani ulanish(lar)i): faqat poligon va doira; tayoqchalar (chiziq), mahalla
  chegaralari (`mahalla_geozones`), МСП / konteyner (`gps_objects`) chiqarilmaydi. Boshqa korxonaga bog'langan yoki CRM yozgan
  geozona — «band» (korxona va shartnoma raqami bilan), tanlanmaydi.
- Taklif: nomi mos (MChJ, qo'shtirnoq, kirill-lotin farqsiz) yoki legal nuqtasi geozona ichida / 300 m gacha.
- Tanlangan geozona: shakl CRM'ga nusxalanadi (`customers.geofence`), nuqta — doirada markazi, poligonda legal nuqtasi (ichida
  bo'lsa) yoki markazi; `customer_zones` o'sha geozonaga bog'lanadi (`linked`, holati `ok`) — SmartGPS'ga hech narsa yozilmaydi.
- Avto-moslash: navbatdagi korxonaga tumanda nomi aynan mos YAGONA bo'sh geozona va legal nuqtasi uning ichida (yoki nuqta yo'q;
  qisman mos nomda — faqat nuqta ichida bo'lsa); bitta geozonaga bir nechta korxona da'vogar bo'lsa — hech biri olinmaydi."""
from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, invalid, not_found
from app.db.base import utcnow
from app.models import Customer, CustomerZone, GeozoneFolder, GeozoneGroup, Geozone, GpsObject, GpsSource, MahallaGeozone, User
from app.models.enums import LocationStatus
from app.services import access
from app.services.geo import distance_m, in_polygon
from app.services.normalize import key

NEAR_M = 300
LIST_MAX = 200
# Tashkiliy-huquqiy shakl va umumiy so'zlar — nom solishtirishda tashlanadi
_FORMS = {"mchj", "masuliyati", "mas'uliyati", "cheklangan", "jamiyati", "jamiyat", "aj", "aksiyadorlik", "xk", "xususiy", "korxona",
          "korxonasi", "ok", "oilaviy", "yatt", "qk", "dk", "uk", "ooo", "chp", "ip", "fx", "fermer", "xo'jaligi", "mchjsi", "llc"}


def name_key(text: str | None) -> str:
    """'«Асака Авто» МЧЖ' → 'asaka avto' (shakl so'zlari va tutuq belgisi tashlanadi)."""
    return " ".join(w for w in key(text).replace("'", "").split() if w not in {f.replace("'", "") for f in _FORMS})


def name_match(a: str, b: str) -> str | None:
    """'exact' — kalitlar teng; 'part' — biri ikkinchisida butun so'zlar bilan (qisqasi ≥ 6 belgi); aks holda None."""
    if not a or not b:
        return None
    if a == b:
        return "exact"
    s, l_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(s) >= 6 and re.search(rf"(^| ){re.escape(s)}( |$)", l_):
        return "part"
    return None


# --- geozona shakli ---
def _coords(g: Geozone) -> list:
    try:
        return json.loads(g.coords)
    except ValueError:
        return []


def polygon_points(g: Geozone) -> list[list[float]]:
    """[[lat, lng], ...] — yopuvchi (birinchisiga teng oxirgi) nuqtasiz."""
    pts = [[float(p[1]), float(p[0])] for p in _coords(g) if isinstance(p, (list, tuple)) and len(p) >= 2]
    if len(pts) > 3 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def circle_of(g: Geozone) -> tuple[float, float, int] | None:
    c = _coords(g)
    r = g.radius_m or g.width_m
    if not (isinstance(c, (list, tuple)) and len(c) >= 2 and r):
        return None
    return float(c[1]), float(c[0]), int(round(float(r)))


def center_of(g: Geozone) -> tuple[float, float]:
    if g.kind == "circle" and (ci := circle_of(g)):
        return ci[0], ci[1]
    return (g.min_lat + g.max_lat) / 2, (g.min_lng + g.max_lng) / 2


def contains(g: Geozone, lat: float, lng: float) -> bool:
    if g.kind == "circle":
        ci = circle_of(g)
        return bool(ci) and distance_m(ci[0], ci[1], lat, lng) <= ci[2]
    if not (g.min_lat <= lat <= g.max_lat and g.min_lng <= lng <= g.max_lng):
        return False
    return in_polygon(lat, lng, polygon_points(g))


def dist_to(g: Geozone, lat: float, lng: float) -> int:
    """0 — ichida; aks holda chegaraga (doira) yoki eng yaqin uchiga (poligon) taxminiy masofa, m."""
    if contains(g, lat, lng):
        return 0
    if g.kind == "circle" and (ci := circle_of(g)):
        return max(0, distance_m(ci[0], ci[1], lat, lng) - ci[2])
    pts = polygon_points(g)
    return min((distance_m(p[0], p[1], lat, lng) for p in pts), default=distance_m(*center_of(g), lat, lng))


def shape_for(g: Geozone, c: Customer) -> dict | None:
    """Korxonaga yoziladigan joylashuv: {lat, lng, geofence}. Poligonda legal nuqtasi ichida bo'lsa — o'sha nuqta qoladi."""
    if g.kind == "circle":
        ci = circle_of(g)
        return {"lat": ci[0], "lng": ci[1], "geofence": {"type": "circle", "radius": ci[2]}} if ci else None
    pts = polygon_points(g)
    if len(pts) < 3:
        return None
    if c.lat is not None and c.lng is not None and in_polygon(c.lat, c.lng, pts):
        lat, lng = c.lat, c.lng
    else:
        lat, lng = center_of(g)
        if not in_polygon(lat, lng, pts):  # botiq poligon — markaz tashqarida bo'lsa, uchlar o'rtachasi
            lat, lng = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return {"lat": round(lat, 7), "lng": round(lng, 7), "geofence": {"type": "polygon", "points": pts}}


# --- tumandagi tanlanadigan geozonalar ---
async def _source_ids(db: AsyncSession, district_id: int) -> list[int]:
    return list((await db.execute(select(GpsSource.id).where(GpsSource.district_id == district_id, GpsSource.is_active.is_(True)))).scalars())


async def pool(db: AsyncSession, district_id: int) -> list[Geozone]:
    sids = await _source_ids(db, district_id)
    if not sids:
        return []
    skip = select(MahallaGeozone.geozone_id)
    objs = select(GpsObject.geozone_id)
    # respublika / viloyat / tuman chegarasi korxona joyi bo'la olmaydi (har qanday nuqta uning ichida)
    area = select(GeozoneFolder.geozone_id).where(GeozoneFolder.level != "group", GeozoneFolder.geozone_id.is_not(None))
    q = (select(Geozone).where(Geozone.source_id.in_(sids), Geozone.is_active.is_(True), Geozone.kind.in_(["polygon", "circle"]),
                               or_(Geozone.crm_state.is_(None), Geozone.crm_state == "synced"),  # yozilmagani SmartGPS'dagidan farq qiladi
                               Geozone.id.not_in(skip), Geozone.id.not_in(objs), Geozone.id.not_in(area)).order_by(Geozone.id))
    return list((await db.execute(q)).scalars())


async def _groups(db: AsyncSession, zones: list[Geozone]) -> dict[tuple[int, int, int], list[str]]:
    sids = {g.source_id for g in zones}
    out: dict[tuple[int, int, int], list[str]] = {}
    for gr in (await db.execute(select(GeozoneGroup).where(GeozoneGroup.source_id.in_(sids or {-1}), GeozoneGroup.is_active.is_(True)))).scalars():
        try:
            ids = json.loads(gr.zone_ids or "[]")
        except ValueError:
            ids = []
        for z in ids:
            out.setdefault((gr.source_id, gr.ext_resource_id, int(z)), []).append(gr.name)
    return out


async def taken(db: AsyncSession, zones: list[Geozone]) -> dict[tuple[int, int, int], int]:
    """{(manba, resurs, geozona): korxona} — bog'langan yoki CRM yozgan (o'chirilmagan) geozonalar."""
    sids = {g.source_id for g in zones}
    rows = (await db.execute(select(CustomerZone.source_id, CustomerZone.ext_resource_id, CustomerZone.ext_zone_id, CustomerZone.customer_id)
                             .where(CustomerZone.source_id.in_(sids or {-1}), CustomerZone.ext_zone_id.is_not(None),
                                    CustomerZone.state != "deleted"))).all()
    return {(s, r, z): cid for s, r, z, cid in rows}


def zkey(g: Geozone) -> tuple[int, int, int]:
    return g.source_id, g.ext_resource_id, g.ext_id


async def _owners(db: AsyncSession, ids: set[int]) -> dict[int, dict]:
    from app.services.gps.crm_zones import _number
    out = {}
    for c in (await db.execute(select(Customer).where(Customer.id.in_(ids or {-1})))).scalars():
        out[c.id] = {"customer": c.name, "contract": await _number(db, c.id)}
    return out


async def candidates(db: AsyncSession, actor: User, customer_id: int, q: str | None = None) -> dict:
    """«SmartGPS geozonasidan» ro'yxati: taklif qilinganlari yuqorida, keyin legal nuqtasiga yaqinlari / nomi bo'yicha (≤200)."""
    c = await db.get(Customer, customer_id)
    if c is None:
        raise not_found("customer")
    access.check_scope(actor, c.district_id)
    zones = await pool(db, c.district_id)
    busy = await taken(db, zones)
    groups = await _groups(db, zones)
    ck, qk = name_key(c.name), key(q or "")
    has_pt = c.lat is not None and c.lng is not None
    rows = []
    for g in zones:
        gk = name_key(g.name)
        if qk and qk not in key(g.name) and not any(qk in key(n) for n in groups.get(zkey(g), [])):
            continue
        d = dist_to(g, c.lat, c.lng) if has_pt else None
        m = name_match(ck, gk)
        rows.append((g, d, m))

    def rank(x):
        g, d, m = x
        sug = m is not None or (d is not None and d <= NEAR_M)
        return (not sug, {"exact": 0, "part": 1}.get(m, 2), d if d is not None else 10 ** 9, key(g.name))
    rows.sort(key=rank)
    total = len(rows)
    rows = rows[:LIST_MAX]
    owners = await _owners(db, {busy[zkey(g)] for g, _, _ in rows if zkey(g) in busy and busy[zkey(g)] != c.id})
    items = []
    for g, d, m in rows:
        sh = shape_for(g, c)
        if sh is None:
            continue
        own = busy.get(zkey(g))
        items.append({"id": g.id, "name": g.name or "—", "kind": g.kind, "groups": groups.get(zkey(g), []), "distance_m": d,
                      "match": m, "suggest": m is not None or (d is not None and d <= NEAR_M), "color": g.color,
                      "taken": owners.get(own) if own and own != c.id else None, "mine": own == c.id, **sh})
    return {"items": items, "total": total, "has_sources": bool(await _source_ids(db, c.district_id))}


# --- bog'lash ---
async def resolve(db: AsyncSession, c: Customer, geozone_id: int) -> Geozone:
    """Korxona uchun tanlanadigan geozona (shu tuman, chiziq / mahalla / МСП / konteyner emas, band emas)."""
    g = await db.get(Geozone, geozone_id)
    if g is None or not g.is_active:
        raise not_found("geozone")
    if g.source_id not in await _source_ids(db, c.district_id) or g.kind not in ("polygon", "circle"):
        raise invalid("zone_not_pickable", "Bu geozona korxona tumaniga tegishli emas yoki tanlab bo'lmaydi")
    if (await db.execute(select(MahallaGeozone.geozone_id).where(MahallaGeozone.geozone_id == g.id).limit(1))).first() or \
            (await db.execute(select(GpsObject.id).where(GpsObject.geozone_id == g.id).limit(1))).first():
        raise invalid("zone_not_pickable", "Mahalla, МСП yoki konteyner geozonasini tanlab bo'lmaydi")
    own = (await taken(db, [g])).get(zkey(g))
    if own is not None and own != c.id:
        raise invalid("zone_taken", "Bu geozona boshqa shartnomaga bog'langan")
    return g


async def link(db: AsyncSession, actor: User, c: Customer, g: Geozone) -> str:
    """`customer_zones` qatorini SmartGPS'dagi geozonaga bog'laydi (commit — chaqiruvchida). Korxona joylashuvi allaqachon yozilgan."""
    from app.services.gps.crm_zones import ACTIVE, build, shape_hash
    row = (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == c.id))).scalar_one_or_none()
    if row is not None and not row.linked and row.ext_zone_id is not None and row.state in ACTIVE and row.op != "delete" \
            and (row.source_id, row.ext_resource_id, row.ext_zone_id) != zkey(g):
        raise invalid("zone_has_crm", "Korxonaning CRM yozgan SmartGPS geozonasi bor — avval «SmartGPS geozonalari»dan o'chiring")
    data = await build(db, c)
    if data is None:
        raise invalid("zone_no_location", "Korxonada joylashuv yo'q")
    if g.crm_state is not None:  # G1b-4: endi `customer_zones` boshqaradi
        from app.services.gps import zone_writes
        await zone_writes.release(db, g)
    data["n"] = (g.name or data["n"])[:200]
    if row is None:
        row = CustomerZone(customer_id=c.id, district_id=c.district_id, name=data["n"], payload="{}", payload_hash="")
        db.add(row)
    row.district_id, row.linked = c.district_id, True
    row.source_id, row.ext_resource_id, row.ext_zone_id = zkey(g)
    row.name, row.payload = data["n"], json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    row.payload_hash = row.remote_hash = shape_hash(data["n"], data["t"], data["p"])
    row.state, row.op, row.attempts, row.next_try_at, row.last_error, row.delete_note = "ok", "update", 0, None, None, None
    row.requested_by_id, row.requested_at, row.checked_at = actor.id, utcnow(), None
    return row.state


# --- avto-moslash ---
async def auto_match(db: AsyncSession, actor: User, district_ids: list[int] | None = None) -> dict:
    """Navbatdagi korxonalar uchun ishonchli juftlar (nomi mos yagona bo'sh geozona + legal nuqtasi ichida yoki yo'q)."""
    from app.services import locations
    queue = (await locations.queue(db, actor, district_ids))["items"]
    by_d: dict[int, list[dict]] = {}
    for it in queue:
        by_d.setdefault(it["customer"]["district_id"], []).append(it)
    pairs: list[tuple[dict, Geozone, str, int | None]] = []
    groups_all: dict = {}
    for did, items in by_d.items():
        zones = await pool(db, did)
        if not zones:
            continue
        busy = await taken(db, zones)
        free = [g for g in zones if zkey(g) not in busy]
        groups_all.update(await _groups(db, zones))
        idx: dict[str, list[Geozone]] = {}
        for g in free:
            idx.setdefault(name_key(g.name), []).append(g)
        for it in items:
            cu = it["customer"]
            ck = name_key(cu["name"])
            if not ck:
                continue
            has_pt = cu["lat"] is not None and cu["lng"] is not None
            exact = idx.get(ck, [])
            if len(exact) == 1:
                g = exact[0]
                d = dist_to(g, cu["lat"], cu["lng"]) if has_pt else None
                if d is None or d == 0:
                    pairs.append((it, g, "exact", d))
                continue
            if exact or not has_pt:
                continue  # nomdoshlar ko'p yoki qisman mosda nuqta yo'q — noaniq
            part = [g for g in free if name_match(ck, name_key(g.name)) == "part" and contains(g, cu["lat"], cu["lng"])]
            if len(part) == 1:
                pairs.append((it, part[0], "part", 0))
    claims: dict[int, int] = {}
    for _, g, _, _ in pairs:
        claims[g.id] = claims.get(g.id, 0) + 1
    out = []
    for it, g, m, d in pairs:
        if claims[g.id] > 1:
            continue
        out.append({"customer": it["customer"], "contract": it["contract"], "state": it["state"],
                    "zone": {"id": g.id, "name": g.name or "—", "kind": g.kind, "groups": groups_all.get(zkey(g), []), "match": m,
                             "distance_m": d, "color": g.color}})
    return {"items": out, "queue": len(queue)}


class AutoItem(BaseModel):
    customer_id: int
    geozone_id: int


class AutoIn(BaseModel):
    items: list[AutoItem] = Field(min_length=1, max_length=500)


async def auto_apply(db: AsyncSession, actor: User, body: AutoIn) -> dict:
    """Belgilangan juftlarni tasdiqlash: har biri «Joylashuvni tasdiqlash» qoidalari bilan (izoh kerak bo'lgani — o'tkazib yuboriladi)."""
    from app.services import locations
    done, skipped = 0, []
    seen: set[int] = set()
    for it in body.items:
        c = await db.get(Customer, it.customer_id)
        if c is None or c.location_status == LocationStatus.confirmed or it.geozone_id in seen:
            skipped.append({"customer_id": it.customer_id, "code": "loc_auto_skip"})
            continue
        access.check_scope(actor, c.district_id)
        try:
            async with db.begin_nested():
                g = await db.get(Geozone, it.geozone_id)
                note = f"Avto-moslash: legal nuqtasi SmartGPS geozonasi «{g.name if g else '—'}» ichida"
                await locations.apply_zone(db, actor, c, it.geozone_id, comment=note, cadastre=None)
            seen.add(it.geozone_id)
            done += 1
        except AppError as e:  # har juft alohida; xato kodi qaytariladi
            skipped.append({"customer_id": it.customer_id, "code": e.code})
    from app.services import notifications, situation
    await situation.commit(db)
    await notifications.publish(db)
    return {"confirmed": done, "skipped": skipped}
