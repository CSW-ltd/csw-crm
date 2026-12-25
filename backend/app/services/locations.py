"""Korxona joylashuvini GPS tasdiqlaydi (2026-11-11 qarori): legal shartnomada ixtiyoriy kiritgan nuqta/geofence/kadastr
yoki umuman kiritilmagan joylashuv — GPS navbatida. Faqat «Tasdiqlash» va «O'zgartirish» (izoh majburiy); o'zgartirilsa —
izoh GPS xodimi F.I.Sh. bilan Vaziyat paneliga va shartnomani kiritgan legal'ning bildirishnomalariga tushadi."""
import json
from datetime import datetime, time, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid, not_found
from app.db.base import utcnow
from app.models import Contract, Customer, Site, SituationEvent, User
from app.models.enums import LocationStatus, SituationLevel
from app.services import access, notifications, schedule, sites, situation
from app.services.geo import SMARTGPS_POINTS, SMARTGPS_RADIUS, coords_error, distance_m, geofence_error

QUEUE_STATUSES = ("signed", "returned", "approved", "draft", "review", "ready", "sent")  # shartnomasi bor korxonalar (loyiha va B2 jarayoni ham)


def geofence_of(c: Customer) -> dict | None:
    try:
        return json.loads(c.geofence) if c.geofence else None
    except ValueError:
        return None


async def _last_contract(db: AsyncSession, customer_id: int) -> Contract | None:
    q = (select(Contract).where(Contract.customer_id == customer_id, Contract.status.in_(QUEUE_STATUSES))
         .order_by(Contract.id.desc()).limit(1))
    return (await db.execute(q)).scalar_one_or_none()


async def queue(db: AsyncSession, actor: User, district_ids: list[int] | None = None) -> dict:
    """Tasdiqlanmagan joylashuvlar (o'z tumanlari): legal kiritgan (kutilmoqda) yoki umuman yo'q («to'ldirish kerak»).
    L: eng uzoq kutayotgani yuqorida (`since` — oxirgi shartnoma yaratilgan vaqt); `confirmed_today` — bugun tasdiqlanganlar."""
    has_contract = select(Contract.id).where(Contract.customer_id == Customer.id, Contract.status.in_(QUEUE_STATUSES)).exists()
    in_pending = select(Site.id).where(Site.id == Customer.site_id, Site.status == "pending").exists()  # bozor bilan birga tasdiqlanadi
    q = select(Customer).where(Customer.location_status != LocationStatus.confirmed, has_contract, ~in_pending).order_by(Customer.id.desc()).limit(500)
    done = select(func.count()).select_from(Customer).where(Customer.location_status == LocationStatus.confirmed,
                                                            Customer.location_confirmed_at >= _today_start())
    s = access.scope(actor)
    if s is not None:
        q = q.where(Customer.district_id.in_(s or {-1}))
        done = done.where(Customer.district_id.in_(s or {-1}))
    if district_ids is not None:  # dispatch oynasidagi tuman tanlovi (doira allaqachon tekshirilgan)
        q = q.where(Customer.district_id.in_(district_ids or [-1]))
        done = done.where(Customer.district_id.in_(district_ids or [-1]))
    items = []
    for c in (await db.execute(q)).scalars():
        ct = await _last_contract(db, c.id)
        author = await db.get(User, ct.created_by_id) if ct and ct.created_by_id else None
        items.append({"customer": brief(c), "contract": {"id": ct.id, "number": ct.display_number, "status": ct.status} if ct else None,
                      "entered_by": author.full_name if author else None,
                      "since": ct.created_at.isoformat(timespec="seconds") if ct and ct.created_at else None,
                      "state": "missing" if c.lat is None or c.lng is None else "pending"})
    items.sort(key=lambda x: (x["since"] is None, x["since"] or "", x["customer"]["id"]))
    return {"items": items, "confirmed_today": (await db.execute(done)).scalar_one(),
            "markets_pending": await sites.pending_count(db, actor, district_ids)}


