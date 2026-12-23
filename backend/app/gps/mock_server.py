"""Soxta SmartGPS (Wialon Local) — test server (dispatch.test.csw.uz) va pytest uchun. FAQAT SUN'IY MA'LUMOT.

    python -m app.gps.mock_server            # 0.0.0.0:8765

Qo'llab-quvvatlaydi: login.html (token bilan redirect_uri'ga qaytaradi), token/login, token/list, core/search_items
(avl_resource zl/zg/rep bilan, avl_unit — 0x400 flagi bilan oxirgi pozitsiya, avl_unit_group), resource/get_zone_data, report/get_report_data,
messages/load_interval (+unload; loadCount), report/exec_report (+select_result_rows, cleanup_result), core/search_item,
core/logout; yozish tokeni (2026-12-21): login.html access_type'da 0x400 bo'lsa — MOCK_WRITE_TOKEN (0x700),
resource/update_zone (create / update / delete) va resource/update_zones_group — faqat yozish tokeni sessiyasida (aks holda 7).
Har qanday boshqa svc — xato 5. Pozitsiya: STATE["pos"]da berilgan bo'lsa — o'sha; aks holda mashina «Test MFY-1» chegarasi
bo'ylab aylanib yuradi (test server xaritasi jonli ko'rinishi uchun) — faqat sun'iy ish kunida (07:00–15:00, tushlik 12:00–12:30),
qolgan vaqtda garajda turadi (texnika smenasi va turib qolish hisoblari haqiqatga yaqin bo'lishi uchun).
Production'da ishga tushmaydi."""
import copy
import json
import math
import os
import time
from urllib.parse import urlencode

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route

MOCK_TOKEN = "a1" * 36  # 72 belgi — soxta, faqat test uchun
MOCK_USER = "test_akkaunt"
MOCK_WRITE_TOKEN = "b2" * 36  # yozish tokeni (0x700) — soxta
RID = 501

def _center() -> tuple[float, float]:
    """Sun'iy mashinalar aylanadigan markaz: GPS_MOCK_CENTER="lat,lng" (test serverda — sinaladigan tuman markazi)."""
    try:
        lat, lng = (float(x) for x in os.environ.get("GPS_MOCK_CENTER", "").split(","))
        return lat, lng
    except ValueError:
        return 40.51, 70.51  # «Test MFY-1» geozonasi markazi


def _circle(n: str, dlat: float, dlng: float, r: int, c: int) -> dict:
    """Markaz atrofidagi sun'iy МСП / konteyner doirasi (test server xaritasida tuman ichida ko'rinsin)."""
    lat, lng = _center()
    return {"n": n, "t": 3, "c": c, "p": [{"x": round(lng + dlng, 6), "y": round(lat + dlat, 6), "r": r}]}


def _mfy2() -> dict:
    """«Test MFY-2» (test server namunasi — docs/samples/gps-eksport-namuna.zip): markaz atrofida chegara (9) va sun'iy
    mashinalar aylanasini kesib o'tadigan 6 ta radial tayoqcha (10–15, 30°+60°·k)."""
    lat, lng = _center()
    d = 0.013
    out = {9: {"id": 9, "n": "Test MFY-2 chegara", "t": 2, "c": 0x3388FF,
               "p": [{"x": round(lng + dx, 6), "y": round(lat + dy, 6)} for dx, dy in ((-d, -d), (d, -d), (d, d), (-d, d))]}}
    for k in range(6):
        a = math.radians(30 + 60 * k)
        out[10 + k] = {"id": 10 + k, "n": str(k + 1), "t": 1, "w": 30, "c": 0x00FF00,
                       "p": [{"x": round(lng + r * math.cos(a), 6), "y": round(lat + r * math.sin(a), 6)} for r in (0.0082, 0.0108)]}
    return out


SCENARIO_GROUP = 50


def _sq(name: str, lat: float, lng: float, d: float, c: int = 0x887744) -> dict:
    return {"n": name, "d": "", "t": 2, "w": 2, "c": c,
            "p": [{"x": round(lng + dx, 6), "y": round(lat + dy, 6), "r": 0} for dx, dy in ((-d, -d), (d, -d), (d, d), (-d, d))]}


