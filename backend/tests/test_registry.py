"""Korxonalar reestri (S1c): preview (faqat sonlar), varaq → tuman, merge / replace, qo'lda moslash, tarix. Faqat sun'iy ma'lumot."""
import io
import json

from openpyxl import Workbook
from sqlalchemy import select

from app.models import RegistryEntity
from app.services import oked, registry_import as ri
from tests.registry_sample import sample_xlsx, stir

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _f(content: bytes, name: str = "namuna.xlsx"):
    return {"file": (name, io.BytesIO(content), XLSX)}


def test_parsers():
    assert ri._oked(1110) == "01110" and ri._oked("47.19.0") == "47190" and ri._oked("47190 - Savdo") == "47190" and ri._oked("savdo") is None
    assert oked.sector_of_text("4 Савдо") == 4 and oked.sector_of_text("4.Savdo") == 4 and oked.sector_of_text("savdo") == 4
    assert oked.sector_of_text("qishloq, o'rmon va baliq xo'jaligi") == 1 and oked.sector_of_text("") is None
    assert oked.section("47190") == "G" and oked.sector_of_oked("01110") == 1 and oked.sector_of_oked("62010") == 7 and oked.sector_of_oked("85310") == 9
    assert ri.latin("Термиз шаҳри") == "termiz shahri"


async def test_preview_import_merge_replace(world, client_factory, sessionmaker):
    admin, legal = await client_factory("admin"), await client_factory("legal")
    a, b = world["districts"]["a"], world["districts"]["b"]
    content = sample_xlsx()
    assert (await legal.post("/api/v1/registry/preview", files=_f(content))).status_code == 403
    r = await admin.post("/api/v1/registry/preview", files=_f(content))
    assert r.status_code == 200, r.text
    sh = {s["title"]: s for s in r.json()["sheets"]}
    assert stir(1) not in r.text and "Namuna Savdo" not in r.text  # nom va STIR qaytarilmaydi
    s0 = sh["Asaka tumani"]
    assert (s0["header_row"], s0["rows"], s0["valid"], s0["errors"], s0["duplicates"], s0["liquidated"], s0["idle"]) == (1, 6, 3, 1, 1, 1, 1)
    assert s0["error_rows"] == [6] and s0["with_oked"] == 3 and s0["sectors"] == {"4": 1, "1": 1, "3": 1}
    assert s0["suggested_district_id"] == a and sh["Термиз шаҳри"]["suggested_district_id"] == b
    assert sh["Термиз шаҳри"]["header_row"] == 2 and sh["Термиз шаҳри"]["valid"] == 2 and sh["Термиз шаҳри"]["with_oked"] == 0
    assert sh["Лист1"]["sectors"] == {"4": 1, "8": 1}
    assert not sh["Жами"]["recognized"] and not sh["Boshqa"]["recognized"] and sh["Boshqa"]["head"][0] == ["Soliq raqami", "Korxona", "Faoliyat"]
    assert s0["head"] == []
    # qo'lda moslash
    m = json.dumps({"4": {"header_row": 1, "cols": {"stir": 0, "name": 1, "oked": 2}}})
    r = await admin.post("/api/v1/registry/preview", files=_f(content), data={"mapping": m})
    assert next(s for s in r.json()["sheets"] if s["title"] == "Boshqa")["with_oked"] == 1

    assign = [{"sheet": 0, "district_id": a, "mode": "merge"}, {"sheet": 1, "district_id": b, "mode": "merge"}]
    bad = await admin.post("/api/v1/registry/import", files=_f(content), data={"assign": json.dumps(assign + [{"sheet": 2, "district_id": a}])})
    assert bad.json()["error"]["code"] == "sheet_district_twice"
    r = await admin.post("/api/v1/registry/import", files=_f(content), data={"assign": json.dumps(assign)})
    assert r.status_code == 200, r.text
    assert sorted((x["district_id"], x["added"], x["liquidated"]) for x in r.json()["batches"]) == sorted([(a, 3, 1), (b, 2, 0)])
    async with sessionmaker() as s:
        rows = {e.stir: e for e in (await s.execute(select(RegistryEntity).where(RegistryEntity.origin == "registry"))).scalars()}
    assert len(rows) == 5 and rows[stir(2)].oked == "01110" and rows[stir(2)].sector == 1 and rows[stir(3)].status == "idle"
    assert rows[stir(11)].director == "Namunaviy Rahbar" and rows[stir(11)].phone == "761112233, 761114455" and rows[stir(12)].employees == 3
    assert json.loads(rows[stir(11)].extra) == {"N": "1", "Махалля": "Namuna MFY"}

    # merge: ikkinchi manba (soliq) — yangi STIR qo'shiladi, bo'sh maydon to'ldiriladi, tugatilgan o'chiriladi
    wb = Workbook()
    ws = wb.active
    ws.append(["ИНН", "Название", "Директор", "LIK_DATA"])
    ws.append([stir(1), "Boshqa nom", "Namunaviy Direktor", None])
    ws.append([stir(2), "Namuna Non XK", None, "2025-01-01"])
    ws.append([stir(5), "Namuna Yangi MChJ", None, None])
    buf = io.BytesIO()
    wb.save(buf)
    r = await admin.post("/api/v1/registry/import", files=_f(buf.getvalue(), "soliq.xlsx"), data={"assign": json.dumps([{"sheet": 0, "district_id": a}])})
    x = r.json()["batches"][0]
    assert (x["added"], x["updated"], x["removed"]) == (1, 1, 1)
    async with sessionmaker() as s:
        rows = {e.stir: e for e in (await s.execute(select(RegistryEntity).where(RegistryEntity.district_id == a, RegistryEntity.origin == "registry"))).scalars()}
    assert set(rows) == {stir(1), stir(3), stir(5)} and rows[stir(1)].name == "Namuna Savdo MChJ" and rows[stir(1)].director == "Namunaviy Direktor"

    # replace: tuman reestri fayldagi bilan almashtiriladi
    r = await admin.post("/api/v1/registry/import", files=_f(content),
                         data={"assign": json.dumps([{"sheet": 2, "district_id": a, "mode": "replace"}])})
    x = r.json()["batches"][0]
    assert (x["added"], x["removed"], x["mode"]) == (2, 3, "replace")
    ov = {d["district_id"]: d for d in (await admin.get("/api/v1/registry")).json()["districts"]}
    assert (ov[a]["active"], ov[a]["idle"], ov[b]["active"]) == (3, 0, 2) and ov[a]["last"]["mode"] == "replace"
    assert (ov[a]["from_contracts"], ov[b]["from_contracts"]) == (1, 0)  # R2: replace shartnomadan qo'shilganni o'chirmaydi
    assert len((await admin.get("/api/v1/registry/batches", params={"district_id": a})).json()) == 3
    assert (await admin.post("/api/v1/registry/preview", files=_f(b"x", "a.pdf"))).json()["error"]["code"] == "registry_format"
