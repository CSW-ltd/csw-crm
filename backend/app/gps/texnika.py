"""Texnika kunlik hisoboti (GPS PR-F) — gps-worker. FAQAT O'QISH (SmartGPS).

Windows agentidagi `texnika_hisobot.py` qoidalari AYNAN ko'chirilgan:
- smena — har mashinaning o'zi: birinchi harakatdan (>5 km/soat) to'xtagan kunining oxirigacha `min_km` dan ko'p yurmagan
  to'xtashgacha; tungi smena boshlangan kuniga yoziladi; kun hali tugamagan bo'lsa — 3 soatdan uzun to'xtash tugash sanaladi;
- smena oralig'ida tumanning ikki SmartGPS shabloni bajariladi (`report/exec_report`, til ru): motochas (Моточасы, Газ
  заправка, Полигон, Поездки, Стоянка более 10 минут) va tezlik (Кол-во, Макс. скорость);
- tezlik oraliqlari 65–75 / 76–90 / 91+ (agent e2e3f9b): har buzilish eng katta tezligi bo'yicha — hisobotning eng pastki
  qatorlaridan; qatorlar jamlangan yoki jami «Кол-во» ga teng bo'lmasa — GPS izidan (uzluksiz bo'lak, nuqtalar orasi ≤ 120 s);
- turib qolgan kunlar — oxirgi harakatdan beri (GPS tarixidan bir marta orqaga qarab topiladi, keyin har kuni yuritiladi).
Kun ichida 06:05–18:05 har soatda, ertasi 10:05 da yakuniy (sozlamalar — app/services/gps/cov_settings.py)."""
import bisect
import json
import logging
import math
import re
import zlib
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.gps import alerts, feeds, objects, tokens
from app.gps.client import GpsError, WialonClient
from app.models import GpsSource, Vehicle, VehicleDay, VehicleDayTrack, VehicleIdle
from app.services import schedule
from app.services.gps import cov_settings, transfers, yearly

log = logging.getLogger("gps_worker.texnika")
TZ = timezone(timedelta(hours=5))
MOVE_KMH = 5   # shundan tez — harakatda
STOP_KMH = 3   # shundan sekin — to'xtab turibdi
IDLE_MAX_DAYS = 1200  # oxirgi xabardan orqaga qarab
IDLE_PER_TICK = 2  # bir aylanishda (5 daqiqa) nechta mashinaning oxirgi harakati tarixdan qidiriladi
MAX_KMH = 200  # undan tez «yurish» — GPS sakrashi


# ---------------------------------------------------------------- hisobot jadvallarini o'qish (agentdagidek)
def _n(s) -> str:
    return re.sub(r"[^0-9a-zа-яёўқғҳ]", "", str(s or "").split("|")[0].lower())


def cell_text(v) -> str:
    if isinstance(v, dict):
        return str(v.get("t", ""))
    return "" if v is None else str(v)


def to_num(v):
    m = re.search(r"-?\d+(?:[.,]\d+)?", cell_text(v).replace(" ", "").replace(" ", ""))
    return float(m.group(0).replace(",", ".")) if m else None


def to_secs(v):
    """«5:23:10», «1 д 2:03:00», «45 мин», «0:12» → soniya."""
    t = cell_text(v).strip()
    if not t:
        return None
    days = 0
    m = re.match(r"^(\d+)\s*(?:д|d|дн\.?|days?)\s+(.*)$", t)
    if m:
        days, t = int(m.group(1)), m.group(2)
    m = re.match(r"^(\d+):(\d{2})(?::(\d{2}))?$", t)
    if m:
        return days * 86400 + int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)
    m = re.match(r"^(\d+)\s*(?:мин|min)", t)
    if m:
        return days * 86400 + int(m.group(1)) * 60
    return None


def parse_ts(v):
    """Hisobot katagidagi sana-vaqt → epoch («18.11.2026 07:22:44» yoki {"t":..., "v": epoch})."""
    if isinstance(v, dict):
        for k in ("v", "y"):
            x = v.get(k)
            if isinstance(x, (int, float)) and x > 1e9:
                return int(x)
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", cell_text(v))
    if m:
        d, mo, y, h, mi, s = (int(x or 0) for x in m.groups())
        return int(datetime(y, mo, d, h, mi, s, tzinfo=TZ).timestamp())
    return None


def col(header, *keys, exclude=()):
    hn = [str(h).strip().lower() for h in header]
    for k in keys:
        if k in hn:
            return hn.index(k)
    for k in keys:
        for i, h in enumerate(hn):
            if k in h and not any(x in h for x in exclude):
                return i
    return None


def tval(tbl, how, *names):
    """Jadvaldan qiymat: avval «Итого» (total), bo'lmasa qatorlar bo'yicha (yig'indi / eng katta / birinchi / oxirgi)."""
    if not tbl:
        return None
    ci = col(tbl["header"], *names)
    if ci is None:
        return None
    conv = {"sum": to_num, "max": to_num, "dur": to_secs, "first": parse_ts, "last": parse_ts}[how]
    tot = tbl["total"]
    if how in ("sum", "max", "dur") and ci < len(tot):
        v = conv(tot[ci])
        if v is not None and cell_text(tot[ci]).strip() not in ("", "-----"):
            return v
    vals = [conv(r["c"][ci]) for r in tbl["rows"] if ci < len(r.get("c") or [])]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    if how in ("sum", "dur"):
        return sum(vals)
    if how == "max":
        return max(vals)
    return min(vals) if how == "first" else max(vals)


def pick(tables, label):
    want = _n(label)
    return next((t for t in tables if _n(t["label"]) == want), None) or \
        next((t for t in tables if want and want in _n(t["label"])), None)


def _leaves(rows) -> list:
    """Ichma-ich qatorlardan eng pastki (bitta hodisa) qatorlar."""
    out = []
    for r in rows or []:
        if r.get("r"):
            out += _leaves(r["r"])
        else:
            out.append(r)
    return out