def scenario_zones(center: tuple[float, float] | None = None) -> dict[int, dict]:
    """Test ssenariysi `zone_pick` (app/scenarios) uchun yuridik geozonalar — «[TEST] YURIDIKLAR» guruhi, markazdan ~2–5 km
    shimoli-sharqda (sun'iy mashinalar aylanasi va «Test MFY» chegaralaridan tashqarida). FAQAT SUN'IY MA'LUMOT."""
    lat, lng = center or _center()
    b = (lat + 0.02, lng + 0.02)  # ssenariy maydoni markazi
    big = [{"x": round(b[1] + 0.005 + 0.002 * math.cos(2 * math.pi * k / 320), 7),
            "y": round(b[0] - 0.004 + 0.002 * math.sin(2 * math.pi * k / 320), 7), "r": 0} for k in range(320)]
    zs = {
        201: _sq("[TEST] Bog'bon Savdo", b[0], b[1], 0.0006),
        202: {"n": "[TEST] Doira Servis", "d": "", "t": 3, "w": 80, "c": 0x887744,
              "p": [{"x": round(b[1] + 0.004, 6), "y": round(b[0], 6), "r": 80}]},
        203: _sq("[TEST] Ikki Nom", b[0] + 0.003, b[1], 0.0005),
        204: _sq("[TEST] IKKI NOM", b[0] + 0.003, b[1] + 0.002, 0.0005),
        205: _sq("[TEST] Uzoq Ombor", b[0] + 0.03, b[1] + 0.03, 0.0008),
        206: {"n": "[TEST] Katta Bozor", "d": "", "t": 2, "w": 2, "c": 0x887744, "p": big},
        207: _sq("[TEST] Band Obyekt", b[0] + 0.0012, b[1], 0.0004),
        208: _sq("[TEST] Yashil Choyxona", b[0] - 0.003, b[1] - 0.003, 0.0005),
    }
    return {i: {"id": i, **z} for i, z in zs.items()}


BOUNDARY_ZONE = 300


def boundary_zone(center: tuple[float, float] | None = None) -> dict[int, dict]:
    """`district_boundary` ssenariysi: sun'iy tuman chegarasi — markaz atrofida ~6 km notekis ko'pburchak (guruhsiz)."""
    lat, lng = center or _center()
    pts = []
    for k in range(48):
        a = 2 * math.pi * k / 48
        r = 0.06 + 0.012 * math.sin(3 * a) + 0.006 * math.cos(7 * a)
        pts.append({"x": round(lng + 1.25 * r * math.cos(a), 6), "y": round(lat + r * math.sin(a), 6), "r": 0})
    return {BOUNDARY_ZONE: {"id": BOUNDARY_ZONE, "n": "[TEST] Tuman chegarasi", "d": "", "t": 2, "w": 2, "c": 0x1565C0, "p": pts}}


DRIFT_ZONE = 209


def drift_zone(center: tuple[float, float] | None = None) -> dict[int, dict]:
    """`geozone_writes` ssenariysi: «SmartGPS'da qo'lda o'zgargan» geozona (guruhsiz)."""
    lat, lng = center or _center()
    return {DRIFT_ZONE: {"id": DRIFT_ZONE, **_sq("[TEST] Farqli", lat - 0.024, lng, 0.001)}}


