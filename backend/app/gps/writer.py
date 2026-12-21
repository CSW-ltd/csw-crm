"""SmartGPS'ga YOZISH (2026-12-21) — faqat shartnoma geozonalari, faqat gps-worker, faqat alohida yozish tokeni bilan.

«SmartGPS'da hech narsa o'zgartirilmaydi» qoidasidan yagona istisno. Chegaralar:
- `WialonWriter` faqat WRITE_ALLOWED buyruqlarini yuboradi (geozona yaratish / yangilash / o'chirish va geozona guruhi);
  boshqa har qanday svc tarmoqqa chiqmaydi (`GpsForbidden`). O'qish klienti (READ_ONLY) va o'qish tokenlari o'zgarmaydi.
- Token — admin «Yozish tokenini ulash» orqali (SmartGPS login sahifasi, access_type 0x700: o'qish + oddiy ma'lumotni
  o'zgartirish). 0x800 va undan yuqori (muhim ma'lumot, xabarlarni o'chirish ...) yoki cheksiz (-1) token rad etiladi.
- Faqat admin tanlagan resurs (`write_resource_id`) va undagi «CRM yuridiklar» guruhi (nomi — `settings.crm_group`);
  boshqa geozonalarga tegilmaydi: yangilash / o'chirish faqat o'zimiz yaratgan `ext_zone_id` bo'yicha.

Aylanish (worker `zone_write_loop`, har 30 s): yangi yozish tokenini tekshirish va resurslar ro'yxati → admin «Sinov yozuvi»
(sinov geozonasini yaratib darhol o'chiradi) → navbat (`customer_zones.state=pending`): xato — 5 marta qayta urinish (1, 2, 4, 8
daqiqa), keyin `error` + ogohlantirish → soatda bir marta drift: SmartGPS'dagi geozona CRM yuborganidan farq qilsa yoki o'chirilgan
bo'lsa — `drift` + ogohlantirish (CRM o'zgarmaydi; dispetcher «Qayta yuborish» bilan CRM'dagisini qayta yozadi)."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import secretbox
from app.db.base import utcnow
from app.gps import objects, tokens
from app.gps.client import GpsError, WialonClient
from app.models import CustomerZone, GpsAlert, GpsSource, User
from app.models.enums import Role, SituationLevel
from app.services import notifications, situation
from app.services.gps.crm_zones import DEFAULT_GROUP, shape_hash

log = logging.getLogger("gps_worker.writer")

WRITE_ALLOWED: frozenset[str] = frozenset({
    "token/login", "token/list", "core/logout", "core/search_items",
    "resource/get_zone_data",
    "resource/update_zone", "resource/update_zones_group",  # yagona o'zgartiruvchi buyruqlar
})
F_BASE, F_ZONES, F_ZGROUPS = 0x1, 0x1000, 0x100000
MAX_ATTEMPTS = 5
DRIFT_EVERY = timedelta(hours=1)
TZ = timezone(timedelta(hours=5))
TEST_NAME = "CSW CRM sinov"


class WialonWriter(WialonClient):
    ALLOWED = WRITE_ALLOWED


def write_ok(access: int | None) -> bool:
    """Yozish tokeni huquqi: 0x400 bor, 0x800 va undan yuqori yo'q. None — server token/list bermadi (sinov yozuvi tekshiradi)."""
    if access is None:
        return True
    return access != -1 and bool(access & 0x400) and not access & ~0x7FF


def settings_of(src: GpsSource) -> dict:
    return objects.settings_of(src)


def group_name(src: GpsSource) -> str:
    return (settings_of(src).get("crm_group") or "").strip() or DEFAULT_GROUP


def _save_settings(src: GpsSource, **kv) -> None:
    s = settings_of(src)
    s.update(kv)
    src.settings = json.dumps(s, ensure_ascii=False)


def _token(src: GpsSource) -> str:
    t = secretbox.decrypt(tokens.enc(src, "write") or "")
    if not t:
        raise GpsError("Yozish tokeni ochilmadi (GPS_ENC_KEY o'zgarganmi?) — qayta ulash kerak", 8)
    return t


