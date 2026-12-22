"""Geozonalar guruh daraxti (G1a, 2026-12-22): Respublika › Viloyat › Tuman avtomatik, SmartGPS guruhlari — avto papkalar
(nomi va tarkibi sinxrondan), cheksiz ichma-ich guruhlar, bitta geozona bir nechta guruhda, o'chirishda ota guruhga o'tish,
doira (tuman / rahbar / admin). Faqat sun'iy ma'lumot (app/gps/mock_server.py)."""
import copy

import pytest
from httpx import ASGITransport
from sqlalchemy import select

from app.gps import mock_server
from app.gps_worker import tick
from app.models import Geozone, User
from app.models.enums import Role
from app.core.security import hash_password
from tests.conftest import PASSWORD

SERVER = "http://gps-mock:8765"
T = ASGITransport(app=mock_server.app)
CENTER = (40.6415, 72.2390)
API = "/api/v1/gps/geozones"


@pytest.fixture(autouse=True)
def fresh_mock():
    saved = copy.deepcopy(mock_server.STATE)
    zones = mock_server.scenario_zones(CENTER)
    mock_server.STATE["zones"].update(zones)
    mock_server.STATE["zgroups"][mock_server.SCENARIO_GROUP] = {"id": mock_server.SCENARIO_GROUP, "n": "[TEST] YURIDIKLAR", "zns": sorted(zones)}
    yield
    mock_server.STATE.clear()
    mock_server.STATE.update(saved)


async def _setup(world, client_factory, sessionmaker):
    admin = await client_factory("admin")
    sid = (await admin.post("/api/v1/dispatch/sources", json={"system": "smartgps", "server": SERVER, "account": mock_server.MOCK_USER,
                                                              "district_id": world["districts"]["a"]})).json()["id"]
    await admin.put(f"/api/v1/dispatch/sources/{sid}/token", json={"token": mock_server.MOCK_TOKEN})
    await admin.patch(f"/api/v1/dispatch/sources/{sid}", json={"templates": {"mahalla": "Test MFY hisoboti", "msp": "Test МСП hisoboti"}})
    await tick(sessionmaker, transport=T)
    return admin, sid


def _by(nodes, name):
    return next(n for n in nodes if n["name"] == name)


async def _gid(sessionmaker, sid, ext):
    async with sessionmaker() as db:
        return (await db.execute(select(Geozone.id).where(Geozone.source_id == sid, Geozone.ext_id == ext))).scalar_one()


async def test_tree_auto_and_groups(world, client_factory, sessionmaker):
    admin, sid = await _setup(world, client_factory, sessionmaker)
    gps = await client_factory("gps")
    t = (await gps.get(f"{API}/tree")).json()
    nodes = t["nodes"]
    root, reg, dist = _by(nodes, "O'zbekiston Respublikasi"), _by(nodes, "Andijon viloyati"), _by(nodes, "Asaka tumani")
    assert (root["level"], reg["parent_id"], dist["parent_id"]) == ("republic", root["id"], reg["id"])
    assert dist["total"] == 23 and t["zones"] == 23
    test = _by(nodes, "[TEST] YURIDIKLAR")
    assert test["auto"] and test["parent_id"] == dist["id"] and test["own"] == 8 and not test["can_edit"] and test["can_move"]
    # 15 ta asosiy geozonadan guruhsizlari: 1–15 dan guruhlarda bo'lmaganlari (3 — MFY-1 chegarasi)
    assert dist["ungrouped"] == 23 - len({4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 1, 2} | set(mock_server.scenario_zones(CENTER)))
    assert not root["can_add"] and not reg["can_add"] and dist["can_add"]  # respublika / viloyat — faqat rahbar / admin
    assert (await gps.post(f"{API}/folders", json={"parent_id": reg["id"], "name": "Viloyat guruhi"})).status_code == 403
    assert (await admin.post(f"{API}/folders", json={"parent_id": reg["id"], "name": "Viloyat guruhi"})).status_code == 200

    # cheksiz ichma-ich: Yuridiklar › Bozorlar › Markaziy bozor › Qator A
    ids = []
    parent = dist["id"]
    for name in ("Yuridiklar", "Bozorlar", "Markaziy bozor", "Qator A"):
        r = await gps.post(f"{API}/folders", json={"parent_id": parent, "name": f"  {name} "})
        assert r.status_code == 200, r.text
        parent = r.json()["id"]
        ids.append(parent)
    y, bz, mb, qa = ids
    g201, g202, g207 = [await _gid(sessionmaker, sid, e) for e in (201, 202, 207)]
    assert (await gps.put(f"{API}/folders/{qa}/items", json={"add": [g201, g202]})).json()["added"] == 2
    assert (await gps.put(f"{API}/folders/{y}/items", json={"add": [g201, g207]})).json()["added"] == 2  # 201 — ikki guruhda
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    assert (_by(nodes, "Yuridiklar")["own"], _by(nodes, "Yuridiklar")["total"]) == (2, 3)  # takrorsiz
    assert _by(nodes, "Qator A")["total"] == 2 and _by(nodes, "Bozorlar")["total"] == 2

    # avto papka: nomi / tarkibi o'zgarmaydi, lekin ko'chiriladi
    r = await gps.patch(f"{API}/folders/{test['id']}", json={"name": "Boshqa"})
    assert r.json()["error"]["code"] == "folder_auto"
    assert (await gps.put(f"{API}/folders/{test['id']}/items", json={"add": [g201]})).json()["error"]["code"] == "folder_auto"
    assert (await gps.patch(f"{API}/folders/{test['id']}", json={"parent_id": y})).status_code == 200
    # o'zining ichiga — yo'q; boshqa tumanga (viloyat guruhi) — yo'q
    assert (await gps.patch(f"{API}/folders/{y}", json={"parent_id": qa})).json()["error"]["code"] == "folder_cycle"
    assert (await gps.patch(f"{API}/folders/{y}", json={"parent_id": reg["id"]})).json()["error"]["code"] == "folder_scope"

    # karta va qidiruv: ikki guruh yo'li
    card = (await gps.get(f"{API}/{g201}")).json()
    paths = [" › ".join(f["path"]) for f in card["folders"]]
    assert any(p.endswith("Asaka tumani › Yuridiklar") for p in paths) and any(p.endswith("Markaziy bozor › Qator A") for p in paths)
    assert card["kind"] == "polygon" and card["area_m2"] > 0 and card["versions"]
    found = (await gps.get(f"{API}/search", params={"q": "bog'bon"})).json()
    assert found[0]["id"] == g201 and len(found[0]["folders"]) == 3

    # xarita: guruh (ichidagilar bilan) va «Guruhsiz»; qatlamlar
    sh = (await gps.get(f"{API}/shapes", params={"folders": str(y)})).json()["zones"]
    assert {z["id"] for z in sh} >= {g201, g202, g207}
    allz = (await gps.get(f"{API}/shapes", params={"folders": str(dist["id"]), "ungrouped": str(world["districts"]["a"])})).json()["zones"]
    layers = {z["layer"] for z in allz}
    assert {"stick", "boundary", "msp", "other"} <= layers and len(allz) == 23

    # o'chirish: izoh ≥15, ichidagilar ota guruhga
    assert (await gps.post(f"{API}/folders/{bz}/delete", json={"note": "qisqa"})).json()["error"]["code"] == "folder_note"
    r = await gps.post(f"{API}/folders/{bz}/delete", json={"note": "Bozorlar alohida kerak emas, birlashtirildi"})
    assert r.json() == {"moved_folders": 1, "moved_zones": 0}
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    assert _by(nodes, "Markaziy bozor")["parent_id"] == y and not [n for n in nodes if n["name"] == "Bozorlar"]
    assert (await gps.post(f"{API}/folders/{test['id']}/delete", json={"note": "SmartGPS guruhini o'chirmoqchiman"})).json()["error"]["code"] == "folder_auto"


