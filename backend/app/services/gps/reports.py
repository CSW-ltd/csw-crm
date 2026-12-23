"""Hisobotlar (G3, 2026-12-23) — SmartGPS «Reports» o'rnida: SmartGPS shablonlari navbati (API SmartGPS'ga chiqmaydi —
`app/gps/reports.py` bajaradi). Shablonlarni admin har ulanishda belgilaydi (`settings.report_templates`, sukut — hech biri);
davr ≤31 kun, bir xodimda ochiq so'rov ≤3 ta, natija 30 kun. Bazadan hisoblanadigan hisobotlar — reports_own.py."""
import io
import json
import time

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, forbidden, invalid, not_found
from app.gps import objects
from app.gps.reports import unpack
from app.models import GpsReport, GpsSource, User, Vehicle, VehicleLink
from app.services import access
from app.services.gps import trails_cfg

MAX_DAYS, MAX_OPEN, RECENT = 31, 3, 30
OPEN = ("queued", "running")


async def _source(db: AsyncSession, district_id: int) -> GpsSource | None:
    """Tumanning tokenli faol ulanishi (feeds.own_source bilan bir xil tartib)."""
    from app.gps import feeds
    return await feeds.own_source(db, district_id)


def allowed(src: GpsSource | None) -> list[dict]:
    """[{name, group}] — admin belgilagan va SmartGPS'da (oxirgi sinxronda) bor shablonlar."""
    if src is None:
        return []
    st = objects.settings_of(src)
    kind = {t["n"]: bool(t.get("g")) for t in st.get("report_types") or []}
    return [{"name": n, "group": kind.get(n, False)} for n in st.get("report_templates") or [] if n in (st.get("seen_templates") or [])]


async def options(db: AsyncSession, user: User, district_id: int) -> dict:
    access.check_scope(user, district_id)
    src = await _source(db, district_id)
    vs = (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id, Vehicle.is_active.is_(True)).order_by(Vehicle.plate))).scalars()
    linked = set((await db.execute(select(VehicleLink.vehicle_id).where(VehicleLink.has_gps.is_(True)))).scalars())
    return {"connected": src is not None, "templates": allowed(src), "groups": objects.settings_of(src).get("unit_groups") or [] if src else [],
            "vehicles": [{"id": v.id, "plate": v.plate, "model": v.model, "gps": v.id in linked} for v in vs], "max_days": MAX_DAYS, "max_open": MAX_OPEN,
            "trails": district_id in await trails_cfg.districts(db)}


def _out(r: GpsReport, user: User, names: dict[int, str]) -> dict:
    return {"id": r.id, "district_id": r.district_id, "template": r.template, "title": r.title, "t_from": r.t_from, "t_to": r.t_to, "status": r.status,
            "done": r.done, "total": r.total, "rows": r.rows, "error": r.error, "by": names.get(r.requested_by_id),
            "mine": r.requested_by_id == user.id, "can_delete": _can_delete(user, r),
            "created_at": r.created_at.isoformat(timespec="seconds"), "finished_at": r.finished_at.isoformat(timespec="seconds") if r.finished_at else None}


def _can_delete(user: User, r: GpsReport) -> bool:
    return r.requested_by_id == user.id or access.scope(user) is None


async def recent(db: AsyncSession, user: User, district_id: int) -> dict:
    access.check_scope(user, district_id)
    from sqlalchemy.orm import defer
    rows = list((await db.execute(select(GpsReport).options(defer(GpsReport.data)).where(GpsReport.district_id == district_id)
                                  .order_by(GpsReport.id.desc()).limit(RECENT))).scalars())
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_({r.requested_by_id for r in rows} or {-1})))).all())
    return {"items": [_out(r, user, names) for r in rows]}


