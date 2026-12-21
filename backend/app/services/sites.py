"""D3b: umumiy nuqtalar (bozor). GPS xodimi yaratadi / ko'chiradi (customers.location_confirm); legal shartnomada korxonani bog'laydi.
Bog'langan korxonaning joylashuvi va chegarasi nuqtadan olinadi va «tasdiqlangan» (manba — site); nuqta ko'chirilsa — hammasi yangilanadi.
Hajm korxonalarga taqsimlanmaydi: nuqta kartasida faqat jami (ma'lumot uchun)."""
import json
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid, not_found
from app.db.base import utcnow
from app.models import Contract, Customer, OrderForm, Request, Site, User
from app.models.enums import LocationStatus
from app.services import access, situation
from app.services.geo import coords_error, distance_m, geofence_error

LIVE = ("signed", "approved")


class SiteIn(BaseModel):
    district_id: int
    name: str = Field(min_length=2, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    geofence: dict


def _check(body: SiteIn) -> None:
    if code := coords_error(body.lat, body.lng):
        raise invalid(f"coords_{code}", "Koordinata noto'g'ri")
    if code := geofence_error(body.geofence):
        raise invalid(code, "Geofence noto'g'ri (radius 10–3000 m yoki 3+ nuqtali poligon)")


def apply_to(cust: Customer, site: Site, actor_id: int | None = None) -> None:
    """Korxona joylashuvi — nuqtaniki, tasdiqlangan (GPS nuqtani tasdiqlagan)."""
    cust.site_id = site.id
    cust.lat, cust.lng, cust.geofence = site.lat, site.lng, site.geofence
    cust.location_status, cust.location_source = LocationStatus.confirmed, "site"
    cust.location_confirmed_by_id = actor_id or site.created_by_id
    cust.location_confirmed_at = utcnow()


def _month_start() -> datetime:
    d = date.today().replace(day=1)
    return datetime.combine(d, time.min) - timedelta(hours=5)  # Toshkent oy boshi (UTC)


async def _stats(db: AsyncSession, ids: list[int]) -> dict[int, dict]:
    out = {i: {"customers": 0, "active_contracts": 0, "month_m3": 0.0} for i in ids}
    if not ids:
        return out
    for sid, n in (await db.execute(select(Customer.site_id, func.count()).where(Customer.site_id.in_(ids)).group_by(Customer.site_id))).all():
        out[sid]["customers"] = n
    today = date.today()
    q = (select(Customer.site_id, func.count(Contract.id)).join(Contract, Contract.customer_id == Customer.id)
         .where(Customer.site_id.in_(ids), Contract.status.in_(LIVE), Contract.valid_from <= today, Contract.valid_to >= today)
         .group_by(Customer.site_id))
    for sid, n in (await db.execute(q)).all():
        out[sid]["active_contracts"] = n
    q = (select(Customer.site_id, func.sum(OrderForm.volume_m3)).join(Request, Request.customer_id == Customer.id)
         .join(OrderForm, OrderForm.request_id == Request.id)
         .where(Customer.site_id.in_(ids), OrderForm.closed_at >= _month_start()).group_by(Customer.site_id))
    for sid, v in (await db.execute(q)).all():
        out[sid]["month_m3"] = float(v or 0)
    return out


def _out(s: Site, st: dict | None = None) -> dict:
    return {"id": s.id, "district_id": s.district_id, "kind": s.kind, "name": s.name, "lat": s.lat, "lng": s.lng,
            "geofence": json.loads(s.geofence), "created_at": s.created_at, **(st or {})}


async def list_(db: AsyncSession, actor: User, district_id: int | None = None) -> list[dict]:
    q = select(Site).order_by(Site.district_id, Site.name)
    sc = access.scope(actor)
    if sc is not None:
        q = q.where(Site.district_id.in_(sc or {-1}))
    if district_id:
        access.check_scope(actor, district_id)
        q = q.where(Site.district_id == district_id)
    rows = list((await db.execute(q)).scalars())
    st = await _stats(db, [s.id for s in rows])
    return [_out(s, st[s.id]) for s in rows]


async def _get(db: AsyncSession, actor: User, site_id: int, lock: bool = False) -> Site:
    s = await db.get(Site, site_id, with_for_update=lock)
    if not s:
        raise not_found("site")
    access.check_scope(actor, s.district_id)
    return s


async def detail(db: AsyncSession, actor: User, site_id: int) -> dict:
    s = await _get(db, actor, site_id)
    st = (await _stats(db, [s.id]))[s.id]
    custs = list((await db.execute(select(Customer).where(Customer.site_id == s.id).order_by(Customer.name))).scalars())
    today = date.today()
    items = []
    for c in custs:
        ct = (await db.execute(select(Contract).where(Contract.customer_id == c.id, Contract.status.notin_(("deleted",)))
                               .order_by(Contract.id.desc()).limit(1))).scalar_one_or_none()
        items.append({"id": c.id, "name": c.name, "brand": c.brand, "code": c.code,
                      "contract": {"id": ct.id, "number": ct.display_number, "status": ct.status,
                                   "active": ct.status in LIVE and ct.valid_from <= today <= ct.valid_to} if ct else None})
    return {**_out(s, st), "customers_list": items}


async def create(db: AsyncSession, actor: User, body: SiteIn) -> dict:
    access.check_scope(actor, body.district_id)
    _check(body)
    s = Site(district_id=body.district_id, name=body.name.strip(), lat=body.lat, lng=body.lng, geofence=json.dumps(body.geofence),
             created_by_id=actor.id)
    db.add(s)
    await db.flush()
    situation.activity(db, "act_site_created", f"Yangi bozor nuqtasi: «{s.name}»", params={"name": s.name},
                       district_id=s.district_id, actor_id=actor.id)
    await db.commit()
    return _out(s, (await _stats(db, [s.id]))[s.id])


async def update(db: AsyncSession, actor: User, site_id: int, body: SiteIn) -> dict:
    s = await _get(db, actor, site_id, lock=True)
    if body.district_id != s.district_id:
        raise invalid("site_district", "Nuqta tumani o'zgarmaydi")
    _check(body)
    gf = json.dumps(body.geofence)
    moved = distance_m(s.lat, s.lng, body.lat, body.lng) > 1 or gf != s.geofence
    s.name, s.lat, s.lng, s.geofence = body.name.strip(), body.lat, body.lng, gf
    n = 0
    if moved:
        from app.services.gps import crm_zones
        for c in (await db.execute(select(Customer).where(Customer.site_id == s.id).with_for_update())).scalars():
            apply_to(c, s, actor.id)
            await crm_zones.on_location_saved(db, actor, c, False)  # SmartGPS'da geozonasi bo'lsa — yangilanadi
            n += 1
        situation.activity(db, "act_site_moved", f"Bozor nuqtasi ko'chirildi: «{s.name}» — {n} ta korxona yangilandi",
                           params={"name": s.name, "n": n}, district_id=s.district_id, actor_id=actor.id)
    await db.commit()
    return _out(s, (await _stats(db, [s.id]))[s.id])