def _today_start() -> datetime:
    """Toshkent vaqti bilan bugun 00:00 — UTC'da (bazada vaqt UTC, tzsiz)."""
    return datetime.combine(schedule.today(), time()) - timedelta(hours=5)


async def info(db: AsyncSession, actor: User, customer_id: int) -> dict:
    """Shartnoma ustasi / kartasi uchun: joylashuv holati, kim va qachon tasdiqlagan, GPS legal nuqtasini ko'chirgan bo'lsa — izohi."""
    c = await db.get(Customer, customer_id)
    if not c:
        raise not_found("customer")
    access.check_scope(actor, c.district_id)
    by = await db.get(User, c.location_confirmed_by_id) if c.location_confirmed_by_id else None
    change = None
    if c.location_status == LocationStatus.confirmed and c.location_source == "gps":
        ev = (await db.execute(select(SituationEvent).where(SituationEvent.kind == "location_changed", SituationEvent.ref_type == "customer",
                                                            SituationEvent.ref_id == c.id).order_by(SituationEvent.id.desc()).limit(1))
              ).scalar_one_or_none()
        if ev and c.location_confirmed_at and ev.created_at >= c.location_confirmed_at - timedelta(minutes=1):
            change = {"comment": json.loads(ev.params or "{}").get("comment")}
    return {"status": c.location_status.value, "source": c.location_source, "lat": c.lat, "lng": c.lng, "has_geofence": bool(c.geofence),
            "confirmed_by": by.full_name if by else None,
            "confirmed_at": c.location_confirmed_at.isoformat(timespec="seconds") if c.location_confirmed_at else None, "change": change}


def brief(c: Customer) -> dict:
    return {"id": c.id, "name": c.name, "code": c.code, "stir": c.stir, "district_id": c.district_id, "lat": c.lat, "lng": c.lng,
            "geofence": geofence_of(c), "cadastre": c.cadastre, "legal_address": c.legal_address, "is_rented": c.is_rented,
            "location_status": c.location_status.value, "location_source": c.location_source}


class ConfirmIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    geofence: dict
    cadastre: str | None = Field(None, max_length=40)
    comment: str | None = Field(None, max_length=500)
    smartgps: bool = True  # «SmartGPS'ga kiritilsin» (2026-12-21); geozonasi bor korxonada baribir yangilanadi
    geozone_id: int | None = None  # SmartGPS'dagi mavjud geozona (2026-12-22): shakl serverda o'sha geozonadan olinadi


async def _save(db: AsyncSession, actor: User, c: Customer, lat: float, lng: float, gf: dict, cadastre: str | None,
                comment: str | None, zone_name: str | None = None) -> None:
    """Joylashuvni yozadi va jurnalga tushiradi (commit — chaqiruvchida). Legal kiritganidan farq qilsa izoh majburiy."""
    cad = (cadastre or "").strip() or None
    old_gf = geofence_of(c)
    moved = c.lat is None or c.lng is None or distance_m(c.lat, c.lng, lat, lng) > 1
    # Legal'ning ma'lumoti o'zgardi: nuqta siljidi, legal chizgan geofence boshqacha yoki kadastr boshqa (geofence qo'shish — o'zgarish emas)
    changed = moved or (old_gf is not None and old_gf != gf) or (cad is not None and c.cadastre is not None and cad != c.cadastre)
    had_legal = c.lat is not None and c.lng is not None and c.location_source == "legal"
    comment = (comment or "").strip()
    if changed and had_legal and len(comment) < 3:
        raise invalid("comment_required", "Legal kiritgan joylashuv o'zgartirildi — izoh majburiy")
    c.lat, c.lng, c.geofence = lat, lng, json.dumps(gf)
    if cad is not None:
        c.cadastre = cad
    c.location_status, c.location_source = LocationStatus.confirmed, "gps"
    c.location_confirmed_by_id, c.location_confirmed_at = actor.id, utcnow()
    ct = await _last_contract(db, c.id)
    num = ct.display_number if ct else "—"
    via = f" (SmartGPS geozonasi «{zone_name}»)" if zone_name else ""
    if changed and had_legal:
        params = {"customer": c.name, "contract": num, "comment": comment, "gps": actor.full_name, **({"zone": zone_name} if zone_name else {})}
        situation.add(db, SituationLevel.info, "location_changed",
                      f"GPS joylashuvni o'zgartirdi{via}: {num} «{c.name}» — {actor.full_name}: {comment}",
                      params=params, district_id=c.district_id, actor_id=actor.id, ref=("customer", c.id))
        if ct and ct.created_by_id and ct.created_by_id != actor.id:
            notifications.add(db, ct.created_by_id, "location_changed",
                              f"{actor.full_name} joylashuvni o'zgartirdi: {num} «{c.name}» — {comment}",
                              params=params, actor_id=actor.id, ref=("customer", c.id))
    else:
        situation.activity(db, "act_location_confirmed", f"GPS joylashuvni tasdiqladi{via}: {num} «{c.name}»",
                           params={"customer": c.name, "contract": num, **({"zone": zone_name} if zone_name else {})},
                           district_id=c.district_id, actor_id=actor.id, ref=("customer", c.id))


