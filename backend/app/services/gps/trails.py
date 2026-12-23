"""Treklar (G2, 2026-12-23): mashina izi, to'xtashlar, signal uzilishlari, tezlik buzilishlari va qatnovlar — faqat bazadan.

Manba: `vehicle_trail_days` (barcha GPS xabarlari — admin yoqqan tumanlar, app/gps/trails.py), u bo'lmasa — smena izi
(`vehicle_day_tracks`), u ham bo'lmasa — jonli kuzatuv (`vehicle_tracks`, daqiqada bitta nuqta). Km GPS nuqtalaridan
hisoblanadi — Texnikadagi SmartGPS hisobotidan biroz farq qilishi mumkin. Hudud: o'sha kundagi tuman bo'yicha."""
import io
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid
from app.db.base import utcnow
from app.gps import texnika
from app.gps.trails import DAYS_BACK, MAX_TRIES, district_on
from app.models import District, GpsSource, User, Vehicle, VehicleDayTrack, VehicleLink, VehicleTrack, VehicleTrailDay
from app.services import access, schedule
from app.services.gps import cov_settings, trails_cfg

TZ = texnika.TZ
MAX_TRACES = 10  # mashina × kun (qaror 2026-12-23)
STOP_S = 300     # bundan uzun turish — to'xtash
GAP_M = 200      # signal yo'q paytda shundan ko'p siljigan — uzilish, aks holda turgan (treker uxlagan)
JITTER_KM = 0.1  # bundan qisqa «qatnov» — turgan mashinadagi GPS sakrashi
MAX_KMH = 200    # shundan tez siljish — xato nuqta, km'ga qo'shilmaydi


def _m(a, b) -> float:
    return texnika.hav((0, a[2], a[1]), (0, b[2], b[1]))


def analyse(pts: list[tuple], limit: float, gap: int) -> dict:
    """pts: [(epoch, lat, lng, km/soat)]. Qatnovlar km yig'indisi = jami km."""
    segs: list[list] = []  # [turi, boshlanish indeksi, tugash indeksi]: st | mv | gap
    for i in range(1, len(pts)):
        a, b = pts[i - 1], pts[i]
        if b[0] - a[0] > gap:
            kind = "gap" if _m(a, b) >= GAP_M else "st"
        else:
            kind = "st" if a[3] <= texnika.STOP_KMH and b[3] <= texnika.STOP_KMH else "mv"
        if segs and segs[-1][0] == kind and kind != "gap":
            segs[-1][2] = i
        else:
            segs.append([kind, i - 1, i])
    blocks: list[list] = []  # [stop | trip, a, b]
    for kind, a, b in segs:
        what = "stop" if kind == "st" and pts[b][0] - pts[a][0] >= STOP_S else "trip"
        if blocks and blocks[-1][0] == what:
            blocks[-1][2] = b
        else:
            blocks.append([what, a, b])

    def km(a: int, b: int) -> float:
        s = 0.0
        for i in range(a + 1, b + 1):
            p, q = pts[i - 1], pts[i]
            dt = q[0] - p[0]
            if dt > gap or (p[3] <= texnika.STOP_KMH and q[3] <= texnika.STOP_KMH):
                continue
            m = _m(p, q)
            if m <= MAX_KMH / 3.6 * max(dt, 1):
                s += m
        return s / 1000

    lost = [i for k, _, i in segs if k == "gap"]
    out: list[list] = []
    for what, a, b in blocks:
        k = km(a, b) if what == "trip" else 0.0
        if what == "trip" and k < JITTER_KM and not any(a < i <= b for i in lost):
            what = "stop"
        if what == "stop" and out and out[-1][0] == "stop":
            out[-1][2] = b
        else:
            out.append([what, a, b, k])
    trips, stops = [], []
    for what, a, b, k in out:
        dur = pts[b][0] - pts[a][0]
        if what == "stop":
            if dur >= STOP_S:
                stops.append({"t0": pts[a][0], "t1": pts[b][0], "lat": pts[a][1], "lng": pts[a][2]})
            continue
        idle = sum(max(0, min(pts[e][0], pts[b][0]) - max(pts[s][0], pts[a][0])) for x, s, e in segs if x == "st" and s < b and e > a)
        trips.append({"t0": pts[a][0], "t1": pts[b][0], "km": round(k, 2), "vmax": max(p[3] for p in pts[a:b + 1]), "idle_s": idle,
                      "gap": any(a < i <= b for i in lost)})
    gaps = [{"t0": pts[i - 1][0], "t1": pts[i][0], "a": [pts[i - 1][1], pts[i - 1][2]], "b": [pts[i][1], pts[i][2]],
             "km": round(_m(pts[i - 1], pts[i]) / 1000, 2)} for i in lost]
    over = [{"t": e[2], "v": e[1], "lat": e[3], "lng": e[4]} for e in texnika.speed_events(
        [(t, lng, lat, v) for t, lat, lng, v in pts], pts[0][0], pts[-1][0], limit)] if pts else []
    return {"trips": trips, "stops": stops, "gaps": gaps, "over": over, "km": round(sum(x["km"] for x in trips), 1),
            "moving_s": sum(x["t1"] - x["t0"] - x["idle_s"] for x in trips) - sum(g["t1"] - g["t0"] for g in gaps),
            "stopped_s": sum(x["t1"] - x["t0"] for x in stops), "vmax": max((x["vmax"] for x in trips), default=0)}


