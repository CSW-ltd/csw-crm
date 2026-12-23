"""Hisobotlar — o'z hisobimiz (G3b, 2026-12-23): bazadagi izlardan (`vehicle_trail_days`, bo'lmasa smena izi `vehicle_day_tracks`)
SmartGPS'ga chiqmasdan: geo (geozonaga kirish / chiqish, borilmaganlari), trips (reyslar), stops (to'xtashlar), speed (tezlik oshishi).

Geozona: poligon — ichida, doira — radiusi, chiziq — qamrovdagi kabi kengligi (w) ichida; iz har 25 m da to'ldiriladi — tez o'tilgani
ham ko'rinadi; 60 soniyadan qisqa chiqib-kirish bitta kirish. Hozirgi shakllar bilan. SmartGPS bilan farq: Texnikadagi (SmartGPS
shabloni) km va buzilishlar soni — o'sha smena oralig'idagi o'z hisobimiz bilan. Og'ir hisob alohida oqimda, bittadan."""
import asyncio
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid
from app.gps import texnika
from app.gps.geometry import _pip, _pt_seg
from app.models import Geozone, GeozoneFolder, GeozoneFolderItem, User, Vehicle, VehicleDay, VehicleDayTrack, VehicleTrailDay
from app.services import access
from app.services.gps import cov_settings, trails, zone_rules, zone_tree
from app.services.gps.reports import MAX_DAYS, sheet_name, text

KINDS = ("geo", "trips", "stops", "speed")
MAX_ROWS, MAX_ZONES = 20_000, 3000
STEP_M, FLICKER_S, CELL, BIG = 25.0, 60, 0.002, 4000
CHUNK = 40  # bir marta xotiraga olinadigan mashina-kun
KY = 111320.0
_lock = asyncio.Semaphore(1)


class ZoneIndex:
    """Geozonalar katakli indeksi: nuqta (lat, lng) → ichidagi geozonalar."""

    def __init__(self, zones: list[Geozone]):
        self.cells: dict[tuple[int, int], list] = defaultdict(list)
        self.big: list = []
        self.kx = KY * math.cos(math.radians(zones[0].min_lat)) if zones else KY
        for z in zones:
            c = json.loads(z.coords)
            if z.kind == "circle":
                pad, geo = float(z.radius_m or z.width_m or 10), (float(c[0]), float(c[1]))
            elif z.kind == "line":
                pad, geo = float(z.width_m or 10), [(float(p[0]) * self.kx, float(p[1]) * KY) for p in c]
            else:
                pad, geo = 0.0, [(float(p[0]), float(p[1])) for p in c]
            la0, la1 = z.min_lat - pad / KY, z.max_lat + pad / KY
            lo0, lo1 = z.min_lng - pad / self.kx, z.max_lng + pad / self.kx
            it = (z.id, z.kind, geo, pad, la0, la1, lo0, lo1)
            i0, i1, j0, j1 = (math.floor(v / CELL) for v in (la0, la1, lo0, lo1))
            if (i1 - i0 + 1) * (j1 - j0 + 1) > BIG:
                self.big.append(it)
                continue
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    self.cells[i, j].append(it)

    def at(self, lat: float, lng: float) -> set[int]:
        out = set()
        for zid, kind, geo, pad, la0, la1, lo0, lo1 in [*self.cells.get((math.floor(lat / CELL), math.floor(lng / CELL)), ()), *self.big]:
            if not (la0 <= lat <= la1 and lo0 <= lng <= lo1):
                continue
            if kind == "polygon":
                ok = _pip(lng, lat, geo)
            elif kind == "circle":
                ok = math.hypot((lng - geo[0]) * self.kx, (lat - geo[1]) * KY) <= pad
            else:
                x, y = lng * self.kx, lat * KY
                ok = any(_pt_seg(x, y, *geo[k - 1], *geo[k]) <= pad for k in range(1, len(geo)))
            if ok:
                out.add(zid)
        return out


