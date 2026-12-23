"""Geozona tahriri va tasdig'i (G1b-3): so'rov → tasdiq / tuzatish / rad / bekor, «Tasdiqsiz», «Bir marta», yashirish, sinxron himoyasi.
Faqat sun'iy ma'lumot (gps-mock)."""
import json

from sqlalchemy import select

from app.gps import mock_server
from app.gps_worker import tick
from app.models import (Geozone, GeozoneRequest, GeozoneVersion, GpsSource, Mahalla, MahallaGeozone, Notification, SituationEvent)
from app.db.base import utcnow
from tests.test_zone_rules import _node, _put, env  # noqa: F401 — fixture
from tests.test_zone_tree import API, T, _by, _gid, fresh_mock  # noqa: F401 — fixture

NOTE = "Chegara joyida aniqlandi, tuzatildi"
SQ = [[72.24, 40.64], [72.242, 40.64], [72.242, 40.642], [72.24, 40.642]]


def poly(pts=SQ):
    return {"kind": "polygon", "coords": pts}


async def _z(env, gid):
    async with env["sm"]() as db:
        return await db.get(Geozone, gid)


async def _sync(env):
    async with env["sm"]() as db:
        (await db.get(GpsSource, env["sid"])).sync_requested_at = utcnow()
        await db.commit()
    await tick(env["sm"], transport=T)


async def _save(c, **b):
    return await c.post(f"{API}/changes", json={"note": NOTE, **b})


async def _code(r):
    return r.json()["error"]["code"]


async def test_update_flow_and_sync(env, client_factory):
    gps, gps2, sm = env["gps"], env["gps2"], env["sm"]
    head = await client_factory("gps_head")
    gid = await _gid(sm, env["sid"], 201)
    was = (await _z(env, gid)).hash
    assert await _code(await gps.post(f"{API}/changes", json={"kind": "update", "geozone_id": gid, "shape": poly(), "note": "qisqa"})) == "zone_change_note"
    r = (await _save(gps, kind="update", geozone_id=gid, shape=poly())).json()
    assert r["state"] == "pending" and (await _z(env, gid)).hash == was  # tasdiqqacha eski shakl
    assert (await gps.get(f"{API}/{gid}")).json()["pending"] == {"id": r["id"], "kind": "update", "mine": True}
    assert (await gps2.get(f"{API}/{gid}")).json()["pending"]["mine"] is False
    assert await _code(await _save(gps2, kind="update", geozone_id=gid, shape=poly())) == "zone_pending"
    assert await _code(await _save(head, kind="delete", geozone_id=gid)) == "zone_pending"
    assert (await gps2.get(f"{API}/changes")).json()["items"] == []  # faqat o'ziniki
    L = (await head.get(f"{API}/changes")).json()
    assert L["counts"] == {"create": 0, "update": 1, "delete": 0} and L["can_decide"] and not L["items"][0]["stale"]
    assert (await gps.post(f"{API}/changes/{r['id']}/approve", json={})).status_code == 403
    assert (await gps.post(f"{API}/changes/{r['id']}/reject", json={"note": "x" * 20})).status_code == 403
    assert (await gps2.post(f"{API}/changes/{r['id']}/cancel")).status_code == 404
    ok = await head.post(f"{API}/changes/{r['id']}/approve", json={})
    assert ok.status_code == 200 and ok.json()["adjusted"] is False
    assert await _code(await head.post(f"{API}/changes/{r['id']}/approve", json={})) == "zone_request_closed"
    z = await _z(env, gid)
    assert (z.crm_state, z.ext_hash, json.loads(z.coords)) == ("edited", was, [*SQ, SQ[0]])
    async with sm() as db:
        vs = (await db.execute(select(GeozoneVersion).where(GeozoneVersion.geozone_id == gid).order_by(GeozoneVersion.id))).scalars().all()
        assert len(vs) == 2 and vs[0].valid_to and vs[1].valid_to is None and vs[1].hash == z.hash
        assert {n.kind for n in (await db.execute(select(Notification))).scalars()} >= {"geozone_request", "geozone_approved"}
        assert (await db.execute(select(SituationEvent.id).where(SituationEvent.kind == "geozone_change"))).scalars().all()
    await _sync(env)  # SmartGPS eski shaklni yuboradi — CRM'niki qoladi
    assert (await _z(env, gid)).hash == z.hash
    # SmartGPS'da ham o'zgardi — ext_hash yangilanadi, CRM shakli qoladi
    for zs in [mock_server.STATE["zones"]]:
        zs[201]["n"] = "[TEST] SmartGPS nomi"
    await _sync(env)
    z2 = await _z(env, gid)
    assert z2.hash == z.hash and z2.ext_hash not in (was, z.hash)


