"""To'xtab qolgan texnika (T1, 2026-12-25): necha kundan beri, qayerda (oxirgi GPS nuqtasi → mahalla / tuman), GPS signali bormi, firmasi.

`places` — Texnika jadvallari uchun; `listing` / `save` — GPS rol rahbari oynasi («To'xtab qolgan texnika»): barcha tumanlar, to'xtagan
sana va joyini qo'lda kiritish. Qo'lda kiritilgan sana shu kungacha yozilgan yurishlardan ustun; mashina keyin yursa — yurgani ustun.
Firma — faqat GPS rol rahbari va admin (passport.sees_firm).
T1b (2026-12-25): SmartGPS / Wialon'da umuman yo'q texnika — `create` (GPS o'rnatilmagan, joyi majburiy, sanasi noma'lum bo'lishi mumkin),
hisobdan chiqqani — `remove` (faolsiz, tarixi saqlanadi)."""
import json
from datetime import date, timezone

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, forbidden, invalid, not_found
from app.gps.geometry import _pip
from app.models import (District, DriverEvent, DriverProfile, Geozone, GeozoneFolder, Mahalla, MahallaGeozone, User, Vehicle, VehicleDay, VehicleEvent, VehicleFirm,
                        VehicleIdle, VehicleLink, VehiclePosition, WorkSchedule)
from app.services import schedule
from app.services.gps import passport
from app.services.gps.texnika_view import TZ, idle_since

INACTIVE_DAYS = 30  # shundan uzoq turgan — «Nofaol»


class IdleBody(BaseModel):
    stopped: date | None = None  # null — qo'lda kiritilgani o'chiriladi
    place: str | None = Field(None, max_length=200)


class NewIdleBody(IdleBody):
    plate: str = Field(min_length=4, max_length=20)
    district_id: int
    model: str | None = Field(None, max_length=80)
    firm_id: int | None = None


class RemoveBody(BaseModel):
    note: str = Field("", max_length=1000)


async def _areas(db: AsyncSession, pts: dict[int, tuple[float, float]]) -> dict[int, tuple[str | None, int | None]]:
    """{mashina: (mahalla nomi, tuman)} — nuqta mahalla chegarasi ichida, bo'lmasa tuman chizmasi ichida."""
    out: dict[int, tuple[str | None, int | None]] = {}
    if not pts:
        return out
    box = (Geozone.kind == "polygon", Geozone.is_active.is_(True), Geozone.min_lat <= max(p[0] for p in pts.values()),
           Geozone.max_lat >= min(p[0] for p in pts.values()), Geozone.min_lng <= max(p[1] for p in pts.values()),
           Geozone.max_lng >= min(p[1] for p in pts.values()))
    cols = (Geozone.id, Geozone.min_lat, Geozone.max_lat, Geozone.min_lng, Geozone.max_lng)
    mah = (await db.execute(select(Mahalla.name, Mahalla.district_id, *cols).join(MahallaGeozone, MahallaGeozone.mahalla_id == Mahalla.id)
                            .join(Geozone, Geozone.id == MahallaGeozone.geozone_id)
                            .where(MahallaGeozone.role == "boundary", Mahalla.is_active.is_(True), *box))).all()
    dis = (await db.execute(select(GeozoneFolder.district_id, *cols).join(Geozone, Geozone.id == GeozoneFolder.geozone_id)
                            .where(GeozoneFolder.level == "district", *box))).all()
    cand = [(n, d, *b) for n, d, *b in mah] + [(None, d, *b) for d, *b in dis]
    hits = {v: [c for c in cand if c[3] <= la <= c[4] and c[5] <= lo <= c[6]] for v, (la, lo) in pts.items()}
    need = {c[2] for h in hits.values() for c in h}
    shapes = {i: [(float(p[0]), float(p[1])) for p in json.loads(c)] for i, c in
              (await db.execute(select(Geozone.id, Geozone.coords).where(Geozone.id.in_(need or {-1})))).all()}
    for v, (la, lo) in pts.items():
        c = next((c for c in hits[v] if _pip(lo, la, shapes[c[2]])), None)  # mahallalar oldin
        if c:
            out[v] = (c[0], c[1])
    return out


