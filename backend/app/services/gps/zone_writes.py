"""Geozonalarni SmartGPS'ga yozish navbati (G1b-4, qaror 2026-12-23) — tarmoqsiz qism: API va sinxron ishlatadi; yozadi
`app/gps/zone_writer.py` (faqat gps-worker, yozish tokeni).

- CRM'da kuchga kirgan har o'zgarish (`zone_requests._apply`) → `enqueue`: geozonaga bitta qator (`GeozoneWrite`), op — holatga qarab.
- `geozones.crm_state`: new — SmartGPS'da hali yo'q; edited — CRM shakli yozilmagan; deleted — CRM'da o'chirilgan; synced — yozilgan,
  CRM boshqaradi. `ext_hash` — CRM o'zgartirgan paytdagi (yoki rahbar ko'rib chiqqan) SmartGPS holati.
- SmartGPS'da qo'lda o'zgargan / o'chirilgan bo'lsa — `drift`: hech qaysi tomon jimgina bosib yozilmaydi; rahbar «CRM'dagisini yozish»
  (`push`) yoki «SmartGPS'dagisini olish» (`take`, Tarixga yoziladi) ni tanlaydi. Faqat rangi o'zgargani farq emas.
- Yangi geozona guruhi — turi bo'yicha (`settings.zone_groups`, admin tanlaydi), tayoqcha — mahallasining o'z guruhi."""
from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, forbidden, not_found
from app.db.base import utcnow
from app.models import District, Geozone, GeozoneFolder, GeozoneWrite, GpsSource, User
from app.models.enums import Role, SituationLevel
from app.services import access, notifications, situation

ZONE_TYPES = ("msp", "kon", "poligon", "other")
OPS = {"new": "create", "edited": "update", "deleted": "delete"}
OPEN = ("pending", "error", "drift")


def remote(z) -> dict:
    """importer.Zone → saqlanadigan ko'rinish."""
    return {"name": z.name, "kind": z.kind, "coords": z.coords, "radius": z.radius, "width": z.width, "color": z.color}


def hash_as(z, color: str | None) -> str:
    """SmartGPS geozonasi xeshi — CRM'dagi rang bilan (faqat rang o'zgargani farq hisoblanmaydi)."""
    from app.services.gps.importer import zone_hash
    return zone_hash(z.kind, z.coords, z.width, z.radius, z.name, color)


