"""D2c: bino rasmlari — 3 tagacha, JPG/PNG/HEIC → JPEG (aylantirilgan, 1600 px, metama'lumotsiz)."""
import io

from PIL import Image
from pillow_heif import register_heif_opener

register_heif_opener()


def _img(fmt: str, size=(3000, 2000), mode="RGB", exif_orientation: int | None = None) -> bytes:
    im = Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30))
    buf = io.BytesIO()
    kw = {}
    if exif_orientation:
        ex = Image.Exif()
        ex[0x0112] = exif_orientation  # Orientation
        ex[0x010F] = "SecretPhone"     # Make — olib tashlanishi kerak
        kw["exif"] = ex.tobytes()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


async def test_photos_convert_limit_and_permissions(world, client_factory):
    legal, gps = await client_factory("legal"), await client_factory("gps")
    cid = world["customer"].id
    url = f"/api/v1/customers/{cid}/photos"
    # JPEG 3000×2000, EXIF orientation 6 (90° aylantirilgan) → 1067×1600, EXIF yo'q
    r = await legal.post(url, files={"file": ("a.jpg", _img("JPEG", exif_orientation=6), "image/jpeg")})
    assert r.status_code == 201, r.text
    p1 = r.json()
    assert (p1["width"], p1["height"]) == (1067, 1600)
    raw = (await gps.get(f"{url}/{p1['id']}")).content  # GPS ko'radi
    im = Image.open(io.BytesIO(raw))
    assert im.format == "JPEG" and im.size == (1067, 1600) and not im.getexif()
    # PNG (shaffof) va HEIC (iPhone) — JPEG'ga; brauzer HEIC'ni octet-stream deb yuborsa ham
    r = await legal.post(url, files={"file": ("b.png", _img("PNG", size=(800, 600), mode="RGBA"), "image/png")})
    assert r.status_code == 201 and (r.json()["width"], r.json()["height"]) == (800, 600)
    r = await legal.post(url, files={"file": ("IMG_0001.HEIC", _img("HEIF", size=(2400, 1800)), "application/octet-stream")})
    assert r.status_code == 201, r.text
    p3 = r.json()
    assert (p3["width"], p3["height"]) == (1600, 1200)
    assert Image.open(io.BytesIO((await legal.get(f"{url}/{p3['id']}")).content)).format == "JPEG"
    # 4-rasm — chegara
    r = await legal.post(url, files={"file": ("d.jpg", _img("JPEG", size=(100, 100)), "image/jpeg")})
    assert r.status_code == 409 and r.json()["error"]["code"] == "photo_limit"
    assert len((await gps.get(url)).json()) == 3
    # GPS yuklay olmaydi va o'chira olmaydi
    assert (await gps.post(url, files={"file": ("d.jpg", _img("JPEG", size=(100, 100)), "image/jpeg")})).status_code == 403
    assert (await gps.delete(f"{url}/{p1['id']}")).status_code == 403
    # O'chirib, yangisini yuklash
    assert (await legal.delete(f"{url}/{p1['id']}")).status_code == 204
    assert (await legal.get(f"{url}/{p1['id']}")).status_code == 404
    assert (await legal.post(url, files={"file": ("d.jpg", _img("JPEG", size=(100, 100)), "image/jpeg")})).status_code == 201


async def test_photo_rejects_non_image(world, client_factory):
    legal = await client_factory("legal")
    url = f"/api/v1/customers/{world['customer'].id}/photos"
    r = await legal.post(url, files={"file": ("x.pdf", b"%PDF-1.4 not an image", "image/jpeg")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_photo"
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    assert (await legal.post(url, files={"file": ("x.gif", gif.getvalue(), "image/gif")})).json()["error"]["code"] == "bad_photo"
    assert (await legal.post(url, files={"file": ("e.jpg", b"", "image/jpeg")})).json()["error"]["code"] == "file_too_large"