STATE = {  # testlar o'zgartirishi mumkin (masalan geozonani o'chirish)
    "tokens": {MOCK_TOKEN: {"user": MOCK_USER, "at": 0x300}, MOCK_WRITE_TOKEN: {"user": MOCK_USER, "at": 0x700}},
    "zones": {
        1: {"id": 1, "n": "1", "t": 1, "w": 30, "c": 0x00FF00, "p": [{"x": 70.501, "y": 40.501}, {"x": 70.502, "y": 40.502}]},
        2: {"id": 2, "n": "2", "t": 1, "w": 30, "c": 0x00FF00, "p": [{"x": 70.505, "y": 40.505}, {"x": 70.506, "y": 40.506}]},
        3: {"id": 3, "n": "Test MFY-1 chegara", "t": 2, "c": 0x3388FF,
            "p": [{"x": 70.5, "y": 40.5}, {"x": 70.52, "y": 40.5}, {"x": 70.52, "y": 40.52}, {"x": 70.5, "y": 40.52}]},
        4: {"id": 4, "n": "Test МСП-1", "t": 3, "c": 0xFF0000, "p": [{"x": 70.51, "y": 40.51, "r": 25}]},
        5: {"id": 5, "n": "Test konteyner-1", "t": 3, "c": 0xFF8800, "p": [{"x": 70.512, "y": 40.512, "r": 15}]},
        6: {"id": 6, **_circle("Test МСП-2", 0.004, -0.006, 25, 0xFF0000)},
        7: {"id": 7, **_circle("Test konteyner-2", -0.003, 0.004, 15, 0xFF8800)},
        8: {"id": 8, **_circle("Test konteyner-3", 0.006, 0.006, 15, 0xFF8800)},
        **_mfy2(),
    },
    "zgroups": {1: {"id": 1, "n": "Test МСП guruhi", "zns": [4, 6]}, 2: {"id": 2, "n": "Test konteynerlar — 1-zona", "zns": [5, 7]},
                3: {"id": 3, "n": "Test konteynerlar — 2-zona", "zns": [8]},
                # mahalla shabloni (MFY): «Test MFY-2» guruhi va barcha jadvallarda takrorlanadigan umumiy guruh (mahallaga tegishli emas)
                4: {"id": 4, "n": "Test MFY-2 guruhi", "zns": [9, 10, 11, 12, 13, 14, 15]},
                5: {"id": 5, "n": "Test barcha tayoqchalar", "zns": [1, 2, 10, 11, 12, 13, 14, 15]}},
    # hisobot shablonlari (PR-E1): har tuman uchun alohida — mahalla / МСП / konteyner. tbl[].p.geozones — Wialon ko'rinishida
    "reports": {
        1: {"id": 1, "n": "Test MFY hisoboti", "tbl": [
            {"n": "unit_group_zones_pass", "l": "(1)Test MFY-1✅", "p": json.dumps({"geozones": f"gr{RID}_5,{RID}_1,{RID}_2,{RID}_3"})},
            {"n": "unit_group_zones_pass", "l": "(2)Test MFY-2", "p": json.dumps({"geozones": f"gr{RID}_4,gr{RID}_5"})},
            {"n": "unit_group_zones_pass", "l": "(3)Test MFY-3  (12)  40", "p": json.dumps({"geozones": f"gr{RID}_5"})},
            {"n": "unit_zones_visit", "l": "Boshqa jadval", "p": json.dumps({"geozones": f"gr{RID}_1"})}]},
        2: {"id": 2, "n": "Test МСП hisoboti", "tbl": [{"n": "unit_group_zones_visit", "l": "МСП", "p": json.dumps({"geozones": f"gr{RID}_1"})}]},
        3: {"id": 3, "n": "Test konteyner hisoboti", "tbl": [
            {"n": "unit_group_zones_visit", "l": "Konteynerlar", "p": json.dumps({"geozones": f"gr{RID}_2,gr{RID}_3"})}]},
        4: {"id": 4, "n": "Test motochas hisoboti", "tbl": []},
        5: {"id": 5, "n": "Test tezlik hisoboti", "tbl": []},
        # tashrif shablonlari (H3): mashinalar guruhi uchun «Геозоны» jadvali — МСП guruhi va konteyner guruhlari
        6: {"id": 6, "n": "Test МСП tashrif", "tbl": [], "_groups": [1]},
        7: {"id": 7, "n": "Test konteyner tashrif", "tbl": [], "_groups": [2, 3]},
        8: {"id": 8, "n": "[TEST] Reyslar hisoboti", "tbl": []},  # G3: ichma-ich qatorlar (kun → reyslar)
    },
    "report_result": None,  # oxirgi exec_report natijasi (select_result_rows uchun)
    "units": {9001: "01 001 AAA (test)", 9002: "60 101 AB", 9003: "99 999 ZZZ"},
    "pos": {},  # {unit_id: {"t", "x", "y", "s", "c"}} — testlar qat'iy pozitsiya beradi
    "unit_groups": {7001: {"id": 7001, "nm": "Test tumani mashinalari", "u": [9001, 9002]}},
    "messages": {},  # {unit_id: [{"t", "pos": {"x", "y", "s"}}]} — testlar beradi; yo'q bo'lsa sun'iy iz (har 30 s)
    "synthetic_messages": True,
    "visits": None,  # [{"zone", "unit", "t_in", "t_out"}] — testlar beradi; None va sun'iy rejim — har kun sun'iy tashriflar
    "calls": [],
    "sids": set(),  # ochiq sessiyalar; testlar tozalasa — sessiya eskirgan (xato 1)
}