async def test_sync_updates_auto_and_scope(world, client_factory, sessionmaker):
    admin, sid = await _setup(world, client_factory, sessionmaker)
    gps = await client_factory("gps")
    # SmartGPS'da guruh tarkibi va nomi o'zgardi — avto papka moslashadi
    mock_server.STATE["zgroups"][mock_server.SCENARIO_GROUP]["zns"] = [201, 202]
    mock_server.STATE["zgroups"][mock_server.SCENARIO_GROUP]["n"] = "[TEST] YURIDIKLAR 2"
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)
    f = _by((await gps.get(f"{API}/tree")).json()["nodes"], "[TEST] YURIDIKLAR 2")
    assert f["auto"] and f["own"] == 2
    # guruh SmartGPS'da o'chdi — oddiy guruh bo'lib qoladi, tarkibi saqlanadi
    del mock_server.STATE["zgroups"][mock_server.SCENARIO_GROUP]
    await admin.post(f"/api/v1/dispatch/sources/{sid}/sync")
    await tick(sessionmaker, transport=T)
    f = _by((await gps.get(f"{API}/tree")).json()["nodes"], "[TEST] YURIDIKLAR 2")
    assert not f["auto"] and f["own"] == 2 and f["can_edit"]

    # boshqa tuman GPS xodimi — bu tumanni ko'rmaydi
    async with sessionmaker() as db:
        db.add(User(username="gps_b", password_hash=hash_password(PASSWORD), full_name="GPS B", role=Role.gps, district_id=world["districts"]["b"]))
        await db.commit()
    other = await client_factory("gps_b")
    t = (await other.get(f"{API}/tree")).json()
    assert t["zones"] == 0 and not [n for n in t["nodes"] if n["name"] == "Asaka tumani"]
    assert (await other.get(f"{API}/tree", params={"district_id": world["districts"]["a"]})).status_code == 403
    g = await _gid(sessionmaker, sid, 201)
    assert (await other.get(f"{API}/{g}")).status_code == 403
    assert (await other.post(f"{API}/folders", json={"parent_id": f["id"], "name": "X"})).status_code == 403


async def test_scenario_geozones(world, client_factory, sessionmaker):
    from app.scenarios import geozones as sc
    admin, sid = await _setup(world, client_factory, sessionmaker)
    async with sessionmaker() as db:
        out = await sc.apply(db)
    assert "4 ta [TEST] guruh" in out[0] and "4 ta geozona" in out[0], out
    gps = await client_factory("gps")
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    qa, y = _by(nodes, "[TEST] Qator A"), _by(nodes, "[TEST] Yuridiklar")
    assert qa["own"] == 2 and y["total"] == 3
    async with sessionmaker() as db:
        assert "allaqachon" in (await sc.apply(db))[0]
        out = await sc.apply(db, reset=True)
    assert "4 ta [TEST] guruh" in out[0]
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    assert len([n for n in nodes if n["name"] == "[TEST] Qator A"]) == 1
