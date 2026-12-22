"""Ommaviy o'chirishdan himoya (G1a, qaror 2026-12-22).

Xodim tumanning SmartGPS akkauntidagi geozonalarni ommaviy o'chirsa, kunlik sinxron ularni CRM'da ham darhol faolsizlantirardi —
qamrov 0%, tashriflar to'xtaydi, soxta ogohlantirishlar. Endi sinxronda bitta ulanishdan birdaniga yo'qolganlar soni
THRESH_N dan ko'p yoki (kamida PCT_MIN_N ta bo'lib) faol geozonalarning THRESH_PCT qismidan ko'p bo'lsa, ular faolsizlantirilmaydi:
`geozones.gone_at` belgisi bilan faol qoladi (hisoblar eski geozonalar bilan davom etadi), admin Vaziyat paneliga `gps_zones_gone`,
adminlar va GPS rol rahbarlariga bildirishnoma. Admin › GPS ulanishlari: «Tasdiqlash» — faolsizlantiriladi (versiya yopiladi,
МСП / konteyner obyekti faolsizlanadi), «Saqlab turish» — CRM'da faol qoladi, qayta ogohlantirilmaydi. Geozona SmartGPS'ga
qaytsa (o'sha ID) belgi o'zi olinadi. Chegaradan kam (kundalik) o'chirishlar avvalgidek darhol o'tadi.
Holat: `gps_sources.settings.zones_gone` = {state: pending | kept, n, new, at, by}."""
import json

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid, not_found
from app.models import Geozone, GpsObject, GpsSource, User
from app.db.base import utcnow
from app.models.enums import Role, SituationLevel
from app.services import notifications, situation

THRESH_N = 20      # bundan ko'p geozona birdan yo'qolsa — himoya
THRESH_PCT = 0.10  # yoki faol geozonalarning shu qismidan ko'pi
PCT_MIN_N = 5      # foiz qoidasi kichik ulanishlarda bitta-ikkita o'chirishga ishlamasligi uchun


def _settings(src: GpsSource) -> dict:
    try:
        v = json.loads(src.settings or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def plan(active: dict, fetched: set) -> tuple[set, int, bool]:
    """active: {kalit: Geozone} — shu manbaning faol geozonalari; fetched: SmartGPS'dan kelgan kalitlar.
    Qaytaradi: (faol qoldiriladigan kalitlar, yangi yo'qolganlar soni, himoya ishladimi). Avval ushlab turilganlar doim ushlanadi."""
    lost = {k for k in active if k not in fetched}
    held = {k for k in lost if active[k].gone_at is not None}
    new = len(lost - held)
    trig = new > THRESH_N or (new >= PCT_MIN_N and new > THRESH_PCT * len(active))
    return (lost if trig else held), new, trig


async def _heads_and_admins(db: AsyncSession) -> list[int]:
    q = select(User.id).where(User.is_active.is_(True), (User.role == Role.admin) | ((User.role == Role.gps) & User.is_head.is_(True)))
    return list((await db.execute(q)).scalars())


async def after_sync(db: AsyncSession, src: GpsSource, hold: set, new_n: int, trig: bool, total: int) -> None:
    """Sinxrondan keyin holatni yozadi; himoya yangi ishlagan bo'lsa — Vaziyat + bildirishnoma."""
    st = _settings(src)
    cur = st.get("zones_gone") or {}
    if not hold:
        if "zones_gone" not in st:
            return
        st.pop("zones_gone")
    elif trig:
        st["zones_gone"] = {"state": "pending", "n": len(hold), "new": new_n, "at": utcnow().isoformat(timespec="seconds")}
        from app.models import District
        d = await db.get(District, src.district_id) if src.district_id else None
        params = {"server": src.server, "district": d.name if d else "", "n": len(hold), "total": total}
        msg = (f"SmartGPS'da {len(hold)} ta geozona birdan yo'qoldi ({params['district']}, {src.server}; jami {total}) — "
               f"CRM'da saqlab turilibdi, admin tasdiqlasin yoki saqlab qolsin")
        situation.add(db, SituationLevel.warning, "gps_zones_gone", msg, params=params, district_id=src.district_id, ref=("gps_source", src.id))
        for uid in await _heads_and_admins(db):
            notifications.add(db, uid, "gps_zones_gone", msg, params=params)
    else:
        cur["n"] = len(hold)
        st["zones_gone"] = cur
    src.settings = json.dumps(st, ensure_ascii=False)


def status(src: GpsSource, held: int) -> dict | None:
    cur = _settings(src).get("zones_gone")
    if not held or not cur:
        return None
    return {"state": cur.get("state", "pending"), "n": held, "at": cur.get("at"), "by": cur.get("by")}


async def held_counts(db: AsyncSession) -> dict[int, int]:
    return dict((await db.execute(select(Geozone.source_id, func.count()).where(Geozone.is_active.is_(True), Geozone.gone_at.is_not(None))
                                  .group_by(Geozone.source_id))).all())


async def resolve(db: AsyncSession, actor: User, source_id: int, action: str) -> dict:
    """confirm — SmartGPS'da yo'qolganlar CRM'da ham faolsizlanadi; keep — faol qoladi, qayta ogohlantirilmaydi."""
    if action not in ("confirm", "keep"):
        raise invalid("zones_gone_action", "Amal noto'g'ri")
    src = await db.get(GpsSource, source_id)
    if src is None:
        raise not_found("GPS ulanishi")
    zones = list((await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.is_active.is_(True),
                                                         Geozone.gone_at.is_not(None)))).scalars())
    if not zones:
        raise invalid("zones_gone_none", "Saqlab turilgan geozona yo'q")
    st = _settings(src)
    params = {"server": src.server, "n": len(zones), "by": actor.full_name}
    if action == "confirm":
        from app.services.gps.importer import _versions
        ids = [g.id for g in zones]
        for g in zones:
            g.is_active, g.gone_at = False, None
        for o in (await db.execute(select(GpsObject).where(GpsObject.geozone_id.in_(ids), GpsObject.is_active.is_(True)))).scalars():
            o.is_active = False
        await db.flush()
        await _versions(db, zones, set(), False)
        st.pop("zones_gone", None)
        msg = f"SmartGPS'da yo'qolgan {len(zones)} ta geozona CRM'da ham faolsizlantirildi ({src.server}) — {actor.full_name}"
    else:
        st["zones_gone"] = {**(st.get("zones_gone") or {}), "state": "kept", "n": len(zones), "by": actor.full_name,
                            "kept_at": utcnow().isoformat(timespec="seconds")}
        msg = f"SmartGPS'da yo'qolgan {len(zones)} ta geozona CRM'da saqlab qolindi ({src.server}) — {actor.full_name}"
    src.settings = json.dumps(st, ensure_ascii=False)
    situation.activity(db, "act_gps_zones_gone", msg, params={**params, "what": f"zg_{action}"}, district_id=src.district_id,
                       actor_id=actor.id, ref=("gps_source", src.id))
    await situation.commit(db)
    return {"n": len(zones), "action": action}