if os.environ.get("GPS_MOCK_SCENARIOS") == "1":  # test server (deploy/test/compose.yml): ssenariy geozonalari; pytest'da yo'q
    STATE["zones"].update(scenario_zones())
    STATE["zones"].update(boundary_zone())
    STATE["zones"].update(drift_zone())
    STATE["zgroups"][SCENARIO_GROUP] = {"id": SCENARIO_GROUP, "n": "[TEST] YURIDIKLAR", "zns": sorted(scenario_zones())}

STATE_FILE = os.environ.get("GPS_MOCK_STATE")  # test server: CRM yozgan geozonalar konteyner yangilanganda (deploy) yo'qolmasin
_BASE = {k: copy.deepcopy(STATE[k]) for k in ("zones", "zgroups")} if STATE_FILE else {}


def _load_state() -> None:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return
    for k in _BASE:
        for i, v in (saved.get(k) or {}).items():
            if v is None:
                STATE[k].pop(int(i), None)
            else:
                STATE[k][int(i)] = v


def _save_state() -> None:
    """Faqat boshlang'ich holatdan farqi saqlanadi (yangi versiyadagi yangi ssenariy geozonalari ham chiqadi)."""
    diff = {k: {str(i): STATE[k].get(i) for i in {*b, *STATE[k]} if STATE[k].get(i) != b.get(i)} for k, b in _BASE.items()}
    tmp = f"{STATE_FILE}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(diff, f, ensure_ascii=False)
    os.replace(tmp, STATE_FILE)


if STATE_FILE:
    _load_state()


WORK = (7 * 60, 15 * 60)    # sun'iy ish kuni (Toshkent vaqti, daqiqa): shu oraliqda aylanib yuradi
LUNCH = (12 * 60, 12 * 60 + 30)  # tushlik — joyida to'xtaydi; qolgan vaqtda garajda turadi (smena tugashi aniqlanishi uchun)


def _pos_at(uid: int, t: int) -> dict:
    m = (t + 5 * 3600) % 86400 // 60
    r = 0.008 + (uid % 3) * 0.001
    lat, lng = _center()
    if not WORK[0] <= m < WORK[1]:  # garaj — aylananing 07:00/15:00 dagi nuqtasi (soat boshida burchak 0): sakrash yo'q
        return {"t": t, "x": round(lng + r, 6), "y": round(lat, 6), "s": 0, "c": 0, "z": 0, "sc": 9}
    if LUNCH[0] <= m < LUNCH[1]:
        t = t - (m - LUNCH[0]) * 60  # tushlik boshlangan nuqtada turadi
        speed = 0
    a = (t / 600 + uid % 7) % 1 * 2 * math.pi  # 10 daqiqada bir aylana
    if not LUNCH[0] <= m < LUNCH[1]:  # aylananing yarmi sekin (≤15 km/s), yarmi tez; sekin yarim har kuni 60° buriladi —
        ph = (t + 5 * 3600) // 86400 % 6 * math.pi / 3  # «Test MFY-2» qamrovi hafta davomida o'sib boradi
        speed = 10 if math.sin(a - ph) >= 0 else 18 + uid % 10
    return {"t": t, "x": round(lng + r * math.cos(a), 6), "y": round(lat + r * math.sin(a), 6),
            "s": speed, "c": int((math.degrees(a) + 360) % 360), "z": 0, "sc": 9}


def _pos(uid: int) -> dict:
    if uid in STATE["pos"]:
        return STATE["pos"][uid]
    return _pos_at(uid, int(time.time()) - 20)


