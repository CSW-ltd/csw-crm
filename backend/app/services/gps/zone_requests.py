"""Geozona tahriri va tasdig'i (G1b-3, qaror 2026-12-23) — yaratish, o'zgartirish, o'chirish.

- Huquq — `zone_rules`: O'zgartirish / O'chirish (geozona), Yaratish (papka). Rahbar / admin — darhol; «Tasdiqsiz» ruxsatli dispetcher —
  darhol; qolgani — so'rov (`GeozoneRequest`, pending) → rahbar / admin tasdiqlaydi, tuzatib tasdiqlaydi yoki rad etadi (izoh ≥10).
- Mahalla chegarasi / tayoqchasi dispetcherga yopiq; «Bir marta» (`GeozoneGrant`) — bitta saqlash, doim tasdiq bilan.
- Kutilayotganda hisoblar eski shakl bilan. O'chirish so'ralgani dispetcherga ko'rinmaydi (`Rights.hidden`), hisobda qoladi.
- Tasdiqlangani CRM'da darhol kuchga kiradi (`geozones.crm_state`), sinxron qaytarmaydi; versiya yoziladi. SmartGPS'ga navbat orqali yoziladi (`zone_writes`, G1b-4) —
  МСП / konteyner tashriflari SmartGPS hisobotidan, shu sabab ular yozilgandan keyin yangi shakl bilan.
- Shartnoma geozonasi bu yerdan o'tmaydi (`zone_contract`) — «Joylashuvni tasdiqlash» (`locations.confirm`) va `crm_zones.delete`.
- Mahalla papkasida yaratilgan chiziq — shu mahalla tayoqchasi (`MahallaGeozone`), qamrovga kiradi."""
from __future__ import annotations

import json
import math

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, forbidden, invalid, not_found
from app.db.base import utcnow
from app.models import (CustomerZone, District, Geozone, GeozoneFolder, GeozoneFolderItem, GeozoneGrant, GeozoneRequest, GeozoneWrite, GpsObject, GpsSource,
                        MahallaGeozone, User)
from app.models.enums import Role, SituationLevel
from app.services import access, notifications, situation
from app.gps.objects import settings_of
from app.services.gps import zone_rules, zone_tree, zone_writes
from app.services.gps.importer import _versions, zone_hash

NOTE_MIN, REJECT_MIN = 15, 10
MAX_POINTS = 3000
CROSS_CHECK_MAX = 600  # o'zini kesish tekshiruvi O(n²)
RADIUS, WIDTH = (5, 50_000), (1, 500)
NEW_COLOR = "#3388ff"
KIND_UZ = {"create": "yaratish", "update": "o'zgartirish", "delete": "o'chirish", "restore": "tiklash"}
ASKED = ("create", "update", "delete")  # so'rov turlari; «Tiklash» — faqat rahbar / admin, darhol


class ShapeIn(BaseModel):
    kind: str = Field(max_length=10)
    coords: list = Field(max_length=MAX_POINTS + 1)
    radius: float | None = None
    width: float | None = None


class ChangeIn(BaseModel):
    kind: str = Field(max_length=10)
    geozone_id: int | None = None
    folder_id: int | None = None
    name: str | None = Field(None, max_length=200)
    shape: ShapeIn | None = None
    note: str | None = Field(None, max_length=500)
    ztype: str | None = Field(None, max_length=10)  # yaratishda: msp | kon | poligon | other — SmartGPS guruhi


class ApproveIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    shape: ShapeIn | None = None  # rahbar tuzatgan shakl
    ztype: str | None = Field(None, max_length=10)
    force: bool = False  # so'rovdan keyin geozona o'zgargan bo'lsa ham


# --- shakl --------------------------------------------------------------------------------------------------------------------

def _pt(p) -> list[float]:
    if not isinstance(p, (list, tuple)) or len(p) < 2 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in p[:2]):
        raise invalid("zone_shape", "Geozona shakli noto'g'ri")
    x, y = float(p[0]), float(p[1])
    if not (math.isfinite(x) and math.isfinite(y) and -180 <= x <= 180 and -90 <= y <= 90) or (x == 0 and y == 0):
        raise invalid("zone_shape", "Geozona shakli noto'g'ri")
    return [round(x, 6), round(y, 6)]


