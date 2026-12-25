"""D3b: umumiy nuqtalar (bozor). Bog'langan korxonaning joylashuvi va chegarasi nuqtadan olinadi (manba — site).

T1c (2026-12-25): legal bozor bilan tuzilgan shartnomadan bozorni ochadi (`open_market`: customer_id — bozor boshqaruvi, `pending`) va
tashkilotlarni biriktiradi (o'z shartnomasi borini ham, yo'g'ini ham — `add_member`). GPS xodimi chegarani chizib tasdiqlaydi: oldinda
barcha tashkilotlar ro'yxati, ularning ham shu hududda ekani alohida tasdiqlanadi (`members_ok` + ko'rilgan ro'yxat `member_ids`), bu
yerda emaslari izoh bilan chiqariladi (`exclude`). Tasdiqlangach — ichidagi hamma korxona «tasdiqlangan»; keyin biriktirilgani darhol
tasdiqlanadi (GPS xodimlariga xabar). Chegara ko'chirilsa ham tarkib qayta tasdiqlanadi va hammasi yangilanadi.
Hajm korxonalarga taqsimlanmaydi: nuqta kartasida faqat jami (ma'lumot uchun)."""
import json
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid, not_found
from app.db.base import utcnow
from app.models import Contract, Customer, OrderForm, Request, Site, User, UserDistrict
from app.models.enums import LocationStatus, Role
from app.services import access, notifications, situation
from app.services.geo import coords_error, distance_m, geofence_error

LIVE = ("signed", "approved")
NO_SHAPE = "null"  # chegarasi hali chizilmagan bozor: JSON null — eski versiyaga qaytilsa ham ro'yxat ochiladi


