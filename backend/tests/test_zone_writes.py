"""Geozonalarni SmartGPS'ga yozish (G1b-4): navbat, guruhlar, farq (drift), xato, nusxa chiqmasligi, «Tiklash». Faqat sun'iy ma'lumot (gps-mock)."""
import copy
import json

from sqlalchemy import select

from app.gps import mock_server, writer, zone_writer
from app.models import Geozone, GeozoneFolderItem, GeozoneWrite, Mahalla, MahallaGeozone, Notification, SituationEvent
from tests.test_zone_requests import NOTE, SQ, _code, _save, _sync, _z, poly
from tests.test_zone_rules import env  # noqa: F401 — fixture
from tests.test_zone_tree import API, T, _gid, fresh_mock  # noqa: F401 — fixture

MSP, OTHER = 70, 71


async def _connect(env):
    mock_server.STATE["zgroups"][MSP] = {"id": MSP, "n": "TEST МСП", "d": "", "f": 0, "zns": []}
    mock_server.STATE["zgroups"][OTHER] = {"id": OTHER, "n": "TEST BOSHQA", "d": "qo'lda", "f": 0, "zns": []}
    adm, sid = env["admin"], env["sid"]
    r = await adm.put(f"/api/v1/dispatch/sources/{sid}/token", params={"slot": "write"}, json={"token": mock_server.MOCK_WRITE_TOKEN})
    assert r.status_code == 200, r.text
    await writer.tick(env["sm"], transport=T)
    await writer.tick(env["sm"], transport=T)
    r = await adm.patch(f"/api/v1/dispatch/sources/{sid}", json={"zone_groups": {"msp": MSP, "other": OTHER}})
    assert r.status_code == 200, r.text
    assert (await adm.patch(f"/api/v1/dispatch/sources/{sid}", json={"zone_groups": {"msp": 9999}})).status_code == 422


async def _go(env, *, now=True) -> int:
    if now:
        async with env["sm"]() as db:
            for w in (await db.execute(select(GeozoneWrite).where(GeozoneWrite.state == "pending"))).scalars():
                w.next_try_at = None
            await db.commit()
    return await zone_writer.process(env["sm"], transport=T)


async def _w(env, gid) -> GeozoneWrite | None:
    async with env["sm"]() as db:
        return (await db.execute(select(GeozoneWrite).where(GeozoneWrite.geozone_id == gid))).scalar_one_or_none()


def _zones():
    return mock_server.STATE["zones"]


async def test_update_keeps_style_and_group(env, client_factory):
    head = await client_factory("gps_head")
    gid = await _gid(env["sm"], env["sid"], 201)
    before = copy.deepcopy(_zones()[201])
    groups = copy.deepcopy(mock_server.STATE["zgroups"])
    assert (await _save(head, kind="update", geozone_id=gid, shape=poly(), name="[TEST] Yangi nom")).json()["state"] == "applied"
    assert await _go(env) == 0  # yozish ulanmagan — kutadi
    w = (await head.get(f"{API}/{gid}")).json()["write"]
    assert (w["state"], w["connected"], w["attempts"]) == ("pending", False, 0) and _zones()[201] == before
    await _connect(env)
    assert await _go(env) == 1
    z = _zones()[201]
    assert z["n"] == "[TEST] Yangi nom" and [[p["x"], p["y"]] for p in z["p"]] == SQ and (z["d"], z["c"]) == (before.get("d", ""), before["c"])
    assert all(mock_server.STATE["zgroups"][k]["zns"] == g["zns"] for k, g in groups.items())
    g = await _z(env, gid)
    h = g.hash
    assert g.crm_state == "synced"
    await _sync(env)
    g = await _z(env, gid)
    assert (g.crm_state, g.hash, (await _w(env, gid)).state) == ("synced", h, "ok")
    _zones()[201]["c"] = 0x123456  # faqat rangi — farq emas
    await _sync(env)
    assert (await _z(env, gid)).color == "#123456" and (await _w(env, gid)).state == "ok"


