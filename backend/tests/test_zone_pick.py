"""Joylashuvni SmartGPS'dagi mavjud geozonadan tanlash (2026-12-22): ro'yxat filtrlari, taklif, bog'lash (SmartGPS'ga yozilmaydi),
drift, keyingi o'zgarishda faqat shakl, bog'lanishni uzish, band geozona, avto-moslash. Faqat sun'iy ma'lumot."""
import json
from datetime import date, timedelta

from sqlalchemy import select, update

from app.gps import mock_server, writer
from app.models import Contract, Customer, CustomerZone, Geozone, GeozoneGroup, GpsObject, Mahalla, MahallaGeozone
from app.models.enums import ContractType, LocationStatus
from app.services.gps.zone_pick import name_key, name_match
from tests.test_gps_crm_zones import STYLE_YUR, T, YUR, _group, _row, _source, fresh_mock  # noqa: F401

LAT, LNG = 40.6415, 72.2390
SQ = [(72.238, 40.640), (72.241, 40.640), (72.241, 40.643), (72.238, 40.643)]  # legal nuqtasi ichida


def _mock_zone(zid: int, name: str, t: int, pts: list[tuple[float, float]], r: int = 0) -> None:
    mock_server.STATE["zones"][zid] = {"id": zid, "n": name, "d": "qo'lda tavsif", "t": t, "w": r if t == 3 else 2, **STYLE_YUR,
                                       "p": [{"x": x, "y": y, "r": r} for x, y in pts]}


def _gz(sid: int, ext: int, name: str, kind: str, pts: list[tuple[float, float]], radius: float | None = None) -> Geozone:
    coords = [list(p) for p in pts] + ([list(pts[0])] if kind == "polygon" else [])
    lngs, lats = [p[0] for p in pts], [p[1] for p in pts]
    return Geozone(source_id=sid, ext_resource_id=mock_server.RID, ext_id=ext, kind=kind, name=name, radius_m=radius,
                   coords=json.dumps(coords[0] if kind == "circle" else coords), min_lat=min(lats), max_lat=max(lats),
                   min_lng=min(lngs), max_lng=max(lngs), hash=f"h{ext}", color="#887744")


async def _setup(world, client_factory, sessionmaker):
    admin, gps = await client_factory("admin"), await client_factory("gps")
    a = world["districts"]["a"]
    sid = await _source(admin, a, sessionmaker)
    _mock_zone(71, "АСАКА АВТО", 2, SQ)
    _mock_zone(72, "Doira obyekt", 3, [(72.2392, 40.6416)], r=100)
    mock_server.STATE["zgroups"][YUR]["zns"] = [61, 71]
    async with sessionmaker() as db:
        zs = {
            "poly": _gz(sid, 71, "АСАКА АВТО", "polygon", SQ),
            "circle": _gz(sid, 72, "Doira obyekt", "circle", [(72.2392, 40.6416)], 100),
            "line": _gz(sid, 73, "Asaka tayoqcha", "line", [(72.238, 40.640), (72.239, 40.641)]),
            "msp": _gz(sid, 74, "Asaka MSP", "circle", [(72.2391, 40.6415)], 20),
            "mfy": _gz(sid, 75, "Asaka MFY chegarasi", "polygon", SQ),
            "far": _gz(sid, 76, "Uzoq bozor", "polygon", [(72.30, 40.70), (72.31, 40.70), (72.31, 40.71)]),
        }
        db.add_all(zs.values())
        await db.flush()
        m = Mahalla(district_id=a, name="Test MFY", name_key="test mfy")
        db.add(m)
        await db.flush()
        db.add(MahallaGeozone(mahalla_id=m.id, geozone_id=zs["mfy"].id, role="boundary"))
        db.add(GeozoneGroup(source_id=sid, ext_resource_id=mock_server.RID, ext_id=YUR, name="TEST TUMAN YURIDIK TASHKILOTLAR",
                            zone_ids="[61, 71]", hash="g"))
        db.add(GpsObject(district_id=a, source_id=sid, kind="msp", geozone_id=zs["msp"].id, name="Asaka MSP", group_name="МСП"))
        # Korxona — legal kiritgan nuqta bilan navbatda
        await db.execute(update(Customer).where(Customer.id == world["customer"].id).values(
            location_status=LocationStatus.pending, location_source="legal", geofence=None))
        await db.commit()
        ids = {k: g.id for k, g in zs.items()}
    return admin, gps, sid, ids


