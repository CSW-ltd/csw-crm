"""Joylashuv → SmartGPS (2026-12-21), API tomoni: shartnoma (korxona) geozonasini tuman SmartGPS akkauntiga yozish navbati. API SmartGPS'ga chiqmaydi — `customer_zones` qatorini `pending` qiladi, gps-worker (app/gps/writer.py,
alohida yozish tokeni) bajaradi.

- Tuman GPS xodimi (dispetcher), GPS rol rahbari, admin «Joylashuvni tasdiqlash»da «SmartGPS'ga kiritilsin» (sukut — yoqiq) bilan
  saqlasa — darhol navbatga (rahbar tasdig'isiz). Manager tasdiqlasa — yozilmaydi, «Yuborilmagan»da qoladi.
- SmartGPS'da geozonasi bor korxonaning joylashuvi kim tomonidan o'zgartirilsa ham — o'sha geozona yangilanadi.
- SmartGPS'dagi oddiy yuridiklar kabi (2026-12-21, ikkinchi tahrir): nomi — faqat korxona (filialda — filial) nomi, tavsif bo'sh;
  guruh — korxona turi (OKED → `business_types`) bo'yicha admin tanlagan mavjud SmartGPS guruhi (`settings.type_groups`, mos
  kelmasa — `settings.default_group_id`); rang / ikonka — o'sha guruhdagi oddiy geozonalardan (worker). CRM bilan bog'lanish —
  faqat bazada (`ext_zone_id`). Payload versiyasi `v` — eski versiyadagi yozuvlarni worker bir marta yangidan yozadi.
- Amaldagi shartnoma qolmasa — «O'chirish kerak» ro'yxatida; dispetcher izoh (≥15) bilan o'chiradi (avtomatik emas).
- Eski tasdiqlanganlar avtomatik yozilmaydi — «Yuborilmagan»dan tanlab yuboriladi.
- Xato (5 urinishdan keyin), SmartGPS'da qo'lda o'zgargani — worker ogohlantiradi; «Qayta yuborish» CRM'dagisini qayta yozadi.
- Bog'langan geozona (2026-12-22, `linked`, `services/gps/zone_pick.py`): «Joylashuvni tasdiqlash»da SmartGPS'dagi mavjud geozona
  tanlansa — yangi geozona yaratilmaydi, qator o'sha geozonaga bog'lanadi (holati `ok`, nomi — SmartGPS'dagi). Keyin joylashuv
  o'zgarsa worker faqat shaklni yangilaydi (nomi, tavsifi, guruhi, ko'rinishi SmartGPS'dagidek); standartlashtirish (`v`) unga
  tegmaydi; «O'chirish» — faqat bog'lanish uziladi, SmartGPS'dagi geozona qoladi."""
from __future__ import annotations

import hashlib
import json
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid, not_found
from app.db.base import utcnow
from app.gps import tokens
from app.models import Contract, Customer, CustomerZone, District, GpsSource, User
from app.models.enums import LocationStatus, Role, SituationLevel
from app.services import access, notifications, situation

ACTIVE = ("pending", "ok", "error", "drift")
DELETE_NOTE_MIN = 15
PAYLOAD_V = 2
LIVE = ("signed", "returned", "approved")  # contracts.LIVE bilan bir xil (aylanma import bo'lmasin)
UNSENT_MAX = 2000


# --- geozona ko'rinishi (worker ham ishlatadi, tarmoqsiz) ---
def zone_name(c: Customer, parent: Customer | None = None) -> str:
    """Faqat nom (SmartGPS'dagi qo'lda chizilgan yuridiklar kabi): korxona yoki filial nomi."""
    return " ".join((c.name or "").split())[:190] or (c.code or c.fixed_no or "?")


def shape(c: Customer) -> tuple[int, list[dict]] | None:
    """Wialon geozona turi va nuqtalari: doira — 3 (markaz — korxona nuqtasi), poligon — 2."""
    try:
        gf = json.loads(c.geofence) if c.geofence else None
    except ValueError:
        gf = None
    if not isinstance(gf, dict) or c.lat is None or c.lng is None:
        return None
    if gf.get("type") == "circle":
        return 3, [{"x": round(c.lng, 7), "y": round(c.lat, 7), "r": int(round(float(gf.get("radius") or 0)))}]
    if gf.get("type") == "polygon":
        # Wialon har nuqtada {x, y, r} talab qiladi (r yo'q — xato 4); poligon nuqtasida r = 0
        return 2, [{"x": round(p[1], 7), "y": round(p[0], 7), "r": 0} for p in gf.get("points") or []]
    return None


