"""MFY qamrovi va МСП/konteyner holati — o'qish (GPS PR-E). Natijani gps-worker yozadi (app/gps/coverage.py); bu yerda faqat
bazadan o'qiladi va agentning «Соатлик» qoidalari bo'yicha foizlar hisoblanadi:
- hafta (Du–Ya) ichida mahallaga qayta chiqilsa — oldingi kunlar yakunidan davom etadi (o'tilgan tayoqchalar birlashadi);
- nazorat soati qiymati = hafta boshidan shu soatgacha o'tilgan tayoqchalar / mahalla tayoqchalari; soat hali kelmagan yoki
  hisoblanmagan bo'lsa — bo'sh; oldingi soatdan o'zgarmagan bo'lsa — «same» (sahifada qizil bo'sh katak);
- «Kechagi yakun» (agent e2e3f9b) — jadvaldagi bevosita oldingi hisoblangan kun boshqa haftada bo'lsa (yoki yo'q) — 0%; aks holda
  hafta boshidan kechagacha, faqat oldingi kunda shu mahalla hisoblangan bo'lsa;
- mahalla «hisoblandi» — biriktirilgan mashinalardan kamida bittasi GPS'da topilgan (sticks JSON «h»); aks holda foizlar bo'sh."""
import io
import json
import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.db.base import utcnow
from app.models import (CoverageDay, CoverageVehicle, Geozone, GpsSource, Mahalla, MahallaGeozone, Vehicle, VehicleLink,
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


def _calc(row: CoverageDay | None) -> bool:
    """Agentning «hisoblandi» belgisi (eski yozuvlarda — GPS izi bor-yo'qligi)."""
    if row is None:
        return False
    h = json.loads(row.sticks).get("h")
    return bool(row.has_gps) if h is None else bool(h)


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
    pd = (await db.execute(select(func.max(CoverageDay.day)).where(CoverageDay.district_id == district_id,
                                                                   CoverageDay.day < day))).scalar()
    new_week = pd is None or week_start(pd) != week_start(day)
    prev_rows = {} if new_week else {r.mahalla_id: r for r in (await db.execute(select(CoverageDay).where(
        CoverageDay.district_id == district_id, CoverageDay.day == pd))).scalars()}
    linked = {v for (v,) in (await db.execute(select(VehicleLink.vehicle_id).join(GpsSource, GpsSource.id == VehicleLink.source_id)
                                              .where(GpsSource.district_id == district_id, VehicleLink.has_gps.is_(True)))).all()}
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
    groups, sum_cov, sum_tot, full, sum_y = [], 0, 0, 0, [0, 0]
    sum_cp = [[0, 0] for _ in cps]
    for mid in order:
        jami = sticks.get(mid, set())
        row = cov.get(mid)
        prev = week.get(mid, set()) & jami
        ok = _ok(row)
        g = {"mahalla_id": mid, "name": names.get(mid, f"#{mid}"), "total": len(jami), "computed": row is not None,
             "has_gps": bool(row and row.has_gps), "yesterday": None, "checkpoints": [None] * len(cps), "day": None,
             "end": None, "yx": None, "vehicles": []}
        if _calc(row) and jami:
            calc_ts = _epoch(row.computed_at)
            last = len(prev)
            for i, cp in enumerate(cps):
                lim = _ts(day, cp)
                if lim > calc_ts or lim > now_ts:
                    continue
                x = len((prev | {k for k, t in ok.items() if t <= lim}) & jami)
                g["checkpoints"][i] = {"pct": round(100 * x / len(jami), 1), "same": x == last, "x": x}
                sum_cp[i][0] += x
                sum_cp[i][1] += len(jami)
                last = x
            end = len((prev | set(ok)) & jami)
            g["day"], g["end"] = round(100 * end / len(jami), 1), end
            if new_week or _calc(prev_rows.get(mid)):
                g["yx"] = 0 if new_week else len(prev)
                g["yesterday"] = round(100 * g["yx"] / len(jami), 1)
                sum_y[0], sum_y[1] = sum_y[0] + g["yx"], sum_y[1] + len(jami)
            sum_cov, sum_tot = sum_cov + end, sum_tot + len(jami)
            full += end == len(jami)
        for vid in by_m[mid]:
            v = veh.get(vid)
            fi = json.loads(v.first_in) if v else {}
            ins = json.loads(v.inside_s) if v else {}
            g["vehicles"].append({"vehicle_id": vid, "plate": plates.get(vid, f"#{vid}"), "has_gps": bool(v and v.has_gps),
                                  "linked": vid in linked, "first_in": _local(fi.get(str(mid))), "first_in_ts": fi.get(str(mid)),
                                  "inside_s": ins.get(str(mid)), "outside_s": v.outside_s if v else None})
        groups.append(g)
    no_gps = sorted({x["plate"] for g in groups for x in g["vehicles"] if not x["has_gps"]})
    computed = max((r.computed_at for r in cov.values()), default=None)
    return {"day": day, "district_id": district_id, "checkpoints": cps, "workday": st["workday"], "vmax": st["vmax"],
            "computed_at": computed.isoformat(timespec="seconds") if computed else None,
            "final": bool(cov) and all(r.final for r in cov.values()), "groups": groups,
            "kpi": {"assigned": len(order), "mahallas": len([m for m in names if m in sticks]),
                    "unassigned": len([m for m in sticks if m in names and m not in by_m]),
                    "pct": round(100 * sum_cov / sum_tot, 1) if sum_tot else None, "full": full, "no_gps": no_gps,
                    "checkpoints": [round(100 * a / b, 1) if b else None for a, b in sum_cp],
                    "yesterday": round(100 * sum_y[0] / sum_y[1], 1) if sum_y[1] else None}}


async def mahalla_detail(db: AsyncSession, district_id: int, mahalla_id: int, day: date, hist_days: int = 7) -> dict:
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
        CoverageDay.mahalla_id == mahalla_id, CoverageDay.day >= day - timedelta(days=hist_days + 6), CoverageDay.day <= day))).scalars()}
    for i in range(hist_days - 1, -1, -1):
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
            "vehicle_refs": [{"id": k, "plate": v} for k, v in plates.items()],
            "computed_at": row.computed_at.isoformat(timespec="seconds") if row else None}


