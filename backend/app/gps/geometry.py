"""MFY qamrovi va МСП/konteyner tashrifi geometriyasi (GPS PR-E). Tarmoqsiz, sof hisob.

Windows agentidagi `mfy_qamrov.py` qoidalari AYNAN ko'chirilgan (natija tayoqcha darajasida agent bilan bir xil bo'lishi
shart — `app/gps/compare.py` tekshiradi): iz metrli mahalliy proyeksiyada, 100 m katakli fazoviy indeks; tayoqcha — chiziq
+ kenglik (w metr); o'tish tezligi — kesishish nuqtasida ikki GPS nuqta orasida chiziqli; GPS uzilishi (gap) dan uzun
oraliq segment emas.

Xabar: (t epoch, x lng, y lat, s km/soat). Geozona: {"id", "p": [{"x", "y"}], "w"}."""
import math

GRID = 100.0  # fazoviy indeks katakchasi, metr
NEAR = 50.0   # o'tilmagan tayoqcha uchun eng yaqin masofa shu radiusda qidiriladi (m)


def _pip(x, y, poly):
    """Nuqta poligon ichidami (lon/lat, ray casting)."""
    inside, n = False, len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def boundary(points: list) -> tuple:
    """[[lng, lat], ...] → (poly, bbox) — in_poly uchun."""
    poly = [(float(p[0]), float(p[1])) for p in points]
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return poly, (min(xs), max(xs), min(ys), max(ys))


def in_poly(x, y, pb):
    poly, (x0, x1, y0, y1) = pb
    return x0 <= x <= x1 and y0 <= y <= y1 and _pip(x, y, poly)


def inside_seconds(msgs, pb, t0, t1, gap):
    """[t0, t1] oralig'ida mashina shu mahalla chegarasi ICHIDA bo'lgan vaqt (soniya), to'xtab turish ham sanaladi."""
    tot = 0
    st = [in_poly(m[1], m[2], pb) for m in msgs]
    for i in range(len(msgs) - 1):
        a, b = msgs[i][0], msgs[i + 1][0]
        lo, hi = max(a, t0), min(b, t1)
        if hi <= lo or not st[i]:
            continue
        if b - a > gap and not st[i + 1]:
            continue
        tot += hi - lo
    return int(tot)


def outside_seconds(msgs, polys, t0, t1, gap):
    """[t0, t1] oralig'ida mashina barcha chegaralardan tashqarida bo'lgan vaqt (soniya).
    To'xtab turgan vaqt ham sanaladi; GPS uzilishida holat o'zgargan bo'lsa — oraliq hisobga olinmaydi."""
    tot = 0
    st = [not any(in_poly(m[1], m[2], pb) for pb in polys) for m in msgs]
    for i in range(len(msgs) - 1):
        a, b = msgs[i][0], msgs[i + 1][0]
        lo, hi = max(a, t0), min(b, t1)
        if hi <= lo or not st[i]:
            continue
        if b - a > gap and not st[i + 1]:
            continue
        tot += hi - lo
    return int(tot)


