"""E1 (2026-12-12): baza cheklovi 500 emas — aniq kod va maydon; mavjud shartnomalar Excel importi sinovda takror / uzun qiymatni ushlaydi.
Faqat sun'iy ma'lumot."""
import io

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError

from app.middleware import db_error
from app.models import Customer, SituationEvent


class _O(Exception):
    pass


def test_db_error_parse():
    ie = lambda m: db_error(IntegrityError("x", {}, _O(m)))  # noqa: E731
    assert ie("(1062, \"Duplicate entry '301112223' for key 'customers.stir'\")") == (409, "duplicate", {"field": "stir", "key": "stir", "value": "301112223"})
    assert ie("(1062, \"Duplicate entry '3-x' for key 'customers.uq_customers_district_name'\")")[2]["field"] == "name"
    assert ie("UNIQUE constraint failed: customers.district_id, customers.name_key")[2]["field"] == "name"
    assert ie("(1451, 'Cannot delete or update a parent row: a foreign key constraint fails')")[:2] == (409, "in_use")
    assert ie("(1452, 'Cannot add or update a child row: a foreign key constraint fails')")[:2] == (409, "reference_missing")
    assert ie("(1048, \"Column 'name' cannot be null\")") == (422, "value_required", {"field": "name"})
    de = lambda m: db_error(DataError("x", {}, _O(m)))  # noqa: E731
    assert de("(1406, \"Data too long for column 'bank' at row 1\")") == (422, "value_too_long", {"field": "bank"})
    assert de("(1264, \"Out of range value for column 'price' at row 1\")")[:2] == (422, "value_out_of_range")
    assert db_error(ValueError("x")) is None


async def test_middleware_maps_db_errors(app, client_factory, sessionmaker):
    async def boom():
        raise IntegrityError("INSERT", {}, _O("(1062, \"Duplicate entry '301112223' for key 'customers.stir'\")"))
    app.router.add_api_route("/api/v1/_test_boom", boom, methods=["GET"])
    c = await client_factory()
    r = await c.get("/api/v1/_test_boom")
    assert r.status_code == 409, r.text
    e = r.json()["error"]
    assert e["code"] == "duplicate" and e["details"]["field"] == "stir" and e["details"]["rid"] == r.headers["x-request-id"]
    async with sessionmaker() as db:
        ev = (await db.execute(select(SituationEvent).where(SituationEvent.kind == "data_error"))).scalars().all()
    assert len(ev) == 1 and "rid=" in ev[0].message


def _row(name, stir, num, acc, vf="01.02.2026", vt="31.12.2026", bank="B"):
    return ["Asaka tumani", name, stir, "Dir", "90 111 22 33", "A", "A", bank, "00873", acc, "", num, "", "kub", "84000", "Eski tarif", "50", vf, vf, vt]


async def _import(legal, rows):
    tpl = await legal.get("/api/v1/contracts/existing/template")
    wb = load_workbook(io.BytesIO(tpl.content))
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    up = lambda dry: legal.post("/api/v1/contracts/existing/import", params={"dry_run": dry},  # noqa: E731
                                files={"file": ("s.xlsx", buf.getvalue(), "application/octet-stream")})
    dry = await up(True)
    assert dry.status_code == 200, dry.text
    return dry.json(), up


async def test_import_same_company_twice(world, client_factory, sessionmaker):
    legal = await client_factory("legal")
    a1, a2 = "20208000900123456001", "20208000900123456002"
    # bir korxona, ikki ketma-ket davr — bitta korxona yaratiladi, ikkala shartnoma kiradi (oldin: 500)
    dry, up = await _import(legal, [_row("Bir MChJ", "301112223", "N-1", a1, "01.01.2026", "30.06.2026"),
                                    _row("Bir mchj", "301112223", "N-2", a1, "01.07.2026", "31.12.2026")])
    assert dry["ok"] == 2 and not dry["errors"], dry
    r = await up(False)
    assert r.status_code == 200 and r.json()["created"] == 2, r.text
    async with sessionmaker() as db:
        assert len((await db.execute(select(Customer).where(Customer.stir == "301112223"))).scalars().all()) == 1

    dry, _ = await _import(legal, [
        _row("Ikki MChJ", "301112224", "M-1", a1), _row("Ikki MChJ", "301112224", "M-2", a1),   # ustma-ust davr
        _row("Uch MChJ", "301112225", "M-3", a2), _row("Uch  mchj", "301112226", "M-4", a2),     # bir nom, boshqa STIR
        _row("To'rt MChJ", "301112227", "M-5", a1, bank="B" * 200),                              # uzun bank
        _row("Besh MChJ", "301112228", "M" * 60, a1),                                            # uzun raqam
        _row("Bir MChJ", "301112299", "M-7", a1, "01.01.2027", "31.12.2027"),                    # bazadagi nom, boshqa STIR
    ])
    errs = {e["line"]: e for e in dry["errors"]}
    assert dry["ok"] == 2, dry
    assert errs[4]["error"] == "overlap_in_file" and errs[4]["other_line"] == 3
    assert errs[6]["error"] == "stir_mismatch_in_file" and errs[6]["other_line"] == 5
    assert (errs[7]["error"], errs[7]["field"], errs[7]["max"]) == ("too_long", "bank", 150)
    assert (errs[8]["error"], errs[8]["field"], errs[8]["max"]) == ("too_long", "number", 40)
    assert errs[9]["error"] == "stir_mismatch"


async def test_import_stir_in_two_districts(world, client_factory):
    """E2: bitta yangi STIR faylda ikki tumanda — sinovda xato (oldin sinov o'tib, haqiqiy import baza xatosi bilan to'xtardi)."""
    admin = await client_factory("admin")
    a1 = "20208000900123456001"
    other = _row("Ikki tuman MChJ", "301113330", "T-2", a1, "01.01.2027", "31.12.2027")
    other[0] = "Termiz shahri"
    dry, up = await _import(admin, [_row("Ikki tuman MChJ", "301113330", "T-1", a1), other])
    assert dry["ok"] == 1, dry
    assert dry["errors"][0]["error"] == "stir_other_district_in_file" and dry["errors"][0]["other_line"] == 3
    r = await up(False)
    assert r.status_code == 200 and r.json()["created"] == 1, r.text
