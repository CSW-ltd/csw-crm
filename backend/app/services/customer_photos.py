"""D2c: bino (obyekt) rasmlari — korxonaga 3 tagacha. Legal shartnoma ustasida / korxona kartasida yuklaydi; GPS va boshqalar ko'radi.

Yuklangan fayl (JPG, JPEG, PNG, HEIC/HEIF — iPhone) serverda JPEG'ga o'tkaziladi: EXIF bo'yicha aylantiriladi, eng uzun tomoni
1600 px gacha kichraytiriladi, metama'lumot (GPS koordinatasi, qurilma) olib tashlanadi. Asl fayl saqlanmaydi."""
import io
from uuid import uuid4

from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import conflict, invalid, not_found
from app.models import Customer, CustomerPhoto, User
from app.services import access
from app.services.storage import Storage

register_heif_opener()
Image.MAX_IMAGE_PIXELS = 80_000_000  # ~ 80 MP — telefon kameralari uchun yetarli, «dekompressiya bombasi»ga qarshi

MAX_PHOTOS = 3
MAX_SIDE = 1600
QUALITY = 85
FORMATS = {"JPEG", "PNG", "HEIF", "HEIC", "MPO", "WEBP"}


def to_jpeg(data: bytes) -> tuple[bytes, int, int]:
    """Rasm → JPEG (aylantirilgan, kichraytirilgan, metama'lumotsiz). Rasm bo'lmasa — `bad_photo`."""
    try:
        im = Image.open(io.BytesIO(data))
        if (im.format or "").upper() not in FORMATS:
            raise invalid("bad_photo", "Faqat JPG, PNG yoki HEIC rasm")
        im = ImageOps.exif_transpose(im)
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        out = io.BytesIO()
        im.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)  # exif berilmaydi — metama'lumot yozilmaydi
        return out.getvalue(), im.width, im.height
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        raise invalid("bad_photo", "Faqat JPG, PNG yoki HEIC rasm")


async def _customer(db: AsyncSession, actor: User, customer_id: int) -> Customer:
    cust = await db.get(Customer, customer_id)
    if not cust:
        raise not_found("customer")
    access.check_scope(actor, cust.district_id)
    return cust


def out(p: CustomerPhoto) -> dict:
    return {"id": p.id, "width": p.width, "height": p.height, "size": p.size, "created_at": p.created_at}


async def list_(db: AsyncSession, actor: User, customer_id: int) -> list[dict]:
    await _customer(db, actor, customer_id)
    rows = (await db.execute(select(CustomerPhoto).where(CustomerPhoto.customer_id == customer_id).order_by(CustomerPhoto.id))).scalars()
    return [out(p) for p in rows]


async def add(db: AsyncSession, storage: Storage, actor: User, customer_id: int, data: bytes) -> dict:
    await _customer(db, actor, customer_id)
    if not data or len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise invalid("file_too_large", f"Fayl bo'sh yoki {get_settings().max_upload_mb} MB dan katta")
    n = (await db.execute(select(func.count()).select_from(CustomerPhoto).where(CustomerPhoto.customer_id == customer_id))).scalar_one()
    if n >= MAX_PHOTOS:
        raise conflict("photo_limit", f"Ko'pi bilan {MAX_PHOTOS} ta rasm")
    jpeg, w, h = await run_in_threadpool(to_jpeg, data)
    key = f"customers/{customer_id}/photos/{uuid4().hex}.jpg"
    await run_in_threadpool(storage.put, key, jpeg, "image/jpeg")
    p = CustomerPhoto(customer_id=customer_id, key=key, width=w, height=h, size=len(jpeg), created_by_id=actor.id)
    db.add(p)
    await db.commit()
    return out(p)


async def _photo(db: AsyncSession, actor: User, customer_id: int, photo_id: int) -> CustomerPhoto:
    await _customer(db, actor, customer_id)
    p = await db.get(CustomerPhoto, photo_id)
    if not p or p.customer_id != customer_id:
        raise not_found("photo")
    return p


async def content(db: AsyncSession, storage: Storage, actor: User, customer_id: int, photo_id: int) -> bytes:
    p = await _photo(db, actor, customer_id, photo_id)
    return await run_in_threadpool(storage.get, p.key)


async def remove(db: AsyncSession, storage: Storage, actor: User, customer_id: int, photo_id: int) -> None:
    """Rasmni o'chirish (yangisini yuklash uchun). Fayl S3'da qoladi (umrbod saqlash qoidasi) — faqat bog'lanish o'chadi."""
    p = await _photo(db, actor, customer_id, photo_id)
    await db.delete(p)
    await db.commit()
