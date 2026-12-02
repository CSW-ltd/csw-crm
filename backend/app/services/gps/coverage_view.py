"""MFY qamrovi va МСП/konteyner holati — o'qish (GPS PR-E). Natijani gps-worker yozadi (app/gps/coverage.py); bu yerda faqat
bazadan o'qiladi va agentning «Соатлик» qoidalari bo'yicha foizlar hisoblanadi:
- hafta (Du–Ya) ichida mahallaga qayta chiqilsa — oldingi kunlar yakunidan davom etadi (o'tilgan tayoqchalar birlashadi);
- nazorat soati qiymati = hafta boshidan shu soatgacha o'tilgan tayoqchalar / mahalla tayoqchalari; soat hali kelmagan yoki
  hisoblanmagan bo'lsa — bo'sh; oldingi soatdan o'zgarmagan bo'lsa — «same» (sahifada qizil bo'sh katak);
- «Kechagi yakun» — hafta boshidan kechagacha (dushanba — 0)."""
import io
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.db.base import utcnow
from app.models import (CoverageDay, CoverageVehicle, Geozone, GpsObject, Mahalla, MahallaGeozone, ObjectVisit, Vehicle,
                        WorkSchedule)
from app.services.gps import cov_settings

TZ = timezone(timedelta(hours=5))
HAFTA = ["Душ", "Сеш", "Чор", "Пай", "Жум", "Шан", "Якш"]


def _ts(d: date, hm: str) -> int:
    h, m = cov_settings.hm(hm)
    return int(datetime(d.year, d.month, d.day, h, m, tzinfo=TZ).timestamp())


def _epoch(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp())


def _local(t: int | None) -> str | None:
    return datetime.fromtimestamp(t, TZ).strftime("%H:%M") if t else None


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


async def _sticks(db: AsyncSession, district_id: int) -> dict[int, set[int]]:
    q = (select(MahallaGeozone.mahalla_id, Geozone.id).join(Geozone, Geozone.id == MahallaGeozone.geozone_id)
         .join(Mahalla, Mahalla.id == MahallaGeozone.mahalla_id)
         .where(Mahalla.district_id == district_id, MahallaGeozone.role == "stick", Geozone.kind == "line",
                Geozone.is_active.is_(True)))
    out: dict[int, set[int]] = {}
    for mid, gid in (await db.execute(q)).all():
        out.setdefault(mid, set()).add(gid)
    return out


def _ok(row: CoverageDay | None) -> dict[int, int]:
    if row is None:
        return {}
    return {int(k): int(v) for k, v in (json.loads(row.sticks).get("ok") or {}).items()}


async def _week(db: AsyncSession, district_id: int, day: date) -> dict[int, set[int]]:
    """Hafta boshidan kechagacha o'tilgan tayoqchalar: {mahalla_id: {geozona_id}}."""
    out: dict[int, set[int]] = {}
    for r in (await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id,
                                                         CoverageDay.day >= week_start(day), CoverageDay.day < day))).scalars():
        out.setdefault(r.mahalla_id, set()).update(_ok(r))
    return out