def _hms(s: int | None) -> str:
    if s is None:
        return ""
    return f"{s // 3600}:{s % 3600 // 60:02d}"


def week_label(w0: date) -> str:
    """Haftalik varaq nomi (agent): «09-15.03.2026», oy chegarasida «30.03-05.04.2026»."""
    sun = w0 + timedelta(days=6)
    return f"{w0:%d}-{sun:%d.%m.%Y}" if w0.month == sun.month else f"{w0:%d.%m}-{sun:%d.%m.%Y}"


async def month_days(db: AsyncSession, district_id: int, day: date) -> list[date]:
    """«Соатлик» kunlari: tanlangan kun oyining 1-kunidan shu kungacha — jadval yoki qamrov bor kunlar (o'sish tartibida)."""
    first = day.replace(day=1)
    a = {d for (d,) in (await db.execute(select(WorkSchedule.day).where(
        WorkSchedule.district_id == district_id, WorkSchedule.day >= first, WorkSchedule.day <= day))).all()}
    b = {d for (d,) in (await db.execute(select(CoverageDay.day).where(
        CoverageDay.district_id == district_id, CoverageDay.day >= first, CoverageDay.day <= day))).all()}
    return sorted(a | b)


async def weeks_data(db: AsyncSession, district_id: int, day: date) -> dict:
    """Haftalik varaqlar ma'lumoti (agentning weekly_sheet'i) — Excel ham, brauzer jadvali ham shundan quriladi.
    Hafta kunlari katagi: {"v": ulush} yoki {"same": True} (texnika chiqqan, qamrov o'zgarmagan — qizil bo'sh) yoki None."""
    first = day.replace(day=1)
    cov_rows = list((await db.execute(select(CoverageDay).where(CoverageDay.district_id == district_id, CoverageDay.day >= first,
                                                                CoverageDay.day <= day))).scalars())
    st = await cov_settings.get(db)
    names = {m.id: m.name for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == district_id))).scalars()}
    sticks = await _sticks(db, district_id)
    znames = {z.id: z.name for z in (await db.execute(select(Geozone).where(
        Geozone.id.in_([g for v in sticks.values() for g in v] or [-1])))).scalars()}
    by_day: dict[date, dict[int, CoverageDay]] = {}
    for r in cov_rows:
        by_day.setdefault(r.day, {})[r.mahalla_id] = r
    keys = sorted({r.mahalla_id for r in cov_rows}, key=lambda k: (names.get(k, ""), k))

    def stick_sort(i):
        nm = znames.get(i) or ""
        m = re.match(r"\d+", nm)
        return (0, int(m.group(0)), nm) if m else (1, 0, nm)

    def label(ids):
        txt = ", ".join(znames.get(i) or f"id{i}" for i in sorted(ids, key=stick_sort))
        return (txt if len(txt) < 32000 else txt[:31990] + " ...") or None

    weeks, w = [], week_start(first)
    while w <= day:
        if any(w <= d <= w + timedelta(days=6) for d in by_day):
            weeks.append(w)
        w += timedelta(days=7)
    out = []
    for w0 in reversed(weeks):
        wdays = [w0 + timedelta(n) for n in range(7)]
        have = [d for d in wdays if d in by_day]
        day_tot = {d: [0, 0] for d in wdays}
        rows = []
        for nn, k in enumerate([k for k in keys if any(k in by_day[d] for d in have)], 1):
            jami = sticks.get(k, set())
            cov, fast = set(), set()
            cells: list[dict | None] = [None] * 7
            for d in [d for d in have if k in by_day[d]]:
                row = by_day[d][k]
                data = json.loads(row.sticks)
                before = len(cov & jami)
                cov.update(int(x) for x in (data.get("ok") or {}))
                fast.update(int(x) for x in (data.get("tez") or {}))
                c_upto = len(cov & jami)
                day_tot[d][0] += c_upto
                day_tot[d][1] += len(jami)
                if _calc(row) and jami:
                    cells[wdays.index(d)] = {"same": True} if c_upto == before else {"v": c_upto / len(jami)}
            cov &= jami
            unc = [i for i in jami if i not in cov]
            fast_unc = [i for i in unc if i in fast]
            rows.append({"n": nn, "id": k, "name": names.get(k, f"#{k}"), "jami": len(jami), "cov": len(cov), "unc": len(unc),
                         "fast": len(fast_unc), "pct": (len(jami) - len(unc)) / len(jami) if jami else None, "days": cells,
                         "fast_ids": label(fast_unc), "unc_ids": label(unc)})
        tj, tu = sum(x["jami"] for x in rows), sum(x["unc"] for x in rows)
        total = {"jami": tj, "cov": sum(x["cov"] for x in rows), "unc": tu, "fast": sum(x["fast"] for x in rows),
                 "pct": (tj - tu) / tj if tj else None, "days": [a / b if b else None for a, b in (day_tot[d] for d in wdays)]}
        out.append({"key": w0.isoformat(), "label": week_label(w0), "from": w0, "to": wdays[-1],
                    "days": [{"date": d, "wd": HAFTA[d.weekday()]} for d in wdays], "rows": rows, "total": total})
    return {"vmax": float(st["vmax"]), "weeks": out}