def crosses(ring: list) -> bool:
    """Poligon (yopiq halqa) o'zini kesadimi."""
    s = list(zip(ring, ring[1:]))
    n = len(s)

    def side(a, b, c) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(n):
        a, b = s[i]
        x0, x1, y0, y1 = min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = s[j]
            if max(c[0], d[0]) < x0 or min(c[0], d[0]) > x1 or max(c[1], d[1]) < y0 or min(c[1], d[1]) > y1:
                continue
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def clean(sh: ShapeIn, name: str | None, old: dict | None = None) -> dict:
    """Tekshirilgan shakl: {name, kind, coords, radius, width} (coords — importer bilan bir xil ko'rinishda)."""
    nm = " ".join((name or "").split())
    if not nm:
        raise invalid("zone_name", "Geozona nomi bo'sh")
    if old is not None and sh.kind != old["kind"]:
        raise invalid("zone_kind", "Geozona turi (poligon / doira / chiziq) o'zgarmaydi")
    out = {"name": nm[:200], "kind": sh.kind, "coords": None, "radius": None, "width": None}
    if sh.kind == "circle":
        r = sh.radius
        if r is None or not math.isfinite(r) or not RADIUS[0] <= r <= RADIUS[1]:
            raise invalid("zone_radius", f"Radius {RADIUS[0]}–{RADIUS[1]} m")
        return out | {"coords": _pt(sh.coords), "radius": float(round(r))}
    pts: list[list[float]] = []
    for p in sh.coords:
        q = _pt(p)
        if not pts or pts[-1] != q:
            pts.append(q)
    if sh.kind == "line":
        w = sh.width
        if w is None or not math.isfinite(w) or not WIDTH[0] <= w <= WIDTH[1]:
            raise invalid("zone_width", f"Kenglik {WIDTH[0]}–{WIDTH[1]} m")
        if len(pts) < 2:
            raise invalid("zone_shape", "Chiziqda kamida 2 ta nuqta bo'lsin")
        return out | {"coords": pts, "width": float(round(w))}
    if sh.kind != "polygon":
        raise invalid("zone_shape", "Geozona turi noto'g'ri")
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if len({tuple(p) for p in pts}) < 3:
        raise invalid("zone_shape", "Poligonda kamida 3 ta nuqta bo'lsin")
    pts.append(pts[0])
    if len(pts) <= CROSS_CHECK_MAX and crosses(pts) and not (old and len(old["coords"]) <= CROSS_CHECK_MAX and crosses(old["coords"])):
        raise invalid("zone_crosses", "Poligon chiziqlari bir-birini kesib o'tgan")
    return out | {"coords": pts}


def _ztype(v: str | None, kind: str, stick: bool) -> str | None:
    """Yangi geozona turi; mahalla papkasidagi chiziq — tayoqcha, turi yo'q."""
    if stick:
        return None
    v = v or "other"
    if v not in zone_writes.ZONE_TYPES or (v != "other" and kind == "line"):
        raise invalid("zone_type", "Geozona turi noto'g'ri: МСП, konteyner va poligon — poligon yoki doira shaklida")
    return v


def _is_stick(f: GeozoneFolder | None, kind: str) -> bool:
    return bool(f is not None and f.auto and f.mahalla_id and kind == "line")


def shape_of(g: Geozone) -> dict:
    return {"name": g.name, "kind": g.kind, "coords": json.loads(g.coords), "radius": g.radius_m, "width": g.width_m}


def _dump(d: dict | None) -> str | None:
    return json.dumps(d, ensure_ascii=False, separators=(",", ":")) if d is not None else None


def _put(g: Geozone, sh: dict) -> None:
    c = sh["coords"]
    pts = [c] if sh["kind"] == "circle" else c
    g.kind, g.name, g.radius_m, g.width_m = sh["kind"], sh["name"], sh["radius"], sh["width"]
    g.coords = json.dumps(c, separators=(",", ":"))
    g.min_lat, g.max_lat = min(p[1] for p in pts), max(p[1] for p in pts)
    g.min_lng, g.max_lng = min(p[0] for p in pts), max(p[0] for p in pts)
    g.hash = zone_hash(g.kind, c, g.width_m, g.radius_m, g.name, g.color)


# --- huquq --------------------------------------------------------------------------------------------------------------------

def _is_boss(u: User) -> bool:
    return access.scope(u) is None


def _boss(u: User) -> None:
    if not _is_boss(u):
        raise forbidden("Geozona so'rovlarini faqat GPS rol rahbari yoki admin hal qiladi")