async def hourly(db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict:
    now = now or utcnow()
    now_ts = _epoch(now)
    st = await cov_settings.get(db)
    cps = st["checkpoints"]
    rows = list((await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == district_id, WorkSchedule.day == day)
                                  .order_by(WorkSchedule.id))).scalars())
    plates = {v.id: v.plate for v in (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id))).scalars()}
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    sticks = await _sticks(db, district_id)
    cov = {r.mahalla_id: r for r in (await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id,
                                                                                CoverageDay.day == day))).scalars()}
    veh = {r.vehicle_id: r for r in (await db.execute(select(CoverageVehicle).where(CoverageVehicle.district_id == district_id,
                                                                                    CoverageVehicle.day == day))).scalars()}
    week = await _week(db, district_id, day)
    order: list[int] = []
    by_m: dict[int, list[int]] = {}
    for r in rows:
        if r.service != "individual":
            continue
        for mid in r.mahalla_ids:
            if mid not in by_m:
                by_m[mid] = []
                order.append(mid)
            if r.vehicle_id not in by_m[mid]:
                by_m[mid].append(r.vehicle_id)
    groups, sum_cov, sum_tot, full = [], 0, 0, 0
    sum_cp = [[0, 0] for _ in cps]
    for mid in order:
        jami = sticks.get(mid, set())
        row = cov.get(mid)
        prev = week.get(mid, set()) & jami
        ok = _ok(row)
        g = {"mahalla_id": mid, "name": names.get(mid, f"#{mid}"), "total": len(jami), "computed": row is not None,
             "has_gps": bool(row and row.has_gps), "yesterday": None, "checkpoints": [None] * len(cps), "day": None,
             "vehicles": []}
        if row is not None and jami:
            calc_ts = _epoch(row.computed_at)
            last = len(prev)
            for i, cp in enumerate(cps):
                lim = _ts(day, cp)
                if lim > calc_ts or lim > now_ts:
                    continue
                x = len((prev | {k for k, t in ok.items() if t <= lim}) & jami)
                g["checkpoints"][i] = {"pct": round(100 * x / len(jami), 1), "same": x == last}
                sum_cp[i][0] += x
                sum_cp[i][1] += len(jami)
                last = x
            end = len((prev | set(ok)) & jami)
            g["day"], g["yesterday"] = round(100 * end / len(jami), 1), round(100 * len(prev) / len(jami), 1)
            sum_cov, sum_tot = sum_cov + end, sum_tot + len(jami)
            full += end == len(jami)
        for vid in by_m[mid]:
            v = veh.get(vid)
            fi = json.loads(v.first_in) if v else {}
            ins = json.loads(v.inside_s) if v else {}
            g["vehicles"].append({"vehicle_id": vid, "plate": plates.get(vid, f"#{vid}"), "has_gps": bool(v and v.has_gps),
                                  "first_in": _local(fi.get(str(mid))), "inside_s": ins.get(str(mid)),
                                  "outside_s": v.outside_s if v else None})
        groups.append(g)
    no_gps = sorted({x["plate"] for g in groups for x in g["vehicles"] if not x["has_gps"]})
    computed = max((r.computed_at for r in cov.values()), default=None)
    return {"day": day, "district_id": district_id, "checkpoints": cps, "workday": st["workday"], "vmax": st["vmax"],
            "computed_at": computed.isoformat(timespec="seconds") if computed else None,
            "final": bool(cov) and all(r.final for r in cov.values()), "groups": groups,
            "kpi": {"assigned": len(order), "mahallas": len([m for m in names if m in sticks]),
                    "unassigned": len([m for m in sticks if m in names and m not in by_m]),
                    "pct": round(100 * sum_cov / sum_tot, 1) if sum_tot else None, "full": full, "no_gps": no_gps,
                    "checkpoints": [round(100 * a / b, 1) if b else None for a, b in sum_cp]}}


