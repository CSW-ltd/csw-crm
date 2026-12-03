"""Test server namunasi: soxta SmartGPS (mock_server) geozonalaridan agentning «GPS eksport» zip'i. FAQAT SUN'IY MA'LUMOT.

    GPS_MOCK_CENTER=40.6415,72.2390 python -m app.gps.mock_sample --out ../docs/samples/gps-eksport-namuna.zip

Zip — Admin › GPS import orqali yuklanadi (bo'lim «Test tumani» → test tumani): «Test MFY-1» (tayoqcha 1, 2, chegara 3) va
«Test MFY-2» (markaz atrofida 6 ta tayoqcha 10–15, chegara 9 — sun'iy mashinalar yo'lida). Geozonalar mock bilan aynan bir xil
(xesh) — jonli sinxron ularni «o'zgardi» deb ko'rmaydi. Markaz (GPS_MOCK_CENTER) test server compose'idagi bilan bir xil bo'lsin."""
import argparse
import io
import json
import zipfile

from app.gps import mock_server
from app.services.gps.importer import wialon_feature
from app.services.gps.names import mfy_key

MAHALLAS = (("Test MFY-1", [1, 2], 3), ("Test MFY-2", list(range(10, 16)), 9))


def build(server: str = "http://gps-mock:8765", tuman: str = "Test tumani") -> bytes:
    st, rid = mock_server.STATE, mock_server.RID
    feats = []
    for z in st["zones"].values():
        f = wialon_feature(z, rid)
        if f:
            f["properties"]["tizim"] = server
            feats.append(f)
    mfy = {"versiya": 1, "tuman": tuman, "tizim": server, "akkaunt": mock_server.MOCK_USER,
           "mahallalar": [{"nomi": n, "kalit": mfy_key(n), "tayoqchalar": [[rid, i] for i in sticks], "chegara": [rid, ch]}
                          for n, sticks, ch in MAHALLAS],
           "mashinalar": [{"id": i, "nomi": nm} for i, nm in st["units"].items()]}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("gps_eksport_namuna/geojson/test_resurs.geojson",
                   json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False, indent=1))
        z.writestr("gps_eksport_namuna/mfy_xarita/test_tumani.json", json.dumps(mfy, ensure_ascii=False, indent=1))
    return buf.getvalue()


def main() -> None:
    p = argparse.ArgumentParser(description="Soxta SmartGPS uchun GPS eksport namunasi (sun'iy)")
    p.add_argument("--server", default="http://gps-mock:8765", help="admin panelidagi ulanish server manzili")
    p.add_argument("--out", default="gps-eksport-namuna.zip")
    a = p.parse_args()
    with open(a.out, "wb") as f:
        f.write(build(a.server))
    print(a.out)


if __name__ == "__main__":
    main()
