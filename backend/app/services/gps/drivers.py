"""Haydovchilar (qaror 2026-12-16) — GPS xodimi o'z tumanida kiritadi va tahrirlaydi.

- Karta: familiya / ism / sharif, telefon, guvohnoma, doimiy texnika (bitta haydovchi ↔ bitta texnika), mahallalar.
- To'rtta PDF majburiy: guvohnoma, texnika biriktirish hujjati, ishga olish buyrug'i, ariza. Fayl avval alohida yuklanadi
  (`upload`), karta saqlanganda biriktiriladi; biriktirilmay qolgani bir kundan keyin o'chiriladi. Eski hujjatlar saqlanadi.
- Texnika almashsa — yangi biriktirish hujjati kerak. Tahrirda texnikani bo'shatish mumkin (almashtirish uchun).
- Login ochilmaydi: foydalanuvchi parolsiz yaratiladi, parolni keyin admin / manager «Xodimlar»da beradi.
- Ishdan ketgan — arxiv (sabab majburiy): texnikasi bo'shaydi, hujjatlari qoladi."""
import re
from datetime import date, timedelta
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.errors import conflict, forbidden, invalid, not_found
from app.db.base import utcnow
from app.models import District, DriverEvent, DriverFile, DriverMahalla, DriverProfile, Mahalla, User, Vehicle
from app.models.enums import Role
from app.repositories import shifts as shift_repo
from app.services import access, schedule, situation
from app.services.storage import Storage

KINDS = ("license", "vehicle_doc", "hire_order", "application")
KIND_UZ = {"license": "guvohnoma", "vehicle_doc": "texnika biriktirish hujjati", "hire_order": "ishga olish buyrug'i", "application": "ariza"}
CATEGORIES = ("A", "B", "C", "D", "BE", "CE", "DE")
SOON_DAYS = 30  # guvohnoma muddati tugashiga shuncha kun qolganda eslatma
REASON_MIN = 10
NO_PASSWORD = "!"  # bcrypt xeshi emas — bu bilan kirib bo'lmaydi


class DriverIn(BaseModel):
    last_name: str = Field(min_length=2, max_length=60)
    first_name: str = Field(min_length=2, max_length=60)
    middle_name: str = Field(min_length=2, max_length=60)
    phone: str = Field(min_length=7, max_length=30)
    license_no: str = Field(min_length=5, max_length=30)
    license_categories: list[str] = Field(min_length=1, max_length=len(CATEGORIES))
    license_issued_on: date
    license_expires_on: date
    vehicle_id: int | None = None
    mahalla_ids: list[int] = Field(default_factory=list, max_length=300)
    files: dict[str, int] = Field(default_factory=dict)  # tur → yangi yuklangan fayl id


# ---------------- o'qish ----------------
def _parts(u: User, p: DriverProfile | None) -> tuple[str, str, str]:
    if p and f"{p.last_name} {p.first_name} {p.middle_name}" == u.full_name:
        return p.last_name, p.first_name, p.middle_name
    x = (u.full_name.split(None, 2) + ["", "", ""])[:3]  # kartasi yo'q yoki ism «Xodimlar»da o'zgartirilgan
    return x[0], x[1], x[2]


def license_state(p: DriverProfile | None, today: date) -> str | None:
    if p is None:
        return None
    return "expired" if p.license_expires_on < today else "soon" if p.license_expires_on <= today + timedelta(days=SOON_DAYS) else "ok"