async def create(db: AsyncSession, user: User, *, district_id: int, template: str, vehicle_ids: list[int], group_id: int | None, t_from: int, t_to: int) -> dict:
    access.check_scope(user, district_id)
    src = await _source(db, district_id)
    if src is None:
        raise invalid("report_no_source", "Bu tumanda ishlaydigan GPS ulanishi yo'q")
    tpl = next((x for x in allowed(src) if x["name"] == template), None)
    if tpl is None:
        raise invalid("report_template", "Bu shablon ruxsat etilmagan")
    now = int(time.time())
    if t_to <= t_from or t_to - t_from > MAX_DAYS * 86400 or t_from > now + 86400:
        raise invalid("report_period", f"Davr noto'g'ri (ko'pi bilan {MAX_DAYS} kun)")
    if tpl["group"]:
        g = next((x for x in objects.settings_of(src).get("unit_groups") or [] if x["id"] == group_id), None)
        if g is None:
            raise invalid("report_target", "Mashinalar guruhini tanlang")
        target, title = {"group": g["id"]}, g["name"]
    else:
        ids = sorted(set(vehicle_ids))
        plates = dict((await db.execute(select(Vehicle.id, Vehicle.plate).where(Vehicle.id.in_(ids or [-1]), Vehicle.district_id == district_id))).all())
        if not ids or len(plates) != len(ids):
            raise invalid("report_target", "Shu tuman mashinalarini tanlang")
        target, title = {"vehicles": ids}, plates[ids[0]] if len(ids) == 1 else f"{plates[ids[0]]} +{len(ids) - 1}"
    n = (await db.execute(select(func.count()).select_from(GpsReport).where(GpsReport.requested_by_id == user.id, GpsReport.status.in_(OPEN)))).scalar_one()
    if n >= MAX_OPEN:
        raise conflict("report_busy", f"Bir vaqtda ko'pi bilan {MAX_OPEN} ta so'rov")
    r = GpsReport(district_id=district_id, template=template, target=json.dumps(target), title=title[:200], t_from=t_from, t_to=t_to, status="queued",
                  requested_by_id=user.id)
    db.add(r)
    await db.commit()
    return _out(r, user, {user.id: user.full_name})


async def _get(db: AsyncSession, user: User, report_id: int) -> GpsReport:
    r = await db.get(GpsReport, report_id)
    if r is None:
        raise not_found("Hisobot")
    access.check_scope(user, r.district_id)
    return r


async def result(db: AsyncSession, user: User, report_id: int) -> dict:
    r = await _get(db, user, report_id)
    names = dict((await db.execute(select(User.id, User.full_name).where(User.id == r.requested_by_id))).all())
    return _out(r, user, names) | {"result": unpack(r.data) if r.status == "done" and r.data else None}


async def remove(db: AsyncSession, user: User, report_id: int) -> None:
    """Navbatdagisi bekor qilinadi (worker keyingi qadamda to'xtaydi), tayyori ro'yxatdan o'chadi."""
    r = await _get(db, user, report_id)
    if not _can_delete(user, r):
        raise forbidden("Faqat o'z so'rovingizni o'chira olasiz")
    await db.delete(r)
    await db.commit()


def sheet_name(used: set[str], label: str, fallback: str) -> str:
    base = "".join(" " if ch in '[]:*?/\\' else ch for ch in label).strip().strip("'")[:28] or fallback
    name, i = base, 2
    while name.casefold() in used:
        name, i = f"{base[:25]} {i}", i + 1
    used.add(name.casefold())
    return name


def text(v):
    """Excel formula bo'lib ochilmasin (SmartGPS'dagi nomlar — tashqi ma'lumot)."""
    return f"'{v}" if isinstance(v, str) and v[:1] in "=+@" else v


async def export(db: AsyncSession, user: User, report_id: int) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    d = await result(db, user, report_id)
    if d["result"] is None:
        raise invalid("report_not_ready", "Hisobot hali tayyor emas")
    res, bold = d["result"], Font(bold=True)
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    many = any(r.get("v") for t in res["tables"] for r in t["rows"]) or any(s.get("v") for s in res["stats"])
    for i, t in enumerate(res["tables"], 1):
        ws = wb.create_sheet(sheet_name(used, t["label"], f"Jadval {i}"))
        ws.append((["Mashina"] if many else []) + [text(h) for h in t["header"]])
        deep = 0

        def put(rows, plate, lvl):
            nonlocal deep
            for r in rows:
                ws.append(([r.get("v") or plate] if many else []) + [text(x) for x in r["c"]])
                if lvl:
                    ws.row_dimensions[ws.max_row].outlineLevel = min(lvl, 7)
                    deep = max(deep, lvl)
                put(r.get("r") or [], r.get("v") or plate, lvl + 1)
        put(t["rows"], None, 0)
        ws.sheet_properties.outlinePr.summaryBelow = False
        for x in t["totals"]:
            ws.append(([x.get("v")] if many else []) + [text(c) for c in x["c"]])
            for c in ws[ws.max_row]:
                c.font = bold
        for c in ws[1]:
            c.font = bold
            ws.column_dimensions[c.column_letter].width = 22
        ws.freeze_panes = "A2"
    if res["stats"] or not wb.sheetnames:
        ws = wb.create_sheet(sheet_name(used, "Umumiy", "Umumiy"))
        for s in res["stats"]:
            ws.append(([s.get("v")] if many else []) + [text(s["k"]), text(s["x"])])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), f"hisobot-{report_id}.xlsx"
