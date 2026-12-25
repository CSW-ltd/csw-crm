"""GPS xodimi: kunlik ish jadvali, qizil kartalar (biriktirilmagan arizalar), mashina biriktirish va buyurtma varaqasi,
jonli xarita (PR-C). GPS xodimi bir nechta tumanga biriktirilishi mumkin — `district_id` doirada bo'lishi shart."""
import hashlib
import json
from datetime import date, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, Path, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, get_storage, require_perm, require_roles
from app.core.errors import forbidden, invalid
from app.models import User
from app.models.enums import Role
from app.repositories import requests as req_repo
from app.schemas import AssignIn, RequestOut
from app.services import access, assignment_service, closures, locations, mahalla_groups, schedule
from app.services.storage import Storage
from app.services.gps import (idle_view, alert_report, alerts_view, book, hashar, compare_view, crm_zones, coverage_view, drivers, grafik, live_view, passport, svodka, tex_detail, tex_kpi, texnika_view, today_view, trails, transfers, zone_pick,
                              recalc, repairs, reports, reports_own, vehicles_view, visits_view, waybills, yearly)

router = APIRouter(prefix="/gps", tags=["gps"])
Gps = Depends(require_roles(Role.gps, Role.admin))
Live = Depends(require_roles(Role.gps, Role.admin, Role.manager))  # jonli xarita — faqat o'qish
Watch = Depends(require_roles(Role.admin, Role.manager))  # «GPS nazorat» — tumanlar solishtiruvi (PR-G3)
Manager = Depends(require_roles(Role.manager))
MONTH = Query(..., pattern=r"^20\d\d-(0[1-9]|1[0-2])$")


def _report_user(user: User = Depends(require_roles(Role.admin, Role.gps))) -> User:
    """Oylik ogohlantirishlar hisoboti — admin va GPS rol rahbari."""
    if user.role != Role.admin and not access.is_head(user):
        raise forbidden("Hisobot admin va GPS rol rahbariga ochiq")
    return user


Report = Depends(_report_user)
Book = Depends(require_roles(Role.admin, Role.manager, Role.gps))
Edit = Depends(require_roles(Role.gps))  # W3a: Grafik (ish jadvali) — faqat GPS xodimi tahrirlaydi; admin/manager ko'radi  # W1: qamrov matritsasi — admin Statistika va dispatch'da bir xil
PERIOD = Query("week", pattern="^(today|week|month|year|range)$")


@router.get("/book/matrix")
async def book_matrix(period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                      district_id: int | None = None, user: User = Book, db: AsyncSession = DB) -> dict:
    """W1: Respublika / viloyat → tumanlar matritsasi (MFY, МСП, konteyner, texnika — agent ko'rsatkichlari), o'tgan davr bilan."""
    return await book.matrix(db, user, period, d_from, d_to, district_id)


@router.get("/book/week-kpi")
async def book_week_kpi(district_id: int | None = None, region_id: int | None = None, user: User = Book, db: AsyncSession = DB) -> dict:
    """Qamrov KPI — joriy hafta (dushanba → bugun), davr tanlovidan mustaqil: MFY qamrovi %, mahalla ichida / tashqarida vaqt,
    borilmagan konteyner / МСП (grafikda rejadagilar)."""
    return await book.week_kpi(db, user, district_id, region_id)


@router.get("/book/week-kpi/{kpi}")
async def book_week_kpi_detail(kpi: str, district_id: int, user: User = Book, db: AsyncSession = DB) -> dict:
    """KPI bosilganda — tuman jadvali (mahallalar / mashinalar / borilmagan obyektlar joylashuvi bilan)."""
    return await book.week_kpi_detail(db, user, kpi, district_id)


class BookKpisIn(BaseModel):
    keys: list[str] = Field(max_length=8)


@router.put("/book/kpis")
async def book_kpis(body: BookKpisIn, user: User = Book, db: AsyncSession = DB) -> dict:
    """Matritsa tepasidagi KPI kartalari — har foydalanuvchiga o'zi uchun (users.prefs)."""
    return {"pinned": await book.set_pinned(db, user, body.keys)}


@router.get("/book/{district_id}/agent-mfy")
async def book_agent_mfy(district_id: int, month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), sheet: str | None = None,
                         user: User = Book, db: AsyncSession = DB) -> dict:
    """W2: tuman kitobi › MFY — agent varaqlari (haftalik / «Соатлик»), Statistika bilan bitta manba."""
    return await book.agent_mfy(db, user, district_id, month, sheet)


@router.get("/book/{district_id}/mahallas/{mahalla_id}")
async def book_mahalla(district_id: int, mahalla_id: int, day: date, user: User = Book, db: AsyncSession = DB) -> dict:
    """W2: o'ng panel — mahalla (mashinalar, tayoqchalar, 14 kunlik qamrov)."""
    return await book.mahalla(db, user, district_id, mahalla_id, day)


@router.get("/book/{district_id}/objects")
async def book_objects(district_id: int, kind: str = Query(..., pattern="^(msp|kon)$"), period: str = PERIOD,
                       d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                       user: User = Book, db: AsyncSession = DB) -> dict:
    """W2: МСП / konteyner — obyekt × kun (agent holatlari), katakda tashriflar."""
    return await book.objects(db, user, district_id, kind, period, d_from, d_to)


@router.get("/book/tex/last-day")
async def book_tex_last_day(district_id: int | None = None, user: User = Book, db: AsyncSession = DB) -> dict:
    """Texnika hisoblangan oxirgi kun — «Texnika» bo'limi shu kun turgan oy bilan ochiladi (bo'sh oyga tushmaydi)."""
    return await book.tex_last_day(db, user, district_id)


@router.get("/book/{district_id}/tex")
async def book_tex(district_id: int, period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                   user: User = Book, db: AsyncSession = DB) -> dict:
    """W2b: Texnika — mashina × kun (agent «Жами» ustunlari, kunlik km / turib / GPS yo'q)."""
    return await book.tex(db, user, district_id, period, d_from, d_to)