def _messages(uid: int, t0: int, t1: int) -> list[dict]:
    if uid in STATE["messages"]:
        return [m for m in STATE["messages"][uid] if t0 <= m["t"] <= t1]
    if not STATE["synthetic_messages"] or uid not in STATE["units"]:
        return []
    now = int(time.time())
    # bitta kunlik so'rov (GPS arxivi) — 40 kun orqagacha; uzunroq oraliqlar — oxirgi sutka (hisoblar tez bo'lsin)
    t0, t1 = max(t0, now - (40 * 86400 if t1 - t0 <= 86400 else 86400)), min(t1, now)
    return [{"t": t, "pos": {k: p[k] for k in ("x", "y", "s", "c")}, "p": {"pwr_ext": 27.6 if p["s"] else 25.1, "io_239": int(p["s"] > 0)}} for t in range(t0 - t0 % 30, t1 + 1, 30)
            if t >= t0 for p in [_pos_at(uid, t)]][:5000]


def _resource() -> dict:
    return {"id": RID, "nm": "Test resurs",
            "zl": {str(i): {"id": i, "n": z["n"], "t": z["t"]} for i, z in STATE["zones"].items()},
            "zg": {str(i): g for i, g in STATE["zgroups"].items()},
            "rep": {str(i): {"id": i, "n": r["n"], "ct": "avl_unit_group" if r.get("_groups") or r.get("_grp") else "avl_unit"} for i, r in STATE["reports"].items()}}


async def ajax(request: Request):
    form = await request.form()
    svc = form.get("svc", "")
    params = json.loads(form.get("params") or "{}")
    STATE["calls"].append(svc)
    if svc == "token/login":
        t = STATE["tokens"].get(params.get("token"))
        if not t:
            return JSONResponse({"error": 4})
        sid = f"mock-sid-{len(STATE['calls'])}"
        STATE["sids"].add(sid)
        if t["at"] & 0x400:
            STATE.setdefault("write_sids", set()).add(sid)
        return JSONResponse({"eid": sid, "au": t["user"], "user": {"nm": t["user"]}})
    if svc == "token/list":
        return JSONResponse([{"h": h, "at": t["at"]} for h, t in STATE["tokens"].items()])
    if svc == "core/logout":
        return JSONResponse({"error": 0})
    if form.get("sid") and form.get("sid") not in STATE["sids"]:
        return JSONResponse({"error": 1})
    if svc == "core/search_items":
        typ = (params.get("spec") or {}).get("itemsType")
        if typ == "avl_resource":
            items = [_resource()]
        elif typ == "avl_unit":
            items = [{"id": i, "nm": n, **({"pos": _pos(i)} if int(params.get("flags") or 0) & 0x400 else {})}
                     for i, n in STATE["units"].items()]
        elif typ == "avl_unit_group":
            items = list(STATE["unit_groups"].values())
        else:
            items = []
        return JSONResponse({"items": items, "totalItemsCount": len(items)})
    if svc == "messages/load_interval":
        msgs = _messages(int(params.get("itemId") or 0), int(params.get("timeFrom") or 0), int(params.get("timeTo") or 0))
        msgs = msgs[:int(params.get("loadCount") or 0)]
        return JSONResponse({"count": len(msgs) + STATE.get("cut", 0), "messages": msgs})
    if svc == "messages/unload":
        return JSONResponse({})
    if svc == "report/exec_report":
        STATE["report_result"] = _exec_report(int(params.get("reportTemplateId") or 0), params.get("interval") or {})
        return JSONResponse({"reportResult": {"tables": [{k: t[k] for k in ("label", "header", "total", "rows", "level") if k in t}
                                                         for t in STATE["report_result"]], "stats": STATE.get("report_stats") or []}})
    if svc == "report/select_result_rows":
        t = (STATE["report_result"] or [])[int(params.get("tableIndex") or 0)]
        if "_rows" not in t:
            return JSONResponse([{"c": t["total"]}])
        lvl = int(((params.get("config") or {}).get("data") or {}).get("level") or 1)
        cut = lambda rows, d: [{"c": r["c"], **({"r": cut(r.get("r") or [], d + 1)} if d < lvl and r.get("r") else {})}  # noqa: E731
                               for r in rows]
        d = (params.get("config") or {}).get("data") or {}
        return JSONResponse(cut(t["_rows"][int(d.get("from") or 0):int(d.get("to", len(t["_rows"]))) + 1], 1))
    if svc in ("report/cleanup_result", "render/set_locale"):
        STATE["report_result"] = None if svc == "report/cleanup_result" else STATE["report_result"]
        return JSONResponse({})
    if svc == "core/search_item":
        uid = int(params.get("id") or 0)
        ms = STATE["messages"].get(uid) or []
        return JSONResponse({"item": {"id": uid, "lmsg": {"t": ms[-1]["t"]} if ms else None}})
    if svc == "report/get_report_data":
        return JSONResponse([STATE["reports"][i] for i in params.get("col") or [] if i in STATE["reports"]])
    if svc in ("resource/update_zone", "resource/update_zones_group"):
        if form.get("sid") not in STATE.setdefault("write_sids", set()):
            return JSONResponse({"error": 7, "reason": "mock: o'qish tokeni bilan o'zgartirib bo'lmaydi"})
        if STATE.get("write_fail"):
            return JSONResponse({"error": STATE["write_fail"]})
        if svc == "resource/update_zone" and params.get("callMode") in ("create", "update") and not _zone_ok(params):
            return JSONResponse({"error": 4, "reason": "VALIDATE_PARAMS_ERROR: {n: text, t: uint, w: uint, f: uint, c: uint, "
                                                      "p: [{x: double, y: double, r: uint}]}"})
        res = _update(svc, params)
        if STATE_FILE:
            _save_state()
        return JSONResponse(res)
    if svc == "resource/get_zone_data":
        return JSONResponse([STATE["zones"][i] for i in params.get("col") or [] if i in STATE["zones"]])
    return JSONResponse({"error": 5, "reason": f"mock: {svc} qo'llab-quvvatlanmaydi"})


