"""W: yo'l varaqasi — grafik saqlanganda shakllanadi, o'zgarsa yangi raqam (eskisi bekor), QR orqali ochiq tekshiruv."""
from datetime import timedelta

from app.services import schedule

URL = "/api/v1/gps/schedule"


def _row(vid, service="legal", driver_id=None):
    return {"vehicle_id": vid, "driver_id": driver_id, "service": service, "mahalla_ids": [], "mahallas": None}


async def test_waybills_lifecycle(world, client_factory):
    anon_client = await client_factory()
    gps, manager, legal = await client_factory("gps"), await client_factory("admin"), await client_factory("legal")
    v1, v2 = world["vehicles"]["v1"], world["vehicles"]["v2"]
    day = (schedule.today() + timedelta(days=40)).isoformat()
    assert (await gps.put(URL, params={"day": day}, json={"rows": [_row(v1), _row(v2)]})).status_code == 200
    ws = (await gps.get("/api/v1/gps/waybills", params={"day": day})).json()
    assert [w["number"] for w in ws] == [1, 2] and all(w["status"] == "active" and w["qr"].startswith("<svg") for w in ws)
    assert ws[0]["district"] and ws[0]["plate"] and "/w/" in ws[0]["url"]
    # o'zgarmagan qayta saqlash — raqam saqlanadi
    await gps.put(URL, params={"day": day}, json={"rows": [_row(v1), _row(v2)]})
    assert [w["number"] for w in (await gps.get("/api/v1/gps/waybills", params={"day": day})).json()] == [1, 2]
    # v2 xizmati o'zgardi, v1 grafikdan chiqdi → v1, v2 eski varaqlari bekor, v2 — yangi raqam
    old1, old2 = ws[0]["url"].rsplit("/", 1)[1], ws[1]["url"].rsplit("/", 1)[1]
    await gps.put(URL, params={"day": day}, json={"rows": [_row(v2, "individual")]})
    ws2 = (await gps.get("/api/v1/gps/waybills", params={"day": day})).json()
    assert [(w["number"], w["vehicle_id"], w["service"]) for w in ws2] == [(3, v2, "individual")]
    # ochiq tekshiruv (kirishsiz): haydovchi ismi yo'q
    r = await anon_client.get(f"/api/v1/gps/waybills/verify/{old2}")
    assert r.status_code == 200 and r.json()["status"] == "annulled" and r.json()["number"] == 2 and "driver" not in r.json()
    new = ws2[0]["url"].rsplit("/", 1)[1]
    assert (await anon_client.get(f"/api/v1/gps/waybills/verify/{new}")).json()["status"] == "active"
    assert (await anon_client.get(f"/api/v1/gps/waybills/verify/{old1}")).json()["status"] == "annulled"
    assert (await anon_client.get("/api/v1/gps/waybills/verify/yoqXXXXXXXXXX")).status_code == 404
    # ko'rish: admin / manager ham; legal — yo'q
    assert (await manager.get("/api/v1/gps/waybills", params={"day": day, "district_id": world["districts"]["a"]})).status_code == 200
    assert (await legal.get("/api/v1/gps/waybills", params={"day": day})).status_code == 403
