"""GPS ulanishlari (PR-B), API tomoni: manba yaratish, «Ulash» havolasi, tokenni shifrlab saqlash, sinxronlashni so'rash.
API SmartGPS'ga HECH QACHON chiqmaydi — tokenni tekshirish va sinxronlashni gps-worker bajaradi (30 soniya ichida)."""
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secretbox
from app.core.config import get_settings
from app.core.errors import AppError, invalid, not_found
from app.db.base import utcnow
from app.gps import objects, tokens
from app.gps.client import WRITE_ACCESS, login_url, valid_token
from app.models import AppSetting, District, Geozone, GeozoneGroup, GpsObject, GpsSource, GpsSyncLog, User, VehicleLink
from app.services import situation

SYSTEMS = ("smartgps", "wialon")
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d{2,5})?$")
WORKER_ALIVE_S = 120


def _server(raw: str) -> str:
    """Faqat host (https). Lokal/test muhitda http://host:port ham (soxta SmartGPS uchun)."""
    s = (raw or "").strip().rstrip("/").lower()
    if s.startswith("https://"):
        s = s[8:]
    if s.startswith("http://"):
        if get_settings().app_env == "production":
            raise invalid("gps_bad_server", "Server manzili https bo'lishi kerak")
        return s
    if not HOST_RE.match(s):
        raise invalid("gps_bad_server", "Server manzili noto'g'ri (masalan: gps.example.uz)")
    return s


async def _get(db: AsyncSession, source_id: int) -> GpsSource:
    src = await db.get(GpsSource, source_id)
    if not src:
        raise not_found("GPS ulanishi")
    return src


async def _district(db: AsyncSession, district_id: int | None) -> int | None:
    if district_id is None:
        return None
    d = await db.get(District, district_id)
    if not d or not d.is_active:
        raise invalid("district_inactive", "Tuman topilmadi yoki faol emas")
    return d.id