async def places(db: AsyncSession, vehicles: list[Vehicle], day: date, user: User | None = None) -> dict[int, dict]:
    """{mashina: {lat, lng, at, no_signal, mahalla, district, away, note, firm?}}. Shu kundan keyin yurgan mashinaning joyi ko'rsatilmaydi
    (oxirgi nuqta endi o'sha to'xtash joyi emas)."""
    ids = [v.id for v in vehicles]
    if not ids:
        return {}
    later = set((await db.execute(select(VehicleDay.vehicle_id).where(VehicleDay.vehicle_id.in_(ids), VehicleDay.day > day,
                                                                      VehicleDay.went.is_(True)).distinct())).scalars())
    pos = {p.vehicle_id: p for p in (await db.execute(select(VehiclePosition).where(VehiclePosition.vehicle_id.in_(ids)))).scalars()
           if p.vehicle_id not in later}
    notes = dict((await db.execute(select(VehicleIdle.vehicle_id, VehicleIdle.manual_place).where(
        VehicleIdle.vehicle_id.in_(ids), VehicleIdle.manual_place.is_not(None)))).all())
    area = await _areas(db, {i: (p.lat, p.lng) for i, p in pos.items()})
    names = dict((await db.execute(select(District.id, District.name))).all())
    see = user is not None and passport.sees_firm(user)
    firms = dict((await db.execute(select(VehicleFirm.id, VehicleFirm.name))).all()) if see else {}
    out = {}
    for v in vehicles:
        p, (mah, did) = pos.get(v.id), area.get(v.id, (None, None))
        last = p.at.replace(tzinfo=timezone.utc).astimezone(TZ).date() if p else None
        out[v.id] = {"lat": p.lat if p else None, "lng": p.lng if p else None, "at": p.at.isoformat() if p else None,
                     "no_signal": (day - last).days if last and last < day else None, "mahalla": mah, "district": names.get(did) if did else None,
                     "no_gps": v.no_gps, "away": bool(did and did != v.district_id), "note": notes.get(v.id) if v.id not in later else None,
                     **({"firm": firms.get(v.firm_id)} if see else {})}
    return out


def _head(user: User) -> None:
    if not passport.sees_firm(user):
        raise forbidden("To'xtab qolgan texnikani GPS rol rahbari yoki admin yuritadi")


async def _last_days(db: AsyncSession, ids: list[int]) -> dict[int, VehicleDay]:
    top = select(VehicleDay.vehicle_id, func.max(VehicleDay.day).label("d")).where(VehicleDay.vehicle_id.in_(ids or [-1])).group_by(
        VehicleDay.vehicle_id).subquery()
    return {r.vehicle_id: r for r in (await db.execute(select(VehicleDay).join(top, (top.c.vehicle_id == VehicleDay.vehicle_id)
                                                                               & (top.c.d == VehicleDay.day)))).scalars()}


async def listing(db: AsyncSession, user: User, district_id: int | None = None) -> dict:
    """Oxirgi hisoblangan kunida yurmagan (yoki hali hisoblanmagan) faol mashinalar; options — qo'lda qo'shish uchun barchasi."""
    _head(user)
    q = select(Vehicle).where(Vehicle.is_active.is_(True)).order_by(Vehicle.plate)
    if district_id is not None:
        q = q.where(Vehicle.district_id == district_id)
    vs = list((await db.execute(q)).scalars())
    names = dict((await db.execute(select(District.id, District.name))).all())
    last, today = await _last_days(db, [v.id for v in vs]), schedule.today()
    idle = [v for v in vs if v.id not in last or not last[v.id].went]
    since, place = await idle_since(db, [v.id for v in idle], today), await places(db, idle, today, user)
    rows = []
    for v in idle:
        s, unknown, manual = since[v.id]
        rows.append({"vehicle_id": v.id, "plate": v.plate, "model": v.model, "district_id": v.district_id, "district": names.get(v.district_id),
                     "no_gps": v.no_gps, "since": s, "days": (today - s).days + 1 if s else None, "unknown": unknown, "manual": manual,
                     "place": place[v.id]})
    rows.sort(key=lambda r: (-(r["days"] or 10 ** 6), r["plate"]))
    return {"day": today, "inactive_days": INACTIVE_DAYS, "rows": rows,
            "options": [{"id": v.id, "plate": v.plate, "district": names.get(v.district_id)} for v in vs]}