def shape_hash(name: str | None, t: int | None, p: list[dict] | None, w: float | None = None) -> str:
    """Bizning payload va SmartGPS'dagi geozona (get_zone_data) uchun bir xil xesh: nom, tur, nuqtalar (6 xona), doira radiusi
    (Wialon doira radiusini `w`da saqlaydi; nuqtadagi `r` bo'lmasa — `w`). Poligonning yopuvchi (birinchisiga teng oxirgi) nuqtasi
    hisobga olinmaydi — SmartGPS'dan olingan geozona shakli bilan bir xil bo'lsin."""
    pts = [[round(float(q.get("y") or 0), 6), round(float(q.get("x") or 0), 6),
            *([round(float(q.get("r") or w or 0))] if t == 3 else [])] for q in p or []]
    if t == 2 and len(pts) > 3 and pts[0] == pts[-1]:
        pts = pts[:-1]
    raw = json.dumps([(name or "").strip(), int(t or 0), pts], separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


async def _parent(db: AsyncSession, c: Customer) -> Customer | None:
    return await db.get(Customer, c.parent_id) if c.parent_id else None


async def _number(db: AsyncSession, customer_id: int) -> str | None:
    ct = (await db.execute(select(Contract).where(Contract.customer_id == customer_id).order_by(Contract.id.desc()).limit(1))).scalar_one_or_none()
    return ct.display_number if ct else None


async def btype(db: AsyncSession, c: Customer, parent: Customer | None) -> int | None:
    """Korxona turi (`business_types`): OKED — korxonaniki → filialda bosh tashkilotniki → reestrniki (STIR bo'yicha)."""
    from app.models import RegistryEntity
    from app.services import business_types as bt
    from app.services.contract_oked import digits
    oked = digits(c.oked) or digits(parent.oked if parent else None)
    stir = c.stir or (parent.stir if parent else None)
    if not oked and stir:
        oked = digits((await db.execute(select(RegistryEntity.oked).where(RegistryEntity.stir == stir, RegistryEntity.oked.is_not(None))
                                        .limit(1))).scalar_one_or_none())
    rows = await bt.load(db)
    return bt.classifier(rows)(oked) if rows else None


async def build(db: AsyncSession, c: Customer) -> dict | None:
    sh = shape(c)
    if sh is None:
        return None
    parent = await _parent(db, c)
    return {"v": PAYLOAD_V, "n": zone_name(c, parent), "d": "", "t": sh[0], "p": sh[1], "bt": await btype(db, c, parent)}


# --- kim yozadi ---
def can_write(user: User) -> bool:
    return user.role == Role.gps or access.is_admin(user)


def _check_writer(user: User, district_id: int) -> None:
    if not can_write(user):
        raise forbidden("SmartGPS'ga faqat GPS xodimi yoki admin yuboradi")
    access.check_scope(user, district_id)


def write_ready(src: GpsSource) -> bool:
    """Yozishga tayyor: yozish tokeni ishlaydi, resurs va umumiy guruh (mos tur guruhi bo'lmasa) tanlangan."""
    from app.gps.objects import settings_of
    return bool(src.is_active and tokens.enc(src, "write") and src.write_token_status == "ok" and src.write_resource_id
                and settings_of(src).get("default_group_id"))


async def district_sources(db: AsyncSession, district_ids: list[int] | None = None) -> dict[int, GpsSource]:
    """{tuman: yozishga tayyor o'z ulanishi} — shartnoma geozonasi faqat tumanning o'z akkauntiga yoziladi."""
    q = select(GpsSource).where(GpsSource.district_id.is_not(None)).order_by(GpsSource.id)
    if district_ids is not None:
        q = q.where(GpsSource.district_id.in_(district_ids or [-1]))
    out: dict[int, GpsSource] = {}
    for s in (await db.execute(q)).scalars():
        if write_ready(s) and s.district_id not in out:
            out[s.district_id] = s
    return out


def _queue(row: CustomerZone, data: dict, actor: User | None) -> None:
    deleted = row.state == "deleted" or row.ext_zone_id is None
    if deleted:
        row.linked = False  # bog'lanish uzilgan — endi CRM o'z geozonasini yaratadi
    elif row.linked:
        data = {**data, "n": row.name}  # bog'langan geozona nomi — SmartGPS'dagidek
    row.name, row.payload = data["n"], json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    row.payload_hash = shape_hash(data["n"], data["t"], data["p"])
    row.op = "create" if deleted else "update"
    if deleted:
        row.ext_zone_id = None
    row.state, row.attempts, row.next_try_at, row.last_error, row.delete_note = "pending", 0, None, None, None
    row.requested_by_id, row.requested_at = actor.id if actor else None, utcnow()


async def on_location_saved(db: AsyncSession, actor: User, c: Customer, want: bool) -> str | None:
    """locations.confirm chaqiradi (commit — o'sha yerda). Qaytaradi: navbat holati yoki None (yozilmaydi)."""
    row = (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == c.id))).scalar_one_or_none()
    live = row is not None and row.state in ACTIVE and row.op != "delete"
    if not live and not (want and can_write(actor)):
        return None
    data = await build(db, c)
    if data is None:
        return row.state if row else None
    if row is None:
        row = CustomerZone(customer_id=c.id, district_id=c.district_id, name=data["n"], payload="{}", payload_hash="")
        db.add(row)
    elif live and row.state == "ok" and row.payload_hash == shape_hash(row.name if row.linked else data["n"], data["t"], data["p"]):
        return row.state  # o'zgarish yo'q
    row.district_id = c.district_id
    _queue(row, data, actor)
    return row.state