async def exec_tables(c: WialonClient, res_id: int, tpl_id: int, obj_id: int, t0: int, t1: int, deep: bool = False) -> list[dict]:
    """Shablonni bitta obyekt uchun bajaradi: [{label, header, rows, total, level[, leaves]}]. Natija sessiyadan darhol tozalanadi.
    deep=True — har jadvalning eng pastki qatorlari ham (masalan, har bir tezlik buzilishi)."""
    try:
        await c.call("render/set_locale", {"tzOffset": 5 * 3600, "language": "ru"}, retries=1)
    except GpsError:
        pass
    out = []
    try:
        ex = await c.call("report/exec_report", {"reportResourceId": res_id, "reportTemplateId": tpl_id,
                                                 "reportObjectId": obj_id, "reportObjectSecId": 0,
                                                 "interval": {"from": int(t0), "to": int(t1), "flags": 0}})
        for i, t in enumerate((ex or {}).get("reportResult", {}).get("tables", []) or []):
            rows, leaves = [], None
            if t.get("rows"):
                rows = await c.call("report/select_result_rows", {"tableIndex": i, "config": {
                    "type": "range", "data": {"from": 0, "to": t["rows"] - 1, "level": max(1, t.get("level", 1) - 1)}}}) or []
                if deep:
                    full = rows if t.get("level", 1) <= 1 else await c.call("report/select_result_rows", {"tableIndex": i, "config": {
                        "type": "range", "data": {"from": 0, "to": t["rows"] - 1, "level": t.get("level", 1)}}}) or []
                    leaves = _leaves(full)
            out.append({"label": t.get("label", ""), "header": t.get("header") or [], "rows": rows, "total": t.get("total") or [],
                        "level": t.get("level", 1), "leaves": leaves})
    finally:
        try:
            await c.call("report/cleanup_result", {}, retries=1)
        except GpsError:
            pass
    return out


def moto_values(mt: list[dict]) -> dict:
    v = {}
    m = pick(mt, "Моточасы")
    v["boshi"] = tval(m, "first", "начало")
    v["oxiri"] = tval(m, "last", "конец")
    v["umumiy"] = tval(m, "dur", "общее время")
    v["turish"] = tval(m, "dur", "длительность стоянки", "стоянки")
    v["motor"] = tval(m, "dur", "моточасы")
    v["harakat"] = tval(m, "dur", "в движении")
    v["xolostoy"] = tval(m, "dur", "холостой ход")
    v["gaz"] = tval(pick(mt, "Газ заправка"), "sum", "посещений", "посещения")
    v["poligon"] = tval(pick(mt, "Полигон"), "sum", "посещений", "посещения")
    tr = pick(mt, "Поездки")
    v["probeg"] = tval(tr, "sum", "пробег")
    v["yoqilgi"] = tval(tr, "sum", "потрачено по нормам", "потрачено по норме", "по норм")
    st = pick(mt, "Стоянка более 10 минут")
    v["toxtash_soni"] = tval(st, "sum", "кол-во", "количество")
    if v["toxtash_soni"] is None and st:
        v["toxtash_soni"] = len(st["rows"])
    v["toxtash_vaqt"] = tval(st, "dur", "длительность")
    return v


# Tezlik oraliqlari (km/soat): 65–75, 76–90, 91+ — har bir buzilish eng katta tezligi bo'yicha
BANDS = ("65–75", "76–90", "91+")


def band_of(v) -> int:
    v = round(v)
    return 0 if v <= 75 else 1 if v <= 90 else 2


def bands_from_report(t, limit=65):
    """Hisobotning har bir buzilish qatoridan oraliqlar. Qatorlar kunlik jami bo'lsa (Кол-во > 1) — None (izdan sanaladi).
    Buzilish bo'lmagan qatorlar (Кол-во = 0, tezlik bo'sh yoki < limit — masalan «0 km/h») hisobga olinmaydi."""
    if not t or t.get("leaves") is None:
        return None
    ci_v = col(t["header"], "макс. скорость", "максимальная скорость", "макс")
    ci_n = col(t["header"], "кол-во", "количество")
    if ci_v is None:
        return None
    out = [0, 0, 0]
    for r in t["leaves"]:
        c = r.get("c") or []
        n = to_num(c[ci_n]) if ci_n is not None and ci_n < len(c) else 1
        v = to_num(c[ci_v]) if ci_v < len(c) else None
        if v is None or v < limit or n == 0:  # «65 км/ч» ham buzilish (65–75 oralig'i; agent 2acedd6)
            continue
        if n is not None and n > 1:
            return None
        out[band_of(v)] += 1
    return out


def bands_from_track(msgs, t0, t1, limit=65, gap=120):
    """GPS izidan: tezlik limit'dan oshgan har bir uzluksiz bo'lak — bitta buzilish, eng katta tezligi bo'yicha oraliq."""
    out, peak, last_t = [0, 0, 0], None, None
    for t, _x, _y, v in msgs:
        if t < t0 or t > t1:
            continue
        if v > limit and (peak is None or last_t is None or t - last_t <= gap):
            peak = max(peak or 0, v)
        else:
            if peak is not None:
                out[band_of(peak)] += 1
            peak = v if v > limit else None
        last_t = t
    if peak is not None:
        out[band_of(peak)] += 1
    return out


def speed_events(msgs, t0, t1, limit=65, gap=120) -> list[list]:
    """Har bir tezlik buzilishi: [boshlanish epoch, eng katta tezlik, o'sha lahza epoch, lat, lng] — bands_from_track bilan
    aynan bir xil bo'laklash. Nuqta — eng katta tezlik qayd etilgan joy (xaritada shu ko'rsatiladi)."""
    out, peak, start, last_t = [], None, None, None  # peak = (tezlik, t, lat, lng)

    def close():
        if peak is not None:
            out.append([int(start), int(round(peak[0])), int(peak[1]), round(peak[2], 6), round(peak[3], 6)])

    for t, x, y, v in msgs:
        if t < t0 or t > t1:
            continue
        if v > limit and (peak is None or last_t is None or t - last_t <= gap):
            if peak is None:
                start = t
            if peak is None or v > peak[0]:
                peak = (v, t, y, x)
        else:
            close()
            peak, start = ((v, t, y, x), t) if v > limit else (None, None)
        last_t = t
    close()
    return out


