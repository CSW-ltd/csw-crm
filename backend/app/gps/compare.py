"""CRM qamrovi ↔ Windows agent natijasi (PR-E tayyorlik mezoni: 5 kun tayoqcha darajasida bir xil). FAQAT O'QISH.

gps-worker konteynerida (SmartGPS'ga faqat u chiqadi):

    ../dc cp kesh.zip gps-worker:/tmp/kesh.zip
    ../dc exec gps-worker python -m app.gps.compare --source <ulanish_id> --kesh /tmp/kesh.zip [--days 2026-11-24,2026-11-25]
    ../dc exec gps-worker python -m app.gps.compare --texnika --source <ulanish_id> --kesh /tmp/texnika_kesh.zip   # PR-F
    ../dc exec gps-worker python -m app.gps.compare --msp --source <ulanish_id> --kesh /tmp/msp_kesh.zip           # H3

kesh.zip — agentning `kesh\\<tuman>` papkasidagi kunlik JSON fayllar (repoga qo'yilmaydi, faqat serverda vaqtincha).
Har kun uchun agentning o'z biriktirishi (`biriktirish`: texnika → mahallalar) olinadi, o'sha kunning GPS xabarlari
SmartGPS'dan qayta yuklanadi (agent hisoblagan vaqtgacha) va CRM algoritmi (app/gps/geometry.py) bilan hisoblanadi.
Bazaga hech narsa yozilmaydi. Natija: farq qilgan mahalla/tayoqchalar ro'yxati; hammasi bir xil bo'lsa — chiqish kodi 0."""
import argparse
import asyncio
import json
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.gps import geometry
from app.gps.coverage import at, bounds, structure
from app.gps.live import LivePoller
from app.models import Geozone, GpsSource, Mahalla
from app.services.gps import cov_settings
from app.services.gps.names import match_unit

TZ = timezone(timedelta(hours=5))
TIME_TOL = 60  # vaqtlar (kirgan / ichida / tashqari) shu soniyagacha farq qilsa — bir xil


def read_kesh(path: str) -> dict[date, dict]:
    out = {}
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if not n.lower().endswith(".json"):
                continue
            try:
                d = json.loads(z.read(n).decode("utf-8"))
                out[date.fromisoformat(d["sana"])] = d
            except (ValueError, KeyError, UnicodeDecodeError):
                continue
    return out


def _calc_ts(d: dict, day: date) -> int:
    try:
        return int(datetime.strptime(d.get("hisoblangan", ""), "%Y-%m-%d %H:%M").replace(tzinfo=TZ).timestamp()) + 59
    except ValueError:
        return bounds(day)[1]


def diff_day(agent: dict, crm: dict, ext: dict[int, int], key_of: dict[int, str]) -> list[str]:
    """Farqlar matni. agent — kesh JSON; crm — geometry.compute natijasi (mahalla_id, geozona_id, mashina=plate kalitlari)."""
    out = []
    am = agent.get("mahallalar") or {}
    for mid, r in crm["mahallalar"].items():
        k = key_of[mid]
        a = am.get(k) or {}
        if not a.get("hisoblandi"):
            continue
        for what in ("otilgan", "tez"):
            mine = {ext[i] for i in r[what]}
            theirs = {int(x) for x in a.get(what) or []}
            if mine != theirs:
                out.append(f"  {k}: {what} — faqat CRM {sorted(mine - theirs)}, faqat agent {sorted(theirs - mine)}")
    for what in ("tashqari",):
        for tex, v in (agent.get(what) or {}).items():
            mine = crm[what].get(tex)
            if mine is None or abs(mine - v) > TIME_TOL:
                out.append(f"  {tex}: {what} agent {v} s, CRM {mine}")
    for what in ("kirgan", "ichida"):
        for tex, per in (agent.get(what) or {}).items():
            for k, v in per.items():
                mine = next((x for mid, x in crm[what].get(tex, {}).items() if key_of.get(mid) == k), None)
                if mine is None or abs(mine - v) > TIME_TOL:
                    out.append(f"  {tex} / {k}: {what} agent {v}, CRM {mine}")
    return out