async def test_create_types_groups_no_duplicate(env, client_factory):
    gps, head = env["gps"], await client_factory("gps_head")
    await _connect(env)
    fid = (await gps.post(f"{API}/folders", json={"parent_id": env["dist"], "name": "Yangi"})).json()["id"]
    c = {"kind": "create", "folder_id": fid}
    assert await _code(await _save(gps, **c, name="X", ztype="msp", shape={"kind": "line", "coords": SQ[:2], "width": 10})) == "zone_type"
    rid = (await _save(gps, **c, name="[TEST] МСП", ztype="other", shape={"kind": "circle", "coords": SQ[0], "radius": 60})).json()["id"]
    r = (await head.post(f"{API}/changes/{rid}/approve", json={"ztype": "msp"})).json()  # rahbar turini tuzatdi
    assert r["adjusted"]
    gid = r["geozone_id"]
    n = len(_zones())
    assert await _go(env) == 1
    g = await _z(env, gid)
    assert g.ext_resource_id > 0 and g.crm_state == "synced" and mock_server.STATE["zgroups"][MSP]["zns"] == [g.ext_id]
    assert _zones()[g.ext_id]["w"] == 60 and len(_zones()) == n + 1
    await _sync(env)
    async with env["sm"]() as db:  # nusxa yo'q, papkasi saqlangan
        assert len((await db.execute(select(Geozone.id).where(Geozone.name == "[TEST] МСП"))).scalars().all()) == 1
        assert (await db.execute(select(GeozoneFolderItem.geozone_id).where(GeozoneFolderItem.folder_id == fid, GeozoneFolderItem.geozone_id == gid))).scalar_one()
    # guruhi tanlanmagan tur — kutadi, urinish sanalmaydi
    gid2 = (await _save(head, **c, name="[TEST] Kon", ztype="kon", shape=poly())).json()["geozone_id"]
    assert await _go(env) == 0
    w = await _w(env, gid2)
    assert (w.state, w.attempts) == ("pending", 0) and "guruhi tanlanmagan" in w.last_error
    # javob kelmay qolgan yaratish: SmartGPS'da bor, sinxron ham olib ulgurgan — nusxa chiqmaydi
    gid3 = (await _save(head, **c, name="[TEST] Yo'qolgan", ztype="other", shape=poly())).json()["geozone_id"]
    _zones()[900] = {"id": 900, "n": "[TEST] Yo'qolgan", "d": "", "t": 2, "w": 0, "c": 255, "p": [{"x": x, "y": y, "r": 0} for x, y in SQ]}
    await _sync(env)
    n = len(_zones())
    assert await _go(env) == 1
    assert len(_zones()) == n and (await _z(env, gid3)).ext_id == 900 and 900 in mock_server.STATE["zgroups"][OTHER]["zns"]
    async with env["sm"]() as db:
        assert len((await db.execute(select(Geozone.id).where(Geozone.name == "[TEST] Yo'qolgan", Geozone.is_active.is_(True)))).scalars().all()) == 1


async def test_stick_goes_to_mahalla_group(env, client_factory):
    head = await client_factory("gps_head")
    await _connect(env)
    tree = (await head.get(f"{API}/tree")).json()["nodes"]
    m2 = next(n["id"] for n in tree if n["name"] == "Test MFY-2")
    shape = {"kind": "line", "coords": SQ[:2], "width": 20}
    # MFY-2 — o'z guruhi (4) bor; umumiy guruhga (5) tushmaydi. MFY-1 geozonalari shablonga alohida qo'shilgan — «Boshqa»
    ids = [(await _save(head, kind="create", folder_id=f, name=n, shape=shape)).json()["geozone_id"] for f, n in ((m2, "[TEST] t2"), (env["m1"], "[TEST] t1"))]
    assert await _go(env) == 2
    for gid, grp, name in ((ids[0], 4, "Test MFY-2"), (ids[1], OTHER, "Test MFY-1")):
        g = await _z(env, gid)
        assert [k for k, x in mock_server.STATE["zgroups"].items() if g.ext_id in x["zns"]] == [grp] and _zones()[g.ext_id]["w"] == 20
        await _sync(env)
        async with env["sm"]() as db:  # mahallada qoladi
            mid = (await db.execute(select(Mahalla.id).where(Mahalla.name == name))).scalar_one()
            assert await db.get(MahallaGeozone, (mid, gid, "stick")) is not None