# --- ro'yxat (dispetcher) ---
async def _live_customers(db: AsyncSession, ids: set[int]) -> set[int]:
    """Amaldagi (yoki boshlanadigan) shartnomasi bor korxonalar."""
    if not ids:
        return set()
    today = date.today()
    return set((await db.execute(select(Contract.customer_id).where(
        Contract.customer_id.in_(ids), Contract.is_active.is_(True), Contract.status.in_(LIVE), Contract.valid_to >= today))).scalars())


def _iso(d) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


async def overview(db: AsyncSession, actor: User, district_ids: list[int] | None) -> dict:
    """Tuman(lar)dagi SmartGPS geozonalari holati: navbatdagilar / yozilganlar / xato / qo'lda o'zgarganlar, o'chirish kerak
    bo'lganlar (amaldagi shartnoma yo'q) va yuborilmagan tasdiqlanganlar (amaldagi shartnomasi bor)."""
    scope = access.scope(actor)
    if district_ids is None:
        district_ids = sorted(scope) if scope is not None else None
    dq = select(District.id, District.name)
    if district_ids is not None:
        dq = dq.where(District.id.in_(district_ids or [-1]))
    dnames = dict((await db.execute(dq)).all())
    dids = list(dnames)
    rows = list((await db.execute(select(CustomerZone).where(CustomerZone.district_id.in_(dids or [-1]))
                                  .order_by(CustomerZone.id.desc()))).scalars())
    custs = {c.id: c for c in (await db.execute(select(Customer).where(Customer.id.in_({r.customer_id for r in rows} or {-1})))).scalars()}
    live = await _live_customers(db, set(custs))
    users = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({r.requested_by_id for r in rows if r.requested_by_id} or {-1})))).all())
    nums = {}
    for cid in custs:
        nums[cid] = await _number(db, cid)
    items = []
    for r in rows:
        c = custs.get(r.customer_id)
        items.append({"id": r.id, "customer_id": r.customer_id, "customer": c.name if c else "—", "code": c.code if c else None,
                      "contract": nums.get(r.customer_id), "district_id": r.district_id, "district": dnames.get(r.district_id),
                      "name": r.name, "state": r.state, "op": r.op, "attempts": r.attempts, "error": r.last_error,
                      "written_at": _iso(r.written_at), "requested_at": _iso(r.requested_at), "requested_by": users.get(r.requested_by_id),
                      "delete_note": r.delete_note, "linked": r.linked, "need_delete": r.state in ACTIVE and r.op != "delete" and r.customer_id not in live})
    taken = select(CustomerZone.customer_id).where(CustomerZone.state != "deleted")
    cands = list((await db.execute(select(Customer).where(
        Customer.district_id.in_(dids or [-1]), Customer.location_status == LocationStatus.confirmed, Customer.geofence.is_not(None),
        Customer.lat.is_not(None), Customer.id.not_in(taken)).order_by(Customer.location_confirmed_at.desc()).limit(UNSENT_MAX * 2))).scalars())
    live_c = await _live_customers(db, {c.id for c in cands})
    unsent = []
    for c in cands:
        if c.id in live_c and len(unsent) < UNSENT_MAX:
            unsent.append({"customer_id": c.id, "customer": c.name, "code": c.code, "contract": await _number(db, c.id),
                           "district_id": c.district_id, "district": dnames.get(c.district_id), "confirmed_at": _iso(c.location_confirmed_at)})
    ready = await district_sources(db, dids)
    return {"items": items, "unsent": unsent, "ready": {str(d): d in ready for d in dids}, "can_write": can_write(actor),
            "delete_note_min": DELETE_NOTE_MIN}


async def _row(db: AsyncSession, zone_id: int, actor: User) -> CustomerZone:
    row = await db.get(CustomerZone, zone_id, with_for_update=True)
    if row is None:
        raise not_found("zone")
    _check_writer(actor, row.district_id)
    return row