async def run(source_id: int, kesh: str, days: list[date] | None) -> int:
    from app.db.session import SessionLocal
    data = read_kesh(kesh)
    if days:
        data = {d: v for d, v in data.items() if d in days}
    if not data:
        print("Kesh'da kun topilmadi")
        return 2
    poller = LivePoller()
    total_diff, total_sticks = 0, 0
    try:
        async with SessionLocal() as db:
            src = await db.get(GpsSource, source_id)
            if not src or not src.district_id:
                print("Ulanish topilmadi yoki tumanga bog'lanmagan")
                return 2
            st = await cov_settings.get(db)
            mahallas = await structure(db, src.district_id)
            key_of = {m.id: m.name_key for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == src.district_id))).scalars()}
            mid_of = {k: mid for mid, k in key_of.items() if mid in mahallas}
            ext = {z.id: z.ext_id for z in (await db.execute(select(Geozone).where(Geozone.source_id == source_id))).scalars()}
            c = await poller._client(db, src)
            units = {int(u["id"]): str(u.get("nm") or "") for u in await c.search("avl_unit", 0x1)}
            for day in sorted(data):
                a = data[day]
                d0, d1 = bounds(day)
                cut = min(d1, _calc_ts(a, day))
                assign, msgs = [], {}
                for tex, keys in a.get("biriktirish") or []:
                    assign.append((tex, [mid_of[k] for k in keys if k in mid_of]))
                    uid = match_unit(units, tex)
                    if uid is not None and tex not in msgs:
                        m = [x for x in await c.messages(uid, d0, d1) if x[0] <= cut]
                        if m:
                            msgs[tex] = m
                try:
                    (h0, m0), (h1, m1) = cov_settings.window(a.get("ish_kuni") or st["workday"])
                except ValueError:
                    (h0, m0), (h1, m1) = cov_settings.window(st["workday"])
                win = (at(day, h0, m0), min(at(day, h1, m1), cut))
                res = geometry.compute(mahallas, assign, msgs, win, float(a.get("vmax") or st["vmax"]), int(st["gap_s"]))
                diffs = diff_day(a, res, ext, key_of)
                n = sum(len(r["jami"]) for r in res["mahallalar"].values())
                total_sticks += n
                total_diff += len(diffs)
                print(f"{day}: {len(res['mahallalar'])} mahalla, {n} tayoqcha — " + ("bir xil" if not diffs else f"{len(diffs)} farq"))
                for line in diffs:
                    print(line)
    finally:
        await poller.close()
    print(f"Jami: {len(data)} kun, {total_sticks} tayoqcha, {total_diff} farq")
    return 0 if total_diff == 0 else 1


TEX_DUR = ("umumiy", "turish", "motor", "harakat", "xolostoy", "toxtash_vaqt")
TEX_NUM = ("gaz", "poligon", "probeg", "yoqilgi", "toxtash_soni", "tezlik_soni", "maxv")


def diff_texnika(agent_unit: dict, sh, vals: dict) -> list[str]:
    """Bitta mashina-kun: smena (±60 s) va hisobot qiymatlari (vaqt ±60 s, son ±0.1) farqlari."""
    out = []
    a_sh = agent_unit.get("smena")
    if bool(a_sh) != bool(sh):
        return [f"smena: agent {a_sh}, CRM {sh}"]
    if sh and (abs(a_sh[0] - sh[0]) > TIME_TOL or abs(a_sh[1] - sh[1]) > TIME_TOL):
        out.append(f"smena: agent {a_sh[:2]}, CRM {list(sh[:2])}")
    h = agent_unit.get("hisobot") or {}
    for k in TEX_DUR + TEX_NUM:
        a, b = h.get(k), vals.get(k)
        tol = TIME_TOL if k in TEX_DUR else 0.1
        if (a is None) != (b is None) or (a is not None and abs(a - b) > tol):
            out.append(f"{k}: agent {a}, CRM {b}")
    if "tezlik_oraliq" in h and list(h["tezlik_oraliq"]) != list(vals.get("tezlik_oraliq") or []):
        out.append(f"tezlik_oraliq: agent {h['tezlik_oraliq']}, CRM {vals.get('tezlik_oraliq')}")
    return out


async def run_texnika(source_id: int, kesh: str, days: list[date] | None) -> int:
    from app.db.session import SessionLocal
    from app.gps import objects, texnika
    data = read_kesh(kesh)
    if days:
        data = {d: v for d, v in data.items() if d in days}
    if not data:
        print("Kesh'da kun topilmadi")
        return 2
    poller = LivePoller()
    total, diffs_n = 0, 0
    try:
        async with SessionLocal() as db:
            src = await db.get(GpsSource, source_id)
            if not src:
                print("Ulanish topilmadi")
                return 2
            st = await cov_settings.get(db)
            c = await poller._client(db, src)
            res = await c.search("avl_resource", 0x2001)
            tp = objects.templates_of(src)
            moto = objects.find_template(res, tp["texnika"]) if tp.get("texnika") else None
            speed = objects.find_template(res, tp["tezlik"]) if tp.get("tezlik") else None
            if not moto:
                print("Texnika (motochas) shabloni admin panelida tanlanmagan yoki topilmadi")
                return 2
            for day in sorted(data):
                d0 = texnika.day_start(day)
                cut = _calc_ts(data[day], day)
                lines = []
                for uid_s, u in (data[day].get("units") or {}).items():
                    if not uid_s.isdigit() or u.get("gps_yoq"):
                        continue
                    uid = int(uid_s)
                    msgs = await c.messages(uid, d0 - 86400, min(cut, d0 + 2 * 86400))
                    sh = texnika.shift_for_day(msgs, day, cut, float(st["tex_min_km"]))
                    vals = {}
                    if sh:
                        vals.update(texnika.moto_values(await texnika.exec_tables(c, *moto, uid, sh[0] - 60, sh[1] + 60)))
                        if speed:
                            vals.update(texnika.speed_values(await texnika.exec_tables(c, *speed, uid, sh[0] - 60, sh[1] + 60, deep=True),
                                                             float(st["tex_speed_limit"])))
                        if vals and "tezlik_oraliq" not in vals:
                            vals["tezlik_oraliq"] = texnika.bands_from_track(msgs, sh[0], sh[1], float(st["tex_speed_limit"]))
                    total += 1
                    for line in diff_texnika(u, sh, vals):
                        lines.append(f"  {u.get('nom', uid_s)}: {line}")
                diffs_n += len(lines)
                print(f"{day}: {len(data[day].get('units') or {})} mashina — " + ("bir xil" if not lines else f"{len(lines)} farq"))
                for line in lines:
                    print(line)
    finally:
        await poller.close()
    print(f"Jami: {len(data)} kun, {total} mashina-kun, {diffs_n} farq")
    return 0 if diffs_n == 0 else 1