def _zone_ok(params: dict) -> bool:
    """Wialon resource/update_zone parametr turlari (haqiqiy serverdagi VALIDATE_PARAMS_ERROR kabi)."""
    uint = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0  # noqa: E731
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    p = params.get("p")
    if params.get("t") == 3 and not params.get("w"):
        return False  # doira radiusi w'siz — yuz 0 (haqiqiy serverda xato bermaydi, lekin geozona yaroqsiz)
    return (isinstance(params.get("n"), str) and all(uint(params.get(k)) for k in ("t", "w", "f", "c"))
            and isinstance(p, list) and bool(p) and all(isinstance(q, dict) and num(q.get("x")) and num(q.get("y")) and uint(q.get("r"))
                                                       for q in p))


def _update(svc: str, params: dict):
    """Geozona / geozona guruhini yaratish, yangilash, o'chirish (Wialon javobi: [id, obyekt])."""
    store = STATE["zones"] if svc == "resource/update_zone" else STATE["zgroups"]
    mode, zid = params.get("callMode"), int(params.get("id") or 0)
    if mode == "delete":
        if zid not in store:
            return {"error": 4}
        store.pop(zid)
        if svc == "resource/update_zone":
            for g in STATE["zgroups"].values():
                g["zns"] = [z for z in g.get("zns") or [] if z != zid]
        return [zid, None]
    if mode == "create":
        zid = max([*store, *(STATE["zones"] if store is STATE["zgroups"] else STATE["zgroups"]), 100]) + 1
    elif zid not in store:
        return {"error": 4}
    if svc == "resource/update_zone":
        obj = {"id": zid, "n": params.get("n"), "d": params.get("d", ""), "t": int(params.get("t") or 0), "w": params.get("w", 0),
               **{k: params.get(k) for k in ("f", "c", "tc", "ts", "min", "max", "path", "libId")}, "p": params.get("p") or []}
        if obj["t"] == 3:  # Wialon: doira yuzi — w (radius) bo'yicha
            obj["ar"] = round(3.14159 * float(obj["w"] or 0) ** 2, 1)
    else:
        obj = {"id": zid, "n": params.get("n"), "d": params.get("d", ""), "f": params.get("f", 0), "zns": [int(x) for x in params.get("zns") or []]}
    store[zid] = obj
    return [zid, obj]