async def save(db: AsyncSession, user: User, vehicle_id: int, body: IdleBody) -> None:
    _head(user)
    v = await db.get(Vehicle, vehicle_id)
    if v is None or not v.is_active:
        raise not_found("vehicle")
    today, place = schedule.today(), (body.place or "").strip() or None
    if body.stopped and body.stopped > today:
        raise invalid("bad_date", "Sana kelajakda bo'lishi mumkin emas")
    if v.no_gps and not place:
        raise invalid("idle_place_required", "GPS o'rnatilmagan mashinaning turgan joyini yozing")
    if place and not body.stopped and not v.no_gps:
        raise invalid("bad_date", "To'xtagan sanani kiriting")
    r = (await _last_days(db, [v.id])).get(v.id)
    if body.stopped and r is not None and r.went and r.day >= body.stopped:
        raise invalid("idle_moving", f"Mashina {r.day:%d.%m.%Y} kuni yurgan — to'xtab qolgan deb kiritib bo'lmaydi")
    await _write(db, user, v.id, body.stopped, place)
    await db.commit()


async def _write(db: AsyncSession, user: User, vehicle_id: int, stopped: date | None, place: str | None) -> None:
    rec = await db.get(VehicleIdle, vehicle_id)
    if rec is None:
        rec = VehicleIdle(vehicle_id=vehicle_id)
        db.add(rec)
    rec.manual_date, rec.manual_place, rec.manual_set = stopped, place, schedule.today() if stopped else None
    rec.manual_by_id = user.id if stopped or place else None
    text = f"To'xtagan sana kiritildi: {stopped:%d.%m.%Y}" if stopped else "To'xtagan sanasi noma'lum" if place \
        else "Qo'lda kiritilgan to'xtagan sana olib tashlandi"
    db.add(VehicleEvent(vehicle_id=vehicle_id, actor_id=user.id, action="idle", summary=text + (f", joyi: {place}" if place else "")))