def _span(t_from: str, t_to: str, n: int) -> tuple[int, int, list[date]]:
    try:
        a, b = (datetime.strptime(x, "%Y-%m-%dT%H:%M").replace(tzinfo=TZ) for x in (t_from, t_to))
    except ValueError:
        raise invalid("trail_period", "Davr noto'g'ri") from None
    if b <= a:
        raise invalid("trail_period", "Davr oxiri boshidan keyin bo'lishi kerak")
    d0, d1 = a.date(), (b - timedelta(seconds=1)).date()
    if ((d1 - d0).days + 1) * n > MAX_TRACES:
        raise invalid("trail_limit", f"Bir vaqtda ko'pi bilan {MAX_TRACES} ta iz (mashina × kun)")
    return int(a.timestamp()), int(b.timestamp()), [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]


async def _points(db: AsyncSession, vid: int, day: date, row: VehicleTrailDay | None) -> tuple[str, list[tuple]]:
    """(manba: full | shift | live | none, nuqtalar)."""
    if row is not None and row.data:
        return "full", texnika.unpack_track(row.data)
    tr = await db.get(VehicleDayTrack, (vid, day))
    if tr is not None and tr.n:
        return "shift", texnika.unpack_track(tr.data)
    start = datetime.combine(day, time.min) - timedelta(hours=5)
    live = (await db.execute(select(VehicleTrack.at, VehicleTrack.lat, VehicleTrack.lng, VehicleTrack.speed).where(
        VehicleTrack.vehicle_id == vid, VehicleTrack.at >= start, VehicleTrack.at < start + timedelta(days=1)).order_by(VehicleTrack.at))).all()
    return ("live" if live else "none"), [(int(p.at.replace(tzinfo=timezone.utc).timestamp()), p.lat, p.lng, round(p.speed or 0)) for p in live]