async def test_adjust_stale_reject_cancel(env, client_factory):
    gps, sm = env["gps"], env["sm"]
    head = await client_factory("gps_head")
    gid = await _gid(sm, env["sid"], 203)
    rid = (await _save(gps, kind="update", geozone_id=gid, shape=poly())).json()["id"]
    async with sm() as db:
        (await db.get(Geozone, gid)).hash = "boshqa"
        await db.commit()
    assert (await head.get(f"{API}/changes")).json()["items"][0]["stale"]
    fixed = [[72.24, 40.64], [72.243, 40.64], [72.243, 40.643]]
    assert await _code(await head.post(f"{API}/changes/{rid}/approve", json={"shape": poly(fixed)})) == "zone_stale"
    r = (await head.post(f"{API}/changes/{rid}/approve", json={"shape": poly(fixed), "name": "[TEST] Tuzatilgan", "force": True})).json()
    assert r["adjusted"]
    h = (await gps.get(f"{API}/changes", params={"state": "done"})).json()["items"][0]
    assert (h["state"], h["final"]["name"], h["new"]["coords"][0], len(h["final"]["coords"])) == ("applied", "[TEST] Tuzatilgan", SQ[0], 4)
    assert (await _z(env, gid)).name == "[TEST] Tuzatilgan"
    g2 = await _gid(sm, env["sid"], 208)
    rid = (await _save(gps, kind="update", geozone_id=g2, shape=poly())).json()["id"]
    assert await _code(await head.post(f"{API}/changes/{rid}/reject", json={"note": "yo'q"})) == "zone_reject_note"
    assert (await head.post(f"{API}/changes/{rid}/reject", json={"note": "Chegara noto'g'ri chizilgan"})).json()["state"] == "rejected"
    rid = (await _save(gps, kind="update", geozone_id=g2, shape=poly())).json()["id"]  # yopilgach yangi so'rov mumkin
    assert (await gps.post(f"{API}/changes/{rid}/cancel")).json()["state"] == "cancelled"
    assert (await _z(env, g2)).crm_state is None


async def test_delete_hidden_and_not_restored(env, client_factory):
    gps, sm = env["gps"], env["sm"]
    head = await client_factory("gps_head")
    gid = await _gid(sm, env["sid"], 205)
    before = (await _node(gps, env["dist"]))["total"]
    rid = (await _save(gps, kind="delete", geozone_id=gid)).json()["id"]
    assert (await gps.get(f"{API}/{gid}")).status_code == 404 and (await head.get(f"{API}/{gid}")).status_code == 200
    assert (await _node(gps, env["dist"]))["total"] == before - 1 and (await _node(head, env["dist"]))["total"] == before
    assert await _code(await _save(gps, kind="update", geozone_id=gid, shape=poly())) == "zone_pending"
    assert (await _z(env, gid)).is_active  # hisobda qoladi
    assert (await head.post(f"{API}/changes/{rid}/approve", json={})).status_code == 200
    await _sync(env)
    z = await _z(env, gid)
    assert (z.is_active, z.crm_state) == (False, "deleted")
    assert (await _node(head, env["dist"]))["total"] == before - 1


async def test_create_and_validation(env, client_factory):
    gps, sm = env["gps"], env["sm"]
    head = await client_factory("gps_head")
    fid = (await gps.post(f"{API}/folders", json={"parent_id": env["dist"], "name": "Yangi obyektlar"})).json()["id"]
    c = {"kind": "create", "folder_id": fid, "name": "[TEST] Yangi"}
    for sh, code in [({"kind": "circle", "coords": SQ[0], "radius": 1}, "zone_radius"), ({"kind": "circle", "coords": SQ[0]}, "zone_radius"),
                     ({"kind": "line", "coords": SQ[:2]}, "zone_width"), (poly(SQ[:2]), "zone_shape"), (poly([["a", 1]] * 3), "zone_shape"),
                     (poly([SQ[0], SQ[2], SQ[1], SQ[3]]), "zone_crosses"), ({"kind": "star", "coords": SQ}, "zone_shape")]:
        r = await _save(gps, **c, shape=sh)
        assert (r.status_code, await _code(r)) == (422, code), sh
    assert await _code(await _save(gps, kind="create", folder_id=fid, name=" ", shape=poly())) == "zone_name"
    sg = _by((await gps.get(f"{API}/tree")).json()["nodes"], "[TEST] YURIDIKLAR")["id"]
    assert await _code(await _save(gps, kind="create", folder_id=sg, name="X", shape=poly())) == "folder_auto"
    r = (await gps.post(f"{API}/changes", json={**c, "shape": {"kind": "circle", "coords": SQ[0], "radius": 60}})).json()  # izoh ixtiyoriy
    assert r["state"] == "pending" and r["geozone_id"] is None
    gid = (await head.post(f"{API}/changes/{r['id']}/approve", json={})).json()["geozone_id"]
    gid2 = (await _save(head, **c, shape=poly())).json()["geozone_id"]  # rahbar — darhol
    z, z2 = await _z(env, gid), await _z(env, gid2)
    assert (z.ext_resource_id, z.ext_id, z2.ext_id, z.crm_state, z.radius_m) == (0, -1, -2, "new", 60)
    assert (await _node(gps, fid))["own"] == 2
    await _sync(env)  # SmartGPS'da yo'q — baribir faol, «yo'qolgan» emas
    z = await _z(env, gid)
    assert z.is_active and z.gone_at is None
    assert (await _save(head, kind="update", geozone_id=gid, shape={"kind": "circle", "coords": SQ[1], "radius": 70})).status_code == 200
    assert (await _z(env, gid)).crm_state == "new"