async def _open(src: GpsSource, transport=None) -> WialonWriter:
    c = WialonWriter(src.server, transport=transport, timeout=60, retry_delay=2)
    try:
        user = await c.login(_token(src))
        if src.account and user and user.strip().lower() != src.account.strip().lower():
            raise GpsError(f"Yozish tokeni «{user}» akkauntiga tegishli, bu ulanish «{src.account}» uchun", 8)
    except BaseException:
        await c.close()
        raise
    return c


def _mark_dead(src: GpsSource, err: GpsError) -> None:
    src.write_token_status = "invalid"
    _save_settings(src, write_error=str(err)[:300])


# --- token tekshiruvi va resurslar ---
async def verify(db: AsyncSession, src: GpsSource, *, transport=None) -> None:
    """Yangi (pending) yozish tokeni: egasi, huquqi, resurslar ro'yxati. Bitta resurs bo'lsa — o'zi tanlanadi."""
    try:
        c = await _open(src, transport)
        try:
            access = await c.token_access(_token(src))
            if not write_ok(access):
                raise GpsError(f"Yozish tokeni huquqi mos emas ({hex(access or 0)}): 0x700 kerak, muhim ma'lumotni o'zgartirish huquqisiz", 7)
            res = await c.search("avl_resource", F_BASE)
        finally:
            await c.close()
    except GpsError as e:
        if e.auth:
            _mark_dead(src, e)
            await db.commit()
        else:
            _save_settings(src, write_error=str(e)[:300])
            await db.commit()
        return
    items = [{"id": int(r["id"]), "name": str(r.get("nm") or r["id"])} for r in res if r.get("id") is not None]
    src.write_token_status, src.write_token_user = "ok", c.user or src.write_token_user
    if len(items) == 1 and not src.write_resource_id:
        src.write_resource_id, src.write_resource_name = items[0]["id"], items[0]["name"]
    _save_settings(src, write_resources=items, write_error=None)
    await db.commit()


async def _resource(c: WialonWriter, rid: int) -> dict:
    res = await c.search("avl_resource", F_BASE | F_ZONES | F_ZGROUPS, prop="sys_id", mask=str(rid))
    r = next((x for x in res if int(x.get("id") or 0) == rid), None)
    if r is None:
        raise GpsError(f"Resurs #{rid} topilmadi yoki yozish tokeni uni ko'rmaydi", 7)
    return r


async def _group(c: WialonWriter, rid: int, r: dict, name: str) -> tuple[int, list[int]]:
    """«CRM yuridiklar» guruhi: (id, tarkibi). Yo'q bo'lsa — yaratiladi."""
    key = name.strip().casefold()
    for g in (r.get("zg") or {}).values():
        if str(g.get("n") or "").strip().casefold() == key:
            return int(g["id"]), [int(x) for x in g.get("zns") or []]
    res = await c.call("resource/update_zones_group", {"itemId": rid, "id": 0, "callMode": "create", "n": name, "d": "CSW CRM", "zns": [], "f": 0},
                       retries=1)
    return int(res[0]), []


async def _set_group(c: WialonWriter, rid: int, gid: int, name: str, zns: list[int]) -> None:
    await c.call("resource/update_zones_group", {"itemId": rid, "id": gid, "callMode": "update", "n": name, "d": "CSW CRM",
                                                 "zns": sorted(set(zns)), "f": 0}, retries=1)


def _zone_params(rid: int, zid: int, mode: str, data: dict) -> dict:
    return {"itemId": rid, "id": zid, "callMode": mode, "n": data["n"], "d": data.get("d", ""), "t": data["t"], "w": 0, "f": 0,
            "c": data.get("c", 0), "tc": 0xFF000000, "ts": 12, "min": 0, "max": 19, "path": "", "libId": "",
            # navbatdagi eski payload'da poligon nuqtalari r'siz bo'lishi mumkin (2026-12-21 gacha) — Wialon {x, y, r} talab qiladi
            "p": [{"x": float(q["x"]), "y": float(q["y"]), "r": int(q.get("r") or 0)} for q in data["p"]]}