def visits(pts: list[tuple], idx: ZoneIndex, gap: int) -> list[tuple[int, int, int, float]]:
    """[(geozona, kirish, chiqish, ichida metr)] — pts: [(epoch, lat, lng, km/soat)]."""
    out: list[list] = []
    last: dict[int, list] = {}  # geozona → oxirgi tashrif (qisqa chiqish birlashadi)
    cur: dict[int, list] = {}
    prev, inside = None, set()

    def step(t, lat, lng, d, lost):
        nonlocal inside
        now = idx.at(lat, lng)
        for z in inside - now:
            v = cur.pop(z)
            v[2] = prev[0] if lost else t
            last[z] = v
        for z in now:
            if z in cur:
                v = cur[z]
                v[2] = t
                v[3] += d if z in inside else 0.0
            elif z in last and t - last[z][2] <= FLICKER_S:
                cur[z] = last.pop(z)
                cur[z][2] = t
            else:
                cur[z] = [z, t, t, 0.0]
                out.append(cur[z])
        inside = now

    for p in pts:
        if prev is not None:
            dt = p[0] - prev[0]
            m = texnika.hav((0, prev[2], prev[1]), (0, p[2], p[1]))
            lost = dt > gap
            n = 1 if lost or m <= STEP_M or m > trails.MAX_KMH / 3.6 * max(dt, 1) else math.ceil(m / STEP_M)
            for k in range(1, n):
                u = k / n
                step(int(prev[0] + dt * u), prev[1] + (p[1] - prev[1]) * u, prev[2] + (p[2] - prev[2]) * u, m / n, False)
            step(p[0], p[1], p[2], 0.0 if lost else m / n, lost)
        else:
            step(p[0], p[1], p[2], 0.0, False)
        prev = p
    return [tuple(v) for v in out]


def band(v: float) -> int:
    return 2 if v > 90 else 1 if v > 75 else 0


async def _zones(db: AsyncSession, user: User, district_id: int, folder_id: int | None) -> tuple[list[Geozone], dict[int, str]]:
    """Ko'rinadigan geozonalar (folder_id berilsa — ichidagilar bilan; tuman chegarasisiz) va guruh yo'li."""
    zd = (await zone_rules.load(db, user)).visible(await zone_tree._zone_districts(db, {district_id}))
    folders = {f.id: f for f in (await db.execute(select(GeozoneFolder))).scalars()}
    if folder_id is not None and (folder_id not in folders or folders[folder_id].district_id != district_id):
        raise invalid("report_folder", "Geozona guruhini tanlang")
    root = folders[folder_id] if folder_id is not None else next((f for f in folders.values() if f.level == "district" and f.district_id == district_id), None)
    sub = await zone_tree._subtree(db, {root.id}) if root is not None else set()
    where: dict[int, list[int]] = defaultdict(list)
    for fid, gid in (await db.execute(select(GeozoneFolderItem.folder_id, GeozoneFolderItem.geozone_id).where(
            GeozoneFolderItem.folder_id.in_(sub or {-1})))).all():
        where[gid].append(fid)
    area = {f.geozone_id for f in folders.values() if f.level != "group" and f.geozone_id}
    for f in folders.values():
        if f.id in sub and f.geozone_id and f.level == "group":
            where[f.geozone_id].append(f.id)
    whole = root is None or root.level == "district"
    ids = sorted(g for g in zd if g not in area and (whole or g in where))
    if folder_id is not None and len(ids) > MAX_ZONES:
        raise invalid("report_zones", f"Geozonalar juda ko'p (ko'pi bilan {MAX_ZONES}) — kichikroq guruhni tanlang")

    def path(gid: int) -> str:
        best: list[str] = []
        for fid in where.get(gid, []):
            names, p = [], fid
            while p is not None and p in folders and folders[p].level == "group":
                names.append(folders[p].name)
                p = folders[p].parent_id
            if len(names) > len(best) or (len(names) == len(best) and names[::-1] < best):
                best = names[::-1]
        return " › ".join(best)
    zones: list[Geozone] = []
    for i in range(0, len(ids), 900):
        zones += (await db.execute(select(Geozone).where(Geozone.id.in_(ids[i:i + 900])))).scalars()
    return zones, {z.id: path(z.id) for z in zones}