async def grant_for(db: AsyncSession, user: User, geozone_id: int, *, lock: bool = False) -> GeozoneGrant | None:
    """Shu geozona (mahalla chegarasi / tayoqchasi) uchun foydalanilmagan «Bir marta» ruxsati."""
    q = (select(GeozoneGrant).join(GeozoneFolder, GeozoneFolder.id == GeozoneGrant.folder_id)
         .join(MahallaGeozone, MahallaGeozone.mahalla_id == GeozoneFolder.mahalla_id)
         .where(MahallaGeozone.geozone_id == geozone_id, GeozoneFolder.auto.is_(True), GeozoneGrant.used_at.is_(None),
                GeozoneGrant.user_id.is_(None) | (GeozoneGrant.user_id == user.id))
         .order_by(GeozoneGrant.user_id.is_(None), GeozoneGrant.id).limit(1))
    return (await db.execute(q.with_for_update() if lock else q)).scalar_one_or_none()


async def _zone(db: AsyncSession, user: User, geozone_id: int, R: zone_rules.Rights) -> tuple[Geozone, int, str]:
    g = await db.get(Geozone, geozone_id, with_for_update=True)
    src = await db.get(GpsSource, g.source_id) if g else None
    if g is None or not g.is_active or src is None or src.district_id is None:
        raise not_found("Geozona")
    access.check_scope(user, src.district_id)
    if not R.zone(g.id, src.district_id, "view"):
        if g.id in R.hidden and access.in_scope(user, src.district_id):
            raise conflict("zone_pending", "Bu geozona bo'yicha so'rov ko'rib chiqilmoqda")
        raise not_found("Geozona")
    return g, src.district_id, (await zone_tree._layers(db, {g.id})).get(g.id, "other")


async def contract_guard(db: AsyncSession, user: User, customer_id: int) -> None:
    """Shartnoma geozonasiga rahbar «O'zgartirish» (yoki «Ko'rish») taqiqini qo'ygan bo'lsa — «Joylashuvni tasdiqlash»da ham amal qiladi."""
    if _is_boss(user):
        return
    g = (await db.execute(select(Geozone).join(CustomerZone, (CustomerZone.source_id == Geozone.source_id)
                                               & (CustomerZone.ext_resource_id == Geozone.ext_resource_id) & (CustomerZone.ext_zone_id == Geozone.ext_id))
                          .where(CustomerZone.customer_id == customer_id, CustomerZone.state != "deleted", Geozone.is_active.is_(True))
                          .limit(1))).scalar_one_or_none()
    if g is None:
        return
    src = await db.get(GpsSource, g.source_id)
    if not (await zone_rules.load(db, user)).zone(g.id, src.district_id, "edit", "contract"):
        raise forbidden("Bu geozonani o'zgartirish huquqi yo'q")


async def extras(db: AsyncSession, user: User, g: Geozone, layer: str, rights: dict) -> dict:
    """Geozona kartasi uchun: kutilayotgan so'rov va «Bir marta»."""
    r = (await db.execute(select(GeozoneRequest).where(GeozoneRequest.open_key == f"g{g.id}"))).scalar_one_or_none()
    once = not rights["edit"] and layer in ("boundary", "stick") and await grant_for(db, user, g.id) is not None
    return {"crm_state": g.crm_state, "crm_only": await zone_writes.is_area(db, g), "once": once, "write": (await zone_writes.briefs(db, {g.id})).get(g.id),
            "pending": {"id": r.id, "kind": r.kind, "mine": r.created_by_id == user.id} if r else None}


# --- saqlash ------------------------------------------------------------------------------------------------------------------

async def _heads(db: AsyncSession) -> list[User]:
    return list((await db.execute(select(User).where(User.role == Role.gps, User.is_head.is_(True), User.is_active.is_(True)))).scalars())


async def _area_node(db: AsyncSession, geozone_id: int) -> GeozoneFolder | None:
    return (await db.execute(select(GeozoneFolder).where(GeozoneFolder.geozone_id == geozone_id))).scalar_one_or_none()


