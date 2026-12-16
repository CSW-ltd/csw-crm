"""Admin › GPS geozonalar › «Arxiv»: sozlama, tumanlar bo'yicha holat, geozona o'zgarishlari. Xodimlarga ko'rinmaydi."""
import json

from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.errors import invalid
from app.db.base import utcnow
from app.models import District, Geozone, GeozoneVersion, GpsArchiveDay, GpsArchiveRef, GpsSource
from app.services.gps import archive_cfg

CHANGES = 200


async def overview(db: AsyncSession) -> dict:
    cfg, state = await archive_cfg.get(db), await archive_cfg.state(db)
    names = dict((await db.execute(select(District.id, District.name))).all())
    srcs = list((await db.execute(select(GpsSource).where(GpsSource.district_id.is_not(None)).order_by(GpsSource.id))).scalars())
    cnt = lambda s: func.sum(case((GpsArchiveDay.status == s, 1), else_=0))  # noqa: E731
    agg = {r[0]: r[1:] for r in (await db.execute(select(
        GpsArchiveDay.source_id, func.min(GpsArchiveDay.day), func.max(GpsArchiveDay.day), cnt("ok"), cnt("empty"), cnt("error"),
        func.sum(GpsArchiveDay.messages), func.sum(GpsArchiveDay.bytes), func.max(GpsArchiveDay.updated_at)).group_by(GpsArchiveDay.source_id))).all()}
    errs: dict[int, str] = {}
    for sid, e in (await db.execute(select(GpsArchiveDay.source_id, GpsArchiveDay.error).where(GpsArchiveDay.status == "error")
                                    .order_by(GpsArchiveDay.updated_at))).all():
        errs[sid] = e
    last_ref = select(func.max(GpsArchiveRef.id)).group_by(GpsArchiveRef.source_id)
    refs = {r.source_id: r for r in (await db.execute(select(GpsArchiveRef).where(GpsArchiveRef.id.in_(last_ref)))).scalars()}
    oldest = state.get("oldest") or {}
    rows = []
    for s in srcs:
        if not s.is_active and s.id not in agg:
            continue
        a = agg.get(s.id) or (None, None, 0, 0, 0, 0, 0, None)
        ref = refs.get(s.id)
        rows.append({"source_id": s.id, "district_id": s.district_id, "district": names.get(s.district_id), "on": s.district_id in cfg["districts"],
                     "from": a[0], "to": a[1], "ok": int(a[2] or 0), "empty": int(a[3] or 0), "error": int(a[4] or 0), "messages": int(a[5] or 0),
                     "bytes": int(a[6] or 0), "updated_at": a[7], "last_error": errs.get(s.id), "oldest": oldest.get(str(s.id)),
                     "depth_known": str(s.id) in oldest, "ref_day": ref.day if ref else None, "ref": json.loads(ref.stats or "{}") if ref else None})
    halted = state.get("halted_until")
    return {"settings": cfg, "max_back": archive_cfg.MAX_BACK, "rows": rows,
            "halted_until": halted if halted and halted > utcnow().isoformat() else None, "halt_error": state.get("halt_error")}


async def save(db: AsyncSession, data: dict) -> dict:
    if "districts" in data:
        known = set((await db.execute(select(GpsSource.district_id).where(GpsSource.district_id.is_not(None)))).scalars())
        if not set(data["districts"]) <= known:
            raise invalid("gps_bad_settings", "Bu tumanda GPS ulanishi yo'q")
    await archive_cfg.put(db, data)
    await archive_cfg.put_state(db, halted_until=None, halt_error=None)  # admin saqladi — kutmasdan davom etadi
    await db.commit()
    return await overview(db)


async def retry(db: AsyncSession) -> int:
    """Xato kunlar yana boshidan urinib ko'riladi."""
    r = await db.execute(update(GpsArchiveDay).where(GpsArchiveDay.status == "error").values(tries=0))
    await archive_cfg.put_state(db, halted_until=None, halt_error=None)
    await db.commit()
    return r.rowcount or 0


async def zone_changes(db: AsyncSession, district_id: int | None = None) -> list[dict]:
    """Geozona o'zgarishlari: qo'shildi / o'zgardi / yo'qoldi — yangisi yuqorida. Versiyalash yoqilganda bor bo'lganlari («base») ko'rsatilmaydi."""
    later = aliased(GeozoneVersion)
    base = (select(GeozoneVersion, District.name).join(Geozone, Geozone.id == GeozoneVersion.geozone_id)
            .join(GpsSource, GpsSource.id == Geozone.source_id).outerjoin(District, District.id == GpsSource.district_id))
    if district_id is not None:
        base = base.where(GpsSource.district_id == district_id)
    out = []
    for v, dist in (await db.execute(base.where(GeozoneVersion.reason != "base").order_by(GeozoneVersion.valid_from.desc()).limit(CHANGES))).all():
        out.append({"id": v.id, "geozone_id": v.geozone_id, "name": v.name, "kind": v.kind, "district": dist, "at": v.valid_from, "action": v.reason})
    gone = base.where(GeozoneVersion.valid_to.is_not(None), ~select(later.id).where(
        later.geozone_id == GeozoneVersion.geozone_id, later.valid_from == GeozoneVersion.valid_to).exists())
    for v, dist in (await db.execute(gone.order_by(GeozoneVersion.valid_to.desc()).limit(CHANGES))).all():
        out.append({"id": -v.id, "geozone_id": v.geozone_id, "name": v.name, "kind": v.kind, "district": dist, "at": v.valid_to, "action": "gone"})
    return sorted(out, key=lambda x: x["at"], reverse=True)[:CHANGES]
