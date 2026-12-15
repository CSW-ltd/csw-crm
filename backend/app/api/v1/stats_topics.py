"""Admin Statistika — mavzular bo'yicha (wireframe v3). Doira va mavzu huquqi — services/stats_topics."""
from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_roles
from app.db.base import utcnow
from app.models import User
from app.models.enums import Role
from app.services import stats_ctr
from app.services import stats_topics as svc
from app.services.stats_topics_export import to_xlsx

router = APIRouter(tags=["stats"])
Viewer = Depends(require_roles(Role.admin, Role.manager, Role.legal, Role.accountant))
PERIOD = Query("month", pattern="^(today|week|month|year|range)$")


@router.get("/stats/topics")
async def topics(user: User = Viewer) -> dict:
    """Foydalanuvchiga ochiq mavzular (tayyor / tez orada)."""
    return await svc.overview(user)


class OrderIn(BaseModel):
    kind: str = Field(pattern="^(topics|roles)$")
    keys: list[str] = Field(max_length=30)


@router.put("/stats/topics/order")
async def set_order(body: OrderIn, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """S7: orolchadagi mavzular tartibi — har foydalanuvchiga o'zi uchun (users.prefs)."""
    return await svc.set_order(db, user, body.kind, body.keys)


class CovKpisIn(BaseModel):
    sub: str = Field(pattern="^(mfy|msp|kon)$")
    keys: list[str] = Field(max_length=8)


@router.put("/stats/topics/kpis")
async def set_cov_kpis(body: CovKpisIn, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """Qamrov: tepadagi KPI kartalari (jadval ustunlaridan) — har foydalanuvchiga o'zi uchun (users.prefs)."""
    return await svc.set_cov_kpis(db, user, body.sub, body.keys)


@router.get("/stats/topics/ctr/uncovered")
async def uncovered(district_id: int | None = None, sector: int | None = Query(None, ge=0, le=9),
                    section: str | None = Query(None, pattern="^[A-U?]$"), region_id: int | None = None, user: User = Viewer,
                    db: AsyncSession = DB) -> dict:
    """Reestrdagi shartnomasiz faol korxonalar (ish ro'yxati); sector 0 — sohasi noma'lum, section «?» — OKEDsiz; region_id — viloyat."""
    return await svc.uncovered(db, user, district_id, sector, section, region_id)


# ---- Shartnomalar v4 (2026-12-12, services/stats_ctr) ----
DAY = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
MONTH = Query(None, pattern=r"^\d{4}-\d{2}$")


@router.get("/stats/topics/ctr/entered")
async def ctr_entered(day: str | None = DAY, week: str | None = DAY, month: str | None = MONTH, year: str | None = Query(None, pattern=r"^\d{4}$"),
                      district_id: int | None = None, region_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """① Kiritilgan shartnomalar: kun (soatlar), hafta (week — haftaning istalgan kuni), oy, yil (oylar); oldingisiga solishtirish."""
    return await stats_ctr.entered(db, user, day, week, month, district_id, region_id, year=year)


@router.get("/stats/topics/ctr/entered/drill")
async def ctr_entered_drill(kind: str = Query(pattern="^(day|week|month|year)$"), value: str | None = Query(None, pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$"),
                            district_id: int | None = None, region_id: int | None = None, staff_id: int | None = None,
                            limit: int = Query(10, ge=1, le=200), offset: int = Query(0, ge=0), q: str | None = Query(None, max_length=100),
                            sort: str | None = Query(None, max_length=20), desc: bool = False, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """Viloyatlar → tumanlar (region_id) → xodimlar (district_id) → shartnomalar (district_id + staff_id, 10 tadan)."""
    return await stats_ctr.entered_drill(db, user, kind, value, district_id, region_id, staff_id, offset, limit=limit, q=q, sort=sort, desc=desc)


@router.get("/stats/topics/ctr/registry/{contract_id}")
async def ctr_registry(contract_id: int, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """Shartnoma kontragenti ↔ reestr: maydonma-maydon solishtirma."""
    return await stats_ctr.registry(db, user, contract_id)


@router.get("/stats/topics/ctr/types")
async def ctr_types(district_id: int | None = None, region_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """② Korxona turlari qamrovi: viloyatlar → tumanlar (region_id) → turlar (district_id)."""
    return await stats_ctr.types(db, user, district_id, region_id)


@router.get("/stats/topics/ctr/types/list")
async def ctr_type_list(district_id: int, type_id: int, status: str = Query("none", pattern="^(none|process|signed)$"),
                        limit: int = Query(10, ge=1, le=200), offset: int = Query(0, ge=0), q: str | None = Query(None, max_length=100),
                        sort: str | None = Query(None, max_length=20), desc: bool = False, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """Tur bo'yicha korxonalar: shartnomasiz / jarayonda / shartnoma bor (10 tadan)."""
    return await stats_ctr.type_list(db, user, district_id, type_id, status, offset, limit, q, sort, desc)


@router.get("/stats/topics/ctr/sum")
async def ctr_sum(period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                  mode: str = Query("signed", pattern="^(signed|process)$"), month: str | None = MONTH, district_id: int | None = None,
                  region_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """③ Shartnomalar summasi (QQS bilan): davr dinamikasi (oldingi davr bilan) va tanlangan oy uchun top-10 tumanlar."""
    return await stats_ctr.sums(db, user, period, d_from, d_to, mode, month, district_id, region_id)


@router.get("/stats/topics/ctr/funnel")
async def ctr_funnel(period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                     district_id: int | None = None, region_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """④ Jarayon voronkasi va bosqich muddatlari (o'rtacha / eng uzoq, kutayotganlar, chegaradan oshganlar)."""
    return await stats_ctr.funnel(db, user, period, d_from, d_to, district_id, region_id)


@router.get("/stats/topics/{key}")
async def topic(key: str, period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                district_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> dict:
    return await svc.topic(db, user, key, period, d_from, d_to, district_id)


@router.get("/stats/topics/{key}/drill")
async def drill(key: str, district_id: int, staff_id: int | None = None, period: str = PERIOD,
                d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                sub: str = Query("mfy", pattern="^(mfy|msp|kon)$"), user: User = Viewer, db: AsyncSession = DB) -> dict:
    """Tuman → xodimlar; staff_id bilan — xodimning yozuvlari. Qamrov: sub — mfy | msp | kon."""
    return await svc.drill(db, user, key, period, district_id, staff_id, d_from, d_to, sub=sub)


@router.get("/stats/topics/tex/agent-export")
async def tex_agent_export(period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                           district_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> Response:
    """Texnika oylik Excel'i — Windows agenti formatida (A–AD kun varaqlari + «Жами»), doiradagi barcha tumanlar bitta faylda."""
    content, day = await svc.tex_agent_file(db, user, period, d_from, d_to, district_id)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="texnika-{day:%Y-%m}.xlsx"'})


@router.get("/stats/topics/cov/agent-export")
async def cov_agent_export(period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                           district_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> Response:
    """Qamrov oylik fayllari — Windows agenti formatida (MFY, МСП, konteyner), doiradagi har tuman uchun, zip."""
    content, day = await svc.cov_agent_file(db, user, period, d_from, d_to, district_id)
    return Response(content, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="qamrov-{day:%Y-%m}.zip"'})


@router.get("/stats/topics/cov/agent/mfy")
async def cov_agent_mfy(district_id: int, month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), sheet: str | None = None,
                        user: User = Viewer, db: AsyncSession = DB) -> dict:
    """S6a: MFY qamrovi — agent Excel varaqlari brauzer uchun (sheet: hourly | hafta dushanbasi ISO)."""
    return await svc.agent_mfy(db, user, district_id, month, sheet)


@router.get("/stats/topics/{key}/export")
async def export(key: str, period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                 district_id: int | None = None, user: User = Viewer, db: AsyncSession = DB) -> Response:
    data = await svc.topic(db, user, key, period, d_from, d_to, district_id)
    content = await run_in_threadpool(to_xlsx, data)
    name = f"statistika-{key}-{data['from']}-{data['to']}-{utcnow().strftime('%H%M')}.xlsx"
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