async def save(db: AsyncSession, actor: User, body: ChangeIn) -> dict:
    note = (body.note or "").strip()
    if body.kind not in ASKED:
        raise invalid("zone_change_kind", "Amal noto'g'ri")
    if body.kind != "create" and len(note) < NOTE_MIN:
        raise invalid("zone_change_note", f"Izoh kamida {NOTE_MIN} belgi")
    R = await zone_rules.load(db, actor)
    boss, now = _is_boss(actor), utcnow()
    grant = None
    if body.kind == "create":
        f = await db.get(GeozoneFolder, body.folder_id) if body.folder_id else None
        if f is None:
            raise not_found("Guruh")
        if f.district_id is None:
            raise invalid("folder_level", "Geozona respublika / viloyat papkasiga emas, uning ichidagi guruhga qo'shiladi")
        if not zone_tree._can_manage(actor, f) or not R.folder(f.id, "create"):
            raise forbidden("Bu guruh ichida geozona yaratish huquqi yo'q")
        if zone_tree._items_locked(f):
            raise invalid("folder_auto", "SmartGPS guruhi — nomi va tarkibi SmartGPS'dan keladi")
        if body.shape is None:
            raise invalid("zone_shape", "Geozona chizilmagan")
        new = clean(body.shape, body.name)
        new["ztype"] = _ztype(body.ztype, new["kind"], _is_stick(f, new["kind"]))
        await _source(db, f.district_id)
        r = GeozoneRequest(kind="create", district_id=f.district_id, folder_id=f.id, name=new["name"], new_shape=_dump(new))
        auto = R.folder(f.id, "auto")
    else:
        if body.geozone_id is None:
            raise not_found("Geozona")
        g, did, layer = await _zone(db, actor, body.geozone_id, R)
        if layer == "contract":
            raise invalid("zone_contract", "Shartnoma geozonasi «Joylashuvni tasdiqlash» orqali o'zgartiriladi")
        node = await _area_node(db, g.id)
        if not boss and node is not None and node.level != "group":
            raise forbidden("Respublika / viloyat / tuman chegarasini faqat GPS rol rahbari yoki admin o'zgartiradi")
        action = "edit" if body.kind == "update" else "delete"
        auto = R.zone(g.id, did, "auto", layer)
        if not R.zone(g.id, did, action, layer):
            grant = await grant_for(db, actor, g.id, lock=True) if action == "edit" and layer in ("boundary", "stick") else None
            if grant is None:
                raise forbidden(f"Bu geozonani {KIND_UZ[body.kind]} huquqi yo'q")
        old = shape_of(g)
        new = None
        if body.kind == "update":
            if body.shape is None:
                raise invalid("zone_shape", "Geozona chizilmagan")
            new = clean(body.shape, body.name if body.name is not None else g.name or f"#{g.ext_id}", old)
            if new == old:
                raise invalid("zone_same", "Geozona o'zgarmadi")
        r = GeozoneRequest(kind=body.kind, district_id=did, geozone_id=g.id, open_key=f"g{g.id}", name=(new or old)["name"], old_shape=_dump(old),
                           new_shape=_dump(new), base_hash=g.hash)
    direct = boss or (auto and grant is None)
    r.state, r.via = "pending", "head" if boss else "auto" if direct else "once" if grant else "approval"
    r.note, r.created_by_id, r.created_at = note or None, actor.id, now
    db.add(r)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise conflict("zone_pending", "Bu geozona bo'yicha so'rov ko'rib chiqilmoqda")
    if grant is not None:
        grant.used_at, grant.used_by_id = now, actor.id
    d = await db.get(District, r.district_id)
    params = {"zone": r.name or "", "what": f"gzc_{r.kind}", "district": d.name if d else "", "by": actor.full_name, "note": note}
    if direct:
        await _apply(db, r, new)
        _close(r, "applied", actor)
        _event(db, r, actor, params)
    else:
        msg = f"Geozona so'rovi ({KIND_UZ[r.kind]}): «{r.name}», {params['district']} — {actor.full_name}. {note}"
        situation.activity(db, "act_geozone_request", msg, params=params, district_id=r.district_id, actor_id=actor.id, ref=("geozone_request", r.id))
        for u in await _heads(db):
            notifications.add(db, u.id, "geozone_request", msg, params=params, actor_id=actor.id, ref=("geozone_request", r.id))
    await situation.commit(db)
    await notifications.publish(db)
    return {"id": r.id, "state": r.state, "geozone_id": r.geozone_id}


def _event(db: AsyncSession, r: GeozoneRequest, actor: User, params: dict) -> None:
    situation.add(db, SituationLevel.info, "geozone_change",
                  f"Geozona ({KIND_UZ[r.kind]}): «{params['zone']}», {params['district']} — {params['by']}. {params['note']}",
                  params=params, district_id=r.district_id, actor_id=actor.id, ref=("geozone_request", r.id))


def _close(r: GeozoneRequest, state: str, actor: User, note: str | None = None) -> None:
    r.state, r.open_key, r.decided_by_id, r.decided_at, r.decision_note = state, None, actor.id, utcnow(), note


async def _source(db: AsyncSession, district_id: int) -> GpsSource:
    src = (await db.execute(select(GpsSource).where(GpsSource.district_id == district_id, GpsSource.is_active.is_(True))
                            .order_by(GpsSource.id).limit(1))).scalar_one_or_none()
    if src is None:
        raise invalid("zone_no_source", "Tumanning faol GPS ulanishi yo'q")
    return src


