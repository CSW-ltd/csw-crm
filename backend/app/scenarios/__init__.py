"""Test ssenariylari (2026-12-22): testga chiqadigan har bosqich uchun mavjud test bazasiga SUN'IY sinov ma'lumoti.

    python -m app.scenarios --list
    python -m app.scenarios --all              # deploy.sh (faqat deploy/test) har deploydan keyin: yo'g'ini qo'shadi
    python -m app.scenarios zone_pick --reset  # shu ssenariy yozuvlarini boshlang'ich holatga qaytaradi

- Bazani tozalamaydi (`app.seed`dan farqi): faqat o'z yozuvlarini (`[TEST]` nomi, `TS-…` raqami) yaratadi / tiklaydi; qayta
  ishga tushirilsa takrorlamaydi, sinovchi o'zgartirgan holatga `--reset`siz tegmaydi.
- Faqat `CSW_SCENARIOS=1` (deploy/test/compose.yml) yoki APP_ENV demo / development / test / local bo'lsa ishlaydi; prod'da — hech qachon.
- Yangi ssenariy: `app/scenarios/<nom>.py` — `TITLE`, `async def apply(db, reset: bool) -> list[str]` (hisobot qatorlari) va
  `SCENARIOS`ga qo'shiladi. Haqiqiy korxona / shaxs ma'lumoti ishlatilmaydi."""
from __future__ import annotations

import os

from app.core.config import get_settings

SAFE_ENVS = {"demo", "development", "dev", "test", "local"}


class ScenarioError(RuntimeError):
    pass


def allowed() -> bool:
    s = get_settings()
    if (s.didox_mode or "").lower() == "live":
        return False
    return os.environ.get("CSW_SCENARIOS") == "1" or (s.app_env or "").lower() in SAFE_ENVS


def registry() -> dict:
    from app.scenarios import district_boundary, geozone_requests, geozone_rules, geozone_writes, geozones, idle_vehicles, market_contract, reports, trails, two_districts, write_no_resource, zone_pick, zones_gone
    return {"zone_pick": zone_pick, "zones_gone": zones_gone, "geozones": geozones, "geozone_rules": geozone_rules,
            "district_boundary": district_boundary, "two_districts": two_districts,
            "geozone_requests": geozone_requests,
            "geozone_writes": geozone_writes, "trails": trails, "reports": reports,
            "write_no_resource": write_no_resource, "idle_vehicles": idle_vehicles,
            "market_contract": market_contract}  # tartib muhim: zones_gone zone_pick olib kelgan geozonalardan