async def apply_zone(db: AsyncSession, actor: User, c: Customer, geozone_id: int, *, comment: str | None, cadastre: str | None) -> str:
    """SmartGPS'dagi mavjud geozona bilan tasdiqlash (commit — chaqiruvchida): shakl geozonadan, `customer_zones` unga bog'lanadi."""
    from app.services.gps import zone_pick
    g = await zone_pick.resolve(db, c, geozone_id)
    sh = zone_pick.shape_for(g, c)
    if sh is None:
        raise invalid("zone_not_pickable", "Geozona shakli o'qilmadi")
    if code := geofence_error(sh["geofence"], max_points=SMARTGPS_POINTS, radius=SMARTGPS_RADIUS):
        raise invalid(code, "Geozona shakli CRM'ga mos emas")
    await _save(db, actor, c, sh["lat"], sh["lng"], sh["geofence"], cadastre, comment, zone_name=g.name or "—")
    return await zone_pick.link(db, actor, c, g)


async def confirm(db: AsyncSession, actor: User, customer_id: int, body: ConfirmIn) -> dict:
    """«Tasdiqlash» — o'zgarishsiz; «O'zgartirish» — nuqta/geofence/kadastr farq qilsa izoh majburiy.
    `geozone_id` — SmartGPS'dagi mavjud geozona tanlangan: yuborilgan shakl e'tiborsiz, SmartGPS'ga hech narsa yozilmaydi."""
    c = await db.get(Customer, customer_id, with_for_update=True)
    if not c:
        raise not_found("customer")
    access.check_scope(actor, c.district_id)
    if await sites.owned(db, c.id):  # aks holda bozor va ichidagilar eski joyda qolib ketardi
        raise conflict("site_owner_location", "Bozor chegarasi «Bozorlar» ro'yxatida, tarkibi bilan birga o'zgartiriladi")
    from app.services.gps import zone_requests
    await zone_requests.contract_guard(db, actor, c.id)
    if body.geozone_id is not None:
        zone = await apply_zone(db, actor, c, body.geozone_id, comment=body.comment, cadastre=body.cadastre)
    else:
        if code := coords_error(body.lat, body.lng):
            raise invalid(f"coords_{code}", "Koordinata noto'g'ri")
        if code := geofence_error(body.geofence):
            raise invalid(code, "Geofence noto'g'ri (radius 10–3000 m yoki 3+ nuqtali poligon)")
        await _save(db, actor, c, body.lat, body.lng, body.geofence, body.cadastre, body.comment)
        from app.services.gps import crm_zones
        zone = await crm_zones.on_location_saved(db, actor, c, body.smartgps)
    await situation.commit(db)
    await notifications.publish(db)
    return brief(c) | {"smartgps": zone}