async def _apply(db: AsyncSession, r: GeozoneRequest, sh: dict | None) -> None:
    """Kuchga kiritish (commit — chaqiruvchida)."""
    if r.kind == "create":
        src = await _source(db, r.district_id)
        g = Geozone(source_id=src.id, ext_resource_id=0, ext_id=await zone_writes.next_new_id(db, src.id), color=NEW_COLOR, crm_state="new", is_active=True,
                    crm_type=sh.get("ztype"))
        _put(g, sh)
        db.add(g)
        await db.flush()
        r.geozone_id = g.id
        f = await db.get(GeozoneFolder, r.folder_id) if r.folder_id else None
        if f is not None and f.level == "group" and not zone_tree._items_locked(f):
            stick = _is_stick(f, g.kind)
            if stick:
                g.crm_type = "stick"
                db.add(MahallaGeozone(mahalla_id=f.mahalla_id, geozone_id=g.id, role="stick"))
            db.add(GeozoneFolderItem(folder_id=f.id, geozone_id=g.id, auto=stick, added_by_id=r.created_by_id))
        if g.crm_type == "poligon":  # tuman poligoni — qatnov hisoblari shundan
            await db.refresh(src, attribute_names=["settings"], with_for_update=True)
            sett = settings_of(src)
            sett["poligon"] = sorted({*(sett.get("poligon") or []), g.id})
            src.settings = json.dumps(sett, ensure_ascii=False)
        await db.flush()
        await _versions(db, [g], {id(g)}, False)
        await zone_writes.enqueue(db, g, r.decided_by_id or r.created_by_id)
        return
    g = await db.get(Geozone, r.geozone_id, with_for_update=True) if r.geozone_id else None
    if g is None or (not g.is_active and r.kind != "restore"):
        raise conflict("zone_inactive", "Geozona endi faol emas — so'rovni rad eting")
    await zone_writes.is_area(db, g)  # chizmasi olinishidan oldin belgilanadi
    if g.crm_state in (None, "synced"):
        g.ext_hash = g.hash
    if r.kind in ("update", "restore"):
        if not g.is_active:  # «Tiklash»: o'chirilgan geozona
            w = await zone_writes.row_of(db, g.id, lock=True)
            g.is_active = True
            if g.ext_resource_id == 0 or (w is not None and w.state == "ok"):  # SmartGPS'dan ham o'chirilgan — qaytadan yaratiladi
                await zone_writes.make_new(db, g)
            for o in (await db.execute(select(GpsObject).where(GpsObject.geozone_id == g.id))).scalars():
                o.is_active = True
        _put(g, sh)
        if g.crm_state != "new":
            g.crm_state = "synced" if g.hash == g.ext_hash else "edited"
    else:
        g.is_active, g.gone_at = False, None
        g.crm_state = "deleted"
        node = await _area_node(db, g.id)
        if node is not None:  # papka qoladi, chizmasi yo'q
            node.geozone_id = None
        for o in (await db.execute(select(GpsObject).where(GpsObject.geozone_id == g.id, GpsObject.is_active.is_(True)))).scalars():
            o.is_active = False
    await db.flush()
    await _versions(db, [g], set(), False)
    await zone_writes.enqueue(db, g, r.decided_by_id or r.created_by_id)


# --- qaror --------------------------------------------------------------------------------------------------------------------

async def _open(db: AsyncSession, request_id: int) -> GeozoneRequest:
    r = await db.get(GeozoneRequest, request_id, with_for_update=True)
    if r is None:
        raise not_found("So'rov")
    if r.state != "pending":
        raise conflict("zone_request_closed", "So'rov allaqachon yopilgan")
    return r


async def _tell(db: AsyncSession, r: GeozoneRequest, actor: User, what: str, note: str = "") -> dict:
    d = await db.get(District, r.district_id)
    who = await db.get(User, r.created_by_id)
    p = {"zone": r.name or "", "what": f"gzc_{r.kind}", "district": d.name if d else "", "by": f"{who.full_name if who else ''} · {actor.full_name}",
         "note": note, "result": what}
    if r.created_by_id != actor.id:
        uz = {"approved": "tasdiqlandi", "adjusted": "tuzatib tasdiqlandi", "rejected": "rad etildi"}[what]
        notifications.add(db, r.created_by_id, f"geozone_{what}", f"Geozona so'rovi {uz}: «{r.name}» — {actor.full_name}. {note}".strip(),
                          params=p | {"by": actor.full_name}, actor_id=actor.id, ref=("geozone_request", r.id))
    return p