class SiteIn(BaseModel):
    district_id: int
    name: str = Field(min_length=2, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    geofence: dict


class SiteUpdateIn(SiteIn):
    member_ids: list[int] = Field(default_factory=list, max_length=5000)  # xodim ko'rgan va tasdiqlagan tashkilotlar
    members_ok: bool = False  # «ularning ham joylashuvi shu yerda» — ikkinchi tasdiq
    exclude: list[int] = Field(default_factory=list, max_length=5000)  # bu bozorda emas — chiqariladi (izoh ≥10)
    comment: str | None = Field(None, max_length=500)
    smartgps: bool = True  # bozor boshqaruvi geozonasi SmartGPS'ga


def _check(body: SiteIn) -> None:
    if code := coords_error(body.lat, body.lng):
        raise invalid(f"coords_{code}", "Koordinata noto'g'ri")
    if code := geofence_error(body.geofence):
        raise invalid(code, "Geofence noto'g'ri (radius 10–3000 m yoki 3+ nuqtali poligon)")


def apply_to(cust: Customer, site: Site, actor_id: int | None = None) -> None:
    """Korxona joylashuvi — nuqtaniki, tasdiqlangan (GPS nuqtani tasdiqlagan). Bozor hali tasdiqlanmagan bo'lsa — faqat bog'lanadi."""
    cust.site_id = site.id
    if site.status != "confirmed":
        return
    cust.lat, cust.lng, cust.geofence = site.lat, site.lng, site.geofence
    cust.location_status, cust.location_source = LocationStatus.confirmed, "site"
    cust.location_confirmed_by_id = site.confirmed_by_id or site.created_by_id or actor_id
    cust.location_confirmed_at = utcnow()


def _month_start() -> datetime:
    d = date.today().replace(day=1)
    return datetime.combine(d, time.min) - timedelta(hours=5)  # Toshkent oy boshi (UTC)


async def _stats(db: AsyncSession, ids: list[int]) -> dict[int, dict]:
    out = {i: {"customers": 0, "active_contracts": 0, "month_m3": 0.0} for i in ids}
    if not ids:
        return out
    for sid, n in (await db.execute(select(Customer.site_id, func.count()).join(Site, Site.id == Customer.site_id)
                                     .where(Customer.site_id.in_(ids), or_(Site.customer_id.is_(None), Site.customer_id != Customer.id))
                                     .group_by(Customer.site_id))).all():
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


async def _owners(db: AsyncSession, rows: list[Site]) -> dict[int, dict]:
    """{nuqta: bozor boshqaruvi va uning oxirgi shartnomasi}."""
    ids = {s.customer_id: s.id for s in rows if s.customer_id}
    out = {ids[c.id]: {"id": c.id, "name": c.name, "contract": None}
           for c in (await db.execute(select(Customer).where(Customer.id.in_(ids or [-1])))).scalars()}
    for ct in (await db.execute(select(Contract).where(Contract.customer_id.in_(ids or [-1]), Contract.status != "deleted")
                                .order_by(Contract.id))).scalars():
        out[ids[ct.customer_id]]["contract"] = _contract(ct)
    return out


def _contract(ct: Contract) -> dict:
    today = date.today()
    return {"id": ct.id, "number": ct.display_number, "status": ct.status, "active": ct.status in LIVE and ct.valid_from <= today <= ct.valid_to}


def _out(s: Site, st: dict | None = None, owner: dict | None = None) -> dict:
    return {"id": s.id, "district_id": s.district_id, "kind": s.kind, "name": s.name, "lat": s.lat, "lng": s.lng,
            "geofence": json.loads(s.geofence) if s.geofence else None, "created_at": s.created_at, "status": s.status,
            "customer_id": s.customer_id, "owner": owner, "confirmed_at": s.confirmed_at, **(st or {})}


async def list_(db: AsyncSession, actor: User, district_id: int | None = None) -> list[dict]:
    q = select(Site).order_by(Site.status.desc(), Site.district_id, Site.name)  # kutilayotganlari yuqorida
    sc = access.scope(actor)
    if sc is not None:
        q = q.where(Site.district_id.in_(sc or {-1}))
    if district_id:
        access.check_scope(actor, district_id)
        q = q.where(Site.district_id == district_id)
    rows = list((await db.execute(q)).scalars())
    st = await _stats(db, [s.id for s in rows])
    own = await _owners(db, rows)
    return [_out(s, st[s.id], own.get(s.id)) for s in rows]


async def pending_count(db: AsyncSession, actor: User, district_ids: list[int] | None) -> int:
    q = select(func.count()).select_from(Site).where(Site.status == "pending")
    sc = access.scope(actor)
    if sc is not None:
        q = q.where(Site.district_id.in_(sc or {-1}))
    if district_ids is not None:
        q = q.where(Site.district_id.in_(district_ids or [-1]))
    return (await db.execute(q)).scalar_one()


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
    items = []
    for c in custs:
        if c.id == s.customer_id:
            continue
        ct = (await db.execute(select(Contract).where(Contract.customer_id == c.id, Contract.status.notin_(("deleted",)))
                               .order_by(Contract.id.desc()).limit(1))).scalar_one_or_none()
        items.append({"id": c.id, "name": c.name, "brand": c.brand, "code": c.code, "stir": c.stir, "lat": c.lat, "lng": c.lng,
                      "location_status": c.location_status.value, "location_source": c.location_source, "contract": _contract(ct) if ct else None})
    return {**_out(s, st, (await _owners(db, [s])).get(s.id)), "customers_list": items}


async def create(db: AsyncSession, actor: User, body: SiteIn) -> dict:
    access.check_scope(actor, body.district_id)
    _check(body)
    s = Site(district_id=body.district_id, name=body.name.strip(), lat=body.lat, lng=body.lng, geofence=json.dumps(body.geofence),
             created_by_id=actor.id, confirmed_by_id=actor.id, confirmed_at=utcnow())
    db.add(s)
    await db.flush()
    situation.activity(db, "act_site_created", f"Yangi bozor nuqtasi: «{s.name}»", params={"name": s.name},
                       district_id=s.district_id, actor_id=actor.id)
    await db.commit()
    return _out(s, (await _stats(db, [s.id]))[s.id])


def _comment(text: str | None, need: int, code: str, msg: str) -> str:
    text = (text or "").strip()
    if len(text) < need:
        raise invalid(code, msg)
    return text


async def update(db: AsyncSession, actor: User, site_id: int, body: SiteUpdateIn) -> dict:
    """GPS: bozorni tasdiqlash yoki chegarasini o'zgartirish. Tarkibi bo'lsa — ro'yxat va ikkinchi tasdiq majburiy; ro'yxat ochilganidan
    keyin o'zgargan bo'lsa — `site_members_changed` (xodim ko'rmagan tashkilot tasdiqlanib ketmasin)."""
    s = await _get(db, actor, site_id, lock=True)
    if body.district_id != s.district_id:
        raise invalid("site_district", "Nuqta tumani o'zgarmaydi")
    _check(body)
    gf, was_pending, had_point = json.dumps(body.geofence), s.status == "pending", s.lat is not None and s.lng is not None
    shifted = not had_point or distance_m(s.lat, s.lng, body.lat, body.lng) > 1
    moved = shifted or gf != s.geofence
    custs = list((await db.execute(select(Customer).where(Customer.site_id == s.id).order_by(Customer.id).with_for_update()
                                   .execution_options(populate_existing=True))).scalars())
    owner = next((c for c in custs if c.id == s.customer_id), None)
    members = {c.id: c for c in custs if c is not owner}
    out_ids = set(body.exclude)
    apply = was_pending or moved or bool(out_ids)
    if apply and members:
        if set(body.member_ids) | out_ids != set(members) or set(body.member_ids) & out_ids:
            raise conflict("site_members_changed", "Bozor tarkibi o'zgargan — ro'yxatni qayta ko'ring")
        if not body.members_ok:
            raise invalid("site_members_confirm", "Bozordagi tashkilotlar joylashuvi ham shu yerda ekanini tasdiqlang")
    comment = (body.comment or "").strip()
    if out_ids:
        comment = _comment(comment, 10, "site_exclude_note", "Bozorda emas deb chiqarilgan tashkilotlar uchun izoh kamida 10 belgi")
    elif was_pending and had_point and shifted:
        comment = _comment(comment, 3, "comment_required", "Legal kiritgan joylashuv o'zgartirildi — izoh majburiy")
    s.name = body.name.strip()
    zone = None
    if apply:
        from app.services.gps import crm_zones, zone_requests
        if owner is not None:
            await zone_requests.contract_guard(db, actor, owner.id)
        s.lat, s.lng, s.geofence, s.status = body.lat, body.lng, gf, "confirmed"
        s.confirmed_by_id, s.confirmed_at = actor.id, utcnow()
        gone = [members.pop(i) for i in sorted(out_ids)]
        for c in gone:
            detach(c)
            await crm_zones.on_location_saved(db, actor, c, False)
        for c in [*([owner] if owner else []), *members.values()]:
            apply_to(c, s, actor.id)
            st = await crm_zones.on_location_saved(db, actor, c, body.smartgps and c is owner)  # tarkibdagilar — faqat geozonasi bo'lsa
            zone = st if c is owner else zone
        n, params = len(members), {"name": s.name, "n": len(members), "out": len(gone), "comment": comment}
        tail = (f", {len(gone)} ta tashkilot chiqarildi" if gone else "") + (f". Izoh: {comment}" if comment else "")
        if was_pending:
            text = f"Bozor joylashuvi tasdiqlandi: «{s.name}» — ichidagi {n} ta tashkilot bilan{tail}"
            situation.activity(db, "act_site_confirmed", text, params=params, district_id=s.district_id, actor_id=actor.id, ref=("site", s.id))
        else:
            text = f"Bozor nuqtasi ko'chirildi: «{s.name}» — {n} ta korxona yangilandi{tail}"
            situation.activity(db, "act_site_moved", text, params=params, district_id=s.district_id, actor_id=actor.id)
        if (was_pending or gone) and s.created_by_id and s.created_by_id != actor.id:
            notifications.add(db, s.created_by_id, "site_confirmed", text, params=params, actor_id=actor.id, ref=("site", s.id))
    await situation.commit(db)
    await notifications.publish(db)
    return {**_out(s, (await _stats(db, [s.id]))[s.id], (await _owners(db, [s])).get(s.id)), "smartgps": zone}


def detach(c: Customer) -> None:
    """Bozordan chiqdi. Joylashuvi bozordan olingan bo'lsa — nuqta qoladi, chegara o'chadi, GPS qayta tasdiqlaydi; o'ziniki bo'lsa — o'zgarmaydi."""
    c.site_id = None
    if c.location_source == "site":
        c.geofence = None
        has = c.lat is not None and c.lng is not None
        c.location_status, c.location_source = (LocationStatus.pending, "legal") if has else (LocationStatus.none, None)
        c.location_confirmed_by_id = c.location_confirmed_at = None


async def owned(db: AsyncSession, customer_id: int) -> Site | None:
    """Shu korxona bozor boshqaruvi bo'lsa — uning bozori."""
    return (await db.execute(select(Site).where(Site.customer_id == customer_id))).scalar_one_or_none()


async def for_contract(db: AsyncSession, cust: Customer, site_id: int | None) -> Site | None:
    """Shartnoma ustasi: tanlangan bozor; bozor boshqaruvining o'zi doim o'z bozorida qoladi."""
    own = await owned(db, cust.id) if cust.id else None
    return own or (await db.get(Site, site_id) if site_id else None)


async def tell_gps(db: AsyncSession, actor: User, s: Site, kind: str, text: str, params: dict) -> None:
    """Tuman GPS xodimlariga (rahbardan tashqari) bildirishnoma."""
    extra = select(UserDistrict.user_id).where(UserDistrict.district_id == s.district_id)
    for uid in (await db.execute(select(User.id).where(User.role == Role.gps, User.is_active.is_(True), User.is_head.is_(False),
                                                       or_(User.district_id == s.district_id, User.id.in_(extra))))).scalars():
        notifications.add(db, uid, kind, text, params=params, actor_id=actor.id, ref=("site", s.id))