def _day(kind: str, pts: list[tuple], idx: ZoneIndex | None, limit: float, gap: int, shift: tuple[int, int] | None) -> tuple[list[dict], tuple | None]:
    """Bitta mashina-kun (alohida oqimda). Qaytaradi: qatorlar, smena ichidagi (km, buzilishlar)."""
    rows, own = [], None
    if kind == "geo":
        rows = [{"z": z, "t0": a, "t1": b, "km": round(m / 1000, 2)} for z, a, b, m in visits(pts, idx, gap)]
    else:
        r = trails.analyse(pts, limit, gap)
        if kind == "trips":
            at = {p[0]: p for p in pts}
            rows = [{"t0": x["t0"], "t1": x["t1"], "km": x["km"], "vmax": x["vmax"], "idle": x["idle_s"],
                     "a": list(at[x["t0"]][1:3]), "b": list(at[x["t1"]][1:3])} for x in r["trips"]]
        elif kind == "stops":
            for x in r["stops"]:
                near = idx.at(x["lat"], x["lng"]) if idx else set()
                rows.append({"t0": x["t0"], "t1": x["t1"], "a": [x["lat"], x["lng"]], "zs": sorted(near)})
        else:
            rows = [{"t0": x["t"], "v": x["v"], "a": [x["lat"], x["lng"]], "band": band(x["v"])} for x in r["over"]]
    if shift and kind in ("trips", "speed"):
        x = trails.analyse([p for p in pts if shift[0] <= p[0] <= shift[1]], limit, gap)
        own = (sum(y["km"] for y in x["trips"]), len(x["over"]))
    return rows, own