TRIP_JOIN_S = 900  # poligon bo'laklari orasida mahallaga kirmagan ≤15 daq — bitta qatnov


def trips_of(segs: list, t0: int | None = None) -> list[list[int]]:
    """Holat oraliqlari ([a, b, in|pol|out|no]) → poligon reyslari [yo'lga chiqqan, poligonga kirgan, poligondan chiqqan, poligonda s].
    Yo'lga chiqqan — biriktirilgan mahalladan oxirgi chiqqan vaqt; mahallaga kirmagan bo'lsa — oldingi poligondan chiqqan yoki
    smena boshi (t0). Mahallaga kirmay turib keyingi poligon bo'lagi ≤ TRIP_JOIN_S — o'sha reys (GPS uzilishi)."""
    trips: list[list[int]] = []
    start, inside_since_trip = t0, True
    for a, b, s in segs:
        if s == "in":
            start, inside_since_trip = b, True
        elif s == "pol":
            if trips and not inside_since_trip and a - trips[-1][2] <= TRIP_JOIN_S:
                trips[-1][2] = b
                trips[-1][3] += b - a
            else:
                trips.append([start if start is not None else a, a, b, b - a])
            start, inside_since_trip = b, False
    return trips


def pack_track(msgs, t0: int, t1: int, beat: int | None = None) -> tuple[int, bytes]:
    """Smena izi: (nuqtalar soni, siqilgan farqlar). Turgan joyidagi takror nuqtalar (≤3 km/soat, 15 m ichida) tashlanadi;
    beat — turgan bo'lsa ham shuncha soniyada bitta nuqta qoladi (Treklar: signal uzilishini turishdan ajratish uchun)."""
    pts, last = [], None
    inside = [m for m in msgs if t0 <= m[0] <= t1]
    row = lambda m: (int(m[0]), round(m[2] * 1e5), round(m[1] * 1e5), round(m[3]))  # noqa: E731
    for i, m in enumerate(inside):
        prev = inside[i - 1] if i else None
        if last is None or i == len(inside) - 1 or m[3] > STOP_KMH or hav(last, m) > 15 or (beat and (
                m[0] - last[0] >= beat or prev[3] > STOP_KMH)):  # beat: to'xtash boshi va oxiri aniq qolsin
            if beat and prev is not None and prev is not last and m[3] > STOP_KMH:
                pts.append(row(prev))
            pts.append(row(m))
            last = m
    prev, rows = (0, 0, 0), []
    for t, la, lo, v in pts:
        rows.append([t - prev[0], la - prev[1], lo - prev[2], v])
        prev = (t, la, lo)
    return len(pts), zlib.compress(json.dumps(rows, separators=(",", ":")).encode(), 9)


def unpack_track(data: bytes) -> list[tuple[int, float, float, int]]:
    """[(epoch, lat, lng, km/soat)]"""
    out, t, la, lo = [], 0, 0, 0
    for dt, dla, dlo, v in json.loads(zlib.decompress(data)):
        t, la, lo = t + dt, la + dla, lo + dlo
        out.append((t, la / 1e5, lo / 1e5, v))
    return out


def speed_values(tz: list[dict], limit: float = 65) -> dict:
    """tezlik_soni, maxv va (hisobotdan chiqsa) tezlik_oraliq; chiqmasa — run_day GPS izidan to'ldiradi."""
    t = next((x for x in tz if col(x["header"], "макс. скорость") is not None and col(x["header"], "кол-во") is not None), None) \
        or next((x for x in tz if col(x["header"], "макс. скорость", "макс") is not None), None)
    v = {"tezlik_soni": tval(t, "sum", "кол-во", "количество"),
         "maxv": tval(t, "max", "макс. скорость", "максимальная скорость", "макс")}
    b = bands_from_report(t, limit)
    if b is not None and sum(b) != int(round(v.get("tezlik_soni") or 0)):
        log.warning("tezlik oraliqlari jami (%s) «Кол-во» (%s) bilan mos emas — GPS izidan sanaladi", sum(b), v.get("tezlik_soni"))
        b = None
    if b is not None:
        v["tezlik_oraliq"], v["tezlik_manba"] = b, "hisobot"
    elif not v.get("tezlik_soni"):
        v["tezlik_oraliq"], v["tezlik_manba"] = [0, 0, 0], "hisobot"
    return v


# ---------------------------------------------------------------- smena va harakat
def hav(a, b) -> float:
    """Ikki GPS nuqta orasidagi masofa (m); nuqta = (t, lon, lat, tezlik)."""
    R = 6371000.0
    la1, la2 = math.radians(a[2]), math.radians(b[2])
    dla, dlo = la2 - la1, math.radians(b[1] - a[1])
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(h)))


def midnight(ts: int) -> int:
    d = datetime.fromtimestamp(ts, TZ).date()
    return int(datetime(d.year, d.month, d.day, tzinfo=TZ).timestamp())


def day_start(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=TZ).timestamp())