async def approve(db: AsyncSession, actor: User, request_id: int, body: ApproveIn) -> dict:
    _boss(actor)
    r = await _open(db, request_id)
    if r.kind != "create":
        g = await db.get(Geozone, r.geozone_id) if r.geozone_id else None
        if g is None or not g.is_active:
            raise conflict("zone_inactive", "Geozona endi faol emas — so'rovni rad eting")
        if g.hash != r.base_hash and not body.force:
            raise conflict("zone_stale", "So'rovdan keyin geozona o'zgargan — qayta ko'rib chiqing")
    sh = json.loads(r.new_shape) if r.new_shape else None
    adjusted = False
    ztype = sh.pop("ztype", None) if sh else None
    if r.kind == "create" and body.ztype and ztype and body.ztype != ztype:
        ztype, adjusted = _ztype(body.ztype, sh["kind"], False), True
    if sh is not None and (body.shape is not None or body.name is not None):
        fixed = clean(body.shape or ShapeIn(**{k: sh[k] for k in ("kind", "coords", "radius", "width")}), body.name if body.name is not None else sh["name"], sh)
        if fixed != sh:
            adjusted, sh, r.name = True, fixed, fixed["name"]
    if r.kind == "create":
        sh["ztype"] = ztype
    if adjusted:
        r.final_shape = _dump(sh)
    await _apply(db, r, sh)
    _close(r, "applied", actor)
    p = await _tell(db, r, actor, "adjusted" if adjusted else "approved")
    _event(db, r, actor, p | {"note": r.note or ""})
    await situation.commit(db)
    await notifications.publish(db)
    return {"id": r.id, "state": r.state, "geozone_id": r.geozone_id, "adjusted": adjusted}


async def reject(db: AsyncSession, actor: User, request_id: int, note: str) -> dict:
    _boss(actor)
    r = await _open(db, request_id)
    text = (note or "").strip()
    if len(text) < REJECT_MIN:
        raise invalid("zone_reject_note", f"Izoh kamida {REJECT_MIN} belgi")
    _close(r, "rejected", actor, text)
    p = await _tell(db, r, actor, "rejected", text)
    situation.activity(db, "act_geozone_request", f"Geozona so'rovi rad etildi ({KIND_UZ[r.kind]}): «{r.name}» — {actor.full_name}. {text}",
                       params=p, district_id=r.district_id, actor_id=actor.id, ref=("geozone_request", r.id))
    await db.commit()
    await notifications.publish(db)
    return {"id": r.id, "state": r.state}


async def cancel(db: AsyncSession, actor: User, request_id: int) -> dict:
    r = await _open(db, request_id)
    if r.created_by_id != actor.id:
        raise not_found("So'rov")
    _close(r, "cancelled", actor)
    situation.activity(db, "act_geozone_request", f"Geozona so'rovi bekor qilindi ({KIND_UZ[r.kind]}): «{r.name}» — {actor.full_name}",
                       params={"zone": r.name or "", "what": f"gzc_{r.kind}", "by": actor.full_name}, district_id=r.district_id, actor_id=actor.id,
                       ref=("geozone_request", r.id))
    await db.commit()
    return {"id": r.id, "state": r.state}