async def view(db: AsyncSession, user: User, kind: str, district_id: int, vehicle_ids: list[int], t_from: str, t_to: str,
               folder_id: int | None = None, min_s: int = 0) -> dict:
    access.check_scope(user, district_id)
    if kind == "geo" and folder_id is None:
        raise invalid("report_folder", "Geozona guruhini tanlang")
    try:
        a, b = (datetime.strptime(x, "%Y-%m-%dT%H:%M").replace(tzinfo=texnika.TZ) for x in (t_from, t_to))
    except ValueError:
        raise invalid("report_period", "Davr noto'g'ri") from None
    if b <= a or b - a > timedelta(days=MAX_DAYS):
        raise invalid("report_period", f"Davr noto'g'ri (ko'pi bilan {MAX_DAYS} kun)")
    t0, t1 = int(a.timestamp()), int(b.timestamp())
    d0, d1 = a.date(), min((b - timedelta(seconds=1)).date(), datetime.now(texnika.TZ).date())
    st = await cov_settings.get(db)
    limit, gap = float(st["tex_speed_limit"]), max(int(st["gap_s"]), 300)
    zones, paths = await _zones(db, user, district_id, folder_id) if kind in ("geo", "stops") else ([], {})
    # shu kunlarda shu tumanda bo'lgan mashinalar (ko'chirilgani — o'z kunlari bilan)
    keys: dict[tuple[int, date], str] = {}
    qt = select(VehicleTrailDay.vehicle_id, VehicleTrailDay.day).where(VehicleTrailDay.district_id == district_id, VehicleTrailDay.day.between(d0, d1),
                                                                      VehicleTrailDay.n > 0)
    qd = select(VehicleDay).where(VehicleDay.district_id == district_id, VehicleDay.day.between(d0, d1))
    if vehicle_ids:
        qt, qd = qt.where(VehicleTrailDay.vehicle_id.in_(vehicle_ids)), qd.where(VehicleDay.vehicle_id.in_(vehicle_ids))
    tex = {(r.vehicle_id, r.day): r for r in (await db.execute(qd)).scalars()}
    for vid, d in (await db.execute(select(VehicleDayTrack.vehicle_id, VehicleDayTrack.day).where(
            VehicleDayTrack.vehicle_id.in_({v for v, _ in tex} or {-1}), VehicleDayTrack.day.between(d0, d1), VehicleDayTrack.n > 0))).all():
        if (vid, d) in tex:
            keys[vid, d] = "shift"
    for vid, d in (await db.execute(qt)).all():
        keys[vid, d] = "full"
    vq = select(Vehicle).where(Vehicle.district_id == district_id, Vehicle.is_active.is_(True)) if not vehicle_ids else select(Vehicle).where(Vehicle.id.in_(vehicle_ids))
    want = {v.id: v for v in (await db.execute(vq)).scalars()}
    if vehicle_ids and not any(v.district_id == district_id or any(k[0] == v.id for k in keys) for v in want.values()):
        raise forbidden("Bu mashina sizning doirangizda emas")
    want |= {v.id: v for v in (await db.execute(select(Vehicle).where(Vehicle.id.in_({k[0] for k in keys} - set(want) or {-1})))).scalars()}
    want = {i: v for i, v in want.items() if v.district_id == district_id or any(k[0] == i for k in keys)}
    ndays = (d1 - d0).days + 1
    rows: list[dict] = []
    cmp: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0, 0])  # mashina → [o'z, SmartGPS, kun]
    truncated, seen, tot = False, set(), {"n": 0, "s": 0, "km": 0.0}
    order = sorted(keys, key=lambda k: (k[1], want[k[0]].plate if k[0] in want else ""))
    async with _lock:
        idx = await asyncio.to_thread(ZoneIndex, zones) if zones else (ZoneIndex([]) if kind == "geo" else None)
        for i in range(0, len(order), CHUNK):
            part = order[i:i + CHUNK]
            data: dict[tuple[int, date], bytes] = {}
            for model, src in ((VehicleTrailDay, "full"), (VehicleDayTrack, "shift")):
                ks = [k for k in part if keys[k] == src]
                if ks:
                    for vid, d, blob in (await db.execute(select(model.vehicle_id, model.day, model.data).where(
                            model.vehicle_id.in_({k[0] for k in ks}), model.day.in_({k[1] for k in ks})))).all():
                        if keys.get((vid, d)) == src:
                            data[vid, d] = blob
            for k in part:
                shift, vd, rep = None, tex.get(k), {}
                day0 = texnika.day_start(k[1])
                if vd is not None and vd.shift_start and vd.shift_end and t0 <= day0 and day0 + 86400 <= t1 + 60:
                    rep = json.loads(vd.report or "{}")
                    shift = tuple(int(x.replace(tzinfo=timezone.utc).timestamp()) for x in (vd.shift_start, vd.shift_end))

                def work(blob=data.get(k), shift=shift):
                    pts = [p for p in texnika.unpack_track(blob) if t0 <= p[0] <= t1] if blob else []
                    return _day(kind, pts, idx, limit, gap, shift) if pts else ([], None)
                got, own = await asyncio.to_thread(work)
                for r in got:
                    if min_s and kind in ("geo", "stops") and r["t1"] - r["t0"] < min_s:
                        continue
                    if kind == "geo":
                        seen.add(r["z"])
                    tot["n"] += 1
                    tot["s"] += r.get("t1", r["t0"]) - r["t0"]
                    tot["km"] += r.get("km", 0.0)
                    if len(rows) >= MAX_ROWS:
                        truncated = True
                        continue
                    rows.append({"vid": k[0], "day": k[1].isoformat(), **r})
                smart = rep.get("probeg") if kind == "trips" else rep.get("tezlik_soni")
                if own is not None and smart is not None:
                    c = cmp[k[0]]
                    c[0] += own[0 if kind == "trips" else 1]
                    c[1] += float(smart)
                    c[2] += 1
    names = {z.id: z.name or f"#{z.id}" for z in zones}
    used = {r["z"] for r in rows} if kind == "geo" else {z for r in rows for z in r.get("zs", [])}
    if kind == "stops":  # joyi — eng kichik geozona
        size = {z.id: (z.max_lat - z.min_lat) * (z.max_lng - z.min_lng) for z in zones}
        for r in rows:
            zs = r.pop("zs")
            r["z"] = min(zs, key=lambda x: size[x]) if zs else None
        used = {r["z"] for r in rows if r["z"]}
    out = {"kind": kind, "rows": rows, "truncated": truncated, "total": tot | {"km": round(tot["km"], 1)}, "limit": limit, "vehicles": {v.id: v.plate for v in want.values()},
           "zones": {z: {"name": names[z], "path": paths[z]} for z in used},
           "days": {"all": len(want) * ndays, "full": sum(s == "full" for s in keys.values()), "shift": sum(s == "shift" for s in keys.values())}}
    if kind == "geo":
        out["zones_total"] = len(zones)
        out["missed"] = sorted(({"id": z.id, "name": names[z.id], "path": paths[z.id]} for z in zones if z.id not in seen), key=lambda x: (x["path"], x["name"]))
    if cmp:
        o, s = sum(c[0] for c in cmp.values()), sum(c[1] for c in cmp.values())
        out["diff"] = {"own": round(o, 1), "smart": round(s, 1), "days": sum(c[2] for c in cmp.values()), "pct": round(abs(o - s) / s * 100, 1) if s else None,
                       "rows": [{"plate": want[v].plate, "own": round(c[0], 1), "smart": round(c[1], 1), "days": c[2]} for v, c in
                                sorted(cmp.items(), key=lambda x: want[x[0]].plate)]}
    return out