@router.get("/book/{district_id}/tex/kpi")
async def book_tex_kpi(district_id: int, day: date | None = None, period: str = PERIOD, d_from: date | None = Query(None, alias="from"),
                       d_to: date | None = Query(None, alias="to"), user: User = Book, db: AsyncSession = DB) -> dict:
    """Texnika KPI'lari: day — kun varag'i; aks holda davr («Жами», oy boshidan). Ro'yxatlar: chiqqan / chiqmagan, km, poligon,
    tezlik buzilishlari (vaqti bilan), uzoq turib qolganlar, tuman dispetcherlari."""
    from app.db.base import utcnow
    from app.services import stats_topics as st
    book.check_district(user, district_id)
    if day:
        return await tex_kpi.day_kpi(db, district_id, day)
    w = st.window(period, d_from, d_to, utcnow())
    return await tex_kpi.period_kpi(db, district_id, w.d0, w.d1)


@router.get("/book/{district_id}/tex/detail")
async def book_tex_detail(district_id: int, kind: str = Query(..., pattern="^(speed|poligon|km)$"), day: date | None = None, period: str = PERIOD,
                          d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                          vehicle_id: int | None = None, band: int | None = Query(None, ge=0, le=2), user: User = Book, db: AsyncSession = DB) -> dict:
    """Jadvaldagi son bosilganda: tezlik buzilishlari (nuqtasi bilan), poligon reyslari yoki kunlik masofalar."""
    from app.db.base import utcnow
    from app.services import stats_topics as st
    book.check_district(user, district_id)
    if day:
        d0, d1 = day, day + timedelta(days=1)
    else:
        w = st.window(period, d_from, d_to, utcnow())
        d0, d1 = w.d0, w.d1
    return await tex_detail.detail(db, district_id, kind, d0, d1, vehicle_id, band)


@router.get("/book/{district_id}/tex/{vehicle_id}/track")
async def book_tex_track(district_id: int, vehicle_id: int, day: date, t0: int | None = None, t1: int | None = None,
                         user: User = Book, db: AsyncSession = DB) -> dict:
    """Mashinaning kunlik aniq izi; t0–t1 (epoch) — bitta reys."""
    book.check_district(user, district_id)
    return await tex_detail.track(db, district_id, vehicle_id, day, t0, t1)


@router.get("/book/{district_id}/tex/{vehicle_id}/poligon")
async def book_tex_poligon(district_id: int, vehicle_id: int, day: date, user: User = Book, db: AsyncSession = DB) -> dict:
    """Mashinaning kunlik poligon qatnovlari — mahalladan chiqqandan poligondan chiqquncha jonli iz (raqamlangan)."""
    book.check_district(user, district_id)
    return await tex_kpi.poligon_trips(db, district_id, vehicle_id, day)


@router.get("/book/{district_id}/tex/{vehicle_id}")
async def book_tex_day(district_id: int, vehicle_id: int, day: date, user: User = Book, db: AsyncSession = DB) -> dict:
    """W2b: o'ng panel — mashinaning bir kuni (agent kunlik varag'i, smena chizig'i)."""
    return await book.tex_day(db, user, district_id, vehicle_id, day)


@router.get("/book/{district_id}/groups")
async def book_groups(district_id: int, kind: str = Query(..., pattern="^(msp|kon)$"), period: str = PERIOD,
                      d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                      user: User = Book, db: AsyncSession = DB) -> dict:
    """W2b: «Гуруҳлар текшируви» — SmartGPS guruhlari va guruhsiz obyektlar, davr bo'yicha borilganlar."""
    return await book.groups(db, user, district_id, kind, period, d_from, d_to)