async def listing(db: AsyncSession, user: User, state: str, district_id: int | None) -> dict:
    """Rahbar / admin — hamma so'rovlar, dispetcher — faqat o'ziniki. state: pending | done (oxirgi 200 ta)."""
    if district_id is not None:
        access.check_scope(user, district_id)
    q = select(GeozoneRequest)
    if not _is_boss(user):
        q = q.where(GeozoneRequest.created_by_id == user.id)
    if district_id is not None:
        q = q.where(GeozoneRequest.district_id == district_id)
    counts = {k: 0 for k in ASKED} | dict((await db.execute(
        q.with_only_columns(GeozoneRequest.kind, func.count()).where(GeozoneRequest.state == "pending").group_by(GeozoneRequest.kind))).all())
    q = (q.where(GeozoneRequest.state == "pending").order_by(GeozoneRequest.id) if state == "pending"
         else q.where(GeozoneRequest.state != "pending").order_by(GeozoneRequest.id.desc())).limit(200)
    rows = list((await db.execute(q)).scalars())
    users = dict((await db.execute(select(User.id, User.full_name).where(
        User.id.in_({u for r in rows for u in (r.created_by_id, r.decided_by_id) if u} or {-1})))).all())
    dist = dict((await db.execute(select(District.id, District.name).where(District.id.in_({r.district_id for r in rows} or {-1})))).all())
    zones = {i: (h, a, g) for i, h, a, g in (await db.execute(select(Geozone.id, Geozone.hash, Geozone.is_active, Geozone).where(
        Geozone.id.in_({r.geozone_id for r in rows if r.geozone_id} or {-1})))).all()}
    folders = {f.id: f for f in (await db.execute(select(GeozoneFolder))).scalars()} if any(r.folder_id for r in rows) else {}
    layers = await zone_tree._layers(db, {r.geozone_id for r in rows if r.geozone_id})
    writes = await zone_writes.briefs(db, set(zones)) if state != "pending" else {}
    boss = _is_boss(user)
    items = []
    for r in rows:
        z = zones.get(r.geozone_id)
        items.append({"id": r.id, "kind": r.kind, "state": r.state, "via": r.via, "name": r.name, "district_id": r.district_id,
                      "district": dist.get(r.district_id), "geozone_id": r.geozone_id, "layer": layers.get(r.geozone_id, "other"),
                      "folder": zone_tree._paths(folders, [r.folder_id])[0]["path"][2:] if r.folder_id in folders else None,
                      "old": json.loads(r.old_shape) if r.old_shape else None, "new": json.loads(r.new_shape) if r.new_shape else None,
                      "final": json.loads(r.final_shape) if r.final_shape else None, "note": r.note, "mine": r.created_by_id == user.id,
                      "by": users.get(r.created_by_id), "at": r.created_at.isoformat(), "decided_by": users.get(r.decided_by_id),
                      "decided_at": r.decided_at.isoformat() if r.decided_at else None, "decision_note": r.decision_note,
                      "write": writes.get(r.geozone_id),
                      "can_restore": bool(boss and z and _restorable(r, z[2], layers.get(r.geozone_id))),
                      "stale": r.state == "pending" and r.kind != "create" and (z is None or not z[1] or z[0] != r.base_hash),
                      "inactive": r.state == "pending" and r.kind != "create" and (z is None or not z[1])})
    return {"counts": counts, "items": items, "can_decide": _is_boss(user), "note_min": NOTE_MIN, "reject_min": REJECT_MIN}


# --- «Tiklash» (G1b-4) --------------------------------------------------------------------------------------------------------

def _restorable(r: GeozoneRequest, g: Geozone, layer: str | None) -> bool:
    """O'chirilgani — hali o'chiq bo'lsa; o'zgartirilgani — geozona faol va hozirgi shakli avvalgisidan farq qilsa."""
    if r.state != "applied" or not r.old_shape or layer == "contract":
        return False
    if r.kind == "delete":
        return not g.is_active and g.crm_state == "deleted"
    return g.is_active and json.loads(r.old_shape) != shape_of(g)


async def restore(db: AsyncSession, actor: User, request_id: int, note: str) -> dict:
    """Tarixdagi o'zgarishdan oldingi shaklni (yoki o'chirilgan geozonani) qaytaradi — darhol, SmartGPS'ga ham yoziladi."""
    _boss(actor)
    text = (note or "").strip()
    if len(text) < NOTE_MIN:
        raise invalid("zone_change_note", f"Izoh kamida {NOTE_MIN} belgi")
    src_r = await db.get(GeozoneRequest, request_id)
    g = await db.get(Geozone, src_r.geozone_id, with_for_update=True) if src_r and src_r.geozone_id else None
    if g is None:
        raise not_found("Geozona")
    if not _restorable(src_r, g, (await zone_tree._layers(db, {g.id})).get(g.id)):
        raise conflict("zone_not_restorable", "Tiklab bo'lmaydi — geozona holati o'zgargan")
    return await _record(db, actor, g, "restore", json.loads(src_r.old_shape), text)


async def _record(db: AsyncSession, actor: User, g: Geozone, kind: str, new: dict | None, note: str) -> dict:
    """Rahbar / adminning darhol amali: Tarix + kuchga kiritish + Vaziyat."""
    src = await db.get(GpsSource, g.source_id)
    old = shape_of(g)
    r = GeozoneRequest(kind=kind, state="pending", via="head", open_key=f"g{g.id}", district_id=src.district_id, geozone_id=g.id,
                       name=(new or old)["name"], old_shape=_dump(old), new_shape=_dump(new), base_hash=g.hash, note=note or None,
                       created_by_id=actor.id, created_at=utcnow())
    db.add(r)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise conflict("zone_pending", "Bu geozona bo'yicha so'rov ko'rib chiqilmoqda")
    await _apply(db, r, new)
    _close(r, "applied", actor)
    d = await db.get(District, src.district_id)
    _event(db, r, actor, {"zone": r.name or "", "what": f"gzc_{kind}", "district": d.name if d else "", "by": actor.full_name, "note": note})
    await situation.commit(db)
    await notifications.publish(db)
    return {"id": r.id, "state": r.state, "geozone_id": g.id}