async def row_of(db: AsyncSession, geozone_id: int, *, lock: bool = False) -> GeozoneWrite | None:
    q = select(GeozoneWrite).where(GeozoneWrite.geozone_id == geozone_id)
    return (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()


async def next_new_id(db: AsyncSession, source_id: int) -> int:
    """SmartGPS'da hali yo'q geozona kaliti: (0, manfiy id)."""
    low = (await db.execute(select(func.min(Geozone.ext_id)).where(Geozone.source_id == source_id, Geozone.ext_resource_id == 0))).scalar_one()
    return min(low or 0, 0) - 1


async def make_new(db: AsyncSession, g: Geozone) -> None:
    """SmartGPS'da endi yo'q geozona — qaytadan yaratiladi."""
    g.ext_id, g.ext_resource_id = await next_new_id(db, g.source_id), 0
    g.crm_state, g.ext_hash = "new", None


async def is_area(db: AsyncSession, g: Geozone) -> bool:
    """Respublika / viloyat / tuman chegarasi (qaror 2026-12-22) — o'zgarishi faqat CRM'da, SmartGPS'ga yozilmaydi. Belgi (`crm_type=area`)
    geozonada saqlanadi: chegara o'chirilib, tiklanganda ham bilinadi."""
    if g.crm_type != "area" and (await db.execute(select(GeozoneFolder.id).where(
            GeozoneFolder.geozone_id == g.id, GeozoneFolder.level != "group").limit(1))).first() is not None:
        g.crm_type = "area"
    return g.crm_type == "area"


async def area_changed(db: AsyncSession, new_id: int | None, old_id: int | None, user_id: int | None) -> None:
    """Hudud chizmasi almashdi: yangisi navbatdan olinadi, avvalgisi yana oddiy geozona (commit — chaqiruvchida)."""
    await db.flush()
    if new_id is not None and (g := await db.get(Geozone, new_id)) is not None and await is_area(db, g):
        await enqueue(db, g, user_id)
    if old_id is not None and old_id != new_id and (g := await db.get(Geozone, old_id)) is not None and g.crm_type == "area":
        g.crm_type = None
        if g.crm_state in ("new", "edited"):
            await enqueue(db, g, user_id)


async def enqueue(db: AsyncSession, g: Geozone, user_id: int | None) -> GeozoneWrite | None:
    """CRM'dagi o'zgarish kuchga kirdi (commit — chaqiruvchida). Hudud chegarasi — navbatga tushmaydi."""
    w = await row_of(db, g.id, lock=True)
    if await is_area(db, g):
        if w is not None:
            await db.delete(w)
            await db.flush()
        return None
    if w is None:
        w = GeozoneWrite(geozone_id=g.id, op="update", state="ok")
        db.add(w)
    drifted = w.state == "drift"
    w.requested_by_id, w.requested_at = user_id, utcnow()
    w.op = OPS.get(g.crm_state or "", "update")
    if g.crm_state in (None, "synced") or (g.crm_state == "deleted" and g.ext_resource_id == 0):
        w.state = "ok"  # yoziladigan narsa yo'q
    elif drifted and w.op == "update":
        return w  # SmartGPS'dagi qo'lda o'zgarish hal qilinmagan — rahbar tanlaydi
    else:
        w.state = "pending"
    w.attempts, w.next_try_at, w.last_error, w.remote_shape = 0, None, None, None
    await db.flush()
    return w


async def release(db: AsyncSession, g: Geozone) -> None:
    """Geozona korxonaga bog'landi — endi `customer_zones` boshqaradi."""
    w = await row_of(db, g.id)
    if w is not None:
        await db.delete(w)
    g.crm_state = g.ext_hash = None


async def alert(db: AsyncSession, district_id: int | None, what: str, name: str, detail: str, geozone_id: int | None = None) -> None:
    """GPS rahbarlari — bildirishnoma, admin — Vaziyat paneli."""
    label = "yozilmadi (5 urinish)" if what == "error" else "SmartGPS'da qo'lda o'zgartirilgan / o'chirilgan"
    msg = f"SmartGPS geozonasi {label}: «{name}» — {detail}"[:500]
    params = {"zone": name, "what": what, "detail": detail[:200]}
    ref = ("geozone", geozone_id) if geozone_id else None
    situation.add(db, SituationLevel.warning, "smartgps_zone", msg, params=params, district_id=district_id, ref=ref)
    for u in (await db.execute(select(User).where(User.role == Role.gps, User.is_head.is_(True), User.is_active.is_(True)))).scalars():
        notifications.add(db, u.id, "smartgps_zone", msg, params=params, ref=ref)


async def mark_drift(db: AsyncSession, items: list[tuple[Geozone, object | None]]) -> int:
    """[(geozona, SmartGPS'dagi Zone yoki None — o'chirilgan)]. Yangi farqlarga bitta umumiy ogohlantirish. Qaytaradi: yangi farqlar."""
    items = [(g, z) for g, z in items if not await is_area(db, g)]  # hudud chegarasi — CRM'dagisi, farq so'ralmaydi
    if not items:
        return 0
    rows = {w.geozone_id: w for w in (await db.execute(select(GeozoneWrite).where(GeozoneWrite.geozone_id.in_([g.id for g, _ in items])))).scalars()}
    fresh = []
    for g, z in items:
        w = rows.get(g.id)
        if w is None:
            w = GeozoneWrite(geozone_id=g.id, op=OPS.get(g.crm_state or "", "update"), state="ok", requested_at=utcnow())
            db.add(w)
        shape = json.dumps(remote(z), ensure_ascii=False, separators=(",", ":")) if z is not None else None
        if w.state != "drift":
            fresh.append((g, z))
        w.state, w.remote_shape, w.next_try_at = "drift", shape, None
        w.last_error = "SmartGPS'da o'chirilgan" if z is None else "SmartGPS'da qo'lda o'zgartirilgan"
    if fresh:
        g, z = fresh[0]
        src = await db.get(GpsSource, g.source_id)
        name = g.name or f"#{g.id}"
        if len(fresh) == 1:
            await alert(db, src.district_id, "drift", name, "o'chirilgan" if z is None else "o'zgartirilgan", g.id)
        else:
            await alert(db, src.district_id, "drift", f"{name} va yana {len(fresh) - 1} ta", f"jami {len(fresh)} ta geozona")
    await db.flush()
    return len(fresh)


# --- API ----------------------------------------------------------------------------------------------------------------------

def _connected(src: GpsSource) -> bool:
    from app.gps import tokens
    return bool(src.is_active and tokens.enc(src, "write") and src.write_token_status == "ok")


def brief(w: GeozoneWrite | None, src: GpsSource) -> dict | None:
    """Karta va tarix uchun holat. waiting — yozish ulanmagan (o'zgarish CRM'da kutib turadi)."""
    if w is None:
        return None
    return {"id": w.id, "op": w.op, "state": w.state, "error": w.last_error, "attempts": w.attempts,
            "connected": _connected(src), "written_at": w.written_at.isoformat() if w.written_at else None}


async def briefs(db: AsyncSession, gids: set[int]) -> dict[int, dict]:
    q = (select(GeozoneWrite, GpsSource).join(Geozone, Geozone.id == GeozoneWrite.geozone_id).join(GpsSource, GpsSource.id == Geozone.source_id)
         .where(GeozoneWrite.geozone_id.in_(gids or {-1})))
    return {w.geozone_id: brief(w, s) for w, s in (await db.execute(q)).all()}


def _boss(u: User) -> None:
    if access.scope(u) is not None:
        raise forbidden("Faqat GPS rol rahbari yoki admin")


async def listing(db: AsyncSession, user: User, district_id: int | None) -> dict:
    """Rahbar / admin: yozilmagan geozonalar — farq (drift), xato, navbat; CRM va SmartGPS shakllari bilan."""
    _boss(user)
    q = (select(GeozoneWrite, Geozone, GpsSource, District.name).join(Geozone, Geozone.id == GeozoneWrite.geozone_id)
         .join(GpsSource, GpsSource.id == Geozone.source_id).join(District, District.id == GpsSource.district_id)
         .where(GeozoneWrite.state.in_(OPEN)))
    if district_id is not None:
        q = q.where(GpsSource.district_id == district_id)
    rows = (await db.execute(q.order_by(GeozoneWrite.id))).all()
    counts = {s: sum(w.state == s for w, *_ in rows) for s in OPEN}
    rows = sorted(rows, key=lambda x: (OPEN[::-1].index(x[0].state), x[0].id))[:300]
    return {"counts": counts, "items": [brief(w, s) | {
        "geozone_id": g.id, "name": g.name, "district_id": s.district_id, "district": dn, "at": w.requested_at.isoformat(),
        "crm": None if g.crm_state == "deleted" else {"name": g.name, "kind": g.kind, "coords": json.loads(g.coords), "radius": g.radius_m,
                                                      "width": g.width_m},
        "remote": json.loads(w.remote_shape) if w.remote_shape else None} for w, g, s, dn in rows]}


async def _get(db: AsyncSession, user: User, write_id: int) -> tuple[GeozoneWrite, Geozone, GpsSource]:
    w = await db.get(GeozoneWrite, write_id)
    g = await db.get(Geozone, w.geozone_id, with_for_update=True) if w else None
    if g is None:
        raise not_found("Geozona")
    w = await row_of(db, g.id, lock=True)
    src = await db.get(GpsSource, g.source_id)
    if w is None:
        raise not_found("Geozona")
    access.check_scope(user, src.district_id)
    return w, g, src


async def retry(db: AsyncSession, user: User, write_id: int) -> dict:
    """«Qayta yuborish» — xatodan keyin (yoki navbatda kutayotganini darhol)."""
    from app.services.gps import zone_rules
    w, g, src = await _get(db, user, write_id)
    if not (await zone_rules.load(db, user)).zone(g.id, src.district_id, "view"):
        raise not_found("Geozona")
    if w.state not in ("error", "pending"):
        raise conflict("zone_write_state", "Holat o'zgargan — ro'yxatni yangilang")
    w.state, w.attempts, w.next_try_at, w.last_error = "pending", 0, None, None
    await db.commit()
    return {"id": w.id, "state": w.state}


async def _drifted(db: AsyncSession, user: User, write_id: int) -> tuple[GeozoneWrite, Geozone, GpsSource]:
    _boss(user)
    w, g, src = await _get(db, user, write_id)
    if w.state != "drift":
        raise conflict("zone_write_state", "Holat o'zgargan — ro'yxatni yangilang")
    return w, g, src


async def push(db: AsyncSession, user: User, write_id: int) -> dict:
    """«CRM'dagisini yozish»: SmartGPS'dagi qo'lda o'zgarish ustidan CRM shakli (o'chirilgan bo'lsa — qaytadan yaratiladi)."""
    w, g, src = await _drifted(db, user, write_id)
    if w.remote_shape is None:
        if g.crm_state == "deleted":
            w.state = "ok"
            await db.commit()
            return {"id": w.id, "state": w.state}
        await make_new(db, g)
    w.op, w.state = OPS[g.crm_state], "pending"
    w.attempts, w.next_try_at, w.last_error, w.remote_shape = 0, None, None, None
    situation.activity(db, "act_geozone_request", f"SmartGPS'ga CRM'dagi geozona yoziladi: «{g.name}» — {user.full_name}",
                       params={"zone": g.name or "", "by": user.full_name}, district_id=src.district_id, actor_id=user.id, ref=("geozone", g.id))
    await db.commit()
    return {"id": w.id, "state": w.state}


async def take(db: AsyncSession, user: User, write_id: int) -> dict:
    """«SmartGPS'dagisini olish»: CRM shakli SmartGPS'dagiga almashadi (o'chirilgan bo'lsa — CRM'da ham o'chadi). Tarixga yoziladi."""
    from app.services.gps import zone_requests
    w, g, _ = await _drifted(db, user, write_id)
    return await zone_requests.take_remote(db, user, g, w)
