"""Mahallalar SmartGPS «mahalla» shablonidan (agent load_structure / pick_boundary): jadval → mahalla, umumiy guruh tashlanadi,
tayoqcha — chiziq, chegara — tayoqchalarni o'z ichiga olgan poligon; qayta sinxronda o'zgarish 0; shablondan chiqqan — faolsiz.
Faqat sun'iy ma'lumot (app/gps/mock_server.py)."""
import copy
import json

import pytest
from httpx import ASGITransport
from sqlalchemy import select

from app.gps import mahallas, mock_server
from app.gps_worker import tick
from app.models import Geozone, Mahalla, MahallaGeozone
from app.services.gps.importer import Zone

SERVER = "http://mock.gps.test"
T = ASGITransport(app=mock_server.app)


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


async def _src(admin, sid) -> dict:
    return next(s for s in (await admin.get("/api/v1/dispatch/sources")).json()["sources"] if s["id"] == sid)


async def _links(sessionmaker, did) -> dict[str, tuple[set, int | None]]:
    async with sessionmaker() as db:
        ms = {m.id: m for m in (await db.execute(select(Mahalla).where(Mahalla.district_id == did, Mahalla.is_active.is_(True)))).scalars()}
        out = {m.name: (set(), None) for m in ms.values()}
        q = select(MahallaGeozone, Geozone).join(Geozone, Geozone.id == MahallaGeozone.geozone_id).where(MahallaGeozone.mahalla_id.in_(list(ms) or [-1]))
        for mg, g in (await db.execute(q)).all():
            sticks, b = out[ms[mg.mahalla_id].name]
            if mg.role == "stick":
                sticks.add(g.ext_id)
            else:
                b = g.ext_id
            out[ms[mg.mahalla_id].name] = (sticks, b)
        return out


async def test_mahallas_from_template(world, client_factory, sessionmaker):
    did = world["districts"]["a"]
    admin = await client_factory("admin")
    r = await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                           "district_id": did, "unit_group": None})
    sid = r.json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"mahalla": "Test MFY hisoboti"}})
    await tick(sessionmaker, transport=T)
    row = await _src(admin, sid)
    st = row["last_stats"]
    assert (st["mahallas"], st["mahallas_created"], st["mahallas_no_sticks"], st["mahallas_no_boundary"]) == (3, 3, 1, 0)
    assert "Tayoqchasi yo'q mahallalar: 1 (Test MFY-3)" in row["last_error"]
    links = await _links(sessionmaker, did)
    # umumiy guruh (5) hamma jadvalda — tashlandi; «Boshqa jadval» (unit_zones_visit) — hisobga olinmaydi
    assert links == {"Test MFY-1": ({1, 2}, 3), "Test MFY-2": ({10, 11, 12, 13, 14, 15}, 9), "Test MFY-3": (set(), None)}

    # qayta sinxron — o'zgarish yo'q
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)
    st = (await _src(admin, sid))["last_stats"]
    assert (st["mahallas_created"], st["mahallas_updated"], st["links_changed"]) == (0, 0, 0)

    # shablondan jadval olib tashlandi — mahalla o'chirilmaydi, faolsiz
    del mock_server.STATE["reports"][1]["tbl"][1]
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)
    assert (await _src(admin, sid))["last_stats"]["mahallas_deactivated"] == 1
    async with sessionmaker() as db:
        m2 = (await db.execute(select(Mahalla).where(Mahalla.name == "Test MFY-2"))).scalar_one()
        assert m2.is_active is False

    # shablon nomi noto'g'ri — ogohlantirish, mahallalar o'zgarmaydi
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"mahalla": "Yo'q shablon"}})
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)
    assert "«Yo'q shablon» SmartGPS'da topilmadi" in (await _src(admin, sid))["last_error"]


def _z(res, ext, kind, coords, name=None):
    return Zone(res, ext, kind, name, None, None, coords, None)


def test_pick_boundary_rules():
    line = _z(1, 1, "line", [[0.1, 0.1], [0.2, 0.2]])
    small = _z(1, 2, "polygon", [[0, 0], [0.3, 0], [0.3, 0.3], [0, 0.3], [0, 0]], "Boshqa")
    big = _z(1, 3, "polygon", [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]], "Boshqa katta")
    far = _z(1, 4, "polygon", [[5, 5], [6, 5], [6, 6], [5, 6], [5, 5]], "Тест")
    # ikkalasi ham hamma nuqtani o'z ichiga oladi — kattasi
    assert mahallas.pick_boundary([((1, 2), small), ((1, 3), big)], [line], "Тест") == (1, 3)
    # nuqtalar ichida emas — chegara yo'q (nomi mos bo'lsa ham 50% dan kam)
    assert mahallas.pick_boundary([((1, 4), far)], [line], "Тест") is None
    assert mahallas.pick_boundary([], [line], "Тест") is None


def test_label_in_parens():
    """Узун: butun nomi qavsdagi jadval ham o'qiladi; boshqa ko'rinishlar o'zgarmaydi."""
    assert mahallas._label("(1)(Узун қишлоқ МФЙ)") == "(1)Узун қишлоқ МФЙ"
    assert mahallas._label("(3)Test MFY-3  (12)  40") == "(3)Test MFY-3  (12)  40"
    assert mahallas._label("(2)(12)") == "(2)(12)"
    tpl = {"tbl": [{"n": "unit_group_zones_pass", "l": f"({i})(Тест-{i} МФЙ)",
                    "p": json.dumps({"geozones": f"gr1_9,gr1_{i},"})} for i in range(1, 4)]}
    groups = {(1, 9): ("Umumiy", [100]), **{(1, i): (f"G{i}", [i]) for i in range(1, 4)}}
    zones = {(1, i): _z(1, i, "line", [[0.1 * i, 0.1], [0.1 * i, 0.2]]) for i in range(1, 4)}
    zones[(1, 100)] = _z(1, 100, "line", [[5, 5], [5, 6]])
    out = mahallas.structure(tpl, 1, groups, zones)
    assert [(m["name"], m["key"], m["sticks"]) for m in out] == [(f"Тест-{i} МФЙ", f"ТЕСТ{i}", [(1, i)]) for i in range(1, 4)]