def shift_for_day(msgs, day: date, now: int, min_km: float):
    """(boshi, oxiri, davom_etmoqda) — shu kuni BOSHLANGAN smena; yo'q bo'lsa None."""
    if len(msgs) < 2:
        return None
    lim = min_km * 1000
    mov = [m[3] > MOVE_KMH for m in msgs]
    cum = [0.0]
    for i in range(1, len(msgs)):
        a, b = msgs[i - 1], msgs[i]
        cum.append(cum[-1] + (hav(a, b) if (a[3] > STOP_KMH or b[3] > STOP_KMH) else 0.0))  # turganda GPS «sakrashi» emas
    ts_ = [m[0] for m in msgs]

    def end_from(i0):
        for i in range(i0, len(msgs)):
            if mov[i] and (i + 1 == len(msgs) or not mov[i + 1]):
                d_end = midnight(msgs[i][0]) + 86400
                j = bisect.bisect_right(ts_, d_end) - 1
                if d_end > now and j == len(msgs) - 1:
                    if cum[j] - cum[i] <= lim and now - msgs[i][0] >= 3 * 3600:
                        return i
                    continue
                if cum[j] - cum[i] <= lim:
                    return i
        return None

    d0 = day_start(day)
    d1 = d0 + 86400
    start_from = d0
    ip = next((i for i, m in enumerate(msgs) if mov[i] and d0 - 86400 <= m[0] < d0), None)
    if ip is not None:
        ie = end_from(ip)
        if ie is None:
            return None  # kechagi smena hali tugamagan
        start_from = max(d0, msgs[ie][0] + 1)
    i0 = next((i for i, m in enumerate(msgs) if mov[i] and start_from <= m[0] < d1), None)
    if i0 is None:
        return None
    ie = end_from(i0)
    if ie is None:
        return (msgs[i0][0], min(now, msgs[-1][0]), True)
    return (msgs[i0][0], msgs[ie][0], False)


def timeline(msgs, t0: int, t1: int, gap: int = 600) -> list[list]:
    """Smena chizig'i: [[boshi, oxiri, "mv"|"st"]] — harakat (>5 km/soat) / to'xtash; GPS uzilishi — bo'sh."""
    out: list[list] = []
    for a, b in zip(msgs, msgs[1:]):
        if b[0] <= t0 or a[0] >= t1 or b[0] - a[0] > gap:
            continue
        k = "mv" if (a[3] > MOVE_KMH or b[3] > MOVE_KMH) else "st"
        s, e = max(a[0], t0), min(b[0], t1)
        if out and out[-1][2] == k and out[-1][1] >= s - 1:
            out[-1][1] = e
        else:
            out.append([s, e, k])
    return [x for x in out if x[1] - x[0] >= 60 or x[2] == "mv"]


def _real(a, b) -> bool:
    """Ikki nuqta orasi haqiqiy yurish: tezlik bor va GPS «sakrashi» emas."""
    return (a[3] > STOP_KMH or b[3] > STOP_KMH) and hav(a, b) <= MAX_KMH / 3.6 * max(b[0] - a[0], 1)


def track_km(msgs, t0: int, t1: int) -> float:
    """SmartGPS hisobotida masofa bo'lmaganda — smena izidan (km)."""
    ms = [m for m in msgs if t0 <= m[0] <= t1]
    return round(sum(hav(a, b) for a, b in zip(ms, ms[1:]) if _real(a, b)) / 1000, 2)


def moved_days(msgs, min_km: float) -> list[date]:
    per: dict[date, float] = {}
    for a, b in zip(msgs, msgs[1:]):
        if _real(a, b):
            k = datetime.fromtimestamp(a[0], TZ).date()
            per[k] = per.get(k, 0) + hav(a, b)
    return [d for d, v in per.items() if v > min_km * 1000]


async def last_move_date(c: WialonClient, uid: int, before_ts: int, min_km: float) -> tuple[date | None, date | None]:
    """(oxirgi marta — kunda min_km dan ko'p — yurgan kun, tarixdagi eng eski xabar kuni) — GPS tarixidan 30 kunlik bo'laklar bilan
    orqaga qarab. Yurgani topilmasa ikkinchisi — «kamida shu kundan beri turibdi»."""
    try:
        it = (await c.call("core/search_item", {"id": uid, "flags": 0x00000401})).get("item") or {}
        last_msg = (it.get("lmsg") or {}).get("t") or (it.get("pos") or {}).get("t")
    except GpsError:
        last_msg = None
    t_hi = min(before_ts, int(last_msg)) + 1 if last_msg else before_ts
    stop = t_hi - IDLE_MAX_DAYS * 86400  # oxirgi xabari juda eski bo'lsa ham tarixi qidiriladi
    empty, oldest = 0, None
    while t_hi > stop:
        t_lo = t_hi - 30 * 86400
        ms = await c.messages(uid, t_lo, t_hi)
        if not ms:
            empty += 1
            if empty >= 3 and not last_msg:
                break
            t_hi = t_lo
            continue
        empty = 0
        oldest = datetime.fromtimestamp(ms[0][0], TZ).date()
        days = moved_days(ms, min_km)
        if days:
            return max(days), oldest
        t_hi = t_lo
    return None, oldest


# ---------------------------------------------------------------- worker aylanishi
def _templates(resources: list[dict], src: GpsSource) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    tp = objects.templates_of(src)
    find = lambda k: objects.find_template(resources, tp[k]) if tp.get(k) else None  # noqa: E731
    return find("texnika"), find("tezlik")


class Trace:
    """GPS izidan olinadigan tafsilotlar (xaritada ko'rsatiladi): buzilish nuqtalari, poligon reyslari, smenaning aniq izi."""

    def __init__(self, borders: dict[int, tuple], poligon: list[tuple], limit: float, gap: int):
        self.borders, self.poligon, self.limit, self.gap = borders, poligon, limit, gap

    @classmethod
    async def load(cls, db: AsyncSession, district_id: int, st: dict) -> "Trace":
        from app.gps import coverage
        pol = await coverage.poligon_areas(db, district_id)
        ms = await coverage.structure(db, district_id) if pol else {}
        return cls({i: m["chegara"] for i, m in ms.items() if m["chegara"]}, pol, float(st["tex_speed_limit"]), int(st["gap_s"]))

    async def apply(self, db: AsyncSession, vehicle_id: int, day: date, msgs, t0: int, t1: int, mahalla_ids: list[int], vals: dict) -> None:
        vals["tezlik_list"] = speed_events(msgs, t0, t1, self.limit)
        if self.poligon:  # admin poligon geozonasini tanlagan
            inside = [m for m in msgs if t0 <= m[0] <= t1]
            segs = alerts.segments(inside, [self.borders[i] for i in mahalla_ids if i in self.borders], t0, t1, self.gap, self.poligon)
            vals["reyslar"] = trips_of(segs, t0)
        n, data = pack_track(msgs, t0, t1)
        row = await db.get(VehicleDayTrack, (vehicle_id, day))
        if row is None:
            db.add(VehicleDayTrack(vehicle_id=vehicle_id, day=day, n=n, data=data))
        else:
            row.n, row.data = n, data
        vals["iz"] = 1