async def retry(db: AsyncSession, actor: User, zone_id: int) -> dict:
    """«Qayta yuborish»: xato, qo'lda o'zgargan yoki xato bilan qayta urinish kutayotgan geozonaga CRM'dagi joylashuv qayta
    yoziladi (payload yangidan tuziladi, urinishlar 0 dan)."""
    row = await _row(db, zone_id, actor)
    if not (row.state in ("error", "drift") or (row.state == "pending" and row.last_error)):
        raise invalid("zone_not_failed", "Faqat xato yoki SmartGPS'da o'zgargan geozona qayta yuboriladi")
    if row.op == "delete":
        row.state, row.attempts, row.next_try_at, row.last_error = "pending", 0, None, None
    else:
        c = await db.get(Customer, row.customer_id)
        data = await build(db, c) if c else None
        if data is None:
            raise invalid("zone_no_location", "Korxonada tasdiqlangan joylashuv yo'q")
        _queue(row, data, actor)
    await db.commit()
    return {"id": row.id, "state": row.state}


class SendIn(BaseModel):
    customer_ids: list[int] = Field(min_length=1, max_length=500)


async def send(db: AsyncSession, actor: User, customer_ids: list[int]) -> dict:
    """Yuborilmagan (eski) tasdiqlangan joylashuvlarni tanlab yuborish."""
    if not can_write(actor):
        raise forbidden("SmartGPS'ga faqat GPS xodimi yoki admin yuboradi")
    n = 0
    for c in (await db.execute(select(Customer).where(Customer.id.in_(set(customer_ids))))).scalars():
        access.check_scope(actor, c.district_id)
        if c.location_status != LocationStatus.confirmed:
            continue
        data = await build(db, c)
        if data is None:
            continue
        row = (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == c.id))).scalar_one_or_none()
        if row is not None and row.state in ACTIVE and row.op != "delete":
            continue
        if row is None:
            row = CustomerZone(customer_id=c.id, district_id=c.district_id, name=data["n"], payload="{}", payload_hash="")
            db.add(row)
        row.district_id = c.district_id
        _queue(row, data, actor)
        n += 1
    await db.commit()
    return {"queued": n}


class DeleteIn(BaseModel):
    note: str = Field(max_length=500)


async def _heads(db: AsyncSession) -> list[User]:
    return list((await db.execute(select(User).where(User.role == Role.gps, User.is_head.is_(True), User.is_active.is_(True)))).scalars())


async def delete(db: AsyncSession, actor: User, zone_id: int, note: str) -> dict:
    """SmartGPS'dagi geozonani o'chirish (amaldagi shartnoma qolmagan yoki noto'g'ri) — izoh ≥15. Admin Vaziyat + GPS rahbarlari."""
    row = await _row(db, zone_id, actor)
    text = (note or "").strip()
    if len(text) < DELETE_NOTE_MIN:
        raise invalid("zone_delete_note", f"Izoh kamida {DELETE_NOTE_MIN} belgi")
    if row.state == "deleted" or (row.op == "delete" and row.state == "pending"):
        return {"id": row.id, "state": row.state}
    if row.linked:  # SmartGPS'dagi mavjud geozona — o'chirilmaydi, faqat bog'lanish uziladi
        row.state, row.op, row.attempts, row.next_try_at, row.last_error = "deleted", "delete", 0, None, None
    elif row.ext_zone_id is None:  # SmartGPS'ga hali yozilmagan — navbatdan olinadi
        row.state, row.op = "deleted", "delete"
    else:
        row.state, row.op, row.attempts, row.next_try_at, row.last_error = "pending", "delete", 0, None, None
    row.delete_note, row.requested_by_id, row.requested_at = text, actor.id, utcnow()
    c = await db.get(Customer, row.customer_id)
    params = {"zone": row.name, "by": actor.full_name, "note": text}
    what = "unlink" if row.linked else "delete"
    msg = (f"SmartGPS geozonasi bilan bog'lanish uzildi (geozona SmartGPS'da qoldi): «{row.name}» — {actor.full_name}. Izoh: {text}"
           if row.linked else f"SmartGPS geozonasi o'chirilmoqda: «{row.name}» — {actor.full_name}. Izoh: {text}")
    situation.add(db, SituationLevel.info, "smartgps_zone", msg, params={**params, "what": what}, district_id=row.district_id,
                  actor_id=actor.id, ref=("customer", c.id if c else row.customer_id))
    for u in await _heads(db):
        if u.id != actor.id:
            notifications.add(db, u.id, "smartgps_zone", msg, params={**params, "what": what}, actor_id=actor.id,
                              ref=("customer", row.customer_id))
    await situation.commit(db)
    await notifications.publish(db)
    return {"id": row.id, "state": row.state}


def status_of(row: CustomerZone | None) -> dict | None:
    return ({"state": row.state, "op": row.op, "error": row.last_error, "written_at": _iso(row.written_at), "linked": row.linked}
            if row else None)


async def status(db: AsyncSession, customer_id: int) -> dict | None:
    row = (await db.execute(select(CustomerZone).where(CustomerZone.customer_id == customer_id))).scalar_one_or_none()
    return status_of(row)

