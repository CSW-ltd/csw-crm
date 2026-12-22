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
    # hammasi guruhda: SmartGPS guruhlari + mahalla papkalari (chegara — chizma, tayoqchalar — avto tarkib)
    assert dist["ungrouped"] == 0
    m1 = _by(nodes, "Test MFY-1")
    assert (m1["kind"], m1["shape_kind"], m1["own"], m1["can_edit"], m1["can_shape"]) == ("mahalla", "polygon", 2, False, False)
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
    assert qa["own"] == 2 and y["total"] == 4  # 201, 208, 202 + «Markaziy bozor» chizmasi (206)
    assert _by(nodes, "[TEST] Markaziy bozor")["shape_kind"] == "polygon"
    async with sessionmaker() as db:
        assert "allaqachon" in (await sc.apply(db))[0]
        out = await sc.apply(db, reset=True)
    assert "4 ta [TEST] guruh" in out[0]
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    assert len([n for n in nodes if n["name"] == "[TEST] Qator A"]) == 1


async def test_nodes_shapes_placement(world, client_factory, sessionmaker):
    """G1b-1: tugun chizmasi, papkaga aylantirish, mahalla avto papkasi, «Joylashtirish»."""
    admin, sid = await _setup(world, client_factory, sessionmaker)
    gps = await client_factory("gps")
    did = world["districts"]["a"]
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    root, reg, dist, m1 = (_by(nodes, n) for n in ("O'zbekiston Respublikasi", "Andijon viloyati", "Asaka tumani", "Test MFY-1"))
    g3, g4, g5, g1, g206, g201 = [await _gid(sessionmaker, sid, e) for e in (3, 4, 5, 1, 206, 201)]

    # mahalla papkasi: tayoqchani olib bo'lmaydi, qo'lda qo'shilgani — erkin; nomi / chizmasi qulf
    r = await gps.put(f"{API}/folders/{m1['id']}/items", json={"remove": [g1]})
    assert r.json()["error"]["code"] == "folder_item_auto"
    assert (await gps.put(f"{API}/folders/{m1['id']}/shape", json={"geozone_id": g206})).json()["error"]["code"] == "folder_auto"
    assert (await gps.put(f"{API}/folders/{m1['id']}/items", json={"add": [g4]})).json()["added"] == 1
    assert (await gps.put(f"{API}/folders/{m1['id']}/items", json={"remove": [g4]})).json()["removed"] == 1

    # respublika / viloyat chizmasi — faqat rahbar / admin; tuman chizmasi — tuman xodimi ham; bitta geozona — bitta tugun
    assert (await gps.put(f"{API}/folders/{root['id']}/shape", json={"geozone_id": g206})).status_code == 403
    assert (await gps.put(f"{API}/folders/{dist['id']}/shape", json={"geozone_id": g3})).json()["error"]["code"] == "folder_shape_taken"
    assert (await admin.put(f"{API}/folders/{root['id']}/shape", json={"geozone_id": g206})).status_code == 200
    assert (await admin.put(f"{API}/folders/{root['id']}/shape", json={"geozone_id": None})).json()["geozone_id"] is None

    # papkaga aylantirish: «[TEST] Katta Bozor» → tugun, ichiga geozona; sanoq va xarita
    r = await gps.post(f"{API}/nodes", json={"geozone_id": g206, "parent_id": dist["id"]})
    assert r.status_code == 200, r.text
    kb = r.json()["id"]
    assert (await gps.post(f"{API}/nodes", json={"geozone_id": g206, "parent_id": dist["id"]})).json()["error"]["code"] == "folder_shape_taken"
    assert (await gps.put(f"{API}/folders/{kb}/items", json={"add": [g201]})).json()["added"] == 1
    assert (await gps.put(f"{API}/folders/{kb}/items", json={"add": [g206]})).json()["error"]["code"] == "folder_shape_self"
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    k = next(n for n in nodes if n["id"] == kb)
    assert (k["name"], k["geozone_id"], k["shape_kind"], k["own"], k["can_edit"]) == ("[TEST] Katta Bozor", g206, "polygon", 1, True)
    sh = (await gps.get(f"{API}/shapes", params={"folders": str(kb)})).json()["zones"]
    assert {z["id"] for z in sh} == {g206, g201} and next(z for z in sh if z["id"] == g206)["node"] == kb
    card = (await gps.get(f"{API}/{g206}")).json()
    assert card["node"]["id"] == kb and card["node"]["path"][-1] == "[TEST] Katta Bozor"

    # joylashtirish: МСП / konteynerlar → «Test MFY-1» (chegara ichida)
    pl = (await gps.get(f"{API}/placement", params={"district_id": did})).json()
    sug = {i["zone_id"]: i for i in pl["items"]}
    assert sug[g4]["folder_id"] == m1["id"] and sug[g4]["path"] == ["Test MFY-1"] and g5 in sug
    assert g201 not in sug and g206 not in sug  # tasniflangan / tugun
    r = await gps.post(f"{API}/placement", json={"items": [{"zone_id": g4, "folder_id": m1["id"]}, {"zone_id": g5, "folder_id": m1["id"]}]})
    assert r.json() == {"placed": 2, "folders": 1}
    pl2 = (await gps.get(f"{API}/placement", params={"district_id": did})).json()
    assert g4 not in {i["zone_id"] for i in pl2["items"]} and pl2["candidates"] == pl["candidates"] - 2
    assert (await gps.post(f"{API}/placement", json={"items": [{"zone_id": g4, "folder_id": dist["id"]}]})).json()["error"]["code"] == "folder_level"

    # tugun o'chirilsa — chizmasi oddiy geozona bo'lib ota guruhga (yo'qolmaydi)
    r = await gps.post(f"{API}/folders/{kb}/delete", json={"note": "Katta bozor papkasi endi kerak emas"})
    assert r.json() == {"moved_folders": 0, "moved_zones": 2}
    card = (await gps.get(f"{API}/{g206}")).json()
    assert card["node"] is None and any(f["path"][-1] == "Asaka tumani" for f in card["folders"])

    # boshqa tuman xodimi — joylashtirish takliflari yo'q
    async with sessionmaker() as db:
        db.add(User(username="gps_c", password_hash=hash_password(PASSWORD), full_name="GPS C", role=Role.gps, district_id=world["districts"]["b"]))
        await db.commit()
    other = await client_factory("gps_c")
    assert (await other.get(f"{API}/placement", params={"district_id": did})).status_code == 403