async def test_auto_once_mahalla_area(env, client_factory):
    gps, gps2, admin, sm, uid = env["gps"], env["gps2"], env["admin"], env["sm"], env["uid"]
    head = await client_factory("gps_head")
    async with sm() as db:
        mid = (await db.execute(select(Mahalla.id).where(Mahalla.name == "Test MFY-1"))).scalar_one()
        links = (await db.execute(select(MahallaGeozone).where(MahallaGeozone.mahalla_id == mid))).scalars().all()
        bnd = next(x.geozone_id for x in links if x.role == "boundary")
    assert (await _save(gps, kind="update", geozone_id=bnd, shape=poly())).status_code == 403  # mahalla — sukut bo'yicha yopiq
    assert await _code(await head.post(f"{API}/grants", json={"folder_id": env["dist"]})) == "grant_mahalla"
    assert (await gps.post(f"{API}/grants", json={"folder_id": env["m1"]})).status_code == 403
    assert (await head.post(f"{API}/grants", json={"folder_id": env["m1"], "user_id": uid})).status_code == 200
    assert (await head.get(f"{API}/rules", params={"folder_id": env["m1"]})).json()["once"][0]["user_id"] == uid
    assert (await gps.get(f"{API}/{bnd}")).json()["once"] and not (await gps2.get(f"{API}/{bnd}")).json()["once"]
    assert (await _save(gps2, kind="update", geozone_id=bnd, shape=poly())).status_code == 403
    assert (await _save(gps, kind="delete", geozone_id=bnd)).status_code == 403  # faqat o'zgartirish
    await _put(admin, [("auto", True, "both")], folder_id=env["m1"])
    r = (await _save(gps, kind="update", geozone_id=bnd, shape=poly())).json()
    assert r["state"] == "pending"  # «Bir marta» — baribir tasdiq bilan
    await head.post(f"{API}/changes/{r['id']}/approve", json={})
    assert (await _save(gps, kind="update", geozone_id=bnd, shape=poly([*SQ[:3]]))).status_code == 403  # ruxsat yopildi
    # Tasdiqsiz — darhol
    gid = await _gid(sm, env["sid"], 202)
    await _put(admin, [("auto", True, "self")], geozone_id=gid, user_id=uid)
    assert (await _save(gps, kind="update", geozone_id=gid, shape={"kind": "circle", "coords": SQ[0], "radius": 90})).json()["state"] == "applied"
    # mahalla papkasida chiziq — tayoqcha; sinxron bog'lanishni o'chirmaydi
    r = (await _save(head, kind="create", folder_id=env["m1"], name="[TEST] tayoqcha", shape={"kind": "line", "coords": SQ[:2], "width": 20})).json()
    await _sync(env)
    async with sm() as db:
        assert (await db.get(MahallaGeozone, (mid, r["geozone_id"], "stick"))) is not None
    # tuman chegarasi — faqat rahbar / admin
    g206 = await _gid(sm, env["sid"], 206)
    assert (await admin.put(f"{API}/folders/{env['dist']}/shape", json={"geozone_id": g206})).status_code == 200
    assert (await _save(gps, kind="update", geozone_id=g206, shape=poly())).status_code == 403
    assert not (await gps.get(f"{API}/{g206}")).json()["rights"]["edit"]
    assert (await _save(head, kind="update", geozone_id=g206, shape=poly())).json()["state"] == "applied"
    async with sm() as db:
        assert {x.via for x in (await db.execute(select(GeozoneRequest))).scalars()} == {"once", "auto", "head"}


async def test_scenario(env, client_factory):
    from app.core.security import hash_password
    from app.models import User
    from app.models.enums import Role
    from app.scenarios import geozone_requests as sc
    from tests.conftest import PASSWORD
    async with env["sm"]() as db:
        db.add(User(username="csw.gps", password_hash=hash_password(PASSWORD), full_name="Demo GPS", role=Role.gps, district_id=env["did"]))
        await db.commit()
    async with env["sm"]() as db:
        assert "3 ta so'rov" in "\n".join(await sc.apply(db)) and "allaqachon" in "\n".join(await sc.apply(db))
    head, c = await client_factory("gps_head"), await client_factory("csw.gps")
    L = (await head.get(f"{API}/changes")).json()
    assert L["counts"] == {"create": 1, "update": 1, "delete": 1}
    for i in L["items"]:
        assert (await head.post(f"{API}/changes/{i['id']}/approve", json={})).status_code == 200
    assert (await c.get(f"{API}/changes", params={"state": "done"})).json()["counts"]["create"] == 0
    async with env["sm"]() as db:
        assert "3 ta so'rov" in "\n".join(await sc.apply(db, True))
    assert (await head.get(f"{API}/changes")).json()["counts"] == {"create": 1, "update": 1, "delete": 1}
    names = {z["name"] for z in (await c.get(f"{API}/search", params={"q": "[TEST]"})).json()}
    assert "[TEST] So'rovli poligon" in names and "[TEST] O'chiriladigan" not in names
