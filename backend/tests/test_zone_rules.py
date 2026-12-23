"""Geozona huquqlari (G1b-2): meros, qamrov, ustunlik, yashirish, cheklovdan qochish. Faqat sun'iy ma'lumot (gps-mock)."""
import pytest
from sqlalchemy import select

from app.core.security import hash_password
from app.models import User
from app.models.enums import Role
from tests.conftest import PASSWORD
from tests.test_zone_tree import API, _by, _gid, _setup, fresh_mock  # noqa: F401 — fixture


@pytest.fixture
async def env(world, client_factory, sessionmaker):
    admin, sid = await _setup(world, client_factory, sessionmaker)
    async with sessionmaker() as db:
        db.add_all([User(username="gps_head", password_hash=hash_password(PASSWORD), full_name="GPS rahbari", role=Role.gps, is_head=True),
                    User(username="gps2", password_hash=hash_password(PASSWORD), full_name="GPS 2", role=Role.gps, district_id=world["districts"]["a"])])
        await db.commit()
        uid = (await db.execute(select(User.id).where(User.username == "gps"))).scalar_one()
    gps = await client_factory("gps")
    nodes = (await gps.get(f"{API}/tree")).json()["nodes"]
    return {"admin": admin, "sid": sid, "gps": gps, "gps2": await client_factory("gps2"), "uid": uid, "did": world["districts"]["a"],
            "dist": _by(nodes, "Asaka tumani")["id"], "m1": _by(nodes, "Test MFY-1")["id"], "sm": sessionmaker}


async def _put(c, items, **target):
    return await c.put(f"{API}/rules", json={**target, "items": [dict(zip(("action", "allow", "scope"), i)) for i in items]})


async def _folder(c, parent, name):
    r = await c.post(f"{API}/folders", json={"parent_id": parent, "name": name})
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def _node(c, fid):
    return next((n for n in (await c.get(f"{API}/tree")).json()["nodes"] if n["id"] == fid), None)


async def test_only_head_and_validation(env, client_factory):
    gps, admin, uid = env["gps"], env["admin"], env["uid"]
    assert (await gps.get(f"{API}/rules", params={"folder_id": env["dist"]})).status_code == 403
    assert (await _put(gps, [("delete", True, "both")], folder_id=env["dist"])).status_code == 403
    assert (await _put(admin, [("fly", True, "both")], folder_id=env["dist"])).json()["error"]["code"] == "rule_value"
    assert (await _put(admin, [("edit", True, "both")])).json()["error"]["code"] == "rule_target"
    assert (await _put(admin, [("edit", True, "both")], folder_id=env["dist"], user_id=999)).json()["error"]["code"] == "rule_user"
    head = await client_factory("gps_head")
    assert (await _put(head, [("delete", False, "both")], folder_id=env["dist"])).json() == {"changed": 1}
    assert (await _put(head, [("delete", False, "both")], folder_id=env["dist"])).json() == {"changed": 0}
    r = (await head.get(f"{API}/rules", params={"folder_id": env["dist"], "user_id": uid})).json()
    assert {s["name"] for s in r["staff"]} == {"GPS", "GPS 2"}  # rahbar ro'yxatda yo'q
    assert r["effective"]["delete"] == {"allow": False, "source": "own", "from": "Asaka tumani", "personal": False}
    assert r["effective"]["auto"]["allow"] is False and r["effective"]["view"] == {"allow": True, "source": None, "from": None, "personal": False}
    assert (await _node(head, env["dist"]))["rules"] == 1 and (await _node(gps, env["dist"]))["rules"] == 0


