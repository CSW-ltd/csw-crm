"""GPS dispatch (docs/plans/gps-dispatch.md). PR-A: admin uchun GPS eksport importi (geozonalar, mahallalar, mashina bog'lanishi).
PR-B: SmartGPS/Wialon ulanishlari (token — faqat o'qish, shifrlangan), sinxronlash gps-worker'da."""
import json

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_perm
from app.core.errors import invalid
from app.gps import tokens
from app.models import User
from app.services.gps import archive_view, connections, cov_settings, importer, trails, zones_gone

router = APIRouter(prefix="/dispatch", tags=["dispatch"])
Import = Depends(require_perm("dispatch.import"))
Connect = Depends(require_perm("dispatch.connect"))


def _mapping(raw: str) -> dict[str, int]:
    """{"<bo'lim (tuman) nomi>": <CRM tuman id>} — JSON matn (multipart forma maydoni)."""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        return {str(k): int(v) for k, v in data.items() if v not in (None, "", 0)}
    except (ValueError, TypeError, AttributeError):
        raise invalid("bad_mapping", "Tumanlar bog'lanishi noto'g'ri")


async def _bundle(file: UploadFile) -> importer.Bundle:
    return importer.read_zip(await file.read(importer.MAX_ZIP + 1))


@router.post("/import/preview")
async def import_preview(file: UploadFile = File(...), mapping: str = Form(""), user: User = Import, db: AsyncSession = DB) -> dict:
    """Tekshirish (bazaga yozmaydi): geozonalar soni va o'zgarishlar, har bo'lim bo'yicha mahalla/tayoqcha/mashina sonlari."""
    return await importer.analyze(db, await _bundle(file), _mapping(mapping))


@router.post("/import/apply")
async def import_apply(file: UploadFile = File(...), mapping: str = Form(...), user: User = Import, db: AsyncSession = DB) -> dict:
    """Import: tanlangan bo'limlar CRM tumanlariga bog'lanadi. Qayta import — faqat o'zgarganlari."""
    return await importer.apply(db, user, await _bundle(file), _mapping(mapping))


@router.get("/summary")
async def summary(user: User = Import, db: AsyncSession = DB) -> dict:
    """Tumanlar bo'yicha import holati: mahallalar, tayoqchalar, chegaralar, GPS'ga bog'langan mashinalar."""
    return await importer.summary(db)


# --- PR-B: GPS ulanishlari ---
class SourceIn(BaseModel):
    system: str = Field(pattern="^(smartgps|wialon)$")
    server: str = Field(min_length=3, max_length=120)
    account: str = Field(min_length=1, max_length=100)
    district_id: int | None = None
    unit_group: str | None = Field(default=None, max_length=150)


class SourcePatch(BaseModel):
    district_id: int | None = None
    unit_group: str | None = Field(default=None, max_length=150)
    account: str | None = Field(default=None, max_length=100)
    backup_account: str | None = Field(default=None, max_length=100)
    is_active: bool | None = None
    # PR-E1: tuman hisobot shablonlari nomi — {mahalla, msp, kon, texnika}; bo'sh qiymat — o'chiriladi
    templates: dict[str, str | None] | None = None
    report_templates: list[str] | None = Field(default=None, max_length=100)  # G3: «Hisobotlar»da ochiq shablonlar
    poligon: list[int] | None = Field(default=None, max_length=50)  # PR-G2: tuman poligon geozonalari
    # 2026-12-21: yozish tokeni — resurs (token ko'radiganlardan); korxona turi → mavjud SmartGPS guruhi, umumiy guruh;
    # write_groups_refresh — guruhlar ro'yxatini worker qayta o'qisin
    write_resource_id: int | None = None
    default_group_id: int | None = None
    type_groups: dict[int, int | None] | None = Field(default=None, max_length=100)
    write_groups_refresh: bool | None = None
    zone_groups: dict[str, int | None] | None = Field(default=None, max_length=10)  # G1b-4: msp / kon / poligon / other → guruh


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@router.get("/sources")
async def sources(user: User = Connect, db: AsyncSession = DB) -> dict:
    """Ulanishlar, token holati, oxirgi sinxronlash va worker holati (heartbeat)."""
    return await connections.overview(db)


# --- PR-E: qamrov sozlamalari (tezlik chegarasi, nazorat soatlari, ish kuni, МСП/konteyner qoidasi) ---
class CoverageSettingsIn(BaseModel):
    vmax: float | None = None
    checkpoints: list[str] | None = Field(default=None, max_length=8)
    workday: str | None = Field(default=None, max_length=20)
    gap_s: int | None = None
    visit_min_s: int | None = None
    visit_day: str | None = Field(default=None, max_length=5)
    final_at: str | None = Field(default=None, max_length=5)
    tex_min_km: float | None = None
    tex_hours: str | None = Field(default=None, max_length=20)
    tex_speed_limit: float | None = None
    alert_out_min: int | None = None
    alert_nogps_min: int | None = None
    alert_entry: str | None = Field(default=None, max_length=5)
    alert_same: bool | None = None
    year_from: str | None = Field(default=None, max_length=7)
    special_prefixes: list[str] | None = Field(default=None, max_length=40)


@router.get("/coverage-settings")
async def get_cov_settings(user: User = Connect, db: AsyncSession = DB) -> dict:
    return await cov_settings.get(db)