def _exec_report(tpl: int, interval: dict) -> list[dict]:
    """Sun'iy hisobot natijasi (ruscha sarlavhalar — haqiqiy SmartGPS kabi). Qiymatlar STATE["report_values"] dan."""
    from datetime import datetime, timedelta, timezone
    tz = timezone(timedelta(hours=5))
    f = lambda t: datetime.fromtimestamp(int(t), tz).strftime("%d.%m.%Y %H:%M:%S")  # noqa: E731
    v = STATE.get("report_values") or {}
    if tpl == 4:
        return [
            {"label": "Моточасы", "rows": 1, "header": ["№", "Начало", "Конец", "Общее время", "Длительность стоянки", "Моточасы",
                                                        "В движении", "Холостой ход"],
             "total": ["Итого", f(interval.get("from", 0) + 60), f(interval.get("to", 0) - 60), v.get("umumiy", "8:00:00"),
                       v.get("turish", "2:00:00"), v.get("motor", "6:30:00"), v.get("harakat", "5:00:00"), v.get("xolostoy", "1:30:00")]},
            {"label": "Газ заправка", "rows": 1, "header": ["№", "Посещений"], "total": ["", v.get("gaz", "1")]},
            {"label": "Полигон", "rows": 1, "header": ["№", "Посещений"], "total": ["", v.get("poligon", "3")]},
            {"label": "Поездки", "rows": 1, "header": ["№", "Пробег", "Потрачено по нормам"],
             "total": ["", v.get("probeg", "42.5 км"), v.get("yoqilgi", "12.3 л")]},
            {"label": "Стоянка более 10 минут", "rows": 1, "header": ["№", "Кол-во", "Длительность"],
             "total": ["", v.get("toxtash_soni", "2"), v.get("toxtash_vaqt", "0:35:00")]},
        ]
    if tpl == 8:
        return _trip_table(int(interval.get("from", 0)), int(interval.get("to", 0)))
    if tpl in (6, 7):
        return _visit_table(tpl, int(interval.get("from", 0)), int(interval.get("to", 0)))
    if tpl == 5:
        # 2 darajali: kun qatori → har bir buzilish (eng katta tezligi bilan); STATE["report_values"]["tezlik_qator"] — tezliklar
        sp = v.get("tezlik_qator", [72])
        leaves = [{"c": [str(i), "1", f"{x} км/ч"]} for i, x in enumerate(sp, 1)]
        return [{"label": "Превышения скорости", "rows": 1, "level": 2, "header": ["№", "Кол-во", "Макс. скорость"],
                 "total": ["", v.get("tezlik_soni", str(len(sp))), v.get("maxv", f"{max(sp, default=0)} км/ч")],
                 "_rows": [{"c": ["1", str(len(sp)), f"{max(sp, default=0)} км/ч"], "r": leaves}]}]
    return []