async def _out(db: AsyncSession, users: list[User]) -> list[dict]:
    ids = [u.id for u in users] or [-1]
    profs = {p.user_id: p for p in (await db.execute(select(DriverProfile).where(DriverProfile.user_id.in_(ids)))).scalars()}
    vehicles = {v.id: v for v in (await db.execute(select(Vehicle).where(
        Vehicle.id.in_([p.vehicle_id for p in profs.values() if p.vehicle_id] or [-1])))).scalars()}
    mah: dict[int, list[dict]] = {}
    for uid, mid, name in (await db.execute(select(DriverMahalla.user_id, Mahalla.id, Mahalla.name).join(Mahalla, Mahalla.id == DriverMahalla.mahalla_id)
                                            .where(DriverMahalla.user_id.in_(ids)).order_by(Mahalla.name))).all():
        mah.setdefault(uid, []).append({"id": mid, "name": name})
    files: dict[int, dict[str, DriverFile]] = {}
    for f in (await db.execute(select(DriverFile).where(DriverFile.user_id.in_(ids), DriverFile.replaced_at.is_(None)).order_by(DriverFile.id))).scalars():
        files.setdefault(f.user_id, {})[f.kind] = f
    names = dict((await db.execute(select(District.id, District.name))).all())
    today = schedule.today()
    out = []
    for u in users:
        p, fs = profs.get(u.id), files.get(u.id, {})
        v = vehicles.get(p.vehicle_id) if p and p.vehicle_id else None
        if v and (not v.is_active or v.district_id != u.district_id):  # mashina boshqa tumanga o'tgan yoki ro'yxatdan chiqqan
            v = None
        missing = [k for k in KINDS if k not in fs and k != "vehicle_doc"]
        if v and (fs.get("vehicle_doc") is None or fs["vehicle_doc"].vehicle_id != v.id):
            missing.append("vehicle_doc")
        last, first, middle = _parts(u, p)
        out.append({"id": u.id, "full_name": u.full_name, "last_name": last, "first_name": first, "middle_name": middle, "phone": u.phone,
                    "district_id": u.district_id, "district": names.get(u.district_id), "is_active": u.is_active,
                    "username": u.username, "has_login": u.password_hash != NO_PASSWORD, "has_card": p is not None,
                    "license_no": p.license_no if p else None, "license_categories": p.license_categories.split(",") if p else [],
                    "license_issued_on": p.license_issued_on if p else None, "license_expires_on": p.license_expires_on if p else None,
                    "license_state": license_state(p, today),
                    "vehicle": {"id": v.id, "plate": v.plate, "model": v.model} if v else None, "mahallas": mah.get(u.id, []),
                    "files": {k: {"id": f.id, "name": f.name, "size": f.size, "at": f.created_at, "vehicle_id": f.vehicle_id} for k, f in fs.items()},
                    "missing": missing, "archived_at": p.archived_at if p else None, "archive_reason": p.archive_reason if p else None})
    return out


async def listing(db: AsyncSession, district_ids: list[int]) -> list[dict]:
    """Tuman(lar) haydovchilari, arxivdagilar bilan (is_active — False)."""
    users = list((await db.execute(select(User).where(User.role == Role.driver, User.approval_status == "approved", User.district_id.in_(district_ids))
                                   .order_by(User.full_name))).scalars())
    return await _out(db, users)


async def options(db: AsyncSession, district_id: int) -> dict:
    """Kiritish oynasi: tuman texnikalari (band bo'lsa — haydovchisi) va mahallalari (kimlarda borligi)."""
    holders = {vid: (uid, name) for vid, uid, name in (await db.execute(select(DriverProfile.vehicle_id, User.id, User.full_name)
               .join(User, User.id == DriverProfile.user_id).where(DriverProfile.vehicle_id.is_not(None), User.is_active.is_(True),
                                                                  User.district_id == district_id))).all()}
    own: dict[int, int] = {}
    for mid in (await db.execute(select(DriverMahalla.mahalla_id).join(User, User.id == DriverMahalla.user_id)
                                 .where(User.district_id == district_id, User.is_active.is_(True)))).scalars():
        own[mid] = own.get(mid, 0) + 1
    vs = (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id, Vehicle.is_active.is_(True)).order_by(Vehicle.plate))).scalars()
    ms = (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id, Mahalla.is_active.is_(True)).order_by(Mahalla.name))).scalars()
    return {"vehicles": [{"id": v.id, "plate": v.plate, "model": v.model, "driver_id": holders.get(v.id, (None, None))[0],
                          "driver": holders.get(v.id, (None, None))[1]} for v in vs],
            "mahallas": [{"id": m.id, "name": m.name, "drivers": own.get(m.id, 0)} for m in ms],
            "categories": list(CATEGORIES), "max_mb": get_settings().max_upload_mb}