async def take_remote(db: AsyncSession, actor: User, g: Geozone, w: GeozoneWrite) -> dict:
    """Farq (drift): SmartGPS'dagisi olinadi — CRM shakli o'shanga almashadi, u yerda o'chirilgan bo'lsa CRM'da ham o'chadi."""
    rem = json.loads(w.remote_shape) if w.remote_shape else None
    color = rem.pop("color", None) if rem else None
    old = shape_of(g)
    if rem is None:
        g.is_active, g.gone_at, g.crm_state = False, None, "deleted"
        for o in (await db.execute(select(GpsObject).where(GpsObject.geozone_id == g.id, GpsObject.is_active.is_(True)))).scalars():
            o.is_active = False
        node = await _area_node(db, g.id)
        if node is not None:
            node.geozone_id = None
        w.op = "delete"
    else:
        g.is_active, g.color = True, color
        _put(g, rem | {"name": rem.get("name") or g.name or ""})
        g.crm_state, g.ext_hash = "synced", g.hash
        w.op = "update"
    w.state, w.attempts, w.next_try_at, w.last_error, w.remote_shape = "ok", 0, None, None, None
    await db.flush()
    await _versions(db, [g], set(), False)
    r = GeozoneRequest(kind="delete" if rem is None else "update", state="applied", via="head", district_id=(await db.get(GpsSource, g.source_id)).district_id,
                       geozone_id=g.id, name=g.name, old_shape=_dump(old), new_shape=_dump(rem), note="SmartGPS'dagisi olindi", created_by_id=actor.id,
                       created_at=utcnow(), decided_by_id=actor.id, decided_at=utcnow())
    db.add(r)
    await db.flush()
    d = await db.get(District, r.district_id)
    _event(db, r, actor, {"zone": r.name or "", "what": f"gzc_{r.kind}", "district": d.name if d else "", "by": actor.full_name, "note": r.note})
    await situation.commit(db)
    return {"id": w.id, "state": w.state}


# --- «Bir marta» ----------------------------------------------------------------------------------------------------------------

async def give(db: AsyncSession, actor: User, folder_id: int, user_id: int | None) -> dict:
    _boss(actor)
    f = await db.get(GeozoneFolder, folder_id)
    if f is None:
        raise not_found("Guruh")
    if not (f.auto and f.mahalla_id):
        raise invalid("grant_mahalla", "«Bir marta» ruxsati faqat mahalla papkasiga beriladi")
    who = None
    if user_id is not None:
        who = next((u for u in await zone_rules._staff(db, f.district_id, None) if u.id == user_id), None)
        if who is None:
            raise invalid("rule_user", "Xodim bu tuman GPS dispetcheri emas")
    same = GeozoneGrant.user_id.is_(None) if user_id is None else GeozoneGrant.user_id == user_id
    x = (await db.execute(select(GeozoneGrant).where(GeozoneGrant.folder_id == f.id, GeozoneGrant.used_at.is_(None), same).limit(1))).scalar_one_or_none()
    if x is None:
        x = GeozoneGrant(folder_id=f.id, user_id=user_id, granted_by_id=actor.id, granted_at=utcnow())
        db.add(x)
        await db.flush()
        whom = who.full_name if who else "barcha dispetcherlar"
        situation.activity(db, "act_geozone_rule", f"«Bir marta» ruxsati: «{f.name}», {whom} — {actor.full_name}",
                           params={"target": f.name, "user": whom, "by": actor.full_name}, district_id=f.district_id, actor_id=actor.id)
        if who is not None:
            notifications.add(db, who.id, "geozone_once", f"«{f.name}» chegarasi va tayoqchalarini bir marta o'zgartirishga ruxsat — {actor.full_name}",
                              params={"zone": f.name, "by": actor.full_name}, actor_id=actor.id)
    await db.commit()
    await notifications.publish(db)
    return {"id": x.id}


async def revoke(db: AsyncSession, actor: User, grant_id: int) -> dict:
    _boss(actor)
    x = await db.get(GeozoneGrant, grant_id)
    if x is None or x.used_at is not None:
        raise not_found("Ruxsat")
    await db.delete(x)
    await db.commit()
    return {"id": grant_id}
