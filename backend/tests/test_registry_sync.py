"""R1 / R2 (2026-12-12): reestr papkadan bazaga (`app.registry_load`) va korxona → reestr avto-to'ldirish (`registry_sync`). Sun'iy ma'lumot."""
import io
import json

from openpyxl import Workbook
from sqlalchemy import delete, select

from app.models import Customer, RegistryEntity
from app.registry_load import run
from app.services import registry_sync
from tests.registry_sample import sample_xlsx, stir

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _rows(sessionmaker, **f) -> dict[str, RegistryEntity]:
    async with sessionmaker() as s:
        q = select(RegistryEntity)
        for k, v in f.items():
            q = q.where(getattr(RegistryEntity, k) == v)
        return {e.stir: e for e in (await s.execute(q)).scalars()}


async def test_load_folder(world, sessionmaker, tmp_path):
    a, b = world["districts"]["a"], world["districts"]["b"]
    (tmp_path / "namuna.xlsx").write_bytes(sample_xlsx())
    (tmp_path / "eslatma.txt").write_text("e'tiborsiz")
    out: list[str] = []
    rc = await run(str(tmp_path), True, None, None, "merge", False, out.append, sessionmaker)
    text = "\n".join(out)
    assert rc == 1 and "SINOV (yozilmadi)" in text and "TANILMADI" in text and "TUMAN ANIQLANMADI" in text  # «Лист1» — tuman yo'q, «Boshqa» — ustun yo'q
    assert stir(1) not in text and "Namuna Savdo" not in text  # faqat agregat
    assert not await _rows(sessionmaker, origin="registry")

    mp = tmp_path.parent / "map.json"
    mp.write_text(json.dumps({"namuna.xlsx": {"2": {"district": "Termiz shahri"}, "3": {"skip": True},
                                              "4": {"district": a, "mapping": {"header_row": 1, "cols": {"stir": 0, "name": 1, "oked": 2}}}}}))
    out.clear()
    rc = await run(str(tmp_path), False, str(mp), "admin", "merge", False, out.append, sessionmaker)
    assert rc == 0, out
    rows = await _rows(sessionmaker, origin="registry")
    assert {stir(1), stir(2), stir(3), stir(11), stir(12), stir(21), stir(22)} <= set(rows)
    assert rows[stir(21)].district_id == b and rows[stir(1)].district_id == a and rows[stir(3)].status == "idle"
    n = len(rows)
    out.clear()
    assert await run(str(tmp_path), False, str(mp), None, "merge", False, out.append, sessionmaker) == 0  # takroriy — xavfsiz
    assert len(await _rows(sessionmaker, origin="registry")) == n and "+0" in out[0]


async def test_customer_sync(world, client_factory, sessionmaker):
    a, b = world["districts"]["a"], world["districts"]["b"]
    # world korxonasi (STIR bor) — reestrda `contract`
    r = await _rows(sessionmaker, stir=world["customer"].stir)
    assert r[world["customer"].stir].origin == "contract" and r[world["customer"].stir].district_id == a

    async with sessionmaker() as s:
        c = Customer(fixed_no="A-0300", stir="306000001", name="Sinov Dorixona MChJ", name_key="sinov dorixona mchj", district_id=a,
                     oked="47.73.0", legal_address="Sinov ko'chasi 1", phone="901234567", director="Sinov Rahbar")
        s.add(c)
        await s.commit()
        cid = c.id
    e = (await _rows(sessionmaker, stir="306000001"))["306000001"]
    assert (e.origin, e.oked, e.sector, e.address, e.status) == ("contract", "47730", 4, "Sinov ko'chasi 1", "active")

    async with sessionmaker() as s:  # OKED va tuman o'zgardi — yozuv ergashadi (eski tumandagi o'chadi)
        c = await s.get(Customer, cid)
        c.oked, c.district_id = "56101", b
        await s.commit()
    r = await _rows(sessionmaker, stir="306000001")
    assert len(r) == 1 and r["306000001"].district_id == b and r["306000001"].oked == "56101"

    # reestr keldi — yozuv reestrnikiga aylanadi, keyin korxona o'zgarsa reestr yozuviga tegilmaydi
    admin = await client_factory("admin")
    wb = Workbook()
    ws = wb.active
    ws.append(["INN", "NAME", "OKED"])
    ws.append(["306000001", "Reestrdagi nom", "47730"])
    buf = io.BytesIO()
    wb.save(buf)
    res = await admin.post("/api/v1/registry/import", files={"file": ("r.xlsx", io.BytesIO(buf.getvalue()), XLSX)},
                           data={"assign": json.dumps([{"sheet": 0, "district_id": b}])})
    assert res.status_code == 200, res.text
    e = (await _rows(sessionmaker, stir="306000001"))["306000001"]
    assert (e.origin, e.name, e.oked) == ("registry", "Reestrdagi nom", "47730")
    async with sessionmaker() as s:
        c = await s.get(Customer, cid)
        c.name, c.name_key = "Yangi nom MChJ", "yangi nom mchj"
        await s.commit()
    assert (await _rows(sessionmaker, stir="306000001"))["306000001"].name == "Reestrdagi nom"

    # STIR'siz korxona — reestrga tushmaydi; STIR olib tashlansa — `contract` yozuvi o'chadi
    async with sessionmaker() as s:
        s.add(Customer(fixed_no="A-0301", name="STIRsiz", name_key="stirsiz", district_id=a))
        c = await s.get(Customer, world["customer"].id)
        c.stir = None
        await s.commit()
    assert not await _rows(sessionmaker, stir=world["customer"].stir)


async def test_backfill(world, sessionmaker):
    async with sessionmaker() as s:
        await s.execute(delete(RegistryEntity))
        await s.commit()
        r = await s.run_sync(lambda x: registry_sync.backfill(x.connection()))
        await s.commit()
        assert r == {"added": 1, "updated": 0, "kept": 0}
        r = await s.run_sync(lambda x: registry_sync.backfill(x.connection()))
        assert r == {"added": 0, "updated": 1, "kept": 0}
    assert (await _rows(sessionmaker, stir=world["customer"].stir))[world["customer"].stir].origin == "contract"