def _iso(d: datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


async def overview(db: AsyncSession) -> dict:
    row = await db.get(AppSetting, "gps_worker_seen")
    seen = datetime.fromisoformat(row.value) if row else None
    from sqlalchemy import func
    zones = dict((await db.execute(select(Geozone.source_id, func.count()).where(Geozone.is_active.is_(True))
                                   .group_by(Geozone.source_id))).all())
    groups = dict((await db.execute(select(GeozoneGroup.source_id, func.count()).where(GeozoneGroup.is_active.is_(True))
                                    .group_by(GeozoneGroup.source_id))).all())
    links = dict((await db.execute(select(VehicleLink.source_id, func.count()).group_by(VehicleLink.source_id))).all())
    objs: dict[int, dict] = {}
    for sid, kind, n in (await db.execute(select(GpsObject.source_id, GpsObject.kind, func.count()).where(GpsObject.is_active.is_(True))
                                          .group_by(GpsObject.source_id, GpsObject.kind))).all():
        objs.setdefault(sid, {})[kind] = n
    districts = {d.id: d.name for d in (await db.execute(select(District))).scalars()}
    from app.services.gps import zones_gone
    held = await zones_gone.held_counts(db)
    out = []
    for s in (await db.execute(select(GpsSource).order_by(GpsSource.id))).scalars():
        last = (await db.execute(select(GpsSyncLog).where(GpsSyncLog.source_id == s.id).order_by(GpsSyncLog.id.desc()).limit(1))).scalar_one_or_none()
        out.append({"id": s.id, "system": s.system, "server": s.server, "account": s.account, "district_id": s.district_id,
                    "district": districts.get(s.district_id), "unit_group": s.unit_group, "is_active": s.is_active,
                    "token_status": s.token_status if s.token_enc else "none", "token_user": s.token_user,
                    "token_set_at": _iso(s.token_set_at), "backup_account": s.backup_account,
                    "backup_token_status": tokens.status(s, "backup"), "backup_token_user": s.backup_token_user,
                    "backup_token_set_at": _iso(s.backup_token_set_at), "active_slot": tokens.active(s),
                    "token_checked_at": _iso(s.token_checked_at), "alert_state": s.alert_state or "ok", "sync_requested": s.sync_requested_at is not None,
                    "last_sync_at": _iso(s.last_sync_at), "last_error": s.last_error, "zones": zones.get(s.id, 0),
                    "groups": groups.get(s.id, 0), "vehicles_linked": links.get(s.id, 0),
                    "templates": objects.templates_of(s), "poligon": poligon_of(s), "seen_templates": objects.settings_of(s).get("seen_templates") or [],
                    "report_templates": objects.settings_of(s).get("report_templates") or [],
                    "objects": {"msp": objs.get(s.id, {}).get("msp", 0), "kon": objs.get(s.id, {}).get("kon", 0)},
                    "write": _write_info(s), "zones_gone": zones_gone.status(s, held.get(s.id, 0)),
                    "last_stats": json.loads(last.stats) if last and last.stats else None})
    alive = bool(seen and utcnow() - seen < timedelta(seconds=WORKER_ALIVE_S))
    from app.services import business_types as bt
    btypes = [{"id": r.id, "name": r.name_uz, "other": r.is_other} for r in await bt.load(db)]
    return {"worker": {"seen_at": _iso(seen), "alive": alive, "enabled": get_settings().gps_worker_enabled},
            "encryption_ready": secretbox.available(), "sources": out, "btypes": btypes}


def _write_info(s: GpsSource) -> dict:
    """Yozish tokeni (2026-12-21): holati, resurs, guruh nomi, resurslar ro'yxati va oxirgi sinov — tokenning o'zi emas."""
    st = objects.settings_of(s)
    return {"status": tokens.status(s, "write"), "user": s.write_token_user, "set_at": _iso(s.write_token_set_at),
            "resource_id": s.write_resource_id, "resource_name": s.write_resource_name, "resources": st.get("write_resources") or [],
            "error": st.get("write_error"), "test": st.get("write_test"), "test_requested": bool(st.get("write_test_requested")),
            # 2026-12-21: korxona turi → mavjud SmartGPS guruhi (resursdan o'qilgan ro'yxat), mos kelmasa — umumiy guruh
            # resurs hali tanlanmagan / guruhlar o'qilmagan bo'lsa ham doim ro'yxat (2026-12-23: None sahifani qulatgan)
            "groups": (st.get("write_groups") or []) if s.write_resource_id and st.get("write_groups_rid") == s.write_resource_id else [],
            "groups_at": st.get("write_groups_at"), "groups_requested": bool(st.get("write_groups_requested")),
            "type_groups": {str(k): int(v) for k, v in (st.get("type_groups") or {}).items() if v},
            "default_group_id": st.get("default_group_id"),
            # G1b-4: «Geozonalar»da yaratilgan geozona turi → SmartGPS guruhi
            "zone_groups": {str(k): int(v) for k, v in (st.get("zone_groups") or {}).items() if v}}


async def _requeue_zones(db: AsyncSession, src: GpsSource) -> None:
    """Guruhlar o'zgardi — shu ulanishga yozilgan geozonalar qayta yoziladi (to'g'ri guruhga ko'chadi)."""
    from app.models import CustomerZone
    for row in (await db.execute(select(CustomerZone).where(CustomerZone.source_id == src.id,
                                                            CustomerZone.state.in_(["ok", "drift"])))).scalars():
        row.state, row.op, row.attempts, row.next_try_at, row.last_error = "pending", "update", 0, None, None


async def create(db: AsyncSession, actor: User, system: str, server: str, account: str, district_id: int | None,
                 unit_group: str | None) -> GpsSource:
    if system not in SYSTEMS:
        raise invalid("gps_bad_system", "Tizim: smartgps yoki wialon")
    server, account = _server(server), (account or "").strip()
    if not account:
        raise invalid("gps_account_required", "SmartGPS akkaunt (login) nomini kiriting")
    exists = (await db.execute(select(GpsSource).where(GpsSource.server == server, GpsSource.account == account))).scalar_one_or_none()
    if exists:
        raise AppError(409, "gps_source_exists", "Bu server va akkaunt uchun ulanish allaqachon bor")
    src = GpsSource(system=system, server=server, account=account[:100], district_id=await _district(db, district_id),
                    unit_group=(unit_group or "").strip()[:150] or None, token_status="none", is_active=True)
    db.add(src)
    await db.flush()
    situation.activity(db, "act_gps_connect", f"GPS ulanishi qo'shildi: {server} ({account})", params={"server": server},
                       actor_id=actor.id, district_id=src.district_id)
    await db.commit()
    return src


async def update(db: AsyncSession, source_id: int, data: dict) -> GpsSource:
    src = await _get(db, source_id)
    if "district_id" in data:
        src.district_id = await _district(db, data["district_id"])
    if "unit_group" in data:
        src.unit_group = (data["unit_group"] or "").strip()[:150] or None
    if "account" in data and data["account"] and data["account"].strip() != src.account:
        src.account = data["account"].strip()[:100]
        if src.token_enc:
            src.token_status = "pending"  # token egasi qayta tekshiriladi
        if src.backup_token_enc and not src.backup_account:
            src.backup_token_status = "pending"
    if "backup_account" in data:
        acc = (data["backup_account"] or "").strip()[:100] or None
        if acc != src.backup_account:
            src.backup_account = acc
            if src.backup_token_enc:
                src.backup_token_status = "pending"
    if "is_active" in data and data["is_active"] is not None:
        src.is_active = bool(data["is_active"])
    if data.get("write_resource_id") is not None:  # yozish tokeni ko'radigan resurslardan biri
        rid = int(data["write_resource_id"])
        found = next((r for r in objects.settings_of(src).get("write_resources") or [] if int(r.get("id") or 0) == rid), None)
        if found is None:
            raise invalid("gps_bad_resource", "Resurs yozish tokeni ko'radigan ro'yxatda yo'q")
        src.write_resource_id, src.write_resource_name = rid, str(found.get("name") or rid)[:150]
    if data.get("write_groups_refresh"):
        sett = objects.settings_of(src)
        sett["write_groups_requested"] = True
        src.settings = json.dumps(sett, ensure_ascii=False)
    if "default_group_id" in data or "type_groups" in data:  # faqat resursdagi mavjud guruhlar
        sett = objects.settings_of(src)
        known = {int(g["id"]) for g in sett.get("write_groups") or []} if sett.get("write_groups_rid") == src.write_resource_id else set()
        before = (sett.get("default_group_id"), sett.get("type_groups") or {})
        if "default_group_id" in data:
            g = data["default_group_id"]
            if g is not None and int(g) not in known:
                raise invalid("gps_bad_group", "Guruh resursdagi guruhlar ro'yxatida yo'q")
            sett["default_group_id"] = int(g) if g is not None else None
        if "type_groups" in data:
            tg = {str(int(k)): int(v) for k, v in (data["type_groups"] or {}).items() if v}
            if set(tg.values()) - known:
                raise invalid("gps_bad_group", "Guruh resursdagi guruhlar ro'yxatida yo'q")
            sett["type_groups"] = tg
        src.settings = json.dumps(sett, ensure_ascii=False)
        if (sett.get("default_group_id"), sett.get("type_groups") or {}) != before:
            await _requeue_zones(db, src)
    if "zone_groups" in data and data["zone_groups"] is not None:
        from app.models import GeozoneWrite
        from app.services.gps.zone_writes import ZONE_TYPES
        sett = objects.settings_of(src)
        known = {int(g["id"]) for g in sett.get("write_groups") or []} if sett.get("write_groups_rid") == src.write_resource_id else set()
        zg = {k: int(v) for k, v in data["zone_groups"].items() if v}
        if set(zg) - set(ZONE_TYPES) or set(zg.values()) - known:
            raise invalid("gps_bad_group", "Guruh resursdagi guruhlar ro'yxatida yo'q")
        sett["zone_groups"] = zg
        src.settings = json.dumps(sett, ensure_ascii=False)
        for w in (await db.execute(select(GeozoneWrite).join(Geozone, Geozone.id == GeozoneWrite.geozone_id).where(
                Geozone.source_id == src.id, GeozoneWrite.state == "pending"))).scalars():
            w.next_try_at = None  # guruh kutayotganlar darhol yozilsin
    if data.get("poligon") is not None:  # PR-G2: tuman poligon(lar)i — shu ulanishning poligon/doira geozonalari
        ids = sorted(set(data["poligon"]))
        ok = set((await db.execute(select(Geozone.id).where(Geozone.id.in_(ids or [-1]), Geozone.source_id == src.id,
                                                           Geozone.kind.in_(["polygon", "circle"])))).scalars())
        if set(ids) - ok:
            raise invalid("gps_bad_poligon", "Poligon — shu ulanishning poligon yoki doira geozonasi bo'lishi kerak")
        sett = objects.settings_of(src)
        sett["poligon"] = ids
        src.settings = json.dumps(sett, ensure_ascii=False)
    if data.get("report_templates") is not None:  # G3: xodimlar «Hisobotlar»da bajara oladigan shablonlar
        sett = objects.settings_of(src)
        names = list(dict.fromkeys(n.strip() for n in data["report_templates"] if n.strip()))
        known = set(sett.get("seen_templates") or []) | set(sett.get("report_templates") or [])
        if set(names) - known:
            raise invalid("gps_bad_template", "Shablon SmartGPS'dagi ro'yxatda yo'q")
        sett["report_templates"] = names
        src.settings = json.dumps(sett, ensure_ascii=False)
    if data.get("templates") is not None:  # shablon o'zgarsa — worker darhol qayta o'qiydi
        sett = objects.settings_of(src)
        cur = dict(sett.get("templates") or {})
        for k, v in data["templates"].items():
            if k not in objects.TEMPLATE_KEYS:
                raise invalid("gps_bad_template", "Shablon turi: mahalla, msp, kon, texnika yoki tezlik")
            v = (v or "").strip()[:200]
            if v:
                cur[k] = v
            else:
                cur.pop(k, None)
        if cur != (sett.get("templates") or {}):
            sett["templates"] = cur
            src.settings = json.dumps(sett, ensure_ascii=False)
            if tokens.has_any(src):
                src.sync_requested_at = utcnow()
    await db.commit()
    return src


def poligon_of(src: GpsSource) -> list[int]:
    """Admin tanlagan poligon geozonalari (CRM geozona id'lari)."""
    v = objects.settings_of(src).get("poligon") or []
    return [int(x) for x in v if isinstance(x, int)]


async def area_zones(db: AsyncSession, source_id: int) -> list[dict]:
    """Poligon tanlash uchun: ulanishning faol poligon va doira geozonalari (nomi bo'yicha)."""
    await _get(db, source_id)
    rows = (await db.execute(select(Geozone).where(Geozone.source_id == source_id, Geozone.is_active.is_(True),
                                                   Geozone.kind.in_(["polygon", "circle"])).order_by(Geozone.name))).scalars()
    return [{"id": z.id, "name": z.name, "kind": z.kind} for z in rows]


def connect_url(src: GpsSource, redirect: str, request_host: str | None) -> str:
    """SmartGPS login sahifasi havolasi. redirect — shu admin sahifasining o'zi bo'lishi kerak (boshqa saytga token ketmasin)."""
    u = urlparse(redirect or "")
    local = u.hostname in ("localhost", "127.0.0.1")
    if u.scheme not in ("https", "http") or (u.scheme == "http" and not local) or not u.netloc:
        raise invalid("gps_bad_redirect", "Qaytish manzili noto'g'ri")
    if request_host and u.netloc.lower() != request_host.lower():
        raise invalid("gps_bad_redirect", "Qaytish manzili shu sayt bo'lishi kerak")
    path = u.path.rstrip("/")
    if not any(path.endswith(f"/gps-callback/{src.id}{x}") for x in ("", "/backup", "/write")):
        raise invalid("gps_bad_redirect", "Qaytish manzili noto'g'ri")
    if path.endswith("/write"):  # yozish tokeni: o'qish + oddiy ma'lumotni o'zgartirish (faqat geozonalar — app/gps/writer.py)
        return login_url(src.server, redirect, access=WRITE_ACCESS)
    return login_url(src.server, redirect)


def _slot(slot: str) -> str:
    if slot not in (*tokens.SLOTS, "write"):
        raise invalid("gps_bad_slot", "Token turi: main, backup yoki write")
    return slot


async def set_token(db: AsyncSession, actor: User, source_id: int, token: str, slot: str = "main") -> GpsSource:
    """Tokenni shifrlab saqlaydi (parol emas — SmartGPS «Ulash» sahifasi bergan faqat o'qish tokeni). Tekshiruv — worker'da."""
    src = await _get(db, source_id)
    slot, token = _slot(slot), (token or "").strip()
    if not valid_token(token):
        raise invalid("gps_bad_token", "Token noto'g'ri ko'rinishda")
    if not secretbox.available():
        raise AppError(503, "gps_encryption_off", "GPS_ENC_KEY sozlanmagan — token saqlanmaydi")
    tokens.set_slot(src, slot, token_enc=secretbox.encrypt(token), status_="pending", user=None, set_at=utcnow())
    if slot == "write":
        sett = objects.settings_of(src)
        sett.pop("write_error", None)
        src.settings = json.dumps(sett, ensure_ascii=False)
    elif slot == "main" or tokens.status(src, "main") != "ok":
        src.sync_requested_at = utcnow()
    if slot != "write":
        src.last_error = None
    label = {"backup": "zaxira tokeni", "write": "yozish tokeni"}.get(slot, "tokeni")
    situation.activity(db, "act_gps_connect", f"GPS {label} yangilandi: {src.server} ({tokens.account(src, slot)})",
                       params={"server": src.server, "slot": slot}, actor_id=actor.id, district_id=src.district_id)
    await db.commit()
    return src


async def clear_token(db: AsyncSession, actor: User, source_id: int, slot: str = "main") -> GpsSource:
    src = await _get(db, source_id)
    slot = _slot(slot)
    tokens.set_slot(src, slot, token_enc=None, status_="none", user=None)
    if slot != "write":
        tokens.pick_active(src)
        if not tokens.has_any(src):
            src.sync_requested_at = None
        src.alert_state = tokens.state(src)  # admin o'zi o'chirdi — ogohlantirish emas
    label = {"backup": "zaxira tokeni", "write": "yozish tokeni"}.get(slot, "tokeni")
    situation.activity(db, "act_gps_connect", f"GPS {label} o'chirildi: {src.server} ({tokens.account(src, slot)})",
                       params={"server": src.server, "slot": slot}, actor_id=actor.id, district_id=src.district_id)
    await db.commit()
    return src


async def delete(db: AsyncSession, actor: User, source_id: int) -> None:
    """Noto'g'ri kiritilgan ulanishni o'chirish (2026-12-19): tokeni yo'q va unga hech narsa bog'lanmagan bo'lsa (geozona, guruh,
    obyekt, mashina bog'lanishi, arxiv ...). Sinxron jurnali birga o'chadi. Aks holda — 409 source_has_token / source_in_use."""
    from sqlalchemy import delete as sa_delete
    from app.db.base import Base
    src = await _get(db, source_id)
    if tokens.has_any(src) or tokens.enc(src, "write"):
        raise AppError(409, "source_has_token", "Avval asosiy, zaxira va yozish tokenini uzing")
    used = []
    for t in Base.metadata.sorted_tables:
        for fk in t.foreign_keys:
            if fk.column.table.name == "gps_sources" and t.name != "gps_sync_log":
                if (await db.execute(select(fk.parent).where(fk.parent == source_id).limit(1))).first():
                    used.append(t.name)
    if used:
        raise AppError(409, "source_in_use", "Ulanishga ma'lumot bog'langan: " + ", ".join(sorted(set(used))), {"tables": sorted(set(used))})
    await db.execute(sa_delete(GpsSyncLog).where(GpsSyncLog.source_id == source_id))
    situation.activity(db, "act_gps_connect", f"GPS ulanishi o'chirildi: {src.server} ({src.account})", params={"server": src.server},
                       actor_id=actor.id, district_id=src.district_id)
    await db.delete(src)
    await db.commit()


async def request_write_test(db: AsyncSession, actor: User, source_id: int) -> GpsSource:
    """«Sinov yozuvi»: worker tanlangan resursda sinov geozonasini yaratib darhol o'chiradi (huquq yetarlimi — tekshiruv)."""
    src = await _get(db, source_id)
    if tokens.status(src, "write") != "ok":
        raise invalid("gps_write_not_ready", "Yozish tokeni ulanmagan yoki tekshirilmagan")
    if not src.write_resource_id:
        raise invalid("gps_write_no_resource", "Avval resursni tanlang")
    sett = objects.settings_of(src)
    sett["write_test_requested"] = utcnow().isoformat(timespec="seconds")
    src.settings = json.dumps(sett, ensure_ascii=False)
    situation.activity(db, "act_gps_connect", f"SmartGPS sinov yozuvi so'raldi: {src.server} ({src.account})", params={"server": src.server},
                       actor_id=actor.id, district_id=src.district_id)
    await db.commit()
    return src


async def request_sync(db: AsyncSession, source_id: int) -> GpsSource:
    src = await _get(db, source_id)
    if not tokens.has_any(src):
        raise invalid("gps_not_connected", "Avval SmartGPS'ga ulang")
    src.sync_requested_at = utcnow()
    await db.commit()
    return src


async def logs(db: AsyncSession, source_id: int, limit: int = 20) -> list[dict]:
    await _get(db, source_id)
    rows = (await db.execute(select(GpsSyncLog).where(GpsSyncLog.source_id == source_id).order_by(GpsSyncLog.id.desc()).limit(limit))).scalars()
    return [{"id": r.id, "started_at": _iso(r.started_at), "finished_at": _iso(r.finished_at), "ok": r.ok,
             "stats": json.loads(r.stats) if r.stats else None, "error": r.error} for r in rows]