async def test_write(db: AsyncSession, src: GpsSource, *, transport=None) -> None:
    """Admin «Sinov yozuvi»: tanlangan resursda sinov geozonasini yaratib, darhol o'chiradi. Natija — settings.write_test."""
    ok, err = False, None
    try:
        if not src.write_resource_id:
            raise GpsError("Resurs tanlanmagan", 4)
        c = await _open(src, transport)
        try:
            rid = int(src.write_resource_id)
            await _resource(c, rid)
            d = {"n": f"{TEST_NAME} {utcnow():%Y-%m-%d %H:%M}", "d": "o'chiriladi", "t": 3, "p": [{"x": 69.2401, "y": 41.2995, "r": 30}], "c": 0x99FF0000}
            res = await c.call("resource/update_zone", _zone_params(rid, 0, "create", d), retries=1)
            zid = int(res[0])
            await c.call("resource/update_zone", {"itemId": rid, "id": zid, "callMode": "delete"}, retries=1)
            ok = True
        finally:
            await c.close()
    except GpsError as e:
        err = str(e)[:300]
        if e.auth:
            _mark_dead(src, e)
    _save_settings(src, write_test={"at": utcnow().isoformat(timespec="seconds"), "ok": ok, "error": err}, write_test_requested=None)
    await db.commit()


# --- navbat ---
async def _heads(db: AsyncSession) -> list[User]:
    return list((await db.execute(select(User).where(User.role == Role.gps, User.is_head.is_(True), User.is_active.is_(True)))).scalars())


def _today() -> date:
    return datetime.now(TZ).date()


async def _alert(db: AsyncSession, row: CustomerZone, kind: str, detail: str) -> None:
    """Tuman manageri — «Ogohlantirishlar» (gps_alerts), GPS rahbarlari — bildirishnoma, admin — Vaziyat paneli."""
    day, key = _today(), f"{kind}:{row.id}"
    exists = (await db.execute(select(GpsAlert).where(GpsAlert.district_id == row.district_id, GpsAlert.key == key,
                                                      GpsAlert.ended_at.is_(None)))).scalars().first()
    if exists is not None:
        return
    db.add(GpsAlert(district_id=row.district_id, day=day, kind=kind, key=key, started_at=utcnow(), note=row.name[:150]))
    what = "error" if kind == "zone_error" else "drift"
    label = "yozilmadi (5 urinish)" if what == "error" else "SmartGPS'da qo'lda o'zgartirilgan / o'chirilgan"
    msg = f"SmartGPS geozonasi {label}: «{row.name}» — {detail}"[:500]
    params = {"zone": row.name, "what": what, "detail": detail[:200]}
    level = SituationLevel.warning
    situation.add(db, level, "smartgps_zone", msg, params=params, district_id=row.district_id, ref=("customer", row.customer_id))
    for u in await _heads(db):
        notifications.add(db, u.id, "smartgps_zone", msg, params=params, ref=("customer", row.customer_id))


async def _resolve(db: AsyncSession, row: CustomerZone) -> None:
    for a in (await db.execute(select(GpsAlert).where(GpsAlert.district_id == row.district_id, GpsAlert.ended_at.is_(None),
                                                      GpsAlert.key.in_([f"zone_error:{row.id}", f"zone_drift:{row.id}"])))).scalars():
        a.ended_at = utcnow()


