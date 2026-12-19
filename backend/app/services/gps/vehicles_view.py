"""«Mening mashinalarim»: tuman mashinalari (SmartGPS «Мониторинг» ro'yxatidan sinxron, `services/gps/fleet.py`) — faqat o'qish.

Doira: GPS xodimi va manager — o'z tumanlari; GPS rol rahbari va admin — hammasi (viloyat → tuman filtri).
Holat: faolsiz (Monitoring ro'yxatidan chiqqan yoki admin o'chirgan) / GPS yo'q (o'rnatilmagan, `no_gps`) /
bog'lanmagan (GPS tizimida topilmadi) /
onlayn (oxirgi signal `alert_nogps_min` ichida) / signal yo'q."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, forbidden, invalid, not_found
from app.db.base import utcnow
from app.models import District, GpsSource, Region, User, Vehicle, VehicleFirm, VehicleLink, VehiclePassport, VehiclePosition, WorkSchedule
from app.models.enums import Role
from app.services import access, schedule
from app.services.gps import cov_settings
from app.services.gps import passport as pp
from app.services.gps.names import plate_key

ROLES = (Role.gps, Role.admin, Role.manager)
STATUSES = ("online", "nosignal", "nogps", "unlinked", "inactive")
PAGE = 10
SORTS = ("plate", "gps_name", "district", "status", "last_at", "in_schedule", "origin", "passport", "firm", "account")
NO_ACCOUNT = "-"  # account filtri: SmartGPS'ga bog'lanmagan mashinalar


def _iso(d: datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") if d else None


async def listing(db: AsyncSession, user: User, *, region_id: int | None = None, district_id: int | None = None,
                  q: str | None = None, status: str | None = None, page: int = 1, now: datetime | None = None, page_size: int = PAGE, firm: int | None = None, passport: str | None = None,
                  sort: str | None = None, desc: bool = False, active: bool | None = None, account: str | None = None,
                  with_ids: bool = False) -> dict:
    if user.role not in ROLES:
        raise forbidden("Mashinalar ro'yxati sizga ochiq emas")
    if district_id is not None:
        access.check_scope(user, district_id)
    scope = access.scope(user)
    now = now or utcnow()
    dists = {d.id: d for d in (await db.execute(select(District).where(District.is_active.is_(True)))).scalars()
             if scope is None or d.id in scope}
    regions = {r.id: r.name for r in (await db.execute(select(Region))).scalars()}
    vs = [v for v in (await db.execute(select(Vehicle).where(Vehicle.district_id.in_(list(dists) or [-1]))
                                       .order_by(Vehicle.plate))).scalars()]
    ids = [v.id for v in vs] or [-1]
    srcs = {s.id: s for s in (await db.execute(select(GpsSource))).scalars()}
    servers = {i: s.server for i, s in srcs.items()}
    vdist = {v.id: v.district_id for v in vs}

    def rank(lk: VehicleLink) -> tuple:  # o'z tumani ulanishi → boshqa tuman → tumansiz umumiy (feeds.links tartibi)
        did = srcs[lk.source_id].district_id if lk.source_id in srcs else None
        return (0 if did == vdist.get(lk.vehicle_id) else 1 if did else 2, lk.id)
    links: dict[int, VehicleLink] = {}
    for lk in sorted((await db.execute(select(VehicleLink).where(VehicleLink.vehicle_id.in_(ids), VehicleLink.has_gps.is_(True)))).scalars(),
                     key=rank):
        links.setdefault(lk.vehicle_id, lk)
    pos = {p.vehicle_id: p for p in (await db.execute(select(VehiclePosition).where(VehiclePosition.vehicle_id.in_(ids)))).scalars()}
    planned = set((await db.execute(select(WorkSchedule.vehicle_id).where(WorkSchedule.day == schedule.today(),
                                                                          WorkSchedule.vehicle_id.in_(ids)))).scalars())
    fresh = timedelta(minutes=int((await cov_settings.get(db))["alert_nogps_min"]))

    def state(v: Vehicle) -> str:
        if not v.is_active:
            return "inactive"
        if v.id not in links:
            return "nogps" if v.no_gps else "unlinked"
        p = pos.get(v.id)
        return "online" if p and now - p.at <= fresh else "nosignal"

    see = pp.sees_firm(user)
    if (firm is not None or account is not None or with_ids) and not see:
        raise forbidden("Firmalar GPS rol rahbari va adminga ochiq")
    firms = dict((await db.execute(select(VehicleFirm.id, VehicleFirm.name))).all()) if see else {}
    pas = {p.vehicle_id: p for p in (await db.execute(select(VehiclePassport).where(VehiclePassport.vehicle_id.in_(ids)))).scalars()}
    hidden = () if pp.sees_price(user) else ("price", "price_on")
    rows = []
    for v in vs:
        d = dists[v.district_id]
        lk, p = links.get(v.id), pos.get(v.id)
        rows.append({"id": v.id, "plate": v.plate, "model": v.model, "gps_name": v.gps_name or (lk.ext_name if lk else None),
                     "origin": v.origin, "no_gps": v.no_gps, "is_active": v.is_active, "district_id": d.id, "district": d.name,
                     "region_id": d.region_id, "region": regions.get(d.region_id), "server": servers.get(lk.source_id) if lk else None,
                     "last_at": _iso(p.at if p else None), "speed": p.speed if p else None, "in_schedule": v.id in planned,
                     "status": state(v), "passport": len(pp.FIELDS) - len(hidden) - sum(k not in hidden for k in pp.missing(pas.get(v.id))),
                     "passport_of": len(pp.FIELDS) - len(hidden)} | ({"firm_id": v.firm_id, "firm": firms.get(v.firm_id),
                                                                     "account": srcs[lk.source_id].account if lk and lk.source_id in srcs else None} if see else {}))
    sel = [r for r in rows if (region_id is None or r["region_id"] == region_id) and (district_id is None or r["district_id"] == district_id)]
    if q and q.strip():
        k, low = plate_key(q), q.strip().lower()
        sel = [r for r in sel if (k and k in plate_key(r["plate"])) or low in r["plate"].lower() or low in (r["gps_name"] or "").lower()]
    if active is not None:
        sel = [r for r in sel if r["is_active"] is active]
    acc_of = lambda r: r["account"] or NO_ACCOUNT  # noqa: E731
    firm_of = lambda r: r["firm_id"] or 0  # noqa: E731 — 0: firmasi belgilanmagan
    accounts: dict[str, int] = {}
    firm_counts: dict[str, int] = {}
    if see:  # har tanlov soni — qolgan filtrlar bilan: akkauntlar — firma tanlovi ichida, firmalar — akkaunt tanlovi ichida
        for r in sel:
            if firm is None or firm_of(r) == firm:
                accounts[acc_of(r)] = accounts.get(acc_of(r), 0) + 1
            if not account or acc_of(r) == account:
                firm_counts[str(firm_of(r))] = firm_counts.get(str(firm_of(r)), 0) + 1
    if account:
        sel = [r for r in sel if acc_of(r) == account]
    if firm is not None:
        sel = [r for r in sel if firm_of(r) == firm]
    if passport == "missing":
        sel = [r for r in sel if r["is_active"] and r["passport"] < r["passport_of"]]
    counts = {"all": len(sel), **{s: sum(1 for r in sel if r["status"] == s) for s in STATUSES}}
    if status in STATUSES:
        sel = [r for r in sel if r["status"] == status]
    if sort:
        if sort not in SORTS or (sort in ("firm", "account") and not see):
            raise invalid("bad_sort", "Tartib: " + ", ".join(SORTS))
        val = (lambda r: STATUSES.index(r["status"])) if sort == "status" else (lambda r: r[sort].lower() if isinstance(r[sort], str) else r[sort])
        sel = sorted((r for r in sel if r[sort] is not None), key=val, reverse=desc) + [r for r in sel if r[sort] is None]
    page = max(1, page)
    return {"items": sel[(page - 1) * page_size: page * page_size], "total": len(sel), "page": page, "page_size": page_size, "counts": counts,
            "regions": sorted(({"id": i, "name": regions.get(i)} for i in {d.region_id for d in dists.values()}), key=lambda x: x["name"] or ""),
            "districts": sorted(({"id": d.id, "name": d.name, "region_id": d.region_id} for d in dists.values()), key=lambda x: x["name"]),
            "nogps_min": int(fresh.total_seconds() // 60)} | ({"firm_counts": firm_counts, "accounts": [{"name": k, "n": n} for k, n in sorted(accounts.items(), key=lambda x: (x[0] == NO_ACCOUNT, x[0].lower()))]}
                if see else {}) | ({"ids": [r["id"] for r in sel]} if with_ids else {})


async def add_no_gps(db: AsyncSession, user: User, plate: str, district_id: int, model: str | None, commit: bool = True) -> dict:
    """GPS o'rnatilmagan mashina (agent `gps_siz`): GPS xodimi — o'z tumanida, admin — hammasi. Raqam ТЕХ СВОДКА bilan
    agent qoidasida moslanadi; SmartGPS'da obyekti paydo bo'lsa sinxron bog'laydi va belgini olib tashlaydi."""
    from app.models.enums import Role as R
    from app.services.admin_service import normalize_plate
    if user.role not in (R.gps, R.admin):
        raise forbidden("GPS'siz mashinani GPS xodimi yoki admin qo'shadi")
    access.check_scope(user, district_id)
    d = await db.get(District, district_id)
    if d is None or not d.is_active:
        raise invalid("district_inactive", "Tuman topilmadi yoki faol emas")
    p = normalize_plate(plate)
    if not plate_key(p) or len(p) < 4:
        raise invalid("bad_plate", "Davlat raqami noto'g'ri")
    k = plate_key(p)
    for v in (await db.execute(select(Vehicle))).scalars():
        if plate_key(v.plate) == k:
            raise conflict("plate_taken", "Bu davlat raqami allaqachon bor")
    v = Vehicle(plate=p, model=(model or "").strip()[:80] or None, district_id=district_id, origin="manual", no_gps=True, is_active=True)
    db.add(v)
    await db.flush()
    from app.services import situation
    situation.activity(db, "act_vehicle_no_gps", f"GPS'siz mashina qo'shildi: {p}", params={"plate": p}, district_id=district_id,
                       actor_id=user.id)
    if not commit:
        return {"id": v.id, "plate": v.plate}
    from app.services.gps import unmatched
    n = await unmatched.link(db, district_id, [v.id])  # ТЕХ СВОДКА'dagi bog'lanmagan qatorlar (o'tgan kunlar ham)
    await db.commit()
    return {"id": v.id, "plate": v.plate, "linked": n}


async def set_no_gps(db: AsyncSession, user: User, vehicle_id: int, no_gps: bool | None, is_active: bool | None) -> dict:
    """Qo'lda qo'shilgan mashina: «GPS o'rnatilmagan» belgisi va faolligi. SmartGPS'dan kelgani (origin=gps) — o'zgarmaydi."""
    from app.models.enums import Role as R
    if user.role not in (R.gps, R.admin):
        raise forbidden("Faqat GPS xodimi yoki admin")
    v = await db.get(Vehicle, vehicle_id)
    if v is None:
        raise not_found("vehicle")
    access.check_scope(user, v.district_id)
    if v.origin == "gps":
        raise invalid("vehicle_from_gps", "SmartGPS'dan kelgan mashina — ro'yxati SmartGPS «Мониторинг»da boshqariladi")
    if no_gps is not None:
        v.no_gps = no_gps
    if is_active is not None:
        v.is_active = is_active
    await db.commit()
    return {"id": v.id, "no_gps": v.no_gps, "is_active": v.is_active}