async def view(db: AsyncSession, user: User, ids: list[int], t_from: str, t_to: str) -> dict:
    ids = list(dict.fromkeys(ids))
    t0, t1, days = _span(t_from, t_to, len(ids))
    st = await cov_settings.get(db)
    limit, gap = float(st["tex_speed_limit"]), max(int(st["gap_s"]), 300)
    vs = {v.id: v for v in (await db.execute(select(Vehicle).where(Vehicle.id.in_(ids)))).scalars()}
    rows = {(r.vehicle_id, r.day): r for r in (await db.execute(select(VehicleTrailDay).where(
        VehicleTrailDay.vehicle_id.in_(ids), VehicleTrailDay.day.in_(days)))).scalars()}
    on = set(await trails_cfg.districts(db))
    linked = set((await db.execute(select(VehicleLink.vehicle_id).where(VehicleLink.vehicle_id.in_(ids)))).scalars())
    today, out, seen = datetime.now(TZ).date(), [], False
    for vid in ids:
        v = vs.get(vid)
        if v is None:
            continue
        for day in days:
            row = rows.get((vid, day))
            did = row.district_id if row is not None else await district_on(db, v, day)
            base = {"key": f"{vid}:{day.isoformat()}", "vehicle_id": vid, "plate": v.plate, "model": v.model, "day": day.isoformat(), "district_id": did}
            if not access.in_scope(user, did):  # o'sha kuni mashina boshqa tumanda edi
                out.append(base | {"status": "other", "points": []})
                continue
            seen = True
            src, pts = await _points(db, vid, day, row)
            pts = [p for p in pts if t0 <= p[0] <= t1]
            if pts:
                status = src
            elif src != "none":
                status = "period"  # kunda iz bor, tanlangan soatlarda yo'q
            elif day > today:
                status = "none"
            elif did in on and vid in linked and (row is None or (row.status == "error" and row.tries < MAX_TRIES)) and (today - day).days <= DAYS_BACK:
                status = "pending"
            else:
                status = "none"
            out.append(base | {"status": status, "points": [[p[1], p[2], p[3], p[0]] for p in pts]} | analyse(pts, limit, gap))
    if not seen:
        raise forbidden("Bu mashina sizning doirangizda emas")
    return {"traces": out, "limit": limit, "max": MAX_TRACES}


async def vehicles(db: AsyncSession, user: User, district_id: int | None) -> dict:
    """Tanlash ro'yxati: doiradagi GPS'li faol mashinalar (yoki faqat bitta tuman)."""
    if district_id is not None:
        access.check_scope(user, district_id)
    q = (select(Vehicle, District.name).join(District, District.id == Vehicle.district_id).where(
        Vehicle.is_active.is_(True), select(VehicleLink.id).where(VehicleLink.vehicle_id == Vehicle.id).exists()
        | select(VehicleTrailDay.vehicle_id).where(VehicleTrailDay.vehicle_id == Vehicle.id).exists()).order_by(District.name, Vehicle.plate))
    scope = {district_id} if district_id is not None else access.scope(user)
    if scope is not None:
        q = q.where(Vehicle.district_id.in_(scope or {-1}))
    rows = (await db.execute(q)).all()
    drivers = {r.vehicle_id: r.driver.full_name for d in ({district_id} if district_id is not None else set())
               for r in await schedule.day_rows(db, d, schedule.today()) if r.driver}
    on = set(await trails_cfg.districts(db))
    return {"max": MAX_TRACES, "items": [{"id": v.id, "plate": v.plate, "model": v.model, "district_id": v.district_id, "district": name,
                                          "driver": drivers.get(v.id), "full": v.district_id in on} for v, name in rows]}


def _dur(s: int) -> str:
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


