"""«GPS nazorat — bugun» (W4, wireframe «Nazorat») — o'qish. Bitta so'rovda:
- 4 KPI: hozirgi qamrov (oxirgi o'tgan nazorat soati bo'yicha, tuman), keyingi nazorat soati va unga qolgan vaqt,
  liniyadagi mashinalar (jadvaldagilardan mahallaga kirganlari), ochiq ogohlantirishlar, «Кечаги якун»;
- «Соатлик» lentasi: jadvaldagi har mahalla × nazorat soati. Katak holati:
  ok — foiz; same — oldingi soatdagidek, texnika kirgan (cov_same qoidasi); no_entry — soat o'tdi, biriktirilgan texnikaning
  birortasi ham hali kirmagan; wait — soat kelmagan yoki hali hisoblanmagan;
- mahallalar kunlik qamrovi (xarita rangi uchun) va gps-worker holati.
Hisob qoidalari — coverage_view.hourly (agentning «Соатлик»i), bu yerda faqat yig'iladi."""
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models import AppSetting
from app.services.gps import alerts_view, coverage_view
from app.services.gps.coverage_view import _epoch, _ts

STALE_S = 300


def _cell(cp: dict | None, cp_hm: str, vehicles: list[dict]) -> dict:
    """cp bo'sh emas — soat o'tgan va hisoblangan (hourly)."""
    if cp is None:
        return {"st": "wait", "pct": None}
    ins = [v["first_in"] for v in vehicles if v["first_in"]]
    if not any(x <= cp_hm for x in ins):
        return {"st": "no_entry", "pct": cp["pct"]}
    if cp["same"] and any(x < cp_hm for x in ins):  # alerts.cov_same bilan bir xil
        return {"st": "same", "pct": cp["pct"]}
    return {"st": "ok", "pct": cp["pct"]}


async def today(db: AsyncSession, district_id: int, day: date, now: datetime | None = None) -> dict:
    now = now or utcnow()
    now_ts = _epoch(now)
    h = await coverage_view.hourly(db, district_id, day, now)
    cps: list[str] = h["checkpoints"]
    passed = [_ts(day, c) <= now_ts for c in cps]
    cur = max((i for i, p in enumerate(passed) if p), default=None)
    nxt = next((i for i, p in enumerate(passed) if not p), None)

    assigned = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"]}
    went = {v["vehicle_id"] for g in h["groups"] for v in g["vehicles"] if v["first_in"]}
    rows = [{"mahalla_id": g["mahalla_id"], "name": g["name"], "total": g["total"], "day": g["day"],
             "vehicles": [{"vehicle_id": v["vehicle_id"], "plate": v["plate"], "has_gps": v["has_gps"]} for v in g["vehicles"]],
             "cells": [_cell(cp, hm, g["vehicles"]) for cp, hm in zip(g["checkpoints"], cps)]}
            for g in h["groups"]]
    alerts = await alerts_view.list_day(db, district_id, day)

    seen_row = await db.get(AppSetting, "gps_worker_seen")
    seen = datetime.fromisoformat(seen_row.value) if seen_row else None
    return {
        "day": day.isoformat(), "district_id": district_id, "checkpoints": cps, "current": cur,
        "next": {"at": cps[nxt], "in_s": _ts(day, cps[nxt]) - now_ts} if nxt is not None else None,
        "computed_at": h["computed_at"], "final": h["final"],
        "worker": {"seen_at": seen.isoformat(timespec="seconds") if seen else None,
                   "stale": seen is None or (now - seen).total_seconds() > STALE_S},
        "kpi": {"pct": h["kpi"]["checkpoints"][cur] if cur is not None else None, "day_pct": h["kpi"]["pct"],
                "vehicles": len(assigned), "went": len(went), "alerts": alerts["open"], "yesterday": h["kpi"]["yesterday"]},
        "rows": rows,
        "mahallas": {str(g["mahalla_id"]): g["day"] for g in h["groups"]},
    }