def test_name_key_and_match():
    assert name_key("\"Asaka Avto\" MChJ") == name_key("АСАКА АВТО") == "asaka avto"
    assert name_match("asaka avto", "asaka avto") == "exact"
    assert name_match("asaka avto", "asaka avto savdo") == "part"
    assert name_match("asaka", "asaka avto") is None  # qisqa (< 6) — qisman mos hisoblanmaydi
    assert name_match("asaka avto", "asakaavto") is None


async def test_list_link_drift_update_unlink(world, client_factory, sessionmaker):
    admin, gps, sid, ids = await _setup(world, client_factory, sessionmaker)
    cid = world["customer"].id

    # Ro'yxat: chiziq, mahalla chegarasi, МСП chiqmaydi; nomi mos poligon — birinchi (taklif), uzoqdagisi — taklif emas
    r = await gps.get(f"/api/v1/gps/locations/{cid}/zones")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    got = {x["id"] for x in items}
    assert ids["poly"] in got and ids["circle"] in got and ids["far"] in got
    assert not got & {ids["line"], ids["msp"], ids["mfy"]}
    first = items[0]
    assert first["id"] == ids["poly"] and first["match"] == "exact" and first["suggest"] and first["distance_m"] == 0
    assert first["groups"] == ["TEST TUMAN YURIDIK TASHKILOTLAR"] and first["geofence"]["type"] == "polygon"
    assert (first["lat"], first["lng"]) == (LAT, LNG) and len(first["geofence"]["points"]) == 4  # legal nuqtasi ichida — qoladi
    far = next(x for x in items if x["id"] == ids["far"])
    assert far["suggest"] is False and far["distance_m"] > 5000
    assert [x["id"] for x in (await gps.get(f"/api/v1/gps/locations/{cid}/zones", params={"q": "doira"})).json()["items"]] == [ids["circle"]]

    # Tasdiqlash — geozona tanlab: shakl serverda olinadi (yuborilgani e'tiborsiz), izoh kerak emas, SmartGPS'ga yozilmaydi
    n_zones = len(mock_server.STATE["zones"])
    r = await gps.post(f"/api/v1/gps/locations/{cid}/confirm",
                       json={"lat": 41.0, "lng": 69.0, "geofence": {"type": "circle", "radius": 10}, "geozone_id": ids["poly"]})
    assert r.status_code == 200, r.text
    assert r.json()["smartgps"] == "ok" and r.json()["geofence"]["type"] == "polygon" and (r.json()["lat"], r.json()["lng"]) == (LAT, LNG)
    row = await _row(sessionmaker, cid)
    assert (row.linked, row.state, row.ext_zone_id, row.source_id, row.name) == (True, "ok", 71, sid, "АСАКА АВТО")
    assert (await writer.tick(sessionmaker, transport=T))["written"] == 0 and len(mock_server.STATE["zones"]) == n_zones
    async with sessionmaker() as db:
        c = await db.get(Customer, cid)
        assert c.location_status == LocationStatus.confirmed and c.location_source == "gps"

    # Drift: shakl bir xil — drift yo'q; SmartGPS'da qo'lda o'zgartirilsa — drift
    async with sessionmaker() as db:
        await db.execute(update(CustomerZone).values(checked_at=None))
        await db.commit()
    assert (await writer.tick(sessionmaker, transport=T, check_drift=True))["drift"] == 0
    assert (await _row(sessionmaker, cid)).state == "ok"

    # Ro'yxatda o'z geozonasi — «mine», band emas
    me = next(x for x in (await gps.get(f"/api/v1/gps/locations/{cid}/zones")).json()["items"] if x["id"] == ids["poly"])
    assert me["mine"] is True and me["taken"] is None

    # Joylashuv keyin o'zgardi → faqat shakl yoziladi: nomi, tavsifi, ko'rinishi, guruhi SmartGPS'dagidek
    sq2 = [[40.640, 72.238], [40.640, 72.242], [40.644, 72.242], [40.644, 72.238]]
    r = await gps.post(f"/api/v1/gps/locations/{cid}/confirm", json={"lat": LAT, "lng": LNG, "geofence": {"type": "polygon", "points": sq2}})
    assert r.status_code == 200 and r.json()["smartgps"] == "pending"
    assert (await writer.tick(sessionmaker, transport=T))["written"] == 1
    z = mock_server.STATE["zones"][71]
    assert z["n"] == "АСАКА АВТО" and z["d"] == "qo'lda tavsif" and {k: z[k] for k in STYLE_YUR} == STYLE_YUR
    assert [(p["y"], p["x"]) for p in z["p"]] == [tuple(p) for p in sq2] and _group(YUR)["zns"] == [61, 71]
    row = await _row(sessionmaker, cid)
    assert row.state == "ok" and row.linked and row.ext_zone_id == 71 and len(mock_server.STATE["zones"]) == n_zones
    async with sessionmaker() as db:
        await db.execute(update(CustomerZone).values(checked_at=None))
        await db.commit()
    assert (await writer.tick(sessionmaker, transport=T, check_drift=True))["drift"] == 0

    # Bog'lanishni uzish: SmartGPS'dagi geozona o'chirilmaydi
    async with sessionmaker() as db:
        await db.execute(update(Contract).values(valid_to=date.today() - timedelta(days=1)))
        await db.commit()
    item = next(x for x in (await gps.get("/api/v1/gps/zones")).json()["items"] if x["customer_id"] == cid)
    assert item["linked"] is True and item["need_delete"] is True
    r = await gps.post(f"/api/v1/gps/zones/{item['id']}/delete", json={"note": "Shartnoma tugadi, bog'lanish uziladi"})
    assert r.status_code == 200 and r.json()["state"] == "deleted"
    await writer.tick(sessionmaker, transport=T)
    assert 71 in mock_server.STATE["zones"] and _group(YUR)["zns"] == [61, 71]