async def _apply(c: WialonWriter, src: GpsSource, row: CustomerZone) -> None:
    rid = int(row.ext_resource_id or src.write_resource_id)
    r = await _resource(c, rid)
    gname = group_name(src)
    gid, zns = await _group(c, rid, r, gname)
    zl = {int(k): z for k, z in (r.get("zl") or {}).items()}
    if row.op == "delete":
        if row.ext_zone_id and int(row.ext_zone_id) in zl:
            if int(row.ext_zone_id) in zns:
                await _set_group(c, rid, gid, gname, [z for z in zns if z != int(row.ext_zone_id)])
            await c.call("resource/update_zone", {"itemId": rid, "id": int(row.ext_zone_id), "callMode": "delete"}, retries=1)
        row.state, row.remote_hash = "deleted", None
        return
    data = json.loads(row.payload)
    zid = int(row.ext_zone_id) if row.ext_zone_id and int(row.ext_zone_id) in zl else 0
    if not zid:  # qayta urinishda dublikat bo'lmasin: shu nomdagi geozona allaqachon yaratilgan bo'lsa — o'sha
        key = data["n"].strip().casefold()
        zid = next((i for i, z in zl.items() if i in zns and str(z.get("n") or "").strip().casefold() == key), 0)
    if zid:
        await c.call("resource/update_zone", _zone_params(rid, zid, "update", data), retries=1)
    else:
        res = await c.call("resource/update_zone", _zone_params(rid, 0, "create", data), retries=1)
        zid = int(res[0])
    if zid not in zns:
        await _set_group(c, rid, gid, gname, [*zns, zid])
    row.source_id, row.ext_resource_id, row.ext_zone_id = src.id, rid, zid
    row.state, row.remote_hash, row.written_at, row.checked_at = "ok", row.payload_hash, utcnow(), utcnow()


def _backoff(attempts: int) -> timedelta:
    return timedelta(minutes=2 ** max(0, attempts - 1))


async def process(sessionmaker: async_sessionmaker, *, transport=None) -> int:
    """Navbatdagi geozonalar. Qaytaradi: muvaffaqiyatli yozilganlar soni."""
    now = utcnow()
    async with sessionmaker() as db:
        rows = list((await db.execute(select(CustomerZone).where(CustomerZone.state == "pending").order_by(CustomerZone.id))).scalars())
        rows = [r for r in rows if r.next_try_at is None or r.next_try_at <= now]
        srcs = {s.id: s for s in (await db.execute(select(GpsSource))).scalars()}
        own = {}
        for s in sorted(srcs.values(), key=lambda s: s.id):
            if s.district_id is not None and s.district_id not in own and s.is_active and tokens.enc(s, "write") and s.write_token_status == "ok" \
                    and s.write_resource_id:
                own[s.district_id] = s.id
        plan: dict[int, list[int]] = {}
        for r in rows:
            sid = r.source_id if r.ext_zone_id and r.source_id else own.get(r.district_id)
            if sid is not None:
                plan.setdefault(sid, []).append(r.id)
    done = 0
    for sid, ids in plan.items():
        async with sessionmaker() as db:
            src = await db.get(GpsSource, sid)
            if not (src and src.is_active and tokens.enc(src, "write") and src.write_token_status == "ok"):
                continue
            try:
                c = await _open(src, transport)
            except GpsError as e:
                if e.auth:
                    _mark_dead(src, e)
                    await db.commit()
                continue
            try:
                for zid in ids:
                    row = await db.get(CustomerZone, zid)
                    if row is None or row.state != "pending":
                        continue
                    try:
                        await _apply(c, src, row)
                        row.attempts, row.next_try_at, row.last_error = 0, None, None
                        await _resolve(db, row)
                        done += 1
                    except GpsError as e:
                        row.attempts += 1
                        row.last_error = str(e)[:500]
                        if e.code == 8:  # token rad etildi (7 — resursga huquq yo'q: token o'lik emas)
                            _mark_dead(src, e)
                        if row.attempts >= MAX_ATTEMPTS:
                            row.state, row.next_try_at = "error", None
                            await _alert(db, row, "zone_error", row.last_error or "")
                        else:
                            row.next_try_at = utcnow() + _backoff(row.attempts)
                    await db.commit()
                    if src.write_token_status != "ok":
                        break
            finally:
                await c.close()
    return done


