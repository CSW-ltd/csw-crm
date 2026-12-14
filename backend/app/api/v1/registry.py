"""Korxonalar reestri (S1c) — faqat admin: tekshirish (preview), import, tumanlar holati va yuklashlar tarixi.
Haqiqiy reestr faqat prod'da yuklanadi; test serverga — faqat sun'iy namuna (docs/samples/reestr-namuna.xlsx)."""
import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, require_roles
from app.core.errors import invalid
from app.models import User
from app.models.enums import Role
from app.services import registry_import as svc
from app.services.table_readers import file_kind

router = APIRouter(tags=["registry"])
Admin = Depends(require_roles(Role.admin))
MAX_BYTES = 40 * 1024 * 1024  # nginx: /api/v1/registry — 40m


async def _read(file: UploadFile) -> bytes:
    if file_kind(file.filename or "") not in ("xlsx", "xls", "csv"):
        raise invalid("registry_format", "Reestr: .xlsx, .xls yoki .csv")
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise invalid("file_too_large", "Fayl hajmi 40 MB dan oshmasin")
    return content


def _json(v: str | None, name: str):
    if not v:
        return None
    try:
        return json.loads(v)
    except ValueError as e:
        raise invalid("bad_json", f"{name}: JSON noto'g'ri") from e


@router.post("/registry/preview")
async def preview(file: UploadFile = File(...), mapping: str | None = Form(None), _: User = Admin, db: AsyncSession = DB) -> dict:
    """Sonlar va ustunlar tanilishi (tanilmagan varaq — birinchi 10 qator, qo'lda moslash uchun); bazaga yozilmaydi."""
    content = await _read(file)
    sheets = await run_in_threadpool(svc.parse, file.filename or "reestr.xlsx", content, _json(mapping, "mapping"))
    return svc.summary(sheets, file.filename or "", await svc.districts(db))


@router.post("/registry/import")
async def do_import(file: UploadFile = File(...), assign: str = Form(...), mapping: str | None = Form(None), user: User = Admin,
                    db: AsyncSession = DB) -> dict:
    """assign: [{"sheet": indeks, "district_id": id, "mode": "merge"|"replace"}] — har varaq bitta tumanga."""
    items = _json(assign, "assign")
    if not isinstance(items, list) or not items:
        raise invalid("nothing_assigned", "Kamida bitta varaqqa tuman tanlang")
    ids = {d.id for d in await svc.districts(db)}
    seen: set[int] = set()
    for a in items:
        if a.get("district_id") not in ids:
            raise invalid("bad_district", "Tuman topilmadi yoki faol emas")
        if a["district_id"] in seen:
            raise invalid("sheet_district_twice", "Bitta tumanga ikki varaq tanlangan")
        seen.add(a["district_id"])
    content = await _read(file)
    sheets = {s.index: s for s in await run_in_threadpool(svc.parse, file.filename or "reestr.xlsx", content, _json(mapping, "mapping"),
                                                          {int(a["sheet"]) for a in items})}
    picked = []
    for a in items:
        sh = sheets.get(int(a["sheet"]))
        if sh is None:
            raise invalid("bad_sheet", "Varaq topilmadi")
        if sh.layout is None:
            raise invalid("sheet_not_recognized", f"«{sh.title}» varag'ida STIR ustuni topilmadi — ustunlarni qo'lda moslang")
        picked.append((sh, a["district_id"], a.get("mode", "merge")))
    # R4: har qator SOATO bo'yicha o'z tumaniga (aralash / viloyat fayli)
    routed, skipped = svc.route(picked, await svc.districts(db))
    out = []
    for sh, did, mode in routed:
        b = await svc.apply(db, user, file.filename or "reestr.xlsx", sh, did, mode)
        out.append(b.id)
    await db.commit()
    return {"batches": [x for x in await svc.batches(db) if x["id"] in out], "skipped_other": skipped}


@router.get("/registry")
async def overview(_: User = Admin, db: AsyncSession = DB) -> dict:
    return await svc.overview(db)


@router.get("/registry/batches")
async def batches(district_id: int | None = None, _: User = Admin, db: AsyncSession = DB) -> list[dict]:
    return await svc.batches(db, district_id)


@router.delete("/registry/batches/{batch_id}")
async def delete_batch(batch_id: int, user: User = Admin, db: AsyncSession = DB) -> dict:
    """R4: yuklamani o'chirish — shu yuklama yozgan reestr qatorlari bazadan olib tashlanadi."""
    b = await svc.delete_batch(db, user, batch_id)
    return {"id": b.id, "deleted_rows": b.deleted_rows}


@router.post("/registry/districts/{district_id}/move-foreign")
async def move_foreign(district_id: int, user: User = Admin, db: AsyncSession = DB) -> dict:
    """R4: tumandagi boshqa tuman SOATO'li qatorlar — o'z tumaniga (tizimda yo'q tumanniki — o'chiriladi)."""
    return await svc.move_foreign(db, user, district_id)


class SoatoIn(BaseModel):
    soato: str | None = Field(None, pattern=r"^\d{7}$")


@router.put("/registry/districts/{district_id}/soato")
async def put_soato(district_id: int, body: SoatoIn, user: User = Admin, db: AsyncSession = DB) -> dict:
    d = await svc.set_soato(db, user, district_id, body.soato)
    return {"district_id": d.id, "soato": d.soato}