TITLES = {"geo": "Geozonaga kirish-chiqish", "trips": "Reyslar", "stops": "To'xtashlar", "speed": "Tezlik oshishi"}
BANDS = ("65–75", "76–90", "91+")


async def export(db: AsyncSession, user: User, kind: str, district_id: int, vehicle_ids: list[int], t_from: str, t_to: str, folder_id: int | None,
                 min_s: int) -> bytes:
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font
    d = await view(db, user, kind, district_id, vehicle_ids, t_from, t_to, folder_id, min_s)
    clock = lambda t: datetime.fromtimestamp(t, texnika.TZ).strftime("%d.%m.%Y %H:%M:%S")  # noqa: E731
    zone = lambda z: d["zones"].get(z, {"name": "", "path": ""})  # noqa: E731
    heads = {"geo": ["Mashina", "Geozona", "Guruh yo'li", "Kirish", "Chiqish", "Ichida", "Masofa ichida, km"],
             "trips": ["Mashina", "Boshlandi", "Tugadi", "Davomiyligi", "Km", "Eng katta tezlik", "Yo'lda turgan"],
             "stops": ["Mashina", "Boshlandi", "Tugadi", "Davomiyligi", "Geozona", "Kenglik", "Uzunlik"],
             "speed": ["Mashina", "Vaqti", "Tezlik, km/soat", "Oralig'i", "Kenglik", "Uzunlik"]}
    wb, used = Workbook(), set()
    ws = wb.active
    ws.title = sheet_name(used, TITLES[kind], "Hisobot")
    ws.append(heads[kind])
    for r in d["rows"]:
        p, dur = d["vehicles"].get(r["vid"], ""), trails._dur(r["t1"] - r["t0"]) if "t1" in r else ""
        ws.append({"geo": lambda: [p, text(zone(r["z"])["name"]), text(zone(r["z"])["path"]), clock(r["t0"]), clock(r["t1"]), dur, r["km"]],
                   "trips": lambda: [p, clock(r["t0"]), clock(r["t1"]), dur, r["km"], r["vmax"], trails._dur(r["idle"])],
                   "stops": lambda: [p, clock(r["t0"]), clock(r["t1"]), dur, text(zone(r["z"])["name"]), *r["a"]],
                   "speed": lambda: [p, clock(r["t0"]), r["v"], BANDS[r["band"]], *r["a"]]}[kind]())
    if kind == "geo":
        m = wb.create_sheet("Borilmagan")
        m.append(["Geozona", "Guruh yo'li"])
        for z in d["missed"]:
            m.append([text(z["name"]), text(z["path"])])
    if d.get("diff"):
        m = wb.create_sheet("SmartGPS bilan farq")
        m.append(["Mashina", "O'z hisobimiz", "SmartGPS", "Kun"])
        for x in d["diff"]["rows"]:
            m.append([x["plate"], x["own"], x["smart"], x["days"]])
    for w in wb.worksheets:
        for c in w[1]:
            c.font = Font(bold=True)
            w.column_dimensions[c.column_letter].width = 22
        w.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