@router.get("/book/agent-export")
async def book_agent_export(period: str = PERIOD, d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                            district_id: int | None = None, user: User = Book, db: AsyncSession = DB) -> Response:
    """Agent fayllari zip'i (MFY, МСП, konteyner) — doiradagi tumanlar (GPS xodimiga ham)."""
    content, day = await book.agent_zip(db, user, period, d_from, d_to, district_id)
    return Response(content, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="qamrov-{day:%Y-%m}.zip"'})


def _district(user: User, district_id: int | None) -> int:
    """So'ralgan tuman (doirada bo'lishi shart) yoki xodimning asosiy tumani."""
    return live_view.pick_district(user, district_id)


class ScheduleRowIn(BaseModel):
    vehicle_id: int
    driver_id: int | None = None
    service: str = Field("legal", pattern="^(legal|individual)$")
    mahallas: str | None = Field(None, max_length=500)  # izoh (topilmagan nomlar / erkin matn)
    mahalla_ids: list[int] = Field(default_factory=list, max_length=300)
    object_ids: list[int] | None = Field(None, max_length=2000)  # МСП/konteyner; None — eski biriktirish saqlanadi


class DayOffIn(BaseModel):
    vehicle_id: int
    reason: str = Field("", max_length=200)


class RepairIn(BaseModel):
    vehicle_id: int
    reason: str = Field("", max_length=1000)


class ScheduleIn(BaseModel):
    rows: list[ScheduleRowIn] = Field(max_length=200)
    off: list[DayOffIn] | None = Field(None, max_length=200)  # W3a «Chiqmaydi»; None — eski ro'yxat saqlanadi
    reason: str | None = Field(None, max_length=1000)  # G1: saqlangan bugungi / o'tgan kunni o'zgartirish izohi
    repairs: list[RepairIn] | None = Field(None, max_length=200)  # G2: kunning «Nosoz» ro'yxati; None — o'zgarmaydi
    repair_close: list[RepairIn] | None = Field(None, max_length=200)  # G2: nosozdan chiqarilganlar izohi


@router.get("/schedule")
async def get_schedule(day: date | None = None, district_id: int | None = Query(None), user: User = Book, db: AsyncSession = DB) -> dict:
    d = _district(user, district_id)
    from sqlalchemy import select
    from app.models import User as U, Vehicle
    day = day or schedule.today()
    vehicles = (await db.execute(select(Vehicle).where(Vehicle.district_id == d, Vehicle.is_active).order_by(Vehicle.plate))).scalars()
    drivers_ = (await db.execute(select(U).where(U.role == Role.driver, U.district_id == d, U.is_active).order_by(U.full_name))).scalars()
    names = await schedule.mahalla_map(db, d)
    rows = await schedule.day_rows(db, d, day)
    staff = list(drivers_)
    have = {u.id for u in staff}
    for r in rows:  # o'sha kuni ishlagan, keyin arxivga o'tgan haydovchi ham ko'rinsin
        if r.driver and r.driver.id not in have:
            have.add(r.driver.id)
            staff.append(r.driver)
    closed_reason = await closures.reason_if_closed(db, user, "gps_schedule_edit", d)
    from app.services.gps import unmatched
    return {"day": day, "district_id": d, "rows": [schedule.row_out(r, names) for r in rows],
            "unlinked": await unmatched.day_items(db, d, day),
            "can_edit": user.role == Role.gps and not closed_reason, "closed_reason": closed_reason,  # R2b: rahbar yopgan bo'lsa
            "locked": await schedule.is_locked(db, d, day), "changes": await schedule.changes(db, d, day),
            "off": [{"vehicle_id": o.vehicle_id, "reason": o.reason} for o in await schedule.day_off(db, d, day)],
            "repairs": [repairs.out(r) for r in (await repairs.active(db, d, day)).values()],  # G2 «Nosoz»
            "too_old": repairs.too_old(day) and not await repairs.unlocked(db, d, day), "window_days": repairs.WINDOW_DAYS,
            "can_unlock": user.role == Role.admin,
            "mahallas": [{"id": i, "name": n} for i, n in names.items()],
            "mahalla_groups": [mahalla_groups.out(g, names) for g in await mahalla_groups.list_(db, d)],
            "objects": [{"id": o.id, "kind": o.kind, "name": o.name, "group": o.group_name, "mahalla_id": o.mahalla_id}
                        for o in await schedule.object_list(db, d)],
            "vehicles": [{"id": v.id, "plate": v.plate, "model": v.model} for v in vehicles],
            "drivers": [{"id": u.id, "full_name": u.full_name, "phone": u.phone} for u in staff],
            "defaults": {str(k): v for k, v in (await drivers.defaults(db, d)).items()},
            "lent": await hashar.day_lent(db, d, day),  # hashar: shu kuni boshqa tumanga berilgan o'z texnikasi
            "hashar_from": {str(r.vehicle_id): n for r, n in await _guest_from(db, rows)}}  # hashar: boshqa tuman texnikasi → egasi tumani


async def _guest_from(db: AsyncSession, rows) -> list:
    from sqlalchemy import select
    from app.models import District
    g = [r for r in rows if r.hashar_id]
    names = dict((await db.execute(select(District.id, District.name).where(District.id.in_([r.vehicle.district_id for r in g] or [-1])))).all())
    return [(r, names.get(r.vehicle.district_id, "")) for r in g]


@router.put("/schedule")
async def put_schedule(body: ScheduleIn, day: date | None = None, district_id: int | None = Query(None), user: User = Edit,
                       db: AsyncSession = DB) -> list[dict]:
    d = _district(user, district_id)
    rows = await schedule.save_day(db, user, d, day or schedule.today(), [r.model_dump() for r in body.rows],
                                   None if body.off is None else [o.model_dump() for o in body.off], body.reason,
                                   None if body.repairs is None else [o.model_dump() for o in body.repairs],
                                   [o.model_dump() for o in body.repair_close or []])
    names = await schedule.mahalla_map(db, d)
    return [schedule.row_out(r, names) for r in rows]


@router.post("/schedule/copy")
async def copy_schedule(from_day: date, day: date | None = None, district_id: int | None = Query(None), user: User = Edit,
                        db: AsyncSession = DB, reason: str | None = Body(None, embed=True, max_length=1000)) -> list[dict]:
    d = _district(user, district_id)
    rows = await schedule.copy_day(db, user, d, day or schedule.today(), from_day, reason)
    names = await schedule.mahalla_map(db, d)
    return [schedule.row_out(r, names) for r in rows]


@router.get("/schedule/week")
async def schedule_week(from_: date = Query(..., alias="from"), district_id: int | None = Query(None), user: User = Book,
                        db: AsyncSession = DB) -> list[dict]:
    """W3a: Grafik hafta lentasi (Du–Ya) — jadval / «Chiqmaydi» soni, kunlik MFY qamrovi %."""
    d = _district(user, district_id)
    return await grafik.week(db, d, from_ - timedelta(days=from_.weekday()))


Admin = Depends(require_roles(Role.admin))


# ---------------- hashar (bir kunlik yordam, 2026-12-19) ----------------
@router.get("/hashar")
async def hashar_list(from_: date | None = Query(None, alias="from"), to: date | None = None, district_id: int | None = Query(None),
                      user: User = Book, db: AsyncSession = DB) -> dict:
    """So'ralgan va berilgan hasharlar (sukut — 7 kun oldindan ertagacha)."""
    t = schedule.today()
    return await hashar.listing(db, user, district_id, from_ or t - timedelta(days=7), to or t + timedelta(days=1))


@router.get("/hashar/options")
async def hashar_options(day: date, district_id: int | None = Query(None), user: User = Edit, db: AsyncSession = DB) -> dict:
    return await hashar.options(db, user, _district(user, district_id), day)


@router.post("/hashar", status_code=201)
async def hashar_request(body: hashar.HasharIn, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await hashar.request(db, user, body)


@router.post("/hashar/{hid}/approve")
async def hashar_approve(hid: int, body: hashar.DecideIn, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await hashar.approve(db, user, hid, body)


@router.post("/hashar/{hid}/reject")
async def hashar_reject(hid: int, body: hashar.DecideIn, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await hashar.reject(db, user, hid, body)


@router.post("/hashar/{hid}/cancel")
async def hashar_cancel(hid: int, body: hashar.DecideIn, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await hashar.cancel(db, user, hid, body)


def _base(request: Request) -> str:
    """QR havolasi — so'rov kelgan portal (edge nginx Host'ni uzatadi); prod / test — https."""
    host = request.headers.get("host") or request.url.netloc
    scheme = "http" if host.startswith(("localhost", "127.0.0.1")) or ":" in host else "https"
    return f"{scheme}://{host}"


@router.get("/waybills/verify/{token}")
async def waybill_verify(token: str = Path(..., min_length=10, max_length=32, pattern=r"^[A-Za-z0-9_-]+$"),
                         db: AsyncSession = DB) -> dict:
    """W (3a): QR orqali ochiq tekshiruv — kirishsiz; faqat raqam, sana, mashina raqami, tuman va holat."""
    return await waybills.verify(db, token)


@router.get("/waybills")
async def waybills_day(request: Request, day: date | None = None, district_id: int | None = Query(None), user: User = Book,
                       db: AsyncSession = DB) -> list[dict]:
    """W: kunning amaldagi yo'l varaqalari (grafik saqlanganda shakllanadi) — chop etish uchun, QR bilan."""
    return await waybills.list_day(db, _district(user, district_id), day or schedule.today(), _base(request))


@router.post("/schedule/unlock")
async def schedule_unlock(day: date, district_id: int | None = Query(None), user: User = Admin, db: AsyncSession = DB) -> dict:
    """G2: 15 kundan eski kun grafigini GPS xodimiga ochish (faqat admin)."""
    await repairs.unlock(db, user, _district(user, district_id), day)
    return {"ok": True}


@router.get("/schedule/recalc")
async def schedule_recalc_state(district_id: int | None = Query(None), user: User = Book, db: AsyncSession = DB) -> dict:
    """G2: «15 kunni qayta hisoblash» — qayta hisoblanadigan kunlar va oxirgi navbat holati."""
    return await recalc.state(db, _district(user, district_id))


@router.post("/schedule/recalc")
async def schedule_recalc(district_id: int | None = Query(None), user: User = Edit, db: AsyncSession = DB) -> dict:
    return await recalc.enqueue(db, user, _district(user, district_id))


class UnmatchedLinkIn(BaseModel):
    raw_plate: str = Field(min_length=2, max_length=40)
    model: str | None = Field(default=None, max_length=80)


@router.post("/schedule/unmatched/add-vehicle")
async def unmatched_add_vehicle(body: UnmatchedLinkIn, district_id: int | None = Query(None), user: User = Gps,
                                db: AsyncSession = DB) -> dict:
    """ТЕХ СВОДКА'da topilmagan raqam → GPS'siz mashina (yoki shu raqamli mavjud mashina); tumandagi barcha bog'lanmagan
    qatorlar (o'tgan kunlar ham) shu mashinaga bog'lanadi."""
    from app.services.gps import unmatched
    return await unmatched.add_and_link(db, user, _district(user, district_id), body.raw_plate, body.model)


# --- mahalla guruhlari (PR-E1): GPS xodimi tuzgan to'plamlar ---
class MahallaGroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    mahalla_ids: list[int] = Field(min_length=1, max_length=300)


@router.post("/mahalla-groups")
async def create_mahalla_group(body: MahallaGroupIn, district_id: int | None = Query(None), user: User = Edit,
                               db: AsyncSession = DB) -> dict:
    return mahalla_groups.out(await mahalla_groups.create(db, user, _district(user, district_id), body.name, body.mahalla_ids))


@router.put("/mahalla-groups/{group_id}")
async def update_mahalla_group(group_id: int, body: MahallaGroupIn, district_id: int | None = Query(None), user: User = Edit,
                               db: AsyncSession = DB) -> dict:
    return mahalla_groups.out(await mahalla_groups.update(db, _district(user, district_id), group_id, body.name, body.mahalla_ids))


@router.delete("/mahalla-groups/{group_id}")
async def delete_mahalla_group(group_id: int, district_id: int | None = Query(None), user: User = Edit, db: AsyncSession = DB) -> dict:
    await mahalla_groups.delete(db, _district(user, district_id), group_id)
    return {"ok": True}


# --- ТЕХ СВОДКА importi (o'tish davri): avval tekshirish, keyin tanlangan kunlarni yozish ---
async def _svodka_file(file: UploadFile) -> bytes:
    content = await file.read(svodka.MAX_BYTES + 1)
    if len(content) > svodka.MAX_BYTES:
        raise invalid("svodka_too_big", "Fayl 5 MB dan katta")
    return content


@router.post("/schedule/import/preview")
async def svodka_preview(file: UploadFile = File(...), district_id: int | None = Query(None), user: User = Edit,
                         db: AsyncSession = DB) -> dict:
    """Dry-run: fayldagi kunlar, moslangan qatorlar, topilmagan mashina/mahalla/haydovchilar. Bazaga yozmaydi."""
    return await svodka.analyze(db, _district(user, district_id), await _svodka_file(file))


@router.post("/schedule/import/apply")
async def svodka_apply(file: UploadFile = File(...), days: str = Form(..., max_length=4000), replace: bool = Form(False),
                       reason: str | None = Form(None, max_length=1000), district_id: int | None = Query(None), user: User = Edit, db: AsyncSession = DB) -> dict:
    """Tanlangan kunlar (vergul bilan, YYYY-MM-DD). Jadvali bor kun faqat replace=true bilan almashtiriladi."""
    try:
        wanted = [date.fromisoformat(x.strip()) for x in days.split(",") if x.strip()]
    except ValueError:
        raise invalid("svodka_bad_days", "Kunlar noto'g'ri") from None
    return await svodka.apply(db, user, _district(user, district_id), await _svodka_file(file), wanted, replace, reason)


# --- MFY qamrovi va МСП/konteynerlar (PR-E): natijani gps-worker yozadi, bu yerda faqat o'qiladi ---
@router.get("/coverage")
async def coverage(day: date | None = None, district_id: int | None = Query(None), user: User = Live, db: AsyncSession = DB) -> dict:
    """«Соатлик»: jadvaldagi mahallalar, nazorat soatlari foizlari (hafta boshidan davom etuvchi), mashina vaqtlari."""
    return await coverage_view.hourly(db, _district(user, district_id), day or schedule.today())


@router.get("/compare")
async def compare(day: date | None = None, user: User = Watch, db: AsyncSession = DB) -> dict:
    """«GPS nazorat» (PR-G3): admin — barcha GPS ulangan tumanlar, manager — o'z tumanlari; eng past qamrov yuqorida."""
    return await compare_view.compare(db, user, day or schedule.today())


@router.get("/today")
async def today(day: date | None = None, district_id: int | None = Query(None), user: User = Live, db: AsyncSession = DB) -> dict:
    """«GPS nazorat — bugun» (W4): 4 KPI, keyingi nazorat soati, «Соатлик» lentasi (MFY × soat), xarita ranglari, worker holati."""
    return await today_view.today(db, _district(user, district_id), day or schedule.today())


@router.get("/coverage/mahallas/{mahalla_id}")
async def coverage_mahalla(mahalla_id: int, day: date | None = None, district_id: int | None = Query(None), user: User = Live,
                           db: AsyncSession = DB) -> dict:
    """Mahalla tafsiloti: tayoqchalar holati (xarita uchun koordinatalar bilan), 7 kunlik qamrov, biriktirilgan texnika."""
    return await coverage_view.mahalla_detail(db, _district(user, district_id), mahalla_id, day or schedule.today())


@router.get("/coverage/export")
async def coverage_export(day: date | None = None, district_id: int | None = Query(None), user: User = Live,
                          db: AsyncSession = DB) -> Response:
    """«Соатлик» Excel (agent formatida, kirill) — tanlangan kun oyi, shu kungacha."""
    from app.models import District
    d = _district(user, district_id)
    day = day or schedule.today()
    dist = await db.get(District, d)
    data = await coverage_view.export_month(db, d, dist.name if dist else str(d), day)
    fname = f"qamrov-{day:%Y-%m}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# --- Texnika kunlik hisoboti (PR-F): gps-worker har soatda yozadi ---
@router.get("/texnika")
async def texnika(day: date | None = None, district_id: int | None = Query(None), user: User = Live, db: AsyncSession = DB) -> dict:
    """A–AD qiymatlari (smena bo'yicha), turib qolgan kunlar, KPI va smena chizig'i."""
    return await texnika_view.report(db, _district(user, district_id), day or schedule.today(), user, places=True)


@router.get("/texnika/export")
async def texnika_export(day: date | None = None, district_id: int | None = Query(None), user: User = Live,
                         db: AsyncSession = DB) -> Response:
    """Oylik Excel (agent formatida): har kun — A–AD varag'i, oxirida «Жами»."""
    from app.models import District
    d = _district(user, district_id)
    day = day or schedule.today()
    dist = await db.get(District, d)
    data = await texnika_view.export_month(db, [(d, dist.name if dist else str(d))], day)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="texnika-{day:%Y-%m}.xlsx"'})


class IdleIn(BaseModel):
    stopped: date | None = None  # null — qo'lda kiritilgan sana o'chiriladi (GPS tarixidan topilgani ishlatiladi)


@router.put("/texnika/idle/{vehicle_id}")
async def texnika_idle(vehicle_id: int, body: IdleIn, district_id: int | None = Query(None), user: User = Gps,
                       db: AsyncSession = DB) -> dict:
    """GPS tarixi bo'lmagan mashina uchun to'xtagan sanani qo'lda kiritish."""
    await texnika_view.set_idle(db, user, _district(user, district_id), vehicle_id, body.stopped)
    return {"ok": True}


# --- To'xtab qolgan texnika (T1, 2026-12-25): GPS rol rahbari oynasi ---
@router.get("/idle")
async def idle_list(district_id: int | None = Query(None), user: User = Gps, db: AsyncSession = DB) -> dict:
    return await idle_view.listing(db, user, district_id)


@router.post("/idle", status_code=201)
async def idle_create(body: idle_view.NewIdleBody, user: User = Gps, db: AsyncSession = DB) -> dict:
    """SmartGPS'da yo'q texnikani nofaol sifatida qo'shish (T1b)."""
    return await idle_view.create(db, user, body)


@router.post("/idle/{vehicle_id}/remove")
async def idle_remove(vehicle_id: int, body: idle_view.RemoveBody, user: User = Gps, db: AsyncSession = DB) -> dict:
    await idle_view.remove(db, user, vehicle_id, body)
    return {"ok": True}


@router.put("/idle/{vehicle_id}")
async def idle_save(vehicle_id: int, body: idle_view.IdleBody, user: User = Gps, db: AsyncSession = DB) -> dict:
    """To'xtagan sana va joyini qo'lda kiritish (stopped: null — olib tashlash)."""
    await idle_view.save(db, user, vehicle_id, body)
    return {"ok": True}


# --- Haydovchilar (2026-12-16): GPS xodimi kiritadi; admin API orqali faqat o'qiydi ---
@router.get("/drivers")
async def driver_list(district_id: int | None = Query(None), all_districts: bool = False, user: User = Gps, db: AsyncSession = DB) -> list[dict]:
    return await drivers.listing(db, await live_view.pick_districts(db, user, district_id, all_districts))


@router.get("/drivers/options")
async def driver_options(district_id: int | None = Query(None), user: User = Gps, db: AsyncSession = DB) -> dict:
    """Biriktirish uchun tuman texnikalari va mahallalari."""
    return await drivers.options(db, _district(user, district_id))


@router.get("/drivers/files/{file_id}")
async def driver_file(file_id: int, user: User = Gps, db: AsyncSession = DB, storage: Storage = Depends(get_storage)) -> Response:
    data, name = await drivers.file(db, storage, user, file_id)
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(name)}", "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/drivers/files", status_code=201)
async def driver_file_upload(kind: str = Form(..., max_length=20), file: UploadFile = File(...), user: User = Edit, db: AsyncSession = DB,
                             storage: Storage = Depends(get_storage)) -> dict:
    """Hujjat (PDF) — avval yuklanadi, karta saqlanganda id'si bilan biriktiriladi."""
    return await drivers.upload(db, storage, user, kind, await file.read(), file.filename or "")


@router.post("/drivers", status_code=201)
async def driver_create(body: drivers.DriverIn, district_id: int | None = Query(None), user: User = Edit, db: AsyncSession = DB) -> dict:
    return await drivers.create(db, user, _district(user, district_id), body)


@router.get("/drivers/{driver_id}")
async def driver_detail(driver_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await drivers.detail(db, user, driver_id)


@router.put("/drivers/{driver_id}")
async def driver_update(driver_id: int, body: drivers.DriverIn, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await drivers.update(db, user, driver_id, body)


class ArchiveIn(BaseModel):
    reason: str = Field(max_length=1000)


@router.post("/drivers/{driver_id}/archive")
async def driver_archive(driver_id: int, body: ArchiveIn, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await drivers.archive(db, user, driver_id, body.reason)


@router.post("/drivers/{driver_id}/restore")
async def driver_restore(driver_id: int, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await drivers.restore(db, user, driver_id)


# --- Ogohlantirishlar (PR-G1): gps-worker yozadi ---
@router.get("/alerts")
async def alerts(day: date | None = None, district_id: int | None = Query(None), user: User = Live, db: AsyncSession = DB) -> dict:
    """Kun ogohlantirishlari: ko'rilmaganlar yuqorida, «Ko'rdim» bosilganlari pastda (jurnal)."""
    return await alerts_view.list_day(db, _district(user, district_id), day or schedule.today())


@router.get("/alerts/report")
async def alerts_report(month: str = MONTH, user: User = Report, db: AsyncSession = DB) -> dict:
    """Oylik hisobot: tumanlar va managerlar kesimida — jami, ko'rilgan / ko'rilmagan, o'rtacha javob vaqti."""
    return await alert_report.report(db, user, month)


@router.get("/alerts/report/items")
async def alerts_report_items(month: str = MONTH, district_id: int | None = None, manager_id: int | None = None,
                              state: str = Query("all", pattern="^(all|seen|unseen)$"), q: str | None = Query(None, max_length=100),
                              sort: str | None = None, desc: bool = False, page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=50),
                              user: User = Report, db: AsyncSession = DB) -> dict:
    return await alert_report.items(db, user, month, district_id, manager_id, state, q, sort, desc, page, page_size)


@router.get("/alerts/report/export")
async def alerts_report_export(month: str = MONTH, user: User = Report, db: AsyncSession = DB) -> Response:
    content = await alert_report.export(db, user, month)
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="ogohlantirishlar-{month}.xlsx"'})


class AckIn(BaseModel):
    note: str | None = Field(None, max_length=300)


@router.post("/alerts/{alert_id}/ack")
async def alert_ack(alert_id: int, body: AckIn, user: User = Manager, db: AsyncSession = DB) -> dict:
    """«Ko'rdim» — faqat hudud manageri, izoh majburiy (≥10 belgi)."""
    return await alerts_view.ack(db, user, alert_id, body.note)


@router.get("/objects/status")
async def objects_status(day: date | None = None, district_id: int | None = Query(None), user: User = Live,
                         db: AsyncSession = DB) -> dict:
    """МСП va konteynerlar (H3, agentdagidek): Борилди / Бошқа техника борди / Борилмади / Режада йўқ, борилган / Режада йўқ."""
    return await visits_view.status(db, _district(user, district_id), day or schedule.today())


@router.get("/objects/export")
async def objects_export(kind: str = Query(..., pattern="^(msp|kon)$"), day: date | None = None,
                         district_id: int | None = Query(None), user: User = Live, db: AsyncSession = DB) -> Response:
    """«МСП қамрови» / «Контейнерлар қамрови» Excel (agent formatida) — tanlangan kun oyi, shu kungacha."""
    day = day or schedule.today()
    data = await visits_view.export_month(db, _district(user, district_id), day, kind)
    fname = f"{'msp' if kind == 'msp' else 'konteyner'}-{day:%Y-%m}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/requests", response_model=list[RequestOut])
async def new_requests(district_id: int | None = Query(None), all_districts: bool = False, user: User = Gps, db: AsyncSession = DB):
    """Qizil kartalar: biriktirilmagan arizalar (yangisi tepada); `seen` — shu xodim ko'rganmi.
    `all_districts` — «Barcha tumanlarim» (faqat biriktirilgan tumanlar)."""
    # Shartnomasiz korxonalar murojaatlari GPS'ga umuman ko'rinmaydi
    if all_districts and not district_id:
        target: int | list[int] | None = await live_view.pick_districts(db, user, None, True)
    else:
        if district_id:
            access.check_scope(user, district_id)
        target = district_id or user.district_id
    rows = [r for r in await req_repo.new_in_district(db, target) if not r.customer.missing_fields]
    seen = await req_repo.seen_ids(db, user.id, [r.id for r in rows])
    out = []
    for r in rows:
        item = RequestOut.model_validate(r)
        item.seen = r.id in seen
        out.append(item)
    return out


@router.get("/requests/{request_id}/vehicles")
async def vehicle_options(request_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await schedule.vehicle_options(db, user, request_id)


@router.post("/requests/{request_id}/assign", response_model=RequestOut)
async def assign(request_id: int, body: AssignIn, user: User = Gps, db: AsyncSession = DB):
    return await assignment_service.assign(db, user, request_id, body.vehicle_id)


# --- Joylashuvni tasdiqlash (faqat GPS; legal kiritgani yoki umuman yo'q) ---
Locator = Depends(require_perm("customers.location_confirm"))


@router.get("/locations")
async def location_queue(district_id: int | None = Query(None), user: User = Locator, db: AsyncSession = DB) -> dict:
    """Tasdiqlanmagan joylashuvlar: shartnoma raqami, korxona, legal kiritgan nuqta/geofence/kadastr («missing» — kiritilmagan).
    district_id berilsa — faqat shu tuman (doirada bo'lishi shart); aks holda xodimning barcha tumanlari."""
    if district_id:
        access.check_scope(user, district_id)
    return await locations.queue(db, user, [district_id] if district_id else None)


@router.get("/locations/auto-match")
async def location_auto_match(district_id: int | None = Query(None), user: User = Locator, db: AsyncSession = DB) -> dict:
    """Avto-moslash (2026-12-22): navbatdagi korxona ↔ SmartGPS'dagi nomi mos yagona bo'sh geozona (legal nuqtasi ichida yoki yo'q)."""
    if district_id:
        access.check_scope(user, district_id)
    return await zone_pick.auto_match(db, user, [district_id] if district_id else None)


@router.post("/locations/auto-match")
async def location_auto_apply(body: zone_pick.AutoIn, user: User = Locator, db: AsyncSession = DB) -> dict:
    """Belgilangan juftlarni tasdiqlash — har biri SmartGPS geozonasiga bog'lanadi (SmartGPS'ga yozilmaydi)."""
    return await zone_pick.auto_apply(db, user, body)


@router.get("/locations/{customer_id}/zones")
async def location_zones(customer_id: int, q: str | None = Query(None, max_length=100), user: User = Locator, db: AsyncSession = DB) -> dict:
    """«SmartGPS geozonasidan»: korxona tumanidagi tanlanadigan geozonalar (taklif, masofa, guruh, band)."""
    return await zone_pick.candidates(db, user, customer_id, q)


@router.post("/locations/{customer_id}/confirm")
async def location_confirm(customer_id: int, body: locations.ConfirmIn, user: User = Locator, db: AsyncSession = DB) -> dict:
    """«Tasdiqlash» yoki «O'zgartirish» (legal kiritganidan farq qilsa izoh majburiy) — nuqta + geofence majburiy."""
    return await locations.confirm(db, user, customer_id, body)


# --- Joylashuv → SmartGPS (2026-12-21): shartnoma geozonalari navbati; yozadi gps-worker (yozish tokeni) ---
@router.get("/zones")
async def zones_overview(district_id: int | None = Query(None), user: User = Locator, db: AsyncSession = DB) -> dict:
    """SmartGPS shartnoma geozonalari holati, o'chirish kerak bo'lganlar va yuborilmagan tasdiqlanganlar."""
    if district_id:
        access.check_scope(user, district_id)
    return await crm_zones.overview(db, user, [district_id] if district_id else None)


@router.post("/zones/send")
async def zones_send(body: crm_zones.SendIn, user: User = Locator, db: AsyncSession = DB) -> dict:
    return await crm_zones.send(db, user, body.customer_ids)


@router.post("/zones/{zone_id}/retry")
async def zones_retry(zone_id: int, user: User = Locator, db: AsyncSession = DB) -> dict:
    return await crm_zones.retry(db, user, zone_id)


@router.post("/zones/{zone_id}/delete")
async def zones_delete(zone_id: int, body: crm_zones.DeleteIn, user: User = Locator, db: AsyncSession = DB) -> dict:
    return await crm_zones.delete(db, user, zone_id, body.note)


# --- Jonli xarita (GPS PR-C): faqat bazadan o'qiydi, SmartGPS'ga gps-worker chiqadi ---
@router.get("/districts")
async def my_districts(user: User = Live, db: AsyncSession = DB) -> list[dict]:
    """Tuman tanlash uchun: xodim doirasidagi faol tumanlar (admin — hammasi)."""
    return await live_view.districts(db, user)


@router.get("/live")
async def live(district_id: int | None = Query(None), all_districts: bool = False, user: User = Live, db: AsyncSession = DB) -> dict:
    """Tuman(lar) mashinalari: oxirgi pozitsiya (tezlik, yo'nalish), GPS bog'langanmi, bugungi haydovchi."""
    return await live_view.live(db, user, await live_view.pick_districts(db, user, district_id, all_districts))


@router.get("/map")
async def map_layers(request: Request, district_id: int | None = Query(None), all_districts: bool = False, user: User = Live,
                     db: AsyncSession = DB) -> Response:
    """Mahalla chegaralari va tayoqchalar. Hajmi katta bo'lishi mumkin — ETag bilan (o'zgarmagan bo'lsa 304)."""
    ids = await live_view.pick_districts(db, user, district_id, all_districts)
    body = json.dumps(await live_view.map_layers(db, ids), ensure_ascii=False, separators=(",", ":"))
    etag = '"' + hashlib.sha1(body.encode()).hexdigest() + '"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


@router.get("/vehicles")
async def vehicles(region_id: int | None = None, district_id: int | None = None, q: str | None = Query(None, max_length=60),
                   status: str | None = Query(None, pattern="^(online|nosignal|nogps|unlinked|inactive)$"), page: int = Query(1, ge=1),
                   page_size: int = Query(10, ge=1, le=200), firm: int | None = Query(None, ge=0),
                   passport_state: str | None = Query(None, alias="passport", pattern="^missing$"),
                   sort: str | None = Query(None, max_length=20), desc: bool = False, active: bool | None = None,
                   account: str | None = Query(None, max_length=100), ids: bool = False, user: User = Book, db: AsyncSession = DB) -> dict:
    """«Mening mashinalarim»: SmartGPS «Мониторинг» ro'yxatidan kelgan tuman mashinalari, doira bo'yicha (faqat o'qish)."""
    return await vehicles_view.listing(db, user, region_id=region_id, district_id=district_id, q=q, status=status, page=page,
                                       page_size=page_size, sort=sort, desc=desc, firm=firm, passport=passport_state, active=active,
                                       account=account, with_ids=ids)


class NoGpsVehicleIn(BaseModel):
    plate: str = Field(min_length=4, max_length=20)
    district_id: int
    model: str | None = Field(default=None, max_length=80)


class VehicleFlagsIn(BaseModel):
    no_gps: bool | None = None
    is_active: bool | None = None


@router.post("/vehicles")
async def add_no_gps_vehicle(body: NoGpsVehicleIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """GPS o'rnatilmagan mashina (texnikada — grafik / ТЕХ СВОДКА bo'yicha yurgan, «GPS yo'q»)."""
    return await vehicles_view.add_no_gps(db, user, body.plate, body.district_id, body.model)


@router.patch("/vehicles/{vehicle_id}")
async def vehicle_flags(vehicle_id: int, body: VehicleFlagsIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await vehicles_view.set_no_gps(db, user, vehicle_id, body.no_gps, body.is_active)


@router.get("/vehicles/year")
async def vehicles_year(year: int | None = None, district_id: int | None = None, user: User = Book, db: AsyncSession = DB) -> dict:
    """«Mening mashinalarim» — yil boshidan jami («Жами» ustunlari); firmalar faqat GPS rahbari va adminga."""
    return await yearly.listing(db, user, year=year, district_id=district_id)


@router.get("/vehicles/year/export")
async def vehicles_year_export(year: int | None = None, district_id: int | None = None, user: User = Book, db: AsyncSession = DB) -> Response:
    data, y = await yearly.export(db, user, year=year, district_id=district_id)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="texnika-{y}.xlsx"'})


# --- Texnika pasporti va firmalar (4-bosqich) ---
@router.get("/vehicles/{vehicle_id}/passport")
async def vehicle_passport(vehicle_id: int, year: int | None = None, user: User = Book, db: AsyncSession = DB) -> dict:
    return await passport.detail(db, user, vehicle_id, year)


@router.put("/vehicles/{vehicle_id}/passport")
async def vehicle_passport_save(vehicle_id: int, body: passport.PassportIn, user: User = Edit, db: AsyncSession = DB) -> dict:
    return await passport.save(db, user, vehicle_id, body)


@router.post("/vehicles/{vehicle_id}/files", status_code=201)
async def vehicle_file_upload(vehicle_id: int, kind: str = Form(..., max_length=10), file: UploadFile = File(...), user: User = Edit,
                              db: AsyncSession = DB, storage: Storage = Depends(get_storage)) -> dict:
    """Texpasport skani (PDF yoki rasm) / mashina rasmi."""
    return await passport.upload(db, storage, user, vehicle_id, kind, await file.read(), file.filename or "")


@router.get("/vehicles/{vehicle_id}/files/{file_id}")
async def vehicle_file(vehicle_id: int, file_id: int, user: User = Book, db: AsyncSession = DB, storage: Storage = Depends(get_storage)) -> Response:
    data, ctype, name = await passport.file(db, storage, user, vehicle_id, file_id)
    return Response(data, media_type=ctype, headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(name)}", "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/vehicles/{vehicle_id}/transfer")
async def vehicle_transfer(vehicle_id: int, body: transfers.TransferIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Texnikani boshqa tumanga ko'chirish — faqat GPS rol rahbari va admin (2026-12-18)."""
    return await transfers.transfer(db, user, vehicle_id, body)


@router.get("/firms")
async def firm_list(user: User = Gps, db: AsyncSession = DB) -> dict:
    return await passport.firms(db, user)


@router.post("/firms", status_code=201)
async def firm_create(body: passport.FirmIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await passport.save_firm(db, user, body)


@router.post("/firms/assign")
async def firm_assign(body: passport.AssignIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Tanlangan mashinalarni firmaga biriktirish (firm_id — null: firmasi olinadi)."""
    return await passport.assign(db, user, body)


@router.put("/firms/{firm_id}")
async def firm_update(firm_id: int, body: passport.FirmIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await passport.save_firm(db, user, body, firm_id)


@router.delete("/firms/{firm_id}")
async def firm_delete(firm_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await passport.delete_firm(db, user, firm_id)


@router.get("/vehicles/{vehicle_id}/track")
async def vehicle_track(vehicle_id: int, day: date | None = None, user: User = Live, db: AsyncSession = DB) -> dict:
    """Mashinaning bir kunlik izi (Toshkent kuni): [lat, lng, tezlik, vaqt]."""
    return await live_view.track(db, user, vehicle_id, day)


# --- Treklar (G2, 2026-12-23): to'liq kunlik iz, to'xtashlar, qatnovlar — faqat bazadan ---
TRAIL_T = dict(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d$")


@router.get("/trails/vehicles")
async def trail_vehicles(district_id: int | None = None, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await trails.vehicles(db, user, district_id)


@router.get("/trails")
async def trail_list(vehicles: str = Query(..., pattern=r"^\d{1,9}(,\d{1,9}){0,9}$"), t_from: str = Query(..., **TRAIL_T), t_to: str = Query(..., **TRAIL_T), user: User = Gps,
                     db: AsyncSession = DB) -> dict:
    """Izlar: ko'pi bilan 10 mashina-kun. Vaqt — Toshkent, «2026-12-23T08:00»."""
    return await trails.view(db, user, [int(x) for x in vehicles.split(",")], t_from, t_to)


@router.get("/trails/export")
async def trail_export(vehicles: str = Query(..., pattern=r"^\d{1,9}(,\d{1,9}){0,9}$"), t_from: str = Query(..., **TRAIL_T), t_to: str = Query(..., **TRAIL_T), user: User = Gps,
                       db: AsyncSession = DB) -> Response:
    data = await trails.export(db, user, [int(x) for x in vehicles.split(",")], t_from, t_to)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="treklar-{t_from[:10]}.xlsx"'})


# --- Hisobotlar (G3, 2026-12-23): o'z hisobimiz (bazadan) va SmartGPS shablonlari (navbat — gps-worker) ---
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
OWN_KIND = Path(..., pattern="^(geo|trips|stops|speed)$")


class ReportIn(BaseModel):
    district_id: int
    template: str = Field(max_length=200)
    vehicle_ids: list[int] = Field(default_factory=list, max_length=500)
    group_id: int | None = None
    t_from: int = Field(ge=0, lt=2**31)
    t_to: int = Field(ge=0, lt=2**31)


def _own_q(district_id: int, t_from: str = Query(..., **TRAIL_T), t_to: str = Query(..., **TRAIL_T), vehicles: str = Query("", max_length=5000, pattern=r"^(\d+(,\d+)*)?$"),
           folder: int | None = None, min_s: int = Query(0, ge=0, le=86400)) -> dict:
    return {"district_id": district_id, "vehicle_ids": [int(x) for x in vehicles.split(",") if 0 < len(x) < 10][:500], "t_from": t_from, "t_to": t_to, "folder_id": folder, "min_s": min_s}


@router.get("/reports/options")
async def report_options(district_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await reports.options(db, user, district_id)


@router.get("/reports/own/{kind}")
async def report_own(kind: str = OWN_KIND, q: dict = Depends(_own_q), user: User = Gps, db: AsyncSession = DB) -> dict:
    return await reports_own.view(db, user, kind, **q)


@router.get("/reports/own/{kind}/export")
async def report_own_export(kind: str = OWN_KIND, q: dict = Depends(_own_q), user: User = Gps, db: AsyncSession = DB) -> Response:
    return Response(await reports_own.export(db, user, kind, **q), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="hisobot-{kind}-{q["t_from"][:10]}.xlsx"'})


@router.get("/reports")
async def report_recent(district_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await reports.recent(db, user, district_id)


@router.post("/reports", status_code=201)
async def report_create(body: ReportIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await reports.create(db, user, **body.model_dump())


@router.get("/reports/{report_id}")
async def report_result(report_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await reports.result(db, user, report_id)


@router.get("/reports/{report_id}/export")
async def report_export(report_id: int, user: User = Gps, db: AsyncSession = DB) -> Response:
    data, name = await reports.export(db, user, report_id)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.delete("/reports/{report_id}", status_code=204)
async def report_delete(report_id: int, user: User = Gps, db: AsyncSession = DB) -> None:
    await reports.remove(db, user, report_id)