async def test_drift_push_take(env, client_factory):
    gps, head, sm = env["gps"], await client_factory("gps_head"), env["sm"]
    await _connect(env)
    gid = await _gid(sm, env["sid"], 201)
    await _save(head, kind="update", geozone_id=gid, shape=poly())
    _zones()[201]["n"] = "[TEST] Qo'lda"  # yozilguncha SmartGPS'da o'zgardi
    assert await _go(env) == 0
    assert _zones()[201]["n"] == "[TEST] Qo'lda"  # bosib yozilmadi
    L = (await head.get(f"{API}/writes")).json()
    assert L["counts"] == {"pending": 0, "error": 0, "drift": 1}
    it = L["items"][0]
    assert it["remote"]["name"] == "[TEST] Qo'lda" and it["crm"]["coords"][0] == SQ[0]
    assert (await gps.get(f"{API}/writes")).status_code == 403 and (await gps.post(f"{API}/writes/{it['id']}/push")).status_code == 403
    await _sync(env)
    async with sm() as db:
        assert len((await db.execute(select(SituationEvent.id).where(SituationEvent.kind == "smartgps_zone"))).scalars().all()) == 1
        assert "smartgps_zone" in {x.kind for x in (await db.execute(select(Notification))).scalars()}
    assert (await head.post(f"{API}/writes/{it['id']}/push")).json()["state"] == "pending"
    assert await _go(env) == 1 and _zones()[201]["n"] != "[TEST] Qo'lda"
    # yozilgandan keyin qo'lda o'zgardi → «SmartGPS'dagisini olish»
    _zones()[201]["n"] = "[TEST] Qo'lda 2"
    await _sync(env)
    assert (await _w(env, gid)).state == "drift" and (await _z(env, gid)).name != "[TEST] Qo'lda 2"
    assert (await head.post(f"{API}/writes/{it['id']}/take")).json()["state"] == "ok"
    g = await _z(env, gid)
    assert (g.name, g.crm_state) == ("[TEST] Qo'lda 2", "synced")
    await _sync(env)
    assert (await _w(env, gid)).state == "ok"
    # SmartGPS'da o'chirildi → CRM'dagisini yozish — qaytadan yaratiladi
    _zones().pop(201)
    await _sync(env)
    assert (await _z(env, gid)).is_active and (await _w(env, gid)).remote_shape is None
    await head.post(f"{API}/writes/{it['id']}/push")
    assert await _go(env) == 1
    assert (await _z(env, gid)).ext_id not in (201, -1)


async def test_error_retry(env, client_factory):
    head = await client_factory("gps_head")
    await _connect(env)
    gid = await _gid(env["sm"], env["sid"], 203)
    await _save(head, kind="update", geozone_id=gid, shape=poly())
    mock_server.STATE["write_fail"] = 6
    for _ in range(5):
        assert await _go(env) == 0
    w = await _w(env, gid)
    assert (w.state, w.attempts) == ("error", 5)
    mock_server.STATE["write_fail"] = None
    assert (await env["gps"].post(f"{API}/writes/{w.id}/retry")).json()["state"] == "pending"
    assert await _go(env, now=False) == 1


async def test_delete_and_restore(env, client_factory):
    head, sm = await client_factory("gps_head"), env["sm"]
    await _connect(env)
    gid = await _gid(sm, env["sid"], 205)
    was = [k for k, g in mock_server.STATE["zgroups"].items() if 205 in g["zns"]]
    old = json.loads((await _z(env, gid)).coords)
    rid = (await _save(head, kind="delete", geozone_id=gid)).json()["id"]
    assert await _go(env) == 1 and 205 not in _zones()
    await _sync(env)
    it = next(i for i in (await head.get(f"{API}/changes", params={"state": "done"})).json()["items"] if i["id"] == rid)
    assert it["can_restore"] and it["write"]["state"] == "ok"
    assert (await env["gps"].post(f"{API}/changes/{rid}/restore", json={"note": NOTE})).status_code == 403
    assert await _code(await head.post(f"{API}/changes/{rid}/restore", json={"note": "qisqa"})) == "zone_change_note"
    assert (await head.post(f"{API}/changes/{rid}/restore", json={"note": NOTE})).status_code == 200
    assert await _code(await head.post(f"{API}/changes/{rid}/restore", json={"note": NOTE})) == "zone_not_restorable"
    assert await _go(env) == 1
    g = await _z(env, gid)
    assert g.is_active and g.crm_state == "synced" and json.loads(g.coords) == old and was
    assert [k for k, x in mock_server.STATE["zgroups"].items() if g.ext_id in x["zns"]] == was  # avvalgi guruhlariga
    # oldingi shaklni qaytarish
    r = (await _save(head, kind="update", geozone_id=gid, shape=poly())).json()
    await _go(env)
    assert (await head.post(f"{API}/changes/{r['id']}/restore", json={"note": NOTE})).status_code == 200
    await _go(env)
    await _sync(env)
    g = await _z(env, gid)
    assert json.loads(g.coords) == old and (await _w(env, gid)).state == "ok"


async def test_created_then_deleted_before_write(env, client_factory):
    head = await client_factory("gps_head")
    await _connect(env)
    fid = (await head.post(f"{API}/folders", json={"parent_id": env["dist"], "name": "Y"})).json()["id"]
    gid = (await _save(head, kind="create", folder_id=fid, name="[TEST] Vaqtincha", ztype="other", shape=poly())).json()["geozone_id"]
    await _save(head, kind="delete", geozone_id=gid)
    n = len(_zones())
    assert await _go(env) == 0 and len(_zones()) == n and (await _w(env, gid)).state == "ok"