async def create(db: AsyncSession, user: User, body: NewIdleBody) -> dict:
    """SmartGPS'da yo'q texnikani «Nofaol» qilib qo'shish. Raqami CRM'da faol bo'lsa — 409 `idle_plate_exists` (qaysi mashina, tumani);
    faolsiz bo'lsa (SmartGPS'dan chiqqan yoki avval olib tashlangan) — o'sha mashina tarixi bilan qayta faollashadi."""
    from app.services.admin_service import normalize_plate
    from app.services.gps import transfers, unmatched, vehicles_view
    from app.services.gps.names import plate_key
    _head(user)
    today, place, model = schedule.today(), (body.place or "").strip(), (body.model or "").strip() or None
    if not place:
        raise invalid("idle_place_required", "GPS o'rnatilmagan mashinaning turgan joyini yozing")
    if body.stopped and body.stopped > today:
        raise invalid("bad_date", "Sana kelajakda bo'lishi mumkin emas")
    d = await db.get(District, body.district_id)
    if d is None or not d.is_active:
        raise invalid("district_inactive", "Tuman topilmadi yoki faol emas")
    firm = await db.get(VehicleFirm, body.firm_id) if body.firm_id else None
    if body.firm_id and firm is None:
        raise not_found("firm")
    k = plate_key(normalize_plate(body.plate))
    same = [v for v in (await db.execute(select(Vehicle).order_by(Vehicle.is_active.desc(), Vehicle.id))).scalars() if k and plate_key(v.plate) == k]
    old = same[0] if same else None
    linked = old is not None and (await db.execute(select(VehicleLink.id).where(VehicleLink.vehicle_id == old.id, VehicleLink.has_gps.is_(True)))).first()
    if old is not None and (old.is_active or linked):
        name = (await db.execute(select(District.name).where(District.id == old.district_id))).scalar()
        raise AppError(409, "idle_plate_exists", f"{old.plate} CRM'da bor: {name}",
                       {"vehicle_id": old.id, "plate": old.plate, "district": name, "active": old.is_active})
    if old is not None:
        r = (await _last_days(db, [old.id])).get(old.id)
        if body.stopped and r is not None and r.went and r.day >= body.stopped:
            raise invalid("idle_moving", f"Mashina {r.day:%d.%m.%Y} kuni yurgan — to'xtab qolgan deb kiritib bo'lmaydi")
        if old.district_id != d.id:
            await transfers.apply(db, old, d.id, today, origin="crm", actor=user, reason="GPS'siz nofaol texnika sifatida kiritildi")
        # origin=manual: SmartGPS sinxroni GPS'siz mashinani qayta faolsizlantirmasin
        old.is_active, old.no_gps, old.origin, old.model = True, True, "manual", model or old.model
        vid = old.id
        db.add(VehicleEvent(vehicle_id=vid, actor_id=user.id, action="add", summary="GPS o'rnatilmagan nofaol texnika sifatida qayta faollashtirildi"))
    else:
        vid = (await vehicles_view.add_no_gps(db, user, body.plate, d.id, model, commit=False))["id"]
        db.add(VehicleEvent(vehicle_id=vid, actor_id=user.id, action="add", summary="GPS o'rnatilmagan nofaol texnika qo'shildi"))
    v = await db.get(Vehicle, vid)
    if firm is not None and v.firm_id != firm.id:
        v.firm_id = firm.id
        db.add(VehicleEvent(vehicle_id=vid, actor_id=user.id, action="firm", summary=f"Firma: {firm.name}"))
    await _write(db, user, vid, body.stopped, place)
    await db.flush()
    await unmatched.link(db, d.id, [vid])  # ТЕХ СВОДКА'dagi bog'lanmagan qatorlar
    await db.commit()
    return {"id": vid, "plate": v.plate, "restored": old is not None}


async def remove(db: AsyncSession, user: User, vehicle_id: int, body: RemoveBody) -> None:
    """Hisobdan chiqqan GPS'siz texnika: faolsiz bo'ladi, tarixi va o'tgan kunlari saqlanadi."""
    _head(user)
    note = body.note.strip()
    if len(note) < 10:
        raise invalid("idle_note_required", "Izoh kamida 10 belgi")
    v = await db.get(Vehicle, vehicle_id)
    if v is None or not v.is_active:
        raise not_found("vehicle")
    if not v.no_gps:
        raise invalid("idle_has_gps", "Faqat GPS o'rnatilmagan mashina olib tashlanadi")
    if (await db.execute(select(WorkSchedule.id).where(WorkSchedule.vehicle_id == v.id, WorkSchedule.day >= schedule.today()))).first():
        raise invalid("idle_scheduled", "Mashina bugungi yoki kelgusi grafikda bor — avval grafikdan oling")
    v.is_active = False
    for dp in (await db.execute(select(DriverProfile).where(DriverProfile.vehicle_id == v.id))).scalars():
        dp.vehicle_id = None
        db.add(DriverEvent(user_id=dp.user_id, actor_id=user.id, action="vehicle", summary=f"Doimiy texnika {v.plate} ro'yxatdan chiqarildi — biriktirish bo'shadi"))
    db.add(VehicleEvent(vehicle_id=v.id, actor_id=user.id, action="remove", summary=f"Ro'yxatdan chiqarildi. Izoh: {note}"))
    await db.commit()