async def test_taken_circle_and_rules(world, client_factory, sessionmaker):
    admin, gps, sid, ids = await _setup(world, client_factory, sessionmaker)
    cid = world["customer"].id
    async with sessionmaker() as db:
        other = Customer(fixed_no="A-0102", name="Boshqa MChJ", name_key="boshqa mchj", district_id=world["districts"]["a"],
                         lat=40.6416, lng=72.2392, location_status=LocationStatus.pending, location_source="legal")
        db.add(other)
        await db.flush()
        db.add(Contract(customer_id=other.id, number="SH-2026/0002", type=ContractType.monthly, valid_from=date.today(), valid_to=date.today() + timedelta(days=300)))
        await db.commit()
        oid = other.id
    assert (await gps.post(f"/api/v1/gps/locations/{cid}/confirm",
                           json={"lat": LAT, "lng": LNG, "geofence": {}, "geozone_id": ids["poly"]})).status_code == 200
    # Band geozona: ro'yxatda egasi bilan, tanlab bo'lmaydi
    it = next(x for x in (await gps.get(f"/api/v1/gps/locations/{oid}/zones")).json()["items"] if x["id"] == ids["poly"])
    assert it["taken"]["customer"] == "\"Asaka Avto\" MChJ" and it["taken"]["contract"]
    r = await gps.post(f"/api/v1/gps/locations/{oid}/confirm", json={"lat": LAT, "lng": LNG, "geofence": {}, "geozone_id": ids["poly"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "zone_taken"
    # Mahalla / МСП geozonasi — tanlanmaydi
    for k in ("mfy", "msp", "line"):
        r = await gps.post(f"/api/v1/gps/locations/{oid}/confirm", json={"lat": LAT, "lng": LNG, "geofence": {}, "geozone_id": ids[k]})
        assert r.status_code == 422 and r.json()["error"]["code"] == "zone_not_pickable", k
    # Doira: nuqta markazga ko'chadi → legal nuqtasi o'zgardi — izoh majburiy
    async with sessionmaker() as db:
        await db.execute(update(Customer).where(Customer.id == oid).values(lat=40.6420, lng=72.2395))
        await db.commit()
    r = await gps.post(f"/api/v1/gps/locations/{oid}/confirm", json={"lat": LAT, "lng": LNG, "geofence": {}, "geozone_id": ids["circle"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "comment_required"
    r = await gps.post(f"/api/v1/gps/locations/{oid}/confirm",
                       json={"lat": LAT, "lng": LNG, "geofence": {}, "geozone_id": ids["circle"], "comment": "SmartGPS'dagi doira"})
    assert r.status_code == 200 and r.json()["geofence"] == {"type": "circle", "radius": 100}
    assert (r.json()["lat"], r.json()["lng"]) == (40.6416, 72.2392)
    row = await _row(sessionmaker, oid)
    assert row.linked and row.ext_zone_id == 72
    async with sessionmaker() as db:
        await db.execute(update(CustomerZone).values(checked_at=None))
        await db.commit()
    assert (await writer.tick(sessionmaker, transport=T, check_drift=True))["drift"] == 0


async def test_auto_match(world, client_factory, sessionmaker):
    admin, gps, sid, ids = await _setup(world, client_factory, sessionmaker)
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        # Nomdosh ikki geozona — noaniq; nuqtasi geozonadan tashqarida — olinmaydi
        db.add_all([_gz(sid, 81, "Ikki Nom", "polygon", SQ), _gz(sid, 82, "IKKI NOM", "polygon", SQ),
                    _gz(sid, 83, "Tashqi Savdo", "polygon", [(72.30, 40.70), (72.31, 40.70), (72.31, 40.71)])])
        made = {}
        for i, (name, lat, lng) in enumerate([("Ikki Nom MChJ", LAT, LNG), ("\"Tashqi Savdo\" MChJ", LAT, LNG), ("Uzoq bozor", None, None)]):
            c = Customer(fixed_no=f"A-02{i}", name=name, name_key=name.lower(), district_id=a, lat=lat, lng=lng,
                         location_status=LocationStatus.pending if lat else LocationStatus.none, location_source="legal" if lat else None)
            db.add(c)
            await db.flush()
            db.add(Contract(customer_id=c.id, number=f"SH-2026/01{i}", type=ContractType.monthly, valid_from=date.today(), valid_to=date.today() + timedelta(days=300)))
            made[name] = c.id
        await db.commit()
    r = await gps.get("/api/v1/gps/locations/auto-match")
    assert r.status_code == 200, r.text
    pairs = {x["customer"]["id"]: x["zone"]["id"] for x in r.json()["items"]}
    cid = world["customer"].id
    assert pairs == {cid: ids["poly"], made["Uzoq bozor"]: ids["far"]}  # nuqtasiz — nomi aynan mos yagona geozona
    r = await gps.post("/api/v1/gps/locations/auto-match", json={"items": [{"customer_id": k, "geozone_id": v} for k, v in pairs.items()]})
    assert r.status_code == 200 and r.json() == {"confirmed": 2, "skipped": []}
    async with sessionmaker() as db:
        rows = list((await db.execute(select(CustomerZone).where(CustomerZone.customer_id.in_(list(pairs))))).scalars())
        assert sorted((r.ext_zone_id, r.linked, r.state) for r in rows) == [(71, True, "ok"), (76, True, "ok")]
        far = await db.get(Customer, made["Uzoq bozor"])
        assert far.location_status == LocationStatus.confirmed and far.geofence
    # Qayta — endi navbatda yo'q
    assert (await gps.get("/api/v1/gps/locations/auto-match")).json()["items"] == []
    r = await gps.post("/api/v1/gps/locations/auto-match", json={"items": [{"customer_id": cid, "geozone_id": ids["poly"]}]})
    assert r.json() == {"confirmed": 0, "skipped": [{"customer_id": cid, "code": "loc_auto_skip"}]}
