"""Qamrov sozlamalari (PR-E): admin panelida o'zgartiriladi, `app_settings` («gps_coverage», JSON). Standart — Windows
agentidagi qiymatlar (sozlama.ini: tezlik_chegarasi, nazorat_vaqtlari, ish_kuni, iz_uzilishi_soniya)."""
import json
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.models import AppSetting

KEY = "gps_coverage"
DEFAULTS = {
    "vmax": 15,                 # tayoqcha shu tezlikdan sekin o'tilsa — «o'tilgan» (km/soat)
    "checkpoints": ["09:00", "10:00", "12:00", "15:00", "18:00"],
    "workday": "07:00-18:00",   # hududdan tashqari / ichida vaqt shu oraliqda
    "gap_s": 600,               # bundan uzun GPS uzilishi — iz segmenti emas
    "obj_vmax": 5,              # МСП / konteyner: doira ichida shu tezlikdan sekin
    "obj_min_s": 60,            # ... kamida shuncha soniya turish — «xizmat ko'rsatildi»
    "final_at": "10:05",        # kun yakuni ertasi shu vaqtda qotiriladi
    "tex_min_km": 1,            # texnika: kunlik shundan kam yurgan — «turgan»; smena tugashi ham shu chegara bilan
    "tex_hours": "06:05-18:05", # texnika hisobi kun ichida shu oraliqda har soatda
    "tex_speed_limit": 65,      # texnika: tezlik buzilishi chegarasi (izdan sanashda; oraliqlar 65–75 / 76–90 / 91+)
    "alert_out_min": 60,        # ogohlantirish (PR-G): ish vaqtida mahallalardan shuncha daqiqa tashqarida
    "alert_nogps_min": 30,      # ... jadvaldagi mashinadan shuncha daqiqa GPS signali yo'q
    "alert_entry": "09:00",     # ... shu vaqtgacha mahallaga texnika kirmagan
    "alert_same": True,         # ... nazorat soatida qamrov o'zgarmagan
}
_HM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def hm(s: str) -> tuple[int, int]:
    m = _HM.match(s.strip())
    if not m:
        raise ValueError(s)
    return int(m.group(1)), int(m.group(2))


def window(s: str) -> tuple[tuple[int, int], tuple[int, int]]:
    a, b = re.split(r"\s*[-–]\s*", s.strip())
    return hm(a), hm(b)


async def get(db: AsyncSession) -> dict:
    row = await db.get(AppSetting, KEY)
    out = dict(DEFAULTS)
    if row:
        try:
            out.update({k: v for k, v in json.loads(row.value).items() if k in DEFAULTS})
        except (ValueError, AttributeError):
            pass
    return out


def clean(data: dict) -> dict:
    out = {}
    try:
        if "vmax" in data:
            out["vmax"] = float(data["vmax"])
            assert 1 <= out["vmax"] <= 60
        if "obj_vmax" in data:
            out["obj_vmax"] = float(data["obj_vmax"])
            assert 1 <= out["obj_vmax"] <= 30  # 0 — turgan mashina GPS'i ham 1–3 km/soat ko'rsatadi, xizmat sanalmay qoladi
        if "obj_min_s" in data:
            out["obj_min_s"] = int(data["obj_min_s"])
            assert 0 <= out["obj_min_s"] <= 3600
        if "gap_s" in data:
            out["gap_s"] = int(data["gap_s"])
            assert 60 <= out["gap_s"] <= 7200
        if "checkpoints" in data:
            cps = sorted({"%02d:%02d" % hm(x) for x in data["checkpoints"]})
            assert 1 <= len(cps) <= 8
            out["checkpoints"] = cps
        if "workday" in data:
            (h0, m0), (h1, m1) = window(data["workday"])
            assert (h0, m0) < (h1, m1)
            out["workday"] = "%02d:%02d-%02d:%02d" % (h0, m0, h1, m1)
        if "tex_min_km" in data:
            out["tex_min_km"] = float(data["tex_min_km"])
            assert 0.1 <= out["tex_min_km"] <= 50
        if "tex_speed_limit" in data:
            out["tex_speed_limit"] = float(data["tex_speed_limit"])
            assert 20 <= out["tex_speed_limit"] <= 150
        if "tex_hours" in data:
            (h0, m0), (h1, m1) = window(data["tex_hours"])
            assert (h0, m0) < (h1, m1)
            out["tex_hours"] = "%02d:%02d-%02d:%02d" % (h0, m0, h1, m1)
        if "final_at" in data:
            out["final_at"] = "%02d:%02d" % hm(data["final_at"])
        for k in ("alert_out_min", "alert_nogps_min"):
            if k in data:
                out[k] = int(data[k])
                assert 5 <= out[k] <= 600
        if "alert_entry" in data:
            out["alert_entry"] = "%02d:%02d" % hm(data["alert_entry"])
        if "alert_same" in data:
            assert isinstance(data["alert_same"], bool)
            out["alert_same"] = data["alert_same"]
    except (AssertionError, ValueError, TypeError):
        raise invalid("gps_bad_settings", "Qamrov sozlamalari noto'g'ri") from None
    return out


async def put(db: AsyncSession, data: dict) -> dict:
    cur = await get(db)
    cur.update(clean(data))
    v = json.dumps(cur, separators=(",", ":"))
    row = await db.get(AppSetting, KEY)
    if row:
        row.value = v
    else:
        db.add(AppSetting(key=KEY, value=v))
    await db.commit()
    return cur