async def mahalla_detail(db: AsyncSession, district_id: int, mahalla_id: int, day: date) -> dict:
    m = await db.get(Mahalla, mahalla_id)
    if not m or m.district_id != district_id:
        raise not_found("mahalla")
    q = (select(MahallaGeozone.role, Geozone).join(Geozone, Geozone.id == MahallaGeozone.geozone_id)
         .where(MahallaGeozone.mahalla_id == mahalla_id, Geozone.is_active.is_(True)))
    lines, boundary = [], None
    for role, z in (await db.execute(q)).all():
        if role == "stick" and z.kind == "line":
            lines.append(z)
        elif role == "boundary" and z.kind == "polygon":
            boundary = json.loads(z.coords)
    lines.sort(key=lambda z: z.id)
    jami = {z.id for z in lines}
    row = (await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id, CoverageDay.day == day,
                                                      CoverageDay.mahalla_id == mahalla_id))).scalar_one_or_none()
    data = json.loads(row.sticks) if row else {}
    ok, tez, near = _ok(row), data.get("tez") or {}, data.get("near") or {}
    prev = (await _week(db, district_id, day)).get(mahalla_id, set())
    out_sticks = []
    for z in lines:
        s = ("ok" if z.id in ok else "prev" if z.id in prev else "tez" if str(z.id) in tez else "yoq")
        out_sticks.append({"id": z.id, "name": z.name, "coords": json.loads(z.coords), "width_m": z.width_m, "status": s,
                           "at": _local(ok.get(z.id)), "speed": tez.get(str(z.id)), "near_m": near.get(str(z.id))})
    hist = []
    rows7 = {r.day: r for r in (await db.execute(select(CoverageDay).where(
        CoverageDay.mahalla_id == mahalla_id, CoverageDay.day >= day - timedelta(days=13), CoverageDay.day <= day))).scalars()}
    for i in range(6, -1, -1):
        d = day - timedelta(days=i)
        r = rows7.get(d)
        if r is None or not jami:
            hist.append({"day": d, "pct": None})
            continue
        before = set()
        for x in range((d - week_start(d)).days):
            before |= set(_ok(rows7.get(week_start(d) + timedelta(days=x))))
        hist.append({"day": d, "pct": round(100 * len((before | set(_ok(r))) & jami) / len(jami), 1)})
    plates = {}
    if row:
        ids = json.loads(row.vehicle_ids)
        plates = {v.id: v.plate for v in (await db.execute(select(Vehicle).where(Vehicle.id.in_(ids or [-1])))).scalars()}
    counts = {k: sum(1 for s in out_sticks if s["status"] == k) for k in ("ok", "prev", "tez", "yoq")}
    return {"mahalla_id": mahalla_id, "name": m.name, "day": day, "total": len(lines), "counts": counts,
            "pct": round(100 * (counts["ok"] + counts["prev"]) / len(lines), 1) if lines and row else None,
            "boundary": boundary, "sticks": out_sticks, "history": hist, "vehicles": list(plates.values()),
            "computed_at": row.computed_at.isoformat(timespec="seconds") if row else None}