def _trip_table(t0: int, t1: int) -> list[dict]:
    """G3 uchun: 1-daraja — kun, 2-daraja — reyslar (sun'iy: har kuni 07:00–12:00 va 12:30–15:00)."""
    from datetime import datetime, timedelta, timezone
    f = lambda t: datetime.fromtimestamp(t, timezone(timedelta(hours=5))).strftime("%d.%m.%Y %H:%M:%S")  # noqa: E731
    rows, total = [], 0.0
    for dn in range((t0 + 5 * 3600) // 86400, (t1 + 5 * 3600 - 1) // 86400 + 1):
        b = dn * 86400 - 5 * 3600
        legs = [(a, z, k) for a, z, k in ((b + 25200, b + 43200, 40 + dn % 7), (b + 45000, b + 54000, 21.5)) if a >= t0 and z <= t1]
        if legs:
            km = sum(k for *_, k in legs)
            total += km
            rows.append({"c": [str(len(rows) + 1), f(legs[0][0]), f(legs[-1][1]), f"{km:.2f} км"],
                         "r": [{"c": [f"{len(rows) + 1}.{j}", f(a), f(z), f"{k:.2f} км"]} for j, (a, z, k) in enumerate(legs, 1)]})
    return [{"label": "Поездки", "rows": len(rows), "level": 2, "header": ["№", "Начало", "Конец", "Пробег"], "total": ["", "", "", f"{total:.2f} км"], "_rows": rows}]


def _synthetic_visits(zones: list[int], t0: int, t1: int) -> list[dict]:
    """Har obyekt × kun uchun barqaror «tasodifiy» holat (test server): yo'q / qisqa / ikki marta / boshqa mashina / bir marta."""
    out = []
    day0 = (t0 + 5 * 3600) // 86400
    for dn in range(day0 - 1, (t1 + 5 * 3600) // 86400 + 1):
        base = dn * 86400 - 5 * 3600  # mahalliy yarim tun
        for z in zones:
            h = (z * 7919 + dn * 104729) % 10
            plan = {2: [(9, 60, 9002)], 3: [(9, 400, 9002), (13, 260, 9002)], 4: [(10, 300, 9001)]}.get(
                h, [] if h < 2 else [(8 + h % 6, 180 + 60 * h, 9002)])
            for hh, dur, uid in plan:
                tin = base + hh * 3600 + (z * 97) % 1800
                out.append({"zone": z, "unit": uid, "t_in": tin, "t_out": tin + dur})
    return out


def _visit_table(tpl: int, t0: int, t1: int) -> list[dict]:
    """«Геозоны» jadvali (SmartGPS ko'rinishida): 1-daraja — mashina, 2-daraja — har bir tashrif."""
    from datetime import datetime, timedelta, timezone
    tz = timezone(timedelta(hours=5))
    f = lambda t: datetime.fromtimestamp(int(t), tz).strftime("%d.%m.%Y %H:%M:%S")  # noqa: E731
    dur = lambda s: f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"  # noqa: E731
    zones = [z for g in STATE["reports"][tpl]["_groups"] for z in STATE["zgroups"][g]["zns"]]
    src = STATE["visits"] if STATE["visits"] is not None else (
        _synthetic_visits(zones, t0, t1) if STATE["synthetic_messages"] else [])
    vs = sorted((v for v in src if v["zone"] in zones and t0 <= v["t_in"] < t1 and v["t_out"] <= max(t1, v["t_in"])),
                key=lambda v: (v["unit"], v["t_in"]))
    by_unit: dict[int, list] = {}
    for v in vs:
        by_unit.setdefault(v["unit"], []).append(v)
    rows = [{"c": [str(i), STATE["units"].get(u, str(u)), "-----", f(lst[0]["t_in"]), f(lst[-1]["t_out"]),
                   dur(sum(v["t_out"] - v["t_in"] for v in lst))],
             "r": [{"c": [f"{i}.{j}", "", STATE["zones"][v["zone"]]["n"], f(v["t_in"]), f(v["t_out"]), dur(v["t_out"] - v["t_in"])]}
                   for j, v in enumerate(lst, 1)]} for i, (u, lst) in enumerate(sorted(by_unit.items()), 1)]
    return [{"label": "Геозоны", "rows": len(rows), "level": 3, "header": ["№", "Группировка", "Геозона", "Время входа",
                                                                          "Время выхода", "Общее время"],
             "total": ["", "", "", "", "", dur(sum(v["t_out"] - v["t_in"] for v in vs))], "_rows": rows}] if rows else []


async def login_page(request: Request):
    """Haqiqiy login.html o'rniga: darhol redirect_uri'ga soxta token bilan qaytaradi."""
    uri = request.query_params.get("redirect_uri") or "/"
    sep = "&" if "?" in uri else "?"
    try:
        write = int(request.query_params.get("access_type") or "0", 0) & 0x400
    except ValueError:
        write = 0
    return RedirectResponse(f"{uri}{sep}{urlencode({'access_token': MOCK_WRITE_TOKEN if write else MOCK_TOKEN, 'user_name': MOCK_USER, 'svc_error': 0})}")


app = Starlette(routes=[Route("/wialon/ajax.html", ajax, methods=["POST"]), Route("/login.html", login_page)])


if __name__ == "__main__":
    if os.environ.get("APP_ENV") == "production" and not os.environ.get("GPS_MOCK_ALLOW"):
        raise SystemExit("Soxta SmartGPS production'da ishga tushmaydi")
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("GPS_MOCK_PORT", "8765")))