class Runner:
    """Har soatlik texnika hisobi. O'z SmartGPS sessiyasi (app.gps.live.LivePoller)."""

    def __init__(self, poller):
        self.poller = poller
        self.ran: dict[tuple[int, date], int] = {}  # (tuman, kun) → oxirgi hisob soati (-1 — yakunlangan)
        self.year_from: str | None = None  # yillik hisob shu boshlanish oyi bilan to'liq yig'ilgan
        self.traced: set[tuple[int, date, bool]] = set()  # izi to'ldirilgan (yoki urinib ko'rilgan) o'tgan kunlar
        self.trace_errors = 0  # oxirgi trace_day'da SmartGPS javob bermagan mashinalar
        self.retry: dict[tuple[int, date, bool], tuple[int, datetime]] = {}  # xato kun: (urinishlar, keyingi urinish vaqti)
        self.refit: set[tuple[int, date]] = set()  # T1: masofasi qayta tekshirilgan o'tgan kunlar
        self.idle_tried: set[tuple[int, date]] = set()  # T1c: bugun oxirgi harakati qidirilgan mashinalar
        self.tried: set[tuple[int, date]] = set()  # G2: avtomatik to'ldirishda olingan o'tgan kunlar

    async def run_day(self, db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict:
        now = now or utcnow()
        now_ts = int(now.replace(tzinfo=timezone.utc).timestamp())
        st = await cov_settings.get(db)
        min_km = float(st["tex_min_km"])
        fh, fm = cov_settings.hm(st["final_at"])
        final = now_ts >= day_start(day + timedelta(days=1)) + fh * 3600 + fm * 60
        vehicles = await transfers.members(db, district_id, day, active_only=True)  # ko'chirilgani — ko'chirilgan kunigacha eski tumanda
        sched = {r.vehicle_id: r for r in await schedule.owner_rows(db, district_id, day)}  # hasharga berilgani ham
        links = await feeds.links(db, district_id, [v.id for v in vehicles])  # o'z ulanishi, bo'lmasa obyektni ko'radigan boshqasi
        own = await feeds.own_source(db, district_id)  # hisobot shablonlari nomlari — tumanning o'z ulanishidan
        old = {r.vehicle_id: r for r in (await db.execute(select(VehicleDay).where(
            VehicleDay.vehicle_id.in_([v.id for v in vehicles] or [-1]), VehicleDay.day == day))).scalars()}
        moved: list[int] = []
        tpl_cache: dict[int, tuple] = {}
        trace: Trace | None = None
        d0 = day_start(day)
        stats = {"vehicles": 0, "went": 0, "errors": 0}
        for v in vehicles:
            row = old.get(v.id) or VehicleDay(district_id=district_id, day=day, vehicle_id=v.id)
            row.district_id = district_id  # ko'chirish kuni ertalab eski tumanda yozilgan qator — endi shu tumanda
            row.computed_at, row.final, row.error = now, final, None
            link = links.get(v.id)
            vals: dict = {}
            sh = None
            segs: list = []
            if link is None:  # GPS o'rnatilmagan — yurgan-yurmagani ish jadvali bo'yicha
                row.has_gps, row.went = False, v.id in sched
            else:
                src, uid = link
                row.has_gps = True
                try:
                    c = await self.poller._client(db, src)
                    msgs = await c.messages(uid, d0 - 86400, min(now_ts, d0 + 2 * 86400))
                    sh = shift_for_day(msgs, day, now_ts, min_km)
                    if sh:
                        if src.id not in tpl_cache:
                            tpl_cache[src.id] = _templates(await c.search("avl_resource", 0x2001), own or src)
                        moto, speed = tpl_cache[src.id]
                        if moto:
                            vals.update(moto_values(await exec_tables(c, *moto, uid, sh[0] - 60, sh[1] + 60)))
                        if speed:
                            vals.update(speed_values(await exec_tables(c, *speed, uid, sh[0] - 60, sh[1] + 60, deep=True),
                                                     float(st["tex_speed_limit"])))
                        if vals and "tezlik_oraliq" not in vals:
                            vals["tezlik_oraliq"] = bands_from_track(msgs, sh[0], sh[1], float(st["tex_speed_limit"]))
                            vals["tezlik_manba"] = "iz"
                        if trace is None:
                            trace = await Trace.load(db, district_id, st)
                        await trace.apply(db, v.id, day, msgs, sh[0], sh[1], sched[v.id].mahalla_ids if v.id in sched else [], vals)
                        segs = timeline(msgs, sh[0], sh[1], int(st["gap_s"]))
                    km = vals.get("probeg")
                    if sh and km is None:  # hisobotda masofa yo'q — bitta GPS sakrashi «yurgan kun» bo'lib qolmasin
                        km = vals["izkm"] = track_km(msgs, sh[0], sh[1])
                    row.went = bool(sh) and km >= min_km  # yurmaganining oxirgi harakati — alohida, `find_idle`
                except GpsError as e:
                    await self.poller._drop(src.id)
                    row.error = str(e)[:300]
                    stats["errors"] += 1
            row.shift_start = datetime.fromtimestamp(sh[0], tz=timezone.utc).replace(tzinfo=None) if sh else None
            row.shift_end = datetime.fromtimestamp(sh[1], tz=timezone.utc).replace(tzinfo=None) if sh else None
            row.shift_open = bool(sh and sh[2])
            row.report = json.dumps(vals, separators=(",", ":"))
            row.timeline = json.dumps(segs, separators=(",", ":"))
            if row.went:
                moved.append(v.id)
                stats["went"] += 1
            db.add(row)
            stats["vehicles"] += 1
        await db.flush()
        # vehicle_idle faqat oxirida: SmartGPS javobini kutayotganda qatorlar qulflanib, xodimning saqlashini to'xtatmasin
        idle = {r.vehicle_id: r for r in (await db.execute(select(VehicleIdle).where(VehicleIdle.vehicle_id.in_(moved or [-1]))
                                                           .execution_options(populate_existing=True))).scalars()}
        for vid in moved:
            rec = idle.get(vid)
            if rec is None:
                rec = VehicleIdle(vehicle_id=vid, checked=True)
                db.add(rec)
            if rec.last_move is None or rec.last_move < day:
                rec.last_move, rec.checked, rec.updated_at = day, True, now
        await db.flush()
        await yearly.refresh(db, [v.id for v in vehicles], day)  # oylik yig'indi («Mening mashinalarim» yillik hisobi)
        await db.commit()
        stats["final"] = final
        return stats

    async def trace_day(self, db: AsyncSession, district_id: int, day: date) -> int:
        """Avval hisoblangan kunga faqat iz tafsilotlarini qo'shadi (SmartGPS hisobotlari qayta bajarilmaydi, jami raqamlar va
        smena o'zgarmaydi). GPS tarixi yo'q bo'lsa — `iz: 0` (qayta urinilmaydi). Qaytaradi: to'ldirilgan mashinalar."""
        st = await cov_settings.get(db)
        trace = await Trace.load(db, district_id, st)
        rows = list((await db.execute(select(VehicleDay).where(VehicleDay.district_id == district_id, VehicleDay.day == day,
                                                                  *no_trace(bool(trace.poligon))))).scalars())
        sched = {r.vehicle_id: r for r in await schedule.owner_rows(db, district_id, day)}  # hasharga berilgani ham
        links = await feeds.links(db, district_id, [r.vehicle_id for r in rows])
        n = self.trace_errors = 0
        for r in rows:
            lk = links.get(r.vehicle_id)
            if lk is None:
                continue
            src, uid = lk
            t0, t1 = (int(x.replace(tzinfo=timezone.utc).timestamp()) for x in (r.shift_start, r.shift_end))
            try:
                msgs = await (await self.poller._client(db, src)).messages(uid, t0, t1)
            except GpsError as e:
                await self.poller._drop(src.id)
                log.warning("iz %s %s mashina %s: %s", district_id, day, r.vehicle_id, e)
                self.trace_errors += 1
                continue
            vals = json.loads(r.report or "{}")
            if msgs:
                await trace.apply(db, r.vehicle_id, day, msgs, t0, t1, sched[r.vehicle_id].mahalla_ids if r.vehicle_id in sched else [], vals)
                n += 1
            else:
                vals["iz"] = 0
            r.report = json.dumps(vals, separators=(",", ":"))
        await db.commit()
        return n

    async def find_idle(self, db: AsyncSession, district_id: int, now: datetime | None = None, limit: int = IDLE_PER_TICK) -> int:
        """Yurmagan mashinalarning oxirgi harakat sanasini GPS tarixidan bir marta topadi (keyin run_day yuritadi). Uzoq turgan bittasiga
        o'nlab so'rov ketadi — shuning uchun bir aylanishda ko'pi `limit` mashina, har biri alohida commit: birinchi kunda SmartGPS'ga
        yuklama bo'linadi, uzilsa topilgani saqlanadi. Xato bergani shu kuni qayta so'ralmaydi. Qaytaradi: topilganlar."""
        now = now or utcnow()
        now_ts = int(now.replace(tzinfo=timezone.utc).timestamp())
        today = now.replace(tzinfo=timezone.utc).astimezone(TZ).date()
        self.idle_tried = {k for k in self.idle_tried if k[1] == today}
        min_km = float((await cov_settings.get(db))["tex_min_km"])
        top = select(VehicleDay.vehicle_id, func.max(VehicleDay.day).label("d")).where(VehicleDay.district_id == district_id).group_by(
            VehicleDay.vehicle_id).subquery()
        ids = list((await db.execute(select(VehicleDay.vehicle_id).join(top, (top.c.vehicle_id == VehicleDay.vehicle_id) & (top.c.d == VehicleDay.day))
                                     .join(Vehicle, Vehicle.id == VehicleDay.vehicle_id)
                                     .outerjoin(VehicleIdle, VehicleIdle.vehicle_id == VehicleDay.vehicle_id)
                                     .where(Vehicle.is_active.is_(True), Vehicle.district_id == district_id, VehicleDay.has_gps.is_(True),
                                            VehicleDay.went.is_(False), VehicleDay.error.is_(None),
                                            VehicleIdle.vehicle_id.is_(None) | VehicleIdle.checked.is_(False))
                                     .order_by(VehicleDay.vehicle_id))).scalars())
        ids = [i for i in ids if (i, today) not in self.idle_tried][:limit]
        links, n = await feeds.links(db, district_id, ids), 0
        for vid in ids:
            self.idle_tried.add((vid, today))
            if vid not in links:
                continue
            src, uid = links[vid]
            try:
                c = await self.poller._client(db, src)
                await db.commit()  # qidiruv uzoq — bu vaqtda tranzaksiya ochiq turmaydi
                found, oldest = await last_move_date(c, uid, min(now_ts, day_start(today)), min_km)
            except GpsError as e:
                await self.poller._drop(src.id)
                log.warning("oxirgi harakat: mashina %s: %s", vid, e)
                continue
            rec = await db.get(VehicleIdle, vid, populate_existing=True)
            if rec is None:
                rec = VehicleIdle(vehicle_id=vid)
                db.add(rec)
            if not (rec.checked and rec.last_move):  # qidiruv paytida yurgan bo'lsa — o'shanisi yangiroq
                rec.last_move, rec.min_since, rec.checked, rec.updated_at = found, None if found else oldest, True, now
            await db.commit()
            n += 1
        return n

    async def refit_day(self, db: AsyncSession, district_id: int, day: date) -> int:
        """T1: SmartGPS hisobotida masofasi bo'lmagan «yurgan» kunlar — masofa GPS izidan (`izkm`); min km'dan kam bo'lsa «yurmagan»ga
        o'tadi va oxirgi harakat sanasi tarixdan qayta qidiriladi. Tarixi yo'q kun o'zgarmaydi (`izkm: null`). Qaytaradi: tuzatilganlar."""
        min_km = float((await cov_settings.get(db))["tex_min_km"])
        rows = list((await db.execute(select(VehicleDay).where(VehicleDay.district_id == district_id, VehicleDay.day == day, *NO_KM))).scalars())
        links = await feeds.links(db, district_id, [r.vehicle_id for r in rows])
        fixed = []
        for r in rows:
            km = None
            if r.vehicle_id in links and r.shift_start and r.shift_end:
                src, uid = links[r.vehicle_id]
                t0, t1 = (int(x.replace(tzinfo=timezone.utc).timestamp()) for x in (r.shift_start, r.shift_end))
                try:
                    msgs = await (await self.poller._client(db, src)).messages(uid, t0, t1)
                except GpsError as e:  # keyingi ishga tushishda qayta uriniladi
                    await self.poller._drop(src.id)
                    log.warning("masofa %s %s mashina %s: %s", district_id, day, r.vehicle_id, e)
                    continue
                km = track_km(msgs, t0, t1) if msgs else None
            r.report = json.dumps(json.loads(r.report or "{}") | {"izkm": km}, separators=(",", ":"))
            if km is not None and km < min_km:
                r.went = False
                fixed.append(r.vehicle_id)
        for rec in (await db.execute(select(VehicleIdle).where(VehicleIdle.vehicle_id.in_(fixed or [-1])))).scalars():
            rec.checked = False
            if rec.last_move == day:
                rec.last_move = None
        await db.flush()
        if fixed:
            await yearly.refresh(db, fixed, day)
        await db.commit()
        return len(fixed)


def due_hour(loc: datetime, window: str) -> int | None:
    """Kun ichidagi hisob soati: oyna (06:05–18:05) ichida har soatning :05 dan keyin — o'sha soat; oxirgi hisobdan keyin —
    oxirgi soat (qayta hisoblanmaydi); oynadan oldin — None."""
    (h0, m0), (h1, m1) = cov_settings.window(window)
    if (loc.hour, loc.minute) < (h0, m0):
        return None
    h = loc.hour if loc.minute >= m0 else loc.hour - 1
    return min(h, h1)


async def _stale_day(sessionmaker: async_sessionmaker, district_id: int, today: date) -> date | None:
    """Joriy oyning tezlik oraliqlarisiz (eski versiyada hisoblangan) ishlagan kuni — bir aylanishda bittadan qayta olinadi."""
    async with sessionmaker() as db:
        rows = (await db.execute(select(VehicleDay.day, VehicleDay.report).where(
            VehicleDay.district_id == district_id, VehicleDay.day >= today.replace(day=1), VehicleDay.day < today,
            VehicleDay.went.is_(True), VehicleDay.has_gps.is_(True)).order_by(VehicleDay.day))).all()
    return next((d for d, rep in rows if '"tezlik_oraliq"' not in (rep or "")), None)


# T1: masofasiz «yurgan» deb yozilgan kunlar (SmartGPS hisobotida km bo'lmagan)
NO_KM = (VehicleDay.went.is_(True), VehicleDay.has_gps.is_(True), VehicleDay.report.not_like('%"probeg"%'), VehicleDay.report.not_like('%"izkm"%'))


async def _no_km_day(sessionmaker: async_sessionmaker, district_id: int, today: date, tried: set) -> date | None:
    """Masofasi tekshirilmagan eng yangi o'tgan kun (davr chegarasisiz) — bir aylanishda bittadan."""
    async with sessionmaker() as db:
        return (await db.execute(select(func.max(VehicleDay.day)).where(
            VehicleDay.district_id == district_id, VehicleDay.day < today, VehicleDay.day.not_in([d for did, d in tried if did == district_id]), *NO_KM))).scalar()


# Izi hali yozilmagan ishlagan kun (3-bosqichdan oldin hisoblangan)
def no_trace(poligon: bool) -> tuple:
    """Poligon geozonasi keyinroq tanlangan bo'lsa — reyslari ajratilmagan kunlar ham (GPS tarixi bor bo'lganlari)."""
    gap = VehicleDay.report.not_like('%"iz":%')
    if poligon:
        gap = or_(gap, and_(VehicleDay.report.like('%"iz":1%'), VehicleDay.report.not_like('%"reyslar":%')))
    return (VehicleDay.went.is_(True), VehicleDay.has_gps.is_(True), VehicleDay.shift_start.is_not(None), VehicleDay.shift_end.is_not(None), gap)


async def _untraced_day(sessionmaker: async_sessionmaker, district_id: int, today: date, traced: set) -> tuple[date, bool] | None:
    """Izsiz o'tgan kunlardan eng yangisi (oxirgi CATCHUP_DAYS kun) — bir aylanishda bittadan to'ldiriladi."""
    from app.gps import coverage
    async with sessionmaker() as db:
        pol = bool(await coverage.poligon_areas(db, district_id))
        skip = [d for did, d, p in traced if did == district_id and p == pol]
        d = (await db.execute(select(func.max(VehicleDay.day)).where(
            VehicleDay.district_id == district_id, VehicleDay.day >= today - timedelta(days=CATCHUP_DAYS), VehicleDay.day < today,
            VehicleDay.day.not_in(skip), *no_trace(pol)))).scalar()
    return (d, pol) if d else None


TRACE_TRIES, TRACE_RETRY = 6, timedelta(minutes=30)
CATCHUP_DAYS = 45  # G2: texnika grafikdan mustaqil — shu kun orqagacha hisoblanmagan kunlar avtomatik to'ldiriladi


async def _missing_day(sessionmaker: async_sessionmaker, district_id: int, today: date, tried: set) -> date | None:
    """Hisoblanmagan eng eski o'tgan kun (kecha — oddiy yakunlashda): GPS ulanishi yaratilgandan keyin, oxirgi 45 kun."""
    async with sessionmaker() as db:
        made = (await db.execute(select(func.min(GpsSource.created_at)).where(GpsSource.district_id == district_id))).scalar()
        lo = today - timedelta(days=CATCHUP_DAYS)
        if made is not None:
            lo = max(lo, made.date())
        hi = today - timedelta(days=1)
        if lo >= hi:
            return None
        has = set((await db.execute(select(VehicleDay.day).where(VehicleDay.district_id == district_id, VehicleDay.day >= lo,
                                                                 VehicleDay.day < hi).distinct())).scalars())
    d = lo
    while d < hi:
        if d not in has and (district_id, d) not in tried:
            return d
        d += timedelta(days=1)
    return None


async def tick(sessionmaker: async_sessionmaker, runner: Runner, now: datetime | None = None) -> int:
    """Bugun — soatda bir marta (oyna ichida); kecha — yakun vaqtidan keyin bir marta (final). Qaytaradi: hisoblangan tuman-kunlar."""
    now = now or utcnow()
    loc = now.replace(tzinfo=timezone.utc).astimezone(TZ)
    today = loc.date()
    async with sessionmaker() as db:
        st = await cov_settings.get(db)
        districts = sorted({s.district_id for s in (await db.execute(select(GpsSource).where(
            GpsSource.is_active.is_(True), GpsSource.district_id.is_not(None)))).scalars() if tokens.candidates(s)})
    if runner.year_from != st["year_from"]:  # ishga tushganda va boshlanish oyi o'zgarganda — barcha oylar
        async with sessionmaker() as db:
            try:
                log.info("yillik hisob: %s oy yig'ildi", await yearly.fill(db))
                runner.year_from = st["year_from"]
            except Exception as e:  # noqa: BLE001
                log.warning("yillik hisob: %s", e)
                await db.rollback()
    runner.ran = {k: v for k, v in runner.ran.items() if k[1] >= today - timedelta(days=1)}
    fin = cov_settings.hm(st["final_at"])
    n = 0
    for did in districts:
        jobs = []
        y = today - timedelta(days=1)
        if (loc.hour, loc.minute) >= fin and runner.ran.get((did, y)) != -1:
            async with sessionmaker() as db:
                done = (await db.execute(select(VehicleDay.id).where(VehicleDay.district_id == did, VehicleDay.day == y,
                                                                     VehicleDay.final.is_(False)).limit(1))).first() is None
                has = (await db.execute(select(VehicleDay.id).where(VehicleDay.district_id == did, VehicleDay.day == y)
                                        .limit(1))).first() is not None
            if has and not done:
                jobs.append((y, -1))
            else:
                runner.ran[(did, y)] = -1
        h = due_hour(loc, st["tex_hours"])
        if h is not None and runner.ran.get((did, today)) != h:
            jobs.append((today, h))
        if not jobs and (old := await _stale_day(sessionmaker, did, today)) is not None:
            jobs.append((old, runner.ran.get((did, old))))
        if not jobs and (miss := await _missing_day(sessionmaker, did, today, runner.tried)) is not None:
            runner.tried.add((did, miss))  # mashinasi yo'q / xato kun qayta-qayta olinmasin
            jobs.append((miss, -1))
        if not jobs and (nokm := await _no_km_day(sessionmaker, did, today, runner.refit)) is not None:
            runner.refit.add((did, nokm))
            async with sessionmaker() as db:
                try:
                    log.info("masofa: tuman %s, %s — %s mashina «yurmagan»ga o'tdi", did, nokm, await runner.refit_day(db, did, nokm))
                except Exception as e:  # noqa: BLE001
                    log.warning("masofa %s %s: %s", did, nokm, e)
                    await db.rollback()
        if not jobs and (old := await _untraced_day(sessionmaker, did, today, runner.traced | {
                k for k, (_, at) in runner.retry.items() if at > now})) is not None:
            old, pol = old
            async with sessionmaker() as db:
                try:
                    log.info("iz: tuman %s, %s — %s mashina", did, old, await runner.trace_day(db, did, old))
                    bad = runner.trace_errors > 0
                except Exception as e:  # noqa: BLE001
                    log.warning("iz %s %s: %s", did, old, e)
                    await db.rollback()
                    bad = True
            key = (did, old, pol)
            tries = runner.retry.pop(key, (0, now))[0] + 1
            if bad and tries < TRACE_TRIES:  # SmartGPS javob bermadi — keyinroq qayta, navbat esa to'xtamaydi
                runner.retry[key] = (tries, now + TRACE_RETRY * tries)
            else:
                runner.traced.add(key)
        async with sessionmaker() as db:  # yangi yurmaganlar va 0081'dan keyingi qayta qidiruv — oz-ozdan
            try:
                await runner.find_idle(db, did, now)
            except Exception as e:  # noqa: BLE001
                log.warning("oxirgi harakat, tuman %s: %s", did, e)
                await db.rollback()
        for day, mark in jobs:
            async with sessionmaker() as db:
                try:
                    await runner.run_day(db, did, day, now)
                    runner.ran[(did, day)] = mark
                    n += 1
                except Exception as e:  # noqa: BLE001
                    log.warning("texnika %s %s: %s", did, day, e)
                    await db.rollback()
    return n