async def defaults(db: AsyncSession, district_id: int) -> dict[int, dict]:
    """Grafik uchun: {mashina: {driver_id, mahalla_ids}} — faol haydovchilarning doimiy biriktirishlari."""
    rows = (await db.execute(select(DriverProfile.vehicle_id, User.id).join(User, User.id == DriverProfile.user_id)
                             .where(DriverProfile.vehicle_id.is_not(None), User.is_active.is_(True), User.district_id == district_id))).all()
    mah: dict[int, list[int]] = {}
    for uid, mid in (await db.execute(select(DriverMahalla.user_id, Mahalla.id).join(Mahalla, Mahalla.id == DriverMahalla.mahalla_id)
                                      .where(DriverMahalla.user_id.in_([u for _, u in rows] or [-1]), Mahalla.is_active.is_(True),
                                             Mahalla.district_id == district_id))).all():
        mah.setdefault(uid, []).append(mid)
    return {vid: {"driver_id": uid, "mahalla_ids": sorted(mah.get(uid, []))} for vid, uid in rows}


async def _get(db: AsyncSession, actor: User, driver_id: int, lock: bool = False) -> User:
    q = select(User).where(User.id == driver_id, User.role == Role.driver, User.approval_status == "approved")
    u = (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()
    if u is None:
        raise not_found("driver")
    access.check_scope(actor, u.district_id)
    return u


async def detail(db: AsyncSession, actor: User, driver_id: int) -> dict:
    u = await _get(db, actor, driver_id)
    ev = (await db.execute(select(DriverEvent, User.full_name).outerjoin(User, User.id == DriverEvent.actor_id)
                           .where(DriverEvent.user_id == u.id).order_by(DriverEvent.id.desc()).limit(100))).all()
    return (await _out(db, [u]))[0] | {"events": [{"at": e.at, "by": by, "action": e.action, "summary": e.summary} for e, by in ev]}


# ---------------- fayllar ----------------
async def upload(db: AsyncSession, storage: Storage, actor: User, kind: str, data: bytes, name: str) -> dict:
    if kind not in KINDS:
        raise invalid("bad_kind", "Hujjat turi: " + ", ".join(KINDS))
    mb = get_settings().max_upload_mb
    if not data or len(data) > mb * 1024 * 1024:
        raise invalid("file_too_large", f"Fayl bo'sh yoki {mb} MB dan katta")
    if b"%PDF-" not in data[:1024]:
        raise invalid("driver_file_pdf", "Hujjat faqat PDF bo'lsin")
    stale = list((await db.execute(select(DriverFile).where(DriverFile.user_id.is_(None), DriverFile.created_at < utcnow() - timedelta(days=1))
                                   .limit(20))).scalars())
    for f in stale:  # saqlanmay qolgan yuklashlar
        await run_in_threadpool(storage.delete, f.file_key)
        await db.delete(f)
    key = f"drivers/{uuid4().hex}.pdf"
    await run_in_threadpool(storage.put, key, data, "application/pdf")
    f = DriverFile(kind=kind, file_key=key, name=(name or "hujjat.pdf").strip()[-150:], size=len(data), uploaded_by_id=actor.id)
    db.add(f)
    await db.commit()
    return {"id": f.id, "kind": f.kind, "name": f.name, "size": f.size}


async def file(db: AsyncSession, storage: Storage, actor: User, file_id: int) -> tuple[bytes, str]:
    f = await db.get(DriverFile, file_id)
    if f is None or (f.user_id is None and f.uploaded_by_id != actor.id):
        raise not_found("file")
    if f.user_id is not None:
        await _get(db, actor, f.user_id)
    return await run_in_threadpool(storage.get, f.file_key), f.name


# ---------------- yozish ----------------
def _event(db: AsyncSession, user_id: int, actor: User | None, action: str, summary: str) -> None:
    db.add(DriverEvent(user_id=user_id, actor_id=actor.id if actor else None, action=action, summary=summary))


def _clean(body: DriverIn) -> dict:
    name = {k: re.sub(r"\s+", " ", getattr(body, k)).strip() for k in ("last_name", "first_name", "middle_name")}
    if any(len(x) < 2 for x in name.values()):
        raise invalid("driver_name", "Familiya, ism va sharifni to'liq yozing")
    phone = body.phone.strip()
    if len(re.sub(r"\D", "", phone)) not in (9, 12) or not re.fullmatch(r"[\d+() -]+", phone):
        raise invalid("driver_phone", "Telefon raqami noto'g'ri")
    lic = re.sub(r"[\s-]", "", body.license_no).upper()
    if not re.fullmatch(r"[A-ZА-ЯЁ0-9]{5,15}", lic) or not re.search(r"\d", lic):
        raise invalid("driver_license_no", "Guvohnoma seriya va raqami noto'g'ri")
    cats = [c for c in CATEGORIES if c in body.license_categories]
    if not cats or set(body.license_categories) - set(CATEGORIES):
        raise invalid("driver_license_cat", "Toifa: " + ", ".join(CATEGORIES))
    if body.license_issued_on > schedule.today() or body.license_expires_on <= body.license_issued_on:
        raise invalid("driver_license_dates", "Guvohnoma sanalari noto'g'ri")
    return name | {"phone": phone, "license_no": lic, "license_categories": ",".join(cats),
                   "license_issued_on": body.license_issued_on, "license_expires_on": body.license_expires_on}


async def _release(db: AsyncSession, p: DriverProfile, actor: User | None, why: str) -> None:
    if p.vehicle_id is None:
        return
    v = await db.get(Vehicle, p.vehicle_id)
    p.vehicle_id = None
    _event(db, p.user_id, actor, "vehicle", f"Texnika: {v.plate if v else '—'} → — ({why})")


async def _take_vehicle(db: AsyncSession, actor: User, vehicle_id: int, district_id: int, driver_id: int | None) -> Vehicle:
    v = (await db.execute(select(Vehicle).where(Vehicle.id == vehicle_id).with_for_update())).scalar_one_or_none()
    if v is None or not v.is_active or v.district_id != district_id:
        raise invalid("bad_vehicle", "Mashina shu tumanga tegishli emas yoki faol emas")
    row = (await db.execute(select(DriverProfile, User).join(User, User.id == DriverProfile.user_id).where(DriverProfile.vehicle_id == vehicle_id))).first()
    if row and row[1].id != driver_id:
        if row[1].is_active and row[1].district_id == district_id:
            raise conflict("vehicle_has_driver", f"{v.plate} — {row[1].full_name}ga biriktirilgan")
        await _release(db, row[0], actor, "boshqa tuman")  # mashina boshqa tumandan o'tgan
        await db.flush()
    return v


async def _apply(db: AsyncSession, actor: User, u: User, p: DriverProfile | None, body: DriverIn, vals: dict) -> list[str]:
    """Texnika, mahallalar va fayllarni yozadi; o'zgarishlar matnini qaytaradi."""
    changes: list[str] = []
    prof = p
    same = (await db.execute(select(User.full_name).join(DriverProfile, DriverProfile.user_id == User.id).where(
        DriverProfile.license_no == vals["license_no"], User.id != u.id))).scalar_one_or_none()
    if same:
        raise conflict("driver_license_taken", f"Bu guvohnoma kiritilgan: {same}")
    if set(body.files) - set(KINDS):
        raise invalid("bad_kind", "Hujjat turi: " + ", ".join(KINDS))
    have = {f.kind: f for f in (await db.execute(select(DriverFile).where(DriverFile.user_id == u.id, DriverFile.replaced_at.is_(None))
                                                 .order_by(DriverFile.id))).scalars()}
    new: dict[str, DriverFile] = {}
    for kind, fid in body.files.items():
        f = await db.get(DriverFile, fid)
        if f is None or f.user_id is not None or f.kind != kind or f.uploaded_by_id != actor.id:
            raise invalid("driver_file_lost", f"Fayl topilmadi, qayta yuklang: {KIND_UZ[kind]}")
        new[kind] = f
    v = await _take_vehicle(db, actor, body.vehicle_id, u.district_id, u.id) if body.vehicle_id else None
    need = [k for k in KINDS if k != "vehicle_doc" and k not in have and k not in new]
    if v and "vehicle_doc" not in new and (have.get("vehicle_doc") is None or have["vehicle_doc"].vehicle_id != v.id):
        need.append("vehicle_doc")
    if need:
        raise invalid("driver_docs_required", "Hujjat yetishmaydi: " + ", ".join(KIND_UZ[k] for k in need))
    if "vehicle_doc" in new and v is None:
        raise invalid("driver_vehicle_required", "Avval texnikani tanlang")
    names = dict((await db.execute(select(Mahalla.id, Mahalla.name).where(Mahalla.district_id == u.district_id, Mahalla.is_active.is_(True)))).all())
    want = set(body.mahalla_ids)
    if want - set(names):
        raise invalid("bad_mahalla", "Mahalla shu tumanga tegishli emas yoki faol emas")

    if prof is None:
        prof = DriverProfile(user_id=u.id, **{k: x for k, x in vals.items() if k != "phone"})
        db.add(prof)
    else:
        labels = {"license_no": "Guvohnoma", "license_categories": "Toifa", "license_issued_on": "Berilgan", "license_expires_on": "Muddati"}
        changes += [f"{lb}: {getattr(prof, k)} → {vals[k]}" for k, lb in labels.items() if getattr(prof, k) != vals[k]]
        for k, x in vals.items():
            if k != "phone":
                setattr(prof, k, x)
    old_v = await db.get(Vehicle, prof.vehicle_id) if prof.vehicle_id else None
    if (old_v.id if old_v else None) != (v.id if v else None):
        changes.append(f"Texnika: {old_v.plate if old_v else '—'} → {v.plate if v else '—'}")
        prof.vehicle_id = v.id if v else None
    old_m = set((await db.execute(select(DriverMahalla.mahalla_id).where(DriverMahalla.user_id == u.id))).scalars())
    if old_m != want:
        all_names = names | dict((await db.execute(select(Mahalla.id, Mahalla.name).where(Mahalla.id.in_((old_m - set(names)) or {-1})))).all())
        add, rem = sorted(all_names[i] for i in want - old_m), sorted(all_names.get(i, f"#{i}") for i in old_m - want)
        changes.append("Mahallalar: " + "; ".join(x for x in ("+ " + ", ".join(add) if add else "", "− " + ", ".join(rem) if rem else "") if x))
        await db.execute(delete(DriverMahalla).where(DriverMahalla.user_id == u.id))
        db.add_all([DriverMahalla(user_id=u.id, mahalla_id=i) for i in sorted(want)])
    now = utcnow()
    for kind, f in new.items():
        if kind in have:
            have[kind].replaced_at = now
        f.user_id, f.vehicle_id = u.id, v.id if kind == "vehicle_doc" and v else None
        changes.append(f"Hujjat: {KIND_UZ[kind]}")
    return changes


def _journal(db: AsyncSession, actor: User, u: User, kind: str, text: str, **params) -> None:
    situation.activity(db, kind, f"{text}: {u.full_name}", params={"name": u.full_name, **params}, district_id=u.district_id, actor_id=actor.id,
                       ref=("user", u.id))


async def create(db: AsyncSession, actor: User, district_id: int, body: DriverIn) -> dict:
    vals = _clean(body)
    d = await db.get(District, district_id)
    if d is None or not d.is_active:
        raise invalid("district_inactive", "Tuman topilmadi yoki faol emas")
    if body.vehicle_id is None:
        raise invalid("driver_vehicle_required", "Texnikani tanlang")
    u = User(username=f"tmp.{uuid4().hex[:20]}", password_hash=NO_PASSWORD, full_name=f"{vals['last_name']} {vals['first_name']} {vals['middle_name']}"[:150],
             phone=vals["phone"], role=Role.driver, district_id=district_id, language=actor.language, must_change_password=True, created_by_id=actor.id)
    db.add(u)
    await db.flush()
    name = f"haydovchi{u.id}"
    while (await db.execute(select(User.id).where(User.username == name))).first():
        name += "a"
    u.username = name
    await _apply(db, actor, u, None, body, vals)
    v = await db.get(Vehicle, body.vehicle_id)
    _event(db, u.id, actor, "created", f"Karta yaratildi. Texnika: {v.plate}; mahallalar: {len(set(body.mahalla_ids))} ta")
    _journal(db, actor, u, "act_driver_created", "Haydovchi kiritildi", plate=v.plate)
    await db.commit()
    return await detail(db, actor, u.id)


async def update(db: AsyncSession, actor: User, driver_id: int, body: DriverIn) -> dict:
    vals = _clean(body)
    u = await _get(db, actor, driver_id, lock=True)
    if not u.is_active:
        raise conflict("driver_archived", "Haydovchi arxivda — avval qaytaring")
    p = await db.get(DriverProfile, u.id)
    full = f"{vals['last_name']} {vals['first_name']} {vals['middle_name']}"[:150]
    head = []
    if u.full_name != full:
        head.append(f"F.I.Sh.: {u.full_name} → {full}")
    if (u.phone or "") != vals["phone"]:
        head.append(f"Telefon: {u.phone or '—'} → {vals['phone']}")
    changes = head + await _apply(db, actor, u, p, body, vals)
    u.full_name, u.phone = full, vals["phone"]
    if p is None:
        changes.insert(0, "Karta to'ldirildi")
    if changes:
        _event(db, u.id, actor, "updated", "\n".join(changes))
        _journal(db, actor, u, "act_driver_updated", "Haydovchi kartasi o'zgardi")
    await db.commit()
    return await detail(db, actor, u.id)


async def archive(db: AsyncSession, actor: User, driver_id: int, reason: str) -> dict:
    u = await _get(db, actor, driver_id, lock=True)
    why = reason.strip()
    if len(why) < REASON_MIN:
        raise invalid("driver_archive_reason", f"Sabab kamida {REASON_MIN} belgi")
    if not u.is_active:
        raise conflict("driver_archived", "Haydovchi allaqachon arxivda")
    if await shift_repo.open_for_driver(db, u.id):
        raise conflict("driver_has_open_shift", "Haydovchida ochiq smena bor — avval smenani yoping")
    p = await db.get(DriverProfile, u.id)
    if p is None:  # kartasi yo'q — sababni saqlaydigan joy yo'q
        raise conflict("driver_no_card", "Avval haydovchi kartasini to'ldiring")
    await _release(db, p, actor, "arxiv")
    p.archived_at, p.archive_reason, u.is_active = utcnow(), why[:300], False
    _event(db, u.id, actor, "archived", f"Arxivga o'tkazildi: {why[:300]}")
    _journal(db, actor, u, "act_driver_archived", "Haydovchi arxivga o'tkazildi", reason=why[:300])
    await db.commit()
    return await detail(db, actor, u.id)


async def restore(db: AsyncSession, actor: User, driver_id: int) -> dict:
    """Arxivdan qaytarish — texnikasiz; texnika va hujjati tahrirda biriktiriladi."""
    u = await _get(db, actor, driver_id, lock=True)
    p = await db.get(DriverProfile, u.id)
    if u.is_active:
        raise conflict("driver_not_archived", "Haydovchi arxivda emas")
    if p is None or p.archived_at is None:  # admin / manager «Xodimlar»da bloklagan — o'sha yerda ochiladi
        raise forbidden("Bu haydovchini admin yoki manager bloklagan")
    p.archived_at, p.archive_reason, u.is_active = None, None, True
    _event(db, u.id, actor, "restored", "Arxivdan qaytarildi")
    _journal(db, actor, u, "act_driver_restored", "Haydovchi arxivdan qaytarildi")
    await db.commit()
    return await detail(db, actor, u.id)


async def on_user_change(db: AsyncSession, actor: User, u: User, district_changed: bool) -> None:
    """Admin / manager «Xodimlar»da haydovchini bloklasa, faollashtirsa yoki tumanini o'zgartirsa — karta mos holatga keladi."""
    p = await db.get(DriverProfile, u.id)
    if p is None:
        return
    if u.is_active and p.archived_at is not None:
        p.archived_at, p.archive_reason = None, None
        _event(db, u.id, actor, "restored", "«Xodimlar»da faollashtirildi")
    if not u.is_active or district_changed or u.role != Role.driver:
        await _release(db, p, actor, "tuman o'zgardi" if district_changed else "bloklandi")
    if district_changed:
        await db.execute(delete(DriverMahalla).where(DriverMahalla.user_id == u.id))