def hourly_table(h: dict) -> dict:
    """«Соатлик» kun bloki (agentning hourly_sheet'i): qatorlar — (texnika, МФЙ) juftlari; texnika va МФЙ kataklari birlashadi (span).
    Ulushlar 0..1; nazorat soati katagi {"v": ulush} | {"same": True} | None. Excel ham, brauzer jadvali ham shundan."""
    n = len(h["checkpoints"])
    rows = []
    tot_cp, tot_day, tot_y = [[0, 0] for _ in range(n)], [0, 0], [0, 0]
    tot_out = tot_in = None
    num, prev_t, prev_k, vrow, krow = 0, None, None, None, None
    seen = set()
    for g in h["groups"]:
        for v in g["vehicles"]:
            row = {"first_in": v["first_in"], "first_in_ts": v["first_in_ts"], "inside_s": v["inside_s"], "vehicle": None, "mahalla": None}
            if v["inside_s"] is not None:
                tot_in = (tot_in or 0) + v["inside_s"]
            tex = v["vehicle_id"]
            if tex != prev_t:
                out = None
                if v["outside_s"] is not None and tex not in seen:
                    out = v["outside_s"]
                    tot_out = (tot_out or 0) + out
                seen.add(tex)
                num += 1
                vrow = {"n": num, "plate": v["plate"], "linked": v["linked"], "outside_s": out, "span": 1}
                row["vehicle"], prev_t = vrow, tex
            else:
                vrow["span"] += 1
            if g["mahalla_id"] != prev_k:
                jj = g["total"]
                m = {"id": g["mahalla_id"], "name": g["name"], "yesterday": None, "cps": [None] * n, "day": None, "span": 1}
                if g["end"] is not None:
                    for q, cp in enumerate(g["checkpoints"]):
                        if cp is not None:
                            m["cps"][q] = {"same": True} if cp["same"] else {"v": cp["x"] / jj}
                            tot_cp[q][0] += cp["x"]
                            tot_cp[q][1] += jj
                    m["day"] = g["end"] / jj
                    if g["yx"] is not None:
                        m["yesterday"] = g["yx"] / jj
                        tot_y[0], tot_y[1] = tot_y[0] + g["yx"], tot_y[1] + jj
                    tot_day[0], tot_day[1] = tot_day[0] + g["end"], tot_day[1] + jj
                row["mahalla"], krow, prev_k = m, m, g["mahalla_id"]
            else:
                krow["span"] += 1
            rows.append(row)
    total = {"cps": [a / b if b else None for a, b in tot_cp], "day": tot_day[0] / tot_day[1] if tot_day[1] else None,
             "yesterday": tot_y[0] / tot_y[1] if tot_y[1] else None, "outside_s": tot_out, "inside_s": tot_in}
    return {"rows": rows, "total": total}