async def test_inherit_scope_priority(env):
    gps, gps2, admin, uid = env["gps"], env["gps2"], env["admin"], env["uid"]
    a = await _folder(gps, env["dist"], "A")
    b = await _folder(gps, a, "B")
    c = await _folder(gps, b, "C")

    async def dels(cl):
        ns = {n["id"]: n for n in (await cl.get(f"{API}/tree")).json()["nodes"]}
        return [ns[i]["can_delete"] for i in (a, b, c)]

    assert await dels(gps) == [True, True, True]
    await _put(admin, [("delete", False, "both")], folder_id=a)
    assert await dels(gps) == [False, False, False]
    await _put(admin, [("delete", True, "both")], folder_id=b, user_id=uid)  # yaqini ustun, faqat shu xodimga
    assert await dels(gps) == [False, True, True] and await dels(gps2) == [False, False, False]
    await _put(admin, [("delete", False, "both")], folder_id=b)  # bir darajada aniq xodim > barchasi
    assert await dels(gps) == [False, True, True]
    await _put(admin, [("delete", True, "self")], folder_id=b, user_id=uid)  # faqat o'zi: C — «barchasi» qoidasi
    assert await dels(gps) == [False, True, False]
    await _put(admin, [("delete", None, "both")], folder_id=b, user_id=uid)
    await _put(admin, [("delete", None, "both")], folder_id=b)
    await _put(admin, [("delete", False, "inside")], folder_id=a)
    assert await dels(gps) == [True, False, False]
    assert (await gps.post(f"{API}/folders/{c}/delete", json={"note": "Endi kerak bo'lmagan guruh"})).status_code == 403
    await _put(admin, [("create", False, "both"), ("edit", False, "both")], folder_id=a)
    assert (await gps.post(f"{API}/folders", json={"parent_id": b, "name": "X"})).status_code == 403
    assert (await gps.patch(f"{API}/folders/{b}", json={"name": "X"})).status_code == 403
    assert (await gps.put(f"{API}/folders/{b}/items", json={"add": []})).status_code == 403
    assert (await admin.patch(f"{API}/folders/{b}", json={"name": "B2"})).status_code == 200  # admin cheklanmaydi


async def test_zone_conflict_and_hidden(env):
    gps, gps2, admin, uid = env["gps"], env["gps2"], env["admin"], env["uid"]
    g201, g202, g205 = [await _gid(env["sm"], env["sid"], e) for e in (201, 202, 205)]
    a, b = await _folder(gps, env["dist"], "A"), await _folder(gps, env["dist"], "B")
    await gps.put(f"{API}/folders/{a}/items", json={"add": [g201, g205]})
    await gps.put(f"{API}/folders/{b}/items", json={"add": [g201]})

    async def rights(cl, g):
        return (await cl.get(f"{API}/{g}")).json()["rights"]

    assert await rights(gps, g201) == {"view": True, "create": True, "edit": True, "delete": True, "auto": False}
    # tumandagi taqiqni aniqroq papka bekor qiladi (geozona SmartGPS papkasida ham tursa ham)
    await _put(admin, [("edit", False, "both")], folder_id=env["dist"])
    assert not (await rights(gps, g201))["edit"]
    await _put(admin, [("edit", True, "both")], folder_id=a)
    assert (await rights(gps, g201))["edit"] and not (await rights(gps, g202))["edit"]
    # ikki mustaqil papka zid — taqiq ustun; geozonaning o'z qoidasi — hammasidan ustun
    await _put(admin, [("edit", False, "both")], folder_id=b)
    assert not (await rights(gps, g201))["edit"]
    await _put(admin, [("edit", True, "both")], geozone_id=g201, user_id=uid)
    assert (await rights(gps, g201))["edit"] and not (await rights(gps2, g201))["edit"]
    assert (await admin.get(f"{API}/{g201}")).json()["rules"] == 1

    # yashirish: papka ko'rinmaydi, geozonasi hech bir yo'l bilan chiqmaydi
    total = (await gps.get(f"{API}/tree")).json()["zones"]
    await _put(admin, [("view", False, "both")], folder_id=a)
    t = (await gps.get(f"{API}/tree")).json()
    assert t["zones"] == total - 2 and a not in {n["id"] for n in t["nodes"]}
    assert (await gps.get(f"{API}/{g205}")).status_code == 404
    assert not (await gps.get(f"{API}/search", params={"q": "uzoq ombor"})).json()
    sh = (await gps.get(f"{API}/shapes", params={"folders": f"{a},{env['dist']}", "ungrouped": str(env["did"])})).json()["zones"]
    assert sh and not {g201, g205} & {z["id"] for z in sh}
    assert (await gps.put(f"{API}/folders/{b}/items", json={"remove": [g201]})).status_code in (403, 404)
    assert (await admin.get(f"{API}/tree")).json()["zones"] == total
    # bitta geozona ochilsa — papka yo'l sifatida ko'rinadi, amallarsiz
    await _put(admin, [("view", True, "both")], geozone_id=g205, user_id=uid)
    n = await _node(gps, a)
    assert (n["own"], n["can_add"], n["can_edit"], n["can_delete"], n["can_items"]) == (1, False, False, False, False)
    assert (await gps.get(f"{API}/{g205}")).status_code == 200 and (await gps2.get(f"{API}/{g205}")).status_code == 404