@router.put("/coverage-settings")
async def put_cov_settings(body: CoverageSettingsIn, user: User = Connect, db: AsyncSession = DB) -> dict:
    return await cov_settings.put(db, body.model_dump(exclude_none=True))


# --- GPS arxivi (A bosqich): SmartGPS ma'lumoti S3'ga; worker bajaradi, API faqat sozlama va holat ---
class ArchiveIn(BaseModel):
    enabled: bool | None = None
    districts: list[int] | None = Field(default=None, max_length=300)
    days_back: int | None = None
    window: str | None = Field(default=None, max_length=20)


@router.get("/archive")
async def archive_status(user: User = Connect, db: AsyncSession = DB) -> dict:
    return await archive_view.overview(db)


@router.put("/archive")
async def archive_save(body: ArchiveIn, user: User = Connect, db: AsyncSession = DB) -> dict:
    return await archive_view.save(db, body.model_dump(exclude_none=True))


@router.post("/archive/retry")
async def archive_retry(user: User = Connect, db: AsyncSession = DB) -> dict:
    return {"n": await archive_view.retry(db)}


@router.get("/archive/zone-changes")
async def archive_zone_changes(district_id: int | None = None, user: User = Connect, db: AsyncSession = DB) -> list[dict]:
    """Geozonalar tarixi: qo'shilgan, o'zgargan, yo'qolgan (oxirgi 200 ta)."""
    return await archive_view.zone_changes(db, district_id)


# --- Treklar (G2): to'liq kunlik iz yig'iladigan tumanlar ---
class TrailsIn(BaseModel):
    districts: list[int] = Field(max_length=300)


@router.get("/trails")
async def trails_status(user: User = Connect, db: AsyncSession = DB) -> dict:
    return await trails.admin_status(db)


@router.put("/trails")
async def trails_save(body: TrailsIn, user: User = Connect, db: AsyncSession = DB) -> dict:
    return await trails.admin_save(db, body.districts)


@router.post("/sources")
async def create_source(body: SourceIn, user: User = Connect, db: AsyncSession = DB) -> dict:
    src = await connections.create(db, user, body.system, body.server, body.account, body.district_id, body.unit_group)
    return {"id": src.id}


@router.patch("/sources/{source_id}")
async def update_source(source_id: int, body: SourcePatch, user: User = Connect, db: AsyncSession = DB) -> dict:
    await connections.update(db, source_id, body.model_dump(exclude_unset=True))
    return {"ok": True}


@router.delete("/sources/{source_id}")
async def delete_source(source_id: int, user: User = Connect, db: AsyncSession = DB) -> dict:
    await connections.delete(db, user, source_id)
    return {"ok": True}


@router.get("/sources/{source_id}/connect-url")
async def connect_url(source_id: int, redirect: str, request: Request, user: User = Connect, db: AsyncSession = DB) -> dict:
    """SmartGPS'ning o'z kirish sahifasi (foydalanuvchi o'zi kiradi, parol CRM'ga kelmaydi). Token redirect bilan qaytadi."""
    src = await connections._get(db, source_id)
    return {"url": connections.connect_url(src, redirect, request.headers.get("host"))}


@router.put("/sources/{source_id}/token")
async def set_token(source_id: int, body: TokenIn, slot: str = "main", user: User = Connect, db: AsyncSession = DB) -> dict:
    """Tokenni shifrlab saqlaydi (slot: main | backup | write — yozish tokeni, faqat geozonalar); tekshiruv (egasi, faqat o'qish huquqi) va sinxronlash — gps-worker'da."""
    src = await connections.set_token(db, user, source_id, body.token, slot)
    return {"token_status": tokens.status(src, slot)}


@router.delete("/sources/{source_id}/token")
async def clear_token(source_id: int, slot: str = "main", user: User = Connect, db: AsyncSession = DB) -> dict:
    await connections.clear_token(db, user, source_id, slot)
    return {"ok": True}


@router.post("/sources/{source_id}/write-test")
async def write_test(source_id: int, user: User = Connect, db: AsyncSession = DB) -> dict:
    """«Sinov yozuvi»: worker tanlangan resursda sinov geozonasini yaratib darhol o'chiradi (natija — sources'da write.test)."""
    await connections.request_write_test(db, user, source_id)
    return {"ok": True}


@router.post("/sources/{source_id}/sync")
async def request_sync(source_id: int, user: User = Connect, db: AsyncSession = DB) -> dict:
    await connections.request_sync(db, source_id)
    return {"ok": True}


class ZonesGoneIn(BaseModel):
    action: str = Field(max_length=10)  # confirm | keep


@router.post("/sources/{source_id}/zones-gone")
async def zones_gone_resolve(source_id: int, body: ZonesGoneIn, user: User = Connect, db: AsyncSession = DB) -> dict:
    """Ommaviy o'chirish himoyasi: SmartGPS'da yo'qolgan geozonalar — «Tasdiqlash» (CRM'da ham faolsizlanadi) yoki «Saqlab turish»."""
    return await zones_gone.resolve(db, user, source_id, body.action)


@router.get("/sources/{source_id}/zones")
async def source_zones(source_id: int, user: User = Connect, db: AsyncSession = DB) -> list[dict]:
    """Poligon tanlash uchun: poligon va doira geozonalari."""
    return await connections.area_zones(db, source_id)


@router.get("/sources/{source_id}/log")
async def sync_log(source_id: int, user: User = Connect, db: AsyncSession = DB) -> list[dict]:
    return await connections.logs(db, source_id)