async def export_month(db: AsyncSession, district_id: int, district_name: str, day: date, now: datetime | None = None) -> bytes:
    """MFY qamrovi — agent formatida (mfy_qamrov.py, e2e3f9b): 1) «Соатлик» (har kun — blok, eng yangi tepada);
    2) haftalik varaqlar (eng yangi birinchi). Tanlangan kun oyining 1-kunidan shu kungacha.
    Ma'lumot — weeks_data / hourly_table (brauzerdagi jadval bilan bir xil)."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style="thin", color="999999")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr, tot_fill, nochg = (PatternFill("solid", fgColor=c) for c in ("DDEBF7", "F2F2F2", "FF4B4B"))
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    mid_c = Alignment(horizontal="center", vertical="center")

    def pct_rules(ws, rng):
        tl = rng.split(":")[0]
        for f, color in ((f"AND(ISNUMBER({tl}),{tl}<0.5)", "F8CBAD"), (f"AND(ISNUMBER({tl}),{tl}>=0.5,{tl}<0.9)", "FFE699"),
                         (f"AND(ISNUMBER({tl}),{tl}>=0.9)", "C6EFCE")):
            ws.conditional_formatting.add(rng, FormulaRule(formula=[f], fill=PatternFill("solid", fgColor=color)))

    def merge_down(ws, col, r0, r1):
        if r1 > r0:
            ws.merge_cells(start_row=r0, start_column=col, end_row=r1, end_column=col)

    days = await month_days(db, district_id, day)
    st = await cov_settings.get(db)
    cps = st["checkpoints"]
    wb = Workbook()
    wb.remove(wb.active)

    # ---------------- haftalik varaqlar (agentning weekly_sheet'i)
    wk = await weeks_data(db, district_id, day)
    vmax = wk["vmax"]
    for w in wk["weeks"]:
        w0, sun = w["from"], w["to"]
        ws = wb.create_sheet(w["label"])
        ws.merge_cells("A1:P1")
        ws["A1"] = (" Иш якунларига бир хафталик эришилган қамров даражаси ҳақида МАЪЛУМОТ\n"
                    "Қизил бўш катак — шу куни техника чиққан, лекин қамров ўзгармаган; оддий бўш — техника чиқмаган")
        ws.row_dimensions[1].height = 36
        ws["A1"].font, ws["A1"].alignment = Font(bold=True, size=12), center
        heads = {1: "Т/р", 2: "Қамраб олинган МФЙ лар", 3: "Жами тайоқча", 4: "Ўтилган", 5: "Ўтилмаган",
                 6: f"{vmax:g} км/с дан баланд ўтилган таёқчалар сони ", 15: f"{vmax:g} км/с дан баланд ўтилган тайоқчалар №",
                 16: "Қамраб олинмаган тайоқчалар №"}
        for c, h in heads.items():
            ws.cell(2, c, h)
            merge_down(ws, c, 2, 4)
        ws.cell(2, 7, f"{w0:%d.%m}-{sun:%d.%m.%Y}")
        ws.merge_cells("G3:G4")
        ws.cell(3, 7, "Қамров даражаси\n%")
        ws.merge_cells("H2:N2")
        ws.cell(2, 8, "Шу кунга кўра эришилган қамров даражаси, %")
        for j, d in enumerate(w["days"]):
            ws.cell(3, 8 + j, d["wd"])
            ws.cell(4, 8 + j, d["date"].strftime("%d.%m"))
        r = 5
        for x in w["rows"]:
            ws.cell(r, 1, x["n"])
            ws.cell(r, 2, x["name"])
            for j, c in enumerate(x["days"]):
                if c is not None:
                    if c.get("same"):
                        ws.cell(r, 8 + j).fill = nochg
                    else:
                        ws.cell(r, 8 + j, c["v"])
            ws.cell(r, 3, x["jami"])
            ws.cell(r, 4, x["cov"])
            ws.cell(r, 5, x["unc"])
            ws.cell(r, 6, x["fast"])
            ws.cell(r, 15, x["fast_ids"])
            ws.cell(r, 16, x["unc_ids"])
            ws.cell(r, 7, f'=IF(C{r}=0,"",(C{r}-E{r})/C{r})')
            r += 1
        ws.cell(r, 2, "Жами")
        for c in "CDEF":
            ws[f"{c}{r}"] = f"=SUM({c}5:{c}{r - 1})"
        ws.cell(r, 7, f'=IF(C{r}=0,"",(C{r}-E{r})/C{r})')
        for j, v in enumerate(w["total"]["days"]):
            if v is not None:
                ws.cell(r, 8 + j, v)
        for row in ws.iter_rows(min_row=2, max_row=r, max_col=16):
            for c in row:
                c.border = box
                if c.row <= 4:
                    c.fill, c.font, c.alignment = hdr, Font(bold=True), center
                elif c.column == 7 or 8 <= c.column <= 14:
                    c.number_format, c.alignment = "0%", mid_c
                elif c.column in (15, 16):
                    c.alignment = Alignment(wrap_text=True, vertical="top")
                elif c.column != 2:
                    c.alignment = mid_c
                else:
                    c.alignment = Alignment(vertical="center")
        for c in ws[r][:16]:
            c.font, c.fill = Font(bold=True), tot_fill
        pct_rules(ws, f"G5:N{r}")
        for col, wdt in zip("ABCDEFGHIJKLMNOP", [5, 24, 10, 10, 11, 15, 11, 7, 7, 7, 7, 7, 7, 7, 30, 50]):
            ws.column_dimensions[col].width = wdt
        ws.row_dimensions[2].height, ws.row_dimensions[3].height = 45, 30
        ws.freeze_panes = "C5"
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    # ---------------- «Соатлик» (agentning hourly_sheet'i) — birinchi varaq
    ws = wb.create_sheet("Соатлик", 0)
    n = len(cps)
    icol, ycol, C0 = 4, 5, 6
    hcol = C0 + n
    ocol, bcol = hcol + 1, hcol + 2
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=bcol)
    ws.cell(1, 1, f"{district_name}: кун давомида соатма-соат эришилган қамров даражаси, %\n"
                  "(МФЙ га шу хафтада олдин чиқилган бўлса — олдинги кун якунидан давом этади; GPS вақти бўйича)\n"
                  "Қизил бўш катак — олдинги соатга нисбатан қамров ўзгармаган (янги тайоқча ўтилмаган)")
    ws.cell(1, 1).font, ws.cell(1, 1).alignment = Font(bold=True, size=12), center
    ws.row_dimensions[1].height = 64
    r = 2
    for d in sorted(days, reverse=True):
        h = await hourly(db, district_id, d, now)
        calc = datetime.fromisoformat(h["computed_at"]).replace(tzinfo=timezone.utc).astimezone(TZ) if h["computed_at"] else None
        for c, t in ((1, "Т/р"), (2, "Бириктирилган техника"), (3, "МФЙ"), (icol, "МФЙ га биринчи кирган вақт"),
                     (bcol, "МФЙ ҳудудида бўлган вақт"), (ycol, "Кечаги якун %"), (hcol, "Кунлик қамров %"),
                     (ocol, f"МФЙ ҳудудидан ташқари вақт\n({h['workday']})")):
            ws.cell(r, c, t)
            merge_down(ws, c, r, r + 2)
        ws.merge_cells(start_row=r, start_column=C0, end_row=r, end_column=C0 - 1 + n)
        ws.cell(r, C0, f"{d:%d.%m.%Y} ({HAFTA[d.weekday()]})")
        ws.merge_cells(start_row=r + 1, start_column=C0, end_row=r + 1, end_column=C0 - 1 + n)
        ws.cell(r + 1, C0, "ҳисоб: " + (calc.strftime("%d.%m %H:%M") if calc else "—"))
        for q, cp in enumerate(cps):
            ws.cell(r + 2, C0 + q, cp)
        ws.row_dimensions[r].height, ws.row_dimensions[r + 1].height = 24, 18
        for rr in range(r, r + 3):
            for c in range(1, bcol + 1):
                cell = ws.cell(rr, c)
                cell.fill, cell.font, cell.alignment, cell.border = hdr, Font(bold=True), center, box
        r += 3
        first_row = r
        tb = hourly_table(h)
        for row in tb["rows"]:
            if row["first_in_ts"]:
                tl = datetime.fromtimestamp(row["first_in_ts"], TZ)
                ws.cell(r, icol, (tl.hour * 3600 + tl.minute * 60 + tl.second) / 86400)
            if row["inside_s"] is not None:
                ws.cell(r, bcol, row["inside_s"] / 86400)
            if (v := row["vehicle"]) is not None:
                for c in (1, 2, ocol):
                    merge_down(ws, c, r, r + v["span"] - 1)
                if v["outside_s"] is not None:
                    ws.cell(r, ocol, v["outside_s"] / 86400)
                ws.cell(r, 1, v["n"])
                ws.cell(r, 2, v["plate"] + ("" if v["linked"] else "  (SmartGPS'да йўқ)"))
                if not v["linked"]:
                    ws.cell(r, 2).font = Font(color="C00000")
            if (m := row["mahalla"]) is not None:
                for c in [3] + list(range(ycol, hcol + 1)):
                    merge_down(ws, c, r, r + m["span"] - 1)
                ws.cell(r, 3, m["name"])
                for q, cp in enumerate(m["cps"]):
                    if cp is not None:
                        if cp.get("same"):
                            ws.cell(r, C0 + q).fill = nochg
                        else:
                            ws.cell(r, C0 + q, cp["v"])
                if m["day"] is not None:
                    ws.cell(r, hcol, m["day"])
                if m["yesterday"] is not None:
                    ws.cell(r, ycol, m["yesterday"])
            r += 1
        if not tb["rows"]:
            ws.cell(r, 3, "Бу кун учун ТЕХ СВОДКА да МФЙ йўқ")
            r += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        ws.cell(r, 1, "Жами (туман)")
        tt = tb["total"]
        for q, v in enumerate(tt["cps"]):
            if v is not None:
                ws.cell(r, C0 + q, v)
        if tt["day"] is not None:
            ws.cell(r, hcol, tt["day"])
        if tt["yesterday"] is not None:
            ws.cell(r, ycol, tt["yesterday"])
        if tt["outside_s"] is not None:
            ws.cell(r, ocol, tt["outside_s"] / 86400)
        if tt["inside_s"] is not None:
            ws.cell(r, bcol, tt["inside_s"] / 86400)
        for rr in range(first_row, r + 1):
            for c in range(1, bcol + 1):
                cell = ws.cell(rr, c)
                cell.border = box
                if c == icol:
                    cell.number_format, cell.alignment = "hh:mm", mid_c
                elif c in (ocol, bcol):
                    cell.number_format, cell.alignment = "[h]:mm", mid_c
                elif c >= 4:
                    cell.number_format, cell.alignment = "0%", mid_c
                else:
                    cell.alignment = Alignment(horizontal="center" if c == 1 else "left", vertical="center", wrap_text=True)
        for c in range(1, bcol + 1):
            ws.cell(r, c).font, ws.cell(r, c).fill = Font(bold=True), tot_fill
        pct_rules(ws, f"{get_column_letter(ycol)}{first_row}:{get_column_letter(hcol)}{r}")
        r += 2
    for col, wdt in (("A", 5), ("B", 24), ("C", 24)):
        ws.column_dimensions[col].width = wdt
    for q in range(n):
        ws.column_dimensions[get_column_letter(C0 + q)].width = 8
    for c, wdt in ((ycol, 10), (icol, 11), (bcol, 14), (hcol, 15), (ocol, 17)):
        ws.column_dimensions[get_column_letter(c)].width = wdt
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