def diff_visits(agent: list[dict], crm: list[dict]) -> list[str]:
    """Tashriflar (H3): kalit — (tur, geozona nomi kaliti, davlat raqami, kirish); davomiylik ±60 s."""
    from app.gps.visits import nkey
    from app.services.gps.names import plate_key
    tur = {"МСП": "msp", "Контейнер": "kon"}
    key = lambda v: (tur.get(v.get("tur"), v.get("tur")), nkey(v["geozona"]), plate_key(v["mashina"]), v["kirish"])  # noqa: E731
    a, c = {key(v): v for v in agent}, {key(v): v for v in crm}
    out = [f"  faqat agent: {v['geozona']} / {v['mashina']} / {v['kirish']}" for k, v in a.items() if k not in c]
    out += [f"  faqat CRM: {v['geozona']} / {v['mashina']} / {v['kirish']}" for k, v in c.items() if k not in a]
    out += [f"  {v['geozona']} / {v['mashina']}: davom agent {v['davom']}, CRM {c[k]['davom']}"
            for k, v in a.items() if k in c and abs((v["davom"] or 0) - (c[k]["davom"] or 0)) > TIME_TOL]
    return out


async def run_msp(source_id: int, kesh: str, days: list[date] | None) -> int:
    from app.db.session import SessionLocal
    from app.gps import visits
    data = read_kesh(kesh)
    if days:
        data = {d: v for d, v in data.items() if d in days}
    if not data:
        print("Kesh'da kun topilmadi")
        return 2
    runner = visits.Runner(LivePoller())
    total, diffs_n = 0, 0
    try:
        async with SessionLocal() as db:
            src = await db.get(GpsSource, source_id)
            if not src or not src.district_id:
                print("Ulanish topilmadi yoki tumanga bog'lanmagan")
                return 2
            st = await cov_settings.get(db)
            for day in sorted(data):
                a = data[day]
                try:
                    cut = int(datetime.fromisoformat(a["hisoblangan"]).timestamp())
                except (KeyError, ValueError):
                    cut = visits.window(day, st["visit_day"])[1]
                crm, err = await runner.fetch(db, src.district_id, day, cut, st["visit_day"])
                if err:
                    print(f"{day}: xato — {err}")
                lines = diff_visits(a.get("tashriflar") or [], crm)
                total += len(crm)
                diffs_n += len(lines)
                print(f"{day}: agent {len(a.get('tashriflar') or [])}, CRM {len(crm)} tashrif — " +
                      ("bir xil" if not lines else f"{len(lines)} farq"))
                for line in lines:
                    print(line)
    finally:
        await runner.poller.close()
    print(f"Jami: {len(data)} kun, {total} tashrif, {diffs_n} farq")
    return 0 if diffs_n == 0 else 1


def main() -> None:
    p = argparse.ArgumentParser(description="CRM qamrovi ↔ agent kesh solishtirish (faqat o'qish)")
    p.add_argument("--source", type=int, required=True, help="GPS ulanish id (admin › GPS ulanishlari)")
    p.add_argument("--kesh", required=True, help="agent kesh papkasining zip fayli")
    p.add_argument("--days", default="", help="vergul bilan YYYY-MM-DD (bo'sh — kesh'dagi hamma kunlar)")
    p.add_argument("--texnika", action="store_true", help="texnika hisoboti kesh'ini solishtirish (PR-F)")
    p.add_argument("--msp", action="store_true", help="МСП/konteyner tashriflari kesh'ini solishtirish (H3, kesh/msp/<tuman>)")
    a = p.parse_args()
    days = [date.fromisoformat(x.strip()) for x in a.days.split(",") if x.strip()] or None
    sys.exit(asyncio.run((run_msp if a.msp else run_texnika if a.texnika else run)(a.source, a.kesh, days)))


if __name__ == "__main__":
    main()