async def export(db: AsyncSession, user: User, ids: list[int], t_from: str, t_to: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    data = await view(db, user, ids, t_from, t_to)
    clock = lambda t: datetime.fromtimestamp(t, TZ).strftime("%d.%m.%Y %H:%M:%S")  # noqa: E731
    wb = Workbook()
    wb.remove(wb.active)
    sheets = {
        "Jami": ["Mashina", "Kun", "Km", "Harakatda", "To'xtab turgan", "Eng katta tezlik", "Qatnov", "To'xtash", "Signal uzilishi", "Tezlik buzilishi"],
        "Qatnovlar": ["Mashina", "Boshlandi", "Tugadi", "Davomiyligi", "Km", "Eng katta tezlik"],
        "To'xtashlar": ["Mashina", "Boshlandi", "Tugadi", "Davomiyligi", "Kenglik", "Uzunlik"],
        "Signal uzilishlari": ["Mashina", "Uzildi", "Tiklandi", "Davomiyligi", "Oradagi masofa, km"],
        "Tezlik buzilishlari": ["Mashina", "Vaqti", "Tezlik, km/soat", "Kenglik", "Uzunlik"],
        "Nuqtalar": ["Mashina", "Vaqti", "Kenglik", "Uzunlik", "Tezlik, km/soat"],
    }
    ws = {}
    for name, head in sheets.items():
        w = ws[name] = wb.create_sheet(name)
        w.append(head)
        for c in w[1]:
            c.font = Font(bold=True)
            w.column_dimensions[c.column_letter].width = 20
        w.freeze_panes = "A2"
    for x in data["traces"]:
        p = x["plate"]
        if x["status"] == "other":
            continue
        ws["Jami"].append([p, date.fromisoformat(x["day"]).strftime("%d.%m.%Y"), x["km"], _dur(x["moving_s"]), _dur(x["stopped_s"]), x["vmax"],
                           len(x["trips"]), len(x["stops"]), len(x["gaps"]), len(x["over"])])
        for r in x["trips"]:
            ws["Qatnovlar"].append([p, clock(r["t0"]), clock(r["t1"]), _dur(r["t1"] - r["t0"]), r["km"], r["vmax"]])
        for r in x["stops"]:
            ws["To'xtashlar"].append([p, clock(r["t0"]), clock(r["t1"]), _dur(r["t1"] - r["t0"]), r["lat"], r["lng"]])
        for r in x["gaps"]:
            ws["Signal uzilishlari"].append([p, clock(r["t0"]), clock(r["t1"]), _dur(r["t1"] - r["t0"]), r["km"]])
        for r in x["over"]:
            ws["Tezlik buzilishlari"].append([p, clock(r["t"]), r["v"], r["lat"], r["lng"]])
        for la, lo, v, t in x["points"]:
            ws["Nuqtalar"].append([p, clock(t), la, lo, v])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --- admin: yoqish va yuklama ---
async def admin_status(db: AsyncSession) -> dict:
    on, st = set(await trails_cfg.districts(db)), await trails_cfg.state(db)
    agg = {r[0]: r[1:] for r in (await db.execute(select(
        VehicleTrailDay.district_id, func.min(VehicleTrailDay.day), func.max(VehicleTrailDay.day), func.count(), func.sum(func.length(VehicleTrailDay.data)))
        .group_by(VehicleTrailDay.district_id))).all()}
    by = {(d, s): n for d, s, n in (await db.execute(select(VehicleTrailDay.district_id, VehicleTrailDay.status, func.count())
                                                     .group_by(VehicleTrailDay.district_id, VehicleTrailDay.status))).all()}
    rows = []
    for did, name in (await db.execute(select(District.id, District.name).where(District.id.in_(
            select(GpsSource.district_id).where(GpsSource.district_id.is_not(None)))).order_by(District.name))).all():
        a = agg.get(did) or (None, None, 0, 0)
        rows.append({"district_id": did, "district": name, "on": did in on, "from": a[0], "to": a[1], "ok": by.get((did, "ok"), 0),
                     "empty": by.get((did, "empty"), 0), "error": by.get((did, "error"), 0), "bytes": int(a[3] or 0),
                     "load": (st.get("load") or {}).get(str(did)) if did in on else None})
    halted = st.get("halted_until")
    return {"rows": rows, "days_back": DAYS_BACK, "halted_until": halted if halted and halted > utcnow().isoformat() else None,
            "halt_error": st.get("halt_error")}


async def admin_save(db: AsyncSession, ids: list[int]) -> dict:
    await trails_cfg.put(db, ids)
    await trails_cfg.put_state(db, halted_until=None, halt_error=None)
    await db.commit()
    return await admin_status(db)
