"""I (2026-12-14): bir necha tumanli hisob — import sinovida tumanlar kesimi, manzildagi boshqa tuman, noto'g'ri tumanga tushganlarni
to'g'rilangan Excel bilan ko'chirish. Sun'iy ma'lumot."""
import io

from openpyxl import load_workbook
from sqlalchemy import select

from app.models import Contract, ContractEvent, Customer
from tests.test_db_errors import _import, _row

A1 = "20208000900123456001"


def _r(district, name, stir, num, addr="A"):
    r = _row(name, stir, num, A1)
    r[0], r[5], r[6] = district, addr, addr
    return r


async def _fix(client, rows, dry, reason=None):
    tpl = await client.get("/api/v1/contracts/existing/template")
    wb = load_workbook(io.BytesIO(tpl.content))
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return await client.post("/api/v1/contracts/existing/fix-districts", params={"dry_run": dry},
                             files={"file": ("s.xlsx", buf.getvalue(), "application/octet-stream")}, data={"reason": reason or ""})


async def test_by_district_and_address_hint(world, client_factory):
    admin = await client_factory("admin")
    dry, _ = await _import(admin, [_r("Asaka tumani", "Bir MChJ", "301110001", "D-1", "Termiz sh., Namuna ko'chasi 1"),
                                   _r("Termiz shahri", "Ikki MChJ", "301110002", "D-2"),
                                   _r("Asaka tumani", "Uch MChJ", "301110003", "D-3")])
    assert [(x["district"], x["count"]) for x in dry["by_district"]] == [("Asaka tumani", 2), ("Termiz shahri", 1)]
    assert dry["warnings"] == [{"line": 3, "warning": "address_other_district", "district": "Asaka tumani", "other": "Termiz shahri",
                                "value": "D-1"}]
    assert dry["one_district_warn"] is False


async def test_fix_districts(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    rows = [_r("Asaka tumani", "Bir MChJ", "301110011", "F-1"), _r("Asaka tumani", "Ikki MChJ", "301110012", "F-2"),
            _r("Asaka tumani", "Uch MChJ", "301110013", "F-3")]
    _, up = await _import(admin, rows)
    assert (await up(False)).json()["created"] == 3
    fixed = [_r("Termiz shahri", "Bir MChJ", "301110011", "F-1"), _r("Termiz shahri", "Ikki MChJ", "301110012", "F-2"),
             _r("Asaka tumani", "Uch MChJ", "301110013", "F-3"), _r("Asaka tumani", "Yo'q MChJ", "301110019", "F-9")]
    r = (await _fix(admin, fixed, True)).json()
    assert (r["contracts"], r["customers"]) == (2, 2) and r["moves"] == [{"from": "Asaka tumani", "to": "Termiz shahri", "count": 2}]
    assert [e["error"] for e in r["errors"]] == ["contract_not_found"]
    bad = await _fix(admin, fixed, False, "qisqa")
    assert bad.json()["error"]["code"] == "reason_required"
    r = await _fix(admin, fixed, False, "Excel'da tuman ustuni noto'g'ri to'ldirilgan edi")
    assert r.status_code == 200 and r.json()["contracts"] == 2, r.text
    b = world["districts"]["b"]
    async with sessionmaker() as s:
        moved = {c.stir: c.district_id for c in (await s.execute(select(Customer).where(Customer.stir.like("30111001%")))).scalars()}
        ev = (await s.execute(select(ContractEvent).where(ContractEvent.action == "district_moved"))).scalars().all()
        c3 = (await s.execute(select(Contract).where(Contract.number == "F-3"))).scalar_one()
        c3.status = "approved"
        await s.commit()
    assert moved["301110011"] == b and moved["301110012"] == b and moved["301110013"] == world["districts"]["a"]
    assert len(ev) == 2 and ev[0].comment.startswith("Excel'da")
    # tasdiqlangan shartnoma ko'chirilmaydi
    r = (await _fix(admin, [_r("Termiz shahri", "Uch MChJ", "301110013", "F-3")], True)).json()
    assert r["errors"][0]["error"] == "move_locked" and r["contracts"] == 0


async def test_one_district_warning(world, client_factory):
    admin = await client_factory("admin")
    rows = [_r("Asaka tumani", f"Firma {i} MChJ", f"3011200{i:02d}", f"W-{i}") for i in range(20)]
    dry, _ = await _import(admin, rows)
    assert dry["ok"] == 20 and dry["one_district_warn"] is True