async def objects_status(db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict:
    now = now or utcnow()
    st = await cov_settings.get(db)
    over = day < datetime.fromtimestamp(_epoch(now), TZ).date() or _epoch(now) > _ts(day, st["workday"].split("-")[1])
    objs = list((await db.execute(select(GpsObject).where(GpsObject.district_id == district_id, GpsObject.is_active.is_(True))
                                  .order_by(GpsObject.kind.desc(), GpsObject.group_name, GpsObject.name))).scalars())
    rows = list((await db.execute(select(WorkSchedule).where(WorkSchedule.district_id == district_id,
                                                             WorkSchedule.day == day))).scalars())
    plates = {v.id: v.plate for v in (await db.execute(select(Vehicle).where(Vehicle.district_id == district_id))).scalars()}
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    who: dict[int, list[int]] = {}
    for r in rows:
        for oid in r.object_ids:
            who.setdefault(oid, []).append(r.vehicle_id)
    visits = {v.object_id: v for v in (await db.execute(select(ObjectVisit).where(ObjectVisit.district_id == district_id,
                                                                                  ObjectVisit.day == day))).scalars()}
    items, groups = [], {}
    for o in objs:
        v = visits.get(o.id)
        status = ("none" if o.id not in who else "ok" if v and v.ok else "short" if v else "miss" if over else "wait")
        items.append({"id": o.id, "kind": o.kind, "name": o.name, "group": o.group_name, "mahalla": names.get(o.mahalla_id),
                      "vehicles": [plates.get(x, f"#{x}") for x in who.get(o.id, [])], "status": status,
                      "entered": datetime.fromtimestamp(_epoch(v.entered_at), TZ).strftime("%H:%M") if v else None,
                      "stay_s": v.stay_s if v else None, "by": plates.get(v.vehicle_id) if v else None})
        g = groups.setdefault((o.kind, o.group_name), {"kind": o.kind, "group": o.group_name, "total": 0,
                                                       "ok": 0, "short": 0, "miss": 0, "wait": 0, "none": 0})
        g["total"] += 1
        g[status] += 1
    kpi = {k: {"total": sum(1 for i in items if i["kind"] == k), "ok": sum(1 for i in items if i["kind"] == k and i["status"] == "ok")}
           for k in ("msp", "kon")}
    kpi["miss"] = sum(1 for i in items if i["status"] == "miss")
    kpi["none"] = sum(1 for i in items if i["status"] == "none")
    return {"day": day, "district_id": district_id, "items": items, "groups": list(groups.values()), "kpi": kpi,
            "rule": {"vmax": st["obj_vmax"], "min_s": st["obj_min_s"]}}


def _hms(s: int | None) -> str:
    if s is None:
        return ""
    return f"{s // 3600}:{s % 3600 // 60:02d}"


async def export_month(db: AsyncSession, district_id: int, district_name: str, day: date, now: datetime | None = None) -> bytes:
    """«Соатлик» (agent formatida, kirill): oyning jadvali bor kunlari, eng yangisi tepada."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style="thin", color="999999")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr, red = PatternFill("solid", fgColor="DDEBF7"), PatternFill("solid", fgColor="FF4B4B")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    first = day.replace(day=1)
    days = sorted({d for (d,) in (await db.execute(select(WorkSchedule.day).where(
        WorkSchedule.district_id == district_id, WorkSchedule.day >= first, WorkSchedule.day <= day))).all()}, reverse=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Соатлик"
    st = await cov_settings.get(db)
    cps = st["checkpoints"]
    heads = ["Т/р", "МФЙ", "Бириктирилган техника", "МФЙ га биринчи кирган вақт", "Кечаги якун %", *cps, "Кунлик қамров %",
             f"МФЙ ҳудудидан ташқари вақт ({st['workday']})", "МФЙ ҳудудида бўлган вақт"]
    ws.cell(1, 1, f"{district_name}: кун давомида соатма-соат эришилган қамров даражаси, %\n"
                  "(МФЙ га шу хафтада олдин чиқилган бўлса — олдинги кун якунидан давом этади; GPS вақти бўйича)\n"
                  "Қизил бўш катак — олдинги соатга нисбатан қамров ўзгармаган")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(heads))
    ws.cell(1, 1).font, ws.cell(1, 1).alignment = Font(bold=True, size=12), center
    ws.row_dimensions[1].height = 60
    r = 2
    for d in days:
        h = await hourly(db, district_id, d, now)
        ws.cell(r, 1, f"{d:%d.%m.%Y} ({HAFTA[d.weekday()]})" + (f" — ҳисоб: {h['computed_at'][11:16]}" if h["computed_at"] else ""))
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(heads))
        ws.cell(r, 1).font = Font(bold=True)
        r += 1
        for c, t in enumerate(heads, 1):
            cell = ws.cell(r, c, t)
            cell.fill, cell.font, cell.alignment, cell.border = hdr, Font(bold=True), center, box
        r += 1
        for n, g in enumerate(h["groups"], 1):
            vs = g["vehicles"] or [{}]
            for j, v in enumerate(vs):
                vals = [n if j == 0 else "", g["name"] if j == 0 else "", v.get("plate", ""), v.get("first_in") or "",
                        g["yesterday"] / 100 if j == 0 and g["yesterday"] is not None else ""]
                for cp in g["checkpoints"]:
                    vals.append("" if j or cp is None or cp["same"] else cp["pct"] / 100)
                vals += [g["day"] / 100 if j == 0 and g["day"] is not None else "", _hms(v.get("outside_s")), _hms(v.get("inside_s"))]
                for c, val in enumerate(vals, 1):
                    cell = ws.cell(r, c, val)
                    cell.border, cell.alignment = box, center
                    if isinstance(val, float):
                        cell.number_format = "0%"
                for i, cp in enumerate(g["checkpoints"]):
                    if j == 0 and cp is not None and cp["same"]:
                        ws.cell(r, 6 + i).fill = red
                r += 1
        r += 1
    for c, w in enumerate([5, 24, 16, 12, 10] + [8] * len(cps) + [10, 14, 12], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
