"""Mahallalar SmartGPS «mahalla» (MFY) hisobot shablonidan — Windows agentidagi `mfy_qamrov.load_structure` va
`pick_boundary` qoidalari AYNAN ko'chirilgan (agent `2acedd6`). Tarmoqsiz: sinxron olgan geozonalar va guruhlar ustida.

- shablondagi `unit_group_zones_pass` jadvallari (yo'q bo'lsa — barcha jadvallar); jadval nomi → mahalla (mfy_key);
- geozona ro'yxati: «gr<resurs>_<guruh>» — guruh, «<resurs>_<geozona>» — alohida geozona;
- 2 dan ko'p jadvalning yarmidan ko'pida uchraydigan guruh — umumiy, mahallaga tegishli emas;
- shablon resursidagi guruhlar afzal (bo'lmasa — boshqa resurslardagi);
- tayoqcha — chiziq geozona; chegara — tayoqcha nuqtalarining eng ko'pini o'z ichiga olgan poligon (teng bo'lsa — kattasi),
  80% dan kam (nomi mahalla nomiga mos bo'lsa — 50%) — chegara yo'q.
Shablonni admin tanlaydi (`gps_sources.settings.templates.mahalla`) — agentdagi avtomatik qidirish ko'chirilmagan.
Agentdan yagona farq (2026-12-18): butun nomi qavsdagi jadval («(1)(Тест МФЙ)», Узун) ham o'qiladi — `_label`."""
import json
import re
from collections import Counter

from app.gps.geometry import boundary, in_poly
from app.services.gps.names import mfy_key


def _label(raw) -> str:
    """Jadval nomi: «(1)(Тест МФЙ)» — butun nom qavsda (Узун) → «(1)Тест МФЙ»; boshqalari o'zgarmaydi (agentdan farqi shu)."""
    s = str(raw or "").strip()
    m = re.fullmatch(r"(\(\d+\)\s*)?\(([^()]*[^\W\d_][^()]*)\)\s*(✅)?", s)
    return f"{m.group(1) or ''}{m.group(2).strip()}{m.group(3) or ''}" if m else s


def _tables(tpl: dict, strict: bool) -> list[tuple[str, str, list, list]]:
    out = []
    for tb in tpl.get("tbl") or []:
        if strict and tb.get("n") != "unit_group_zones_pass":
            continue
        try:
            p = json.loads(tb.get("p") or "{}")
            gz = p.get("geozones", "") if isinstance(p, dict) else ""
        except ValueError:
            gz = ""
        gz = gz if isinstance(gz, str) else ""
        grs = [(int(a), int(b)) for a, b in re.findall(r"gr(\d+)_(\d+)", gz)]
        zns = [(int(a), int(b)) for a, b in re.findall(r"(?<![\w])(\d+)_(\d+)", gz)]
        label = _label(tb.get("l"))
        k = mfy_key(label)
        if k and (grs or zns):
            nomi = re.sub(r"^\(\d+\)\s*|✅|\(\d+\)|\s+\d+\s*$", " ", label)
            out.append((k, re.sub(r"\s+", " ", nomi).strip(), grs, zns))
    return out


def _ring(z) -> list:
    pts = list(z.coords or [])
    return pts[:-1] if len(pts) > 1 and pts[0] == pts[-1] else pts


def pick_boundary(cands: list[tuple], lines: list, nomi: str):
    """cands: [(kalit, Zone)], lines: [Zone] → chegara kaliti yoki None (agent pick_boundary)."""
    def _line(z):  # bitta nuqtali chiziq importda ikkilangan — agentdagidek bitta nuqta
        c = list(z.coords or [])
        return c[:1] if len(c) == 2 and c[0] == c[1] else c
    pts = [(float(q[0]), float(q[1])) for z in lines for q in _line(z)]
    best = None
    for key, z in cands:
        if z is None or z.kind != "polygon":
            continue
        raw = _ring(z)
        if len(raw) < 3:
            continue
        pb = boundary(raw)
        poly = pb[0]
        area = abs(sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(len(poly))))
        inside = sum(1 for x, y in pts if in_poly(x, y, pb))
        if best is None or (inside, area) > best[0]:
            best = ((inside, area), key, z.name or "")
    if best is None:
        return None
    same_name = mfy_key(best[2]) == mfy_key(nomi) or (mfy_key(nomi) and mfy_key(nomi) in mfy_key(best[2]))
    if pts and best[0][0] < (0.5 if same_name else 0.8) * len(pts):
        return None
    return best[1]


def structure(tpl: dict, res_id: int, groups: dict[tuple[int, int], tuple[str, list[int]]], zones: dict) -> list[dict]:
    """Shablon → [{"name", "key", "sticks": [(resurs, geozona)], "boundary": (resurs, geozona) | None}] (importer formati)."""
    tables = _tables(tpl, True) or _tables(tpl, False)
    cnt = Counter(g for _, _, grs, _ in tables for g in set(grs))
    common = {g for g, c in cnt.items() if len(tables) > 2 and c > len(tables) / 2}
    mfy: dict[str, dict] = {}
    for k, nomi, grs, zns in tables:
        own = [g for g in grs if g not in common]
        mine = [g for g in own if g[0] == res_id] or own
        e = mfy.setdefault(k, {"nomi": nomi, "gr": [], "zn": []})
        e["gr"] += mine
        e["zn"] += zns
    out = []
    for k, v in mfy.items():
        keys = []
        for rid, gid in v["gr"]:
            keys += [(rid, z) for z in (groups.get((rid, gid)) or ("", []))[1]]
        keys += list(v["zn"])
        keys = list(dict.fromkeys(keys))
        sticks = [key for key in keys if zones.get(key) is not None and zones[key].kind == "line"]
        ch = pick_boundary([(key, zones.get(key)) for key in keys], [zones[key] for key in sticks], v["nomi"])
        out.append({"name": v["nomi"][:150] or k, "key": k[:150], "sticks": sticks, "boundary": ch})
    return out