async def test_scenario(env, client_factory):
    from app.core.security import hash_password
    from app.models import User
    from app.models.enums import Role
    from app.scenarios import geozone_writes as sc
    from tests.conftest import PASSWORD
    head, sm = await client_factory("gps_head"), env["sm"]
    mock_server.STATE["zgroups"][mock_server.SCENARIO_GROUP] = {"id": mock_server.SCENARIO_GROUP, "n": "[TEST] YURIDIKLAR", "d": "", "f": 0, "zns": []}
    _zones().update(mock_server.drift_zone())
    async with sm() as db:
        db.add(User(username="csw.gps", password_hash=hash_password(PASSWORD), full_name="Demo GPS", role=Role.gps, district_id=env["did"]))
        await db.commit()
    async with sm() as db:
        assert "farq 1, xato 1" in "\n".join(await sc.apply(db, transport=T)) and "allaqachon" in "\n".join(await sc.apply(db))
    for _ in range(2):
        await writer.tick(sm, transport=T)
    L = (await head.get(f"{API}/writes")).json()
    assert (L["counts"]["drift"], L["counts"]["error"]) == (1, 1) and L["items"][0]["connected"]
    by = {i["name"]: i for i in L["items"]}
    assert (await head.post(f"{API}/writes/{by['[TEST] Xatoli']['id']}/retry")).status_code == 200
    assert (await head.post(f"{API}/writes/{by['[TEST] Farqli']['id']}/push")).status_code == 200
    h = next(i for i in (await head.get(f"{API}/changes", params={"state": "done"})).json()["items"] if i["name"] == "[TEST] Tiklanadigan")
    assert (await head.post(f"{API}/changes/{h['id']}/restore", json={"note": NOTE})).status_code == 200
    assert await _go(env) == 3
    assert {"[TEST] Farqli", "[TEST] Xatoli", "[TEST] Tiklanadigan"} <= {z["n"] for z in _zones().values()}
    async with sm() as db:
        await sc.apply(db, True)
    await _go(env)
    await _sync(env)
    assert (await head.get(f"{API}/writes")).json()["counts"] == {"pending": 0, "error": 1, "drift": 1}
    assert "[TEST] Xatoli" not in {z["n"] for z in _zones().values()}
    it = next(i for i in (await head.get(f"{API}/writes")).json()["items"] if i["state"] == "drift")
    assert (await head.post(f"{API}/writes/{it['id']}/take")).json()["state"] == "ok"
    await _sync(env)
    assert (await head.get(f"{API}/writes")).json()["counts"]["drift"] == 0


async def test_area_boundary_stays_in_crm(env, client_factory):
    """Respublika / viloyat / tuman chegarasi SmartGPS'ga hech qachon yozilmaydi (qaror 2026-12-22)."""
    head, sm = await client_factory("gps_head"), env["sm"]
    await _connect(env)
    gid = await _gid(sm, env["sid"], 208)
    before = copy.deepcopy(_zones()[208])
    await _save(head, kind="update", geozone_id=gid, shape=poly())
    assert (await _w(env, gid)).state == "pending"
    r = await head.put(f"{API}/folders/{env['dist']}/shape", json={"geozone_id": gid})  # navbatdagisi tuman chegarasi qilindi
    assert r.status_code == 200, r.text
    assert await _w(env, gid) is None and await _go(env) == 0
    r = await _save(head, kind="update", geozone_id=gid, shape=poly(), name="[TEST] Chegara")
    assert r.json()["state"] == "applied" and (await head.get(f"{API}/{gid}")).json()["crm_only"]
    assert await _go(env) == 0 and _zones()[208] == before
    _zones()[208]["n"] = "[TEST] boshqa"
    await _sync(env)
    assert await _w(env, gid) is None and (await _z(env, gid)).name == "[TEST] Chegara"  # farq ham so'ralmaydi
    rid = (await _save(head, kind="delete", geozone_id=gid)).json()["id"]
    assert await _go(env) == 0 and 208 in _zones()
    assert (await head.post(f"{API}/changes/{rid}/restore", json={"note": NOTE})).status_code == 200
    assert await _go(env) == 0 and _zones()[208]["n"] == "[TEST] boshqa" and await _w(env, gid) is None
    # chegaralikdan chiqdi — yana oddiy geozona, CRM'dagi shakli navbatga (SmartGPS'da farq bo'lsa — rahbar tanlaydi)
    await head.put(f"{API}/folders/{env['dist']}/shape", json={"geozone_id": gid})
    await head.put(f"{API}/folders/{env['dist']}/shape", json={"geozone_id": None})
    assert (await _w(env, gid)).state == "pending"
