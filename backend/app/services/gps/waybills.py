"""W (2026-12-14): yo'l varaqasi (Путевой лист грузового автомобиля, namunaviy idoralararo shakl № 4-c).

Grafik saqlanganda (`schedule.save_day`) har ishlaydigan mashina uchun varaq: raqam — tumanda yil boshidan ketma-ket.
Varaq ma'lumoti (haydovchi, mahallalar, МСП / konteynerlar, poligon) o'zgarsa — eskisi «annulled», yangi raqam (4a);
grafikdan chiqqan mashina varag'i ham bekor. QR — ochiq tekshiruv havolasi (`/w/<token>`): faqat raqam, sana, mashina
raqami, tuman va holat (haydovchi ismi ko'rsatilmaydi, 3a)."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.db.base import utcnow
from app.models import District, Geozone, GpsObject, GpsSource, Mahalla, Provider, Region, User, Waybill
from app.gps import objects

CARGO = "Qattiq maishiy chiqindilar (QMCh)"


async def _context(db: AsyncSession, district_id: int) -> dict:
    d = await db.get(District, district_id)
    region = await db.get(Region, d.region_id) if d else None
    prov = (await db.execute(select(Provider).where(Provider.region_id == d.region_id))).scalar_one_or_none() if d else None
    pol_ids: list[int] = []
    for src in (await db.execute(select(GpsSource).where(GpsSource.district_id == district_id, GpsSource.is_active.is_(True)))).scalars():
        pol_ids += [int(x) for x in (objects.settings_of(src).get("poligon") or []) if isinstance(x, int)]
    pol = sorted({z.name for z in (await db.execute(select(Geozone).where(Geozone.id.in_(pol_ids or [-1])))).scalars()})
    return {"district": d.name if d else "", "region": region.name if region else "",
            "provider": (prov.full_name or prov.name) if prov else "", "poligon": pol}


def _hash(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


async def sync(db: AsyncSession, actor: User | None, district_id: int, day: date) -> dict:
    """Kun grafigi bo'yicha varaqlarni yangilaydi (commit chaqiruvchida). Qaytaradi: {created, kept, annulled}."""
    from app.services import schedule
    await db.flush()
    from sqlalchemy.orm import selectinload
    from app.models import Vehicle, WorkSchedule
    rows = [r for r in await schedule.day_rows(db, district_id, day) if r.hashar_id is None]
    # hashar: o'z texnikasi boshqa tumanda — varaq egasi tumanida («Hashar: X tuman»)
    rows += list((await db.execute(select(WorkSchedule).join(Vehicle, Vehicle.id == WorkSchedule.vehicle_id).where(
        WorkSchedule.day == day, WorkSchedule.hashar_id.is_not(None), Vehicle.district_id == district_id,
        WorkSchedule.district_id != district_id).options(selectinload(WorkSchedule.vehicle), selectinload(WorkSchedule.driver)))).scalars())
    ctx = await _context(db, district_id)
    hdist = dict((await db.execute(select(District.id, District.name).where(
        District.id.in_([r.district_id for r in rows if r.hashar_id] or [-1])))).all())
    mids = sorted({i for r in rows for i in r.mahalla_ids})
    mnames = {m.id: m.name for m in (await db.execute(select(Mahalla).where(
        (Mahalla.district_id == district_id) | Mahalla.id.in_(mids or [-1])))).scalars()}
    oids = sorted({i for r in rows for i in r.object_ids})
    objs = {o.id: o for o in (await db.execute(select(GpsObject).where(GpsObject.id.in_(oids or [-1])))).scalars()}
    old = {w.vehicle_id: w for w in (await db.execute(select(Waybill).where(
        Waybill.district_id == district_id, Waybill.day == day, Waybill.status == "active"))).scalars()}
    nxt = int((await db.execute(select(func.max(Waybill.number)).where(
        Waybill.district_id == district_id, Waybill.year == day.year))).scalar() or 0)
    now = utcnow()
    stats = {"created": 0, "kept": 0, "annulled": 0}
    seen = set()
    for r in rows:
        v = r.vehicle
        data = ctx | {"plate": v.plate, "model": v.model or "",
                      "driver": (r.driver.full_name if r.driver else None) or r.driver_text or "",
                      "service": r.service, "task": r.task or "", "note": r.mahallas or "",
                      "mahallas": [mnames[i] for i in r.mahalla_ids if i in mnames],
                      "msp": [objs[i].name for i in r.object_ids if i in objs and objs[i].kind == "msp"],
                      "kon": [objs[i].name for i in r.object_ids if i in objs and objs[i].kind == "kon"], "cargo": CARGO}
        if r.hashar_id:
            data["hashar"] = hdist.get(r.district_id, "")
        h = _hash(data)
        seen.add(v.id)
        w = old.get(v.id)
        if w is not None and w.data_hash == h:
            stats["kept"] += 1
            continue
        if w is not None:
            w.status, w.annulled_at = "annulled", now
            stats["annulled"] += 1
        nxt += 1
        db.add(Waybill(district_id=district_id, day=day, year=day.year, number=nxt, vehicle_id=v.id,
                       data=json.dumps(data, ensure_ascii=False), data_hash=h, token=secrets.token_urlsafe(16)[:22],
                       created_by_id=actor.id if actor else None, created_at=now))
        stats["created"] += 1
    for vid, w in old.items():
        if vid not in seen:
            w.status, w.annulled_at = "annulled", now
            stats["annulled"] += 1
    return stats


def qr_svg(text: str) -> str:
    from reportlab.graphics import renderSVG
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    w = QrCodeWidget(text, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(x1 - x0, y1 - y0)
    d.add(w)
    svg = renderSVG.drawToString(d)
    return svg[svg.index("<svg"):]


def out(w: Waybill, base: str) -> dict:
    url = f"{base.rstrip('/')}/w/{w.token}"
    return {"id": w.id, "number": w.number, "day": w.day, "vehicle_id": w.vehicle_id, "status": w.status, "url": url,
            "qr": qr_svg(url), **json.loads(w.data)}


async def list_day(db: AsyncSession, district_id: int, day: date, base: str) -> list[dict]:
    rows = (await db.execute(select(Waybill).where(Waybill.district_id == district_id, Waybill.day == day,
                                                   Waybill.status == "active").order_by(Waybill.number))).scalars()
    return [out(w, base) for w in rows]


async def verify(db: AsyncSession, token: str) -> dict:
    w = (await db.execute(select(Waybill).where(Waybill.token == token))).scalar_one_or_none()
    if w is None:
        raise not_found("waybill")
    data = json.loads(w.data)
    return {"number": w.number, "year": w.year, "day": w.day, "plate": data.get("plate"), "district": data.get("district"),
            "region": data.get("region"), "status": w.status,
            "annulled_at": w.annulled_at.isoformat(timespec="minutes") if w.annulled_at else None}