class Track:
    """GPS iz metrlarda (mahalliy proyeksiya)."""

    def __init__(self, msgs, lat0, gap):
        self.kx = 111320.0 * math.cos(math.radians(lat0))
        self.ky = 110540.0
        P = [(m[1] * self.kx, m[2] * self.ky, m[3], m[0]) for m in msgs]
        self.seg = []  # (ax, ay, bx, by, max tezlik, minx, maxx, miny, maxy, vaqt, a tezlik, b tezlik)
        for a, b in zip(P, P[1:]):
            if b[3] - a[3] > gap:
                continue
            self.seg.append((a[0], a[1], b[0], b[1], max(a[2], b[2]),
                             min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]), b[3], a[2], b[2]))
        if len(P) == 1:
            a = P[0]
            self.seg.append((a[0], a[1], a[0], a[1], a[2], a[0], a[0], a[1], a[1], a[3], a[2], a[2]))
        self.grid, self.long = {}, []
        for i, sg in enumerate(self.seg):
            cx0, cx1 = int(sg[5] // GRID), int(sg[6] // GRID)
            cy0, cy1 = int(sg[7] // GRID), int(sg[8] // GRID)
            if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) > 64:
                self.long.append(i)  # juda uzun segment (GPS uzilishi) — har doim tekshiriladi
                continue
            for cx in range(cx0, cx1 + 1):
                for cy in range(cy0, cy1 + 1):
                    self.grid.setdefault((cx, cy), []).append(i)

    def near(self, x0, x1, y0, y1):
        """Shu to'rtburchakka tegishi mumkin bo'lgan segmentlar — vaqt tartibida."""
        out = set(self.long)
        for cx in range(int(x0 // GRID), int(x1 // GRID) + 1):
            for cy in range(int(y0 // GRID), int(y1 // GRID) + 1):
                out.update(self.grid.get((cx, cy), ()))
        return sorted(out)


def _pt_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = ((px - ax) * dx + (py - ay) * dy) / L if L else 0.0
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    qx, qy = ax + t * dx - px, ay + t * dy - py
    return math.sqrt(qx * qx + qy * qy)


def _cross(o, p, q):
    return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])


def _seg_u(a, b, c, d):
    """Iz segmenti a-b ning tayoqcha segmenti c-d ga eng yaqin nuqtasi: a-b bo'ylab ulush (0..1)."""
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return d1 / (d1 - d2)  # kesishish nuqtasi
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    proj = lambda p: max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L)) if L else 0.0  # noqa: E731
    cand = [(_pt_seg(a[0], a[1], c[0], c[1], d[0], d[1]), 0.0), (_pt_seg(b[0], b[1], c[0], c[1], d[0], d[1]), 1.0),
            (_pt_seg(c[0], c[1], a[0], a[1], b[0], b[1]), proj(c)), (_pt_seg(d[0], d[1], a[0], a[1], b[0], b[1]), proj(d))]
    return min(cand)[1]


def _seg_seg(a, b, c, d):
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return 0.0
    return min(_pt_seg(a[0], a[1], c[0], c[1], d[0], d[1]), _pt_seg(b[0], b[1], c[0], c[1], d[0], d[1]),
               _pt_seg(c[0], c[1], a[0], a[1], b[0], b[1]), _pt_seg(d[0], d[1], a[0], a[1], b[0], b[1]))


def zone_status(zone, tracks, vmax):
    """(holat, eng past tez o'tish tezligi, eng yaqin masofa m, birinchi ≤vmax o'tish vaqti)
    holat: 'ok' — ≤vmax tezlikda o'tilgan; 'tez' — faqat vmax dan tez o'tilgan; 'yoq' — o'tilmagan."""
    if not tracks:
        return "yoq", None, None, None
    t0 = tracks[0]
    pts = [(p["x"] * t0.kx, p["y"] * t0.ky) for p in zone.get("p", [])]
    if not pts:
        return "yoq", None, None, None
    R = float(zone.get("w") or 10)
    E = R + NEAR
    x0, x1 = min(p[0] for p in pts) - E, max(p[0] for p in pts) + E
    y0, y1 = min(p[1] for p in pts) - E, max(p[1] for p in pts) + E
    vfast, dmin, t_ok = None, None, None
    for tr in tracks:
        for idx in tr.near(x0, x1, y0, y1):  # vaqt bo'yicha tartiblangan
            s = tr.seg[idx]
            if t_ok is not None and s[9] >= t_ok:
                break
            if s[6] < x0 or s[5] > x1 or s[8] < y0 or s[7] > y1:
                continue
            a, b = (s[0], s[1]), (s[2], s[3])
            if len(pts) == 1:
                d = _pt_seg(pts[0][0], pts[0][1], a[0], a[1], b[0], b[1])
                jbest = None
            else:
                d, jbest = min((_seg_seg(a, b, pts[j - 1], pts[j]), j) for j in range(1, len(pts)))
            if d <= R:
                if jbest is None:
                    dx, dy = b[0] - a[0], b[1] - a[1]
                    L = dx * dx + dy * dy
                    u = max(0.0, min(1.0, ((pts[0][0] - a[0]) * dx + (pts[0][1] - a[1]) * dy) / L)) if L else 0.0
                else:
                    u = _seg_u(a, b, pts[jbest - 1], pts[jbest])
                v = s[10] + (s[11] - s[10]) * u
                if v <= vmax:
                    t_ok = s[9]  # shu mashina uchun eng erta — keyingi mashinaga o'tamiz
                    break
                vfast = v if vfast is None else min(vfast, v)
            if dmin is None or d < dmin:
                dmin = d
    if t_ok is not None:
        return "ok", None, 0.0, t_ok
    if vfast is not None:
        return "tez", vfast, 0.0, None
    return "yoq", None, (round(dmin) if dmin is not None and dmin <= E else None), None


def compute(mahallas: dict, assign: list[tuple], msgs: dict, window: tuple[int, int], vmax: float, gap: int) -> dict:
    """Bir kun (agentning compute_day'i, tarmoqsiz).
    mahallas: {kalit: {"lines": [geozona], "chegara": pb | None}}; assign: [(mashina, [mahalla kaliti])];
    msgs: {mashina: [xabar]} (GPS'da yo'q mashina — kalit yo'q); window: ish kuni (epoch, hozirgacha qisqartirilgan).
    Qaytaradi: {"mahallalar": {kalit: {...}}, "tashqari": {mashina: s}, "kirgan": {mashina: {kalit: t}}, "ichida": {...}}."""
    by_mfy: dict = {}
    for veh, keys in assign:
        for k in keys:
            if k not in mahallas:
                continue
            b = by_mfy.setdefault(k, {"tex": [], "uid": []})
            if veh not in b["tex"]:
                b["tex"].append(veh)
            if veh in msgs and veh not in b["uid"]:
                b["uid"].append(veh)
    lat0 = next((z["p"][0]["y"] for v in mahallas.values() for z in v["lines"] if z.get("p")), 40.0)
    tracks = {u: Track(m, lat0, gap) for u, m in msgs.items()}
    w0, w1 = window
    tashqari, kirgan, ichida = {}, {}, {}
    for veh, keys in assign:
        raw = msgs.get(veh)
        ks = {k for k in keys if k in mahallas}
        polys = [mahallas[k]["chegara"] for k in ks if mahallas[k].get("chegara")]
        enough = raw is not None and w1 > w0 and sum(1 for m in raw if w0 <= m[0] <= w1) >= 2
        if enough and polys:
            tashqari[veh] = outside_seconds(raw, polys, w0, w1, gap)
        for k in ks:
            pb = mahallas[k].get("chegara")
            if raw is None or not pb:
                continue
            t_in = next((m[0] for m in raw if w0 <= m[0] <= w1 and in_poly(m[1], m[2], pb)), None)
            if t_in:
                kirgan.setdefault(veh, {})[k] = int(t_in)
            if enough:
                ichida.setdefault(veh, {})[k] = inside_seconds(raw, pb, w0, w1, gap)
    res = {}
    for k, b in by_mfy.items():
        lines = mahallas[k]["lines"]
        ids = [z["id"] for z in lines]
        trs = [tracks[u] for u in b["uid"]]
        full = {z["id"]: zone_status(z, trs, vmax) for z in lines}
        st = {i: x[0] for i, x in full.items()}
        res[k] = {"jami": ids, "texnika": b["tex"], "otilgan": [i for i in ids if st[i] == "ok"],
                  "tez": [i for i in ids if st[i] == "tez"],
                  "tez_v": {i: full[i][1] for i in ids if st[i] == "tez"},
                  "masofa": {i: full[i][2] for i in ids if st[i] == "yoq" and full[i][2] is not None},
                  "vaqt": {i: full[i][3] for i in ids if st[i] == "ok"},
                  "gps": sum(1 for t in trs if t.seg) > 0, "hisoblandi": bool(b["uid"])}
    return {"mahallalar": res, "tashqari": tashqari, "kirgan": kirgan, "ichida": ichida}


def visit(msgs, center: tuple[float, float], radius: float | None, poly, vmax: float, min_s: int, gap: int) -> dict | None:
    """МСП / konteyner tashrifi: doira (markaz [lng, lat] + radius m) yoki poligon ichida, tezlik ≤vmax bo'lgan ketma-ket
    nuqtalar orasidagi eng uzun turish. Qaytaradi: {"entered": t, "stay": s, "ok": stay ≥ min_s} yoki None (kirmagan)."""
    if not msgs:
        return None
    kx = 111320.0 * math.cos(math.radians(center[1]))
    ky = 110540.0

    def inside(m):
        if poly:
            return in_poly(m[1], m[2], poly)
        dx, dy = (m[1] - center[0]) * kx, (m[2] - center[1]) * ky
        return math.sqrt(dx * dx + dy * dy) <= (radius or 0)

    entered, best, run_start, run = None, 0, None, 0
    prev = None
    for m in msgs:
        ins = inside(m)
        if ins and entered is None:
            entered = m[0]
        if prev is not None and ins and prev[1] and m[0] - prev[0][0] <= gap and m[3] <= vmax and prev[0][3] <= vmax:
            run += m[0] - prev[0][0]
            if run_start is None:
                run_start = prev[0][0]
        elif not ins or (prev is not None and m[0] - prev[0][0] > gap):
            run, run_start = 0, None
        else:
            run, run_start = 0, None
        best = max(best, run)
        prev = (m, ins)
    if entered is None:
        return None
    return {"entered": int(entered), "stay": int(best), "ok": best >= min_s}