async def test_mahalla_default_and_escape(env):
    gps, admin, uid, m1 = env["gps"], env["admin"], env["uid"], env["m1"]
    g1, g4, g201 = [await _gid(env["sm"], env["sid"], e) for e in (1, 4, 201)]
    assert (await gps.get(f"{API}/{g1}")).json()["rights"] == {"view": True, "create": False, "edit": False, "delete": False, "auto": False}
    n = await _node(gps, m1)
    assert (n["can_add"], n["can_move"], n["can_items"]) == (False, False, True)  # joylashtirish ochiq qoladi
    assert (await gps.post(f"{API}/folders", json={"parent_id": m1, "name": "X"})).status_code == 403
    await _put(admin, [("create", True, "both")], folder_id=m1, user_id=uid)
    await _folder(gps, m1, "X")
    await _put(admin, [("edit", False, "both")], folder_id=m1)
    assert (await gps.put(f"{API}/folders/{m1}/items", json={"add": [g4]})).status_code == 403

    # cheklangan papkadan ko'chirib / chiqarib / o'chirib yoki ruxsatli papkaga qo'shib huquq kengaytirilmaydi
    a = await _folder(gps, env["dist"], "A")
    b = await _folder(gps, a, "B")
    free = await _folder(gps, env["dist"], "Erkin")
    await gps.put(f"{API}/folders/{b}/items", json={"add": [g201]})
    await _put(admin, [("delete", False, "both")], folder_id=a)
    code = lambda r: r.json()["error"]["code"]  # noqa: E731
    assert code(await gps.patch(f"{API}/folders/{b}", json={"parent_id": free})) == "rule_escape"
    assert (await _node(gps, b))["parent_id"] == a  # o'zgarmadi
    assert code(await gps.put(f"{API}/folders/{b}/items", json={"remove": [g201]})) == "rule_escape"
    await _put(admin, [("auto", True, "both")], folder_id=free)
    assert code(await gps.put(f"{API}/folders/{free}/items", json={"add": [g201]})) == "rule_escape"
    await _put(admin, [("delete", None, "both")], folder_id=a)
    await _put(admin, [("edit", False, "inside")], folder_id=b)
    assert code(await gps.post(f"{API}/folders/{b}/delete", json={"note": "Endi kerak bo'lmagan guruh"})) == "rule_escape"
    assert (await admin.post(f"{API}/folders/{b}/delete", json={"note": "Endi kerak bo'lmagan guruh"})).status_code == 200


async def test_scenario(env, client_factory):
    from app.scenarios import geozone_rules, geozones
    async with env["sm"]() as db:
        db.add(User(username="csw.gps", password_hash=hash_password(PASSWORD), full_name="Demo GPS", role=Role.gps, district_id=env["did"]))
        await db.commit()
    async with env["sm"]() as db:
        assert "!" in (await geozone_rules.apply(db))[0]
        await geozones.apply(db)
        assert "6 ta" in (await geozone_rules.apply(db))[0]
    async with env["sm"]() as db:
        assert "allaqachon" in (await geozone_rules.apply(db))[0]
        assert "6 ta" in (await geozone_rules.apply(db, reset=True))[0]
    c = await client_factory("csw.gps")
    nodes = (await c.get(f"{API}/tree")).json()["nodes"]
    g = lambda n: _by(nodes, n)  # noqa: E731
    assert not g("[TEST] Yuridiklar")["can_edit"] and g("[TEST] Bozorlar")["can_edit"] and not g("[TEST] Bozorlar")["can_delete"]
    assert not g("[TEST] Markaziy bozor")["can_delete"] and g("[TEST] Qator A")["can_delete"]
    assert g("[TEST] Yopiq papka")["own"] == 1 and not (await c.get(f"{API}/search", params={"q": "Uzoq"})).json()
    assert g("Test MFY-2")["can_add"] and not g("Test MFY-1")["can_add"]
    r = await c.patch(f"{API}/folders/{g('[TEST] Markaziy bozor')['id']}", json={"parent_id": g("[TEST] Yuridiklar")["id"]})
    assert r.json()["error"]["code"] == "rule_escape"
