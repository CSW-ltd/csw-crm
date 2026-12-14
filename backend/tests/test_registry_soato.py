"""R4: aralash (viloyat) reestr fayli — SOATO bo'yicha o'z tumaniga, yuklamani o'chirish, begona qatorlarni ko'chirish. Sun'iy ma'lumot."""
import io
import json

from openpyxl import Workbook
from sqlalchemy import func, select

from app.models import Customer, District, RegistryEntity

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SA, SB, SX = "1799901", "1799902", "1799909"  # sun'iy SOATO: A tuman, B tuman, tizimda yo'q tuman


def _xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Viloyat"
    ws.append(["INN", "Название", "SOATO"])
    for r in rows:
        ws.append(list(r))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _f(c):
    return {"file": ("viloyat.xlsx", io.BytesIO(c), XLSX)}


async def _set_soato(sessionmaker, world):
    async with sessionmaker() as s:
        (await s.get(District, world["districts"]["a"])).soato = SA
        (await s.get(District, world["districts"]["b"])).soato = SB
        await s.commit()


async def _count(sessionmaker, did, origin="registry"):
    async with sessionmaker() as s:
        return (await s.execute(select(func.count()).select_from(RegistryEntity).where(
            RegistryEntity.district_id == did, RegistryEntity.origin == origin))).scalar()


MIXED = [("500000001", "A bir", SA + "000"), ("500000002", "A ikki", SA), ("500000003", "B bir", SB + "123"),
         ("500000004", "Noma'lum", SX), ("500000005", "SOATO'siz", "")]


async def test_route_by_soato_and_delete_batch(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a, b = world["districts"]["a"], world["districts"]["b"]
    await _set_soato(sessionmaker, world)
    c = _xlsx(MIXED)
    pv = (await admin.post("/api/v1/registry/preview", files=_f(c))).json()
    sp = pv["sheets"][0]["soato"]
    assert sp["by_district"] == [{"district_id": a, "count": 2}, {"district_id": b, "count": 1}] and (sp["no_soato"], sp["unknown"]) == (1, 1)
    # butun varaq A tumanga tanlandi — B qatori B'ga, noma'lum tuman qatori yozilmaydi, SOATO'siz — A'ga
    r = await admin.post("/api/v1/registry/import", files=_f(c), data={"assign": json.dumps([{"sheet": 0, "district_id": a, "mode": "replace"}])})
    assert r.status_code == 200, r.text
    assert r.json()["skipped_other"] == 1
    assert sorted((x["district_id"], x["mode"], x["added"]) for x in r.json()["batches"]) == sorted([(a, "replace", 3), (b, "merge", 1)])
    assert await _count(sessionmaker, a) == 3 and await _count(sessionmaker, b) == 1
    # yuklamani o'chirish: A tumanidagi yozuvlar ketadi; shartnomadan kelgan yozuv qayta tiklanadi
    bid = next(x["id"] for x in r.json()["batches"] if x["district_id"] == a)
    hist = {x["id"]: x for x in (await admin.get("/api/v1/registry/batches")).json()}
    assert hist[bid]["live"] == 3
    ct_before = await _count(sessionmaker, a, "contract")
    d = await admin.delete(f"/api/v1/registry/batches/{bid}")
    assert d.status_code == 200 and d.json()["deleted_rows"] == 3, d.text
    assert await _count(sessionmaker, a) == 0 and await _count(sessionmaker, b) == 1
    async with sessionmaker() as s:
        has_stir = (await s.execute(select(func.count()).select_from(Customer).where(Customer.district_id == a, Customer.stir.is_not(None)))).scalar()
    assert await _count(sessionmaker, a, "contract") == max(ct_before, has_stir)
    hist = {x["id"]: x for x in (await admin.get("/api/v1/registry/batches")).json()}
    assert hist[bid]["deleted_at"] and hist[bid]["deleted_rows"] == 3
    assert (await admin.delete(f"/api/v1/registry/batches/{bid}")).json()["error"]["code"] == "batch_deleted"


async def test_move_foreign(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    a, b = world["districts"]["a"], world["districts"]["b"]
    # SOATO'lar qo'yilmagan — eski xatti-harakat: hammasi tanlangan tumanga (aralash reestr)
    c = _xlsx(MIXED + [("500000006", "B ikki", SB)])
    await admin.post("/api/v1/registry/import", files=_f(c), data={"assign": json.dumps([{"sheet": 0, "district_id": a, "mode": "merge"}])})
    await admin.post("/api/v1/registry/import", files=_f(_xlsx([("500000006", "B ikki", SB)])),
                     data={"assign": json.dumps([{"sheet": 0, "district_id": b, "mode": "merge"}])})
    assert await _count(sessionmaker, a) == 6
    r = await admin.post(f"/api/v1/registry/districts/{a}/move-foreign")
    assert r.json()["error"]["code"] == "soato_required"
    assert (await admin.put(f"/api/v1/registry/districts/{a}/soato", json={"soato": SA})).status_code == 200
    assert (await admin.put(f"/api/v1/registry/districts/{b}/soato", json={"soato": SA})).json()["error"]["code"] == "soato_taken"
    assert (await admin.put(f"/api/v1/registry/districts/{b}/soato", json={"soato": SB})).status_code == 200
    ov = {d["district_id"]: d for d in (await admin.get("/api/v1/registry")).json()["districts"]}
    assert ov[a]["foreign"] == 3 and ov[a]["soato"] == SA
    r = await admin.post(f"/api/v1/registry/districts/{a}/move-foreign")
    assert r.status_code == 200 and r.json() == {"moved": 1, "dropped": 2}, r.text  # B bir → B; B ikki (B'da bor) va noma'lum → o'chdi
    assert await _count(sessionmaker, a) == 3 and await _count(sessionmaker, b) == 2