async def drift(sessionmaker: async_sessionmaker, *, transport=None) -> int:
    """Soatlik: yozilgan geozonalar SmartGPS'da CRM yuborganidek turibdimi. Qaytaradi: yangi drift soni."""
    cut = utcnow() - DRIFT_EVERY
    async with sessionmaker() as db:
        rows = list((await db.execute(select(CustomerZone).where(CustomerZone.state.in_(["ok", "drift"]), CustomerZone.ext_zone_id.is_not(None))
                                      )).scalars())
        plan: dict[int, list[int]] = {}
        for r in rows:
            if r.source_id and (r.checked_at is None or r.checked_at <= cut):
                plan.setdefault(r.source_id, []).append(r.id)
    n = 0
    for sid, ids in plan.items():
        async with sessionmaker() as db:
            src = await db.get(GpsSource, sid)
            if not (src and src.is_active and tokens.enc(src, "write") and src.write_token_status == "ok"):
                continue
            try:
                c = await _open(src, transport)
            except GpsError:
                continue
            try:
                rows = [r for r in [await db.get(CustomerZone, i) for i in ids] if r]
                by_res: dict[int, list[CustomerZone]] = {}
                for r in rows:
                    by_res.setdefault(int(r.ext_resource_id), []).append(r)
                for rid, rs in by_res.items():
                    try:
                        zl = (await _resource(c, rid)).get("zl") or {}
                        alive = [int(r.ext_zone_id) for r in rs if str(r.ext_zone_id) in zl]
                        data = {int(z["id"]): z for z in (await c.call("resource/get_zone_data",
                                                                     {"itemId": rid, "col": alive, "flags": 0x1F}) or []) if z.get("id") is not None} if alive else {}
                    except GpsError as e:
                        log.warning("drift %s/%s: %s", sid, rid, e)
                        continue
                    for r in rs:
                        z = data.get(int(r.ext_zone_id))
                        r.remote_hash = shape_hash(z.get("n"), z.get("t"), z.get("p")) if z else None
                        r.checked_at = utcnow()
                        if r.remote_hash == r.payload_hash:
                            if r.state == "drift":
                                r.state, r.last_error = "ok", None
                                await _resolve(db, r)
                        elif r.state == "ok":
                            r.state = "drift"
                            r.last_error = "SmartGPS'da o'chirilgan" if z is None else "SmartGPS'da qo'lda o'zgartirilgan"
                            await _alert(db, r, "zone_drift", r.last_error)
                            n += 1
                await db.commit()
            finally:
                await c.close()
    return n


async def tick(sessionmaker: async_sessionmaker, *, transport=None, check_drift: bool = False) -> dict:
    """Bir aylanish: yangi tokenlar → sinov yozuvlari → navbat → (soatlik) drift."""
    async with sessionmaker() as db:
        srcs = list((await db.execute(select(GpsSource).where(GpsSource.is_active.is_(True)))).scalars())
        pend = [s.id for s in srcs if tokens.enc(s, "write") and s.write_token_status == "pending"]
        tests = [s.id for s in srcs if tokens.enc(s, "write") and settings_of(s).get("write_test_requested")]
    for sid in pend:
        async with sessionmaker() as db:
            try:
                await verify(db, await db.get(GpsSource, sid), transport=transport)
            except Exception:
                log.exception("yozish tokeni %s: kutilmagan xato", sid)
                await db.rollback()
    for sid in tests:
        async with sessionmaker() as db:
            src = await db.get(GpsSource, sid)
            try:
                if src.write_token_status == "ok":
                    await test_write(db, src, transport=transport)
                else:
                    _save_settings(src, write_test={"at": utcnow().isoformat(timespec="seconds"), "ok": False,
                                                    "error": "Yozish tokeni ishlamayapti"}, write_test_requested=None)
                    await db.commit()
            except Exception:
                log.exception("sinov yozuvi %s: kutilmagan xato", sid)
                await db.rollback()
    out = {"written": await process(sessionmaker, transport=transport)}
    if check_drift:
        out["drift"] = await drift(sessionmaker, transport=transport)
    return out
