"""Korxona turlari (2026-12-12): prefiks yozuvi, eng uzun prefiks tasnifi, admin CRUD / tartib / tiklash, ruxsat. Sun'iy ma'lumot."""
import pytest

from app.core.business_types import DEFAULTS, fmt_prefix, parse_prefixes
from app.models import BusinessType, RegistryEntity
from app.services import business_types as svc

URL = "/api/v1/settings/business-types"


def test_parse_prefixes():
    assert parse_prefixes("47.73, 4781") == ["4773", "4781"]
    assert parse_prefixes("10-12") == parse_prefixes("10 – 12") == ["10", "11", "12"]
    assert parse_prefixes("41 42;43") == ["41", "42", "43"] and parse_prefixes("") == []
    for bad in ("4", "ab", "33-10", "47-4799", "123456"):
        with pytest.raises(ValueError):
            parse_prefixes(bad)
    assert fmt_prefix("4773") == "47.73" and fmt_prefix("47") == "47" and fmt_prefix("47730") == "47.73.0"
    for x in DEFAULTS:
        assert parse_prefixes(x[3])


def test_classifier_longest_prefix():
    rows = [BusinessType(id=1, prefixes="47", is_other=False), BusinessType(id=2, prefixes="4773", is_other=False),
            BusinessType(id=3, prefixes="10,11", is_other=False), BusinessType(id=9, prefixes="", is_other=True)]
    cls = svc.classifier(rows)
    assert cls("47730") == 2 and cls("47190") == 1 and cls("11020") == 3
    assert cls("62010") == 9 and cls(None) == 9 and cls("") == 9


async def test_admin_crud(world, client_factory, sessionmaker):
    admin, legal, manager = await client_factory("admin"), await client_factory("legal"), await client_factory("manager")
    for c in (legal, manager):
        assert (await c.get(URL)).status_code == 403
    a = world["districts"]["a"]
    async with sessionmaker() as db:
        db.add_all([RegistryEntity(district_id=a, stir=f"30000000{i}", name=f"Namuna {i}", oked=o, status=st)
                    for i, (o, st) in enumerate([("47730", "active"), ("47290", "active"), ("47730", "idle"), (None, "active"), ("62010", "active")])])
        await db.commit()

    r = await admin.get(URL)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == len(DEFAULTS) + 1 and items[-1]["is_other"] and r.json()["no_oked"] == 2  # + world korxonasi (R2: shartnomadan)
    by = {x["name_uz"]: x for x in items}
    assert by["Dorixonalar"]["count"] == 1 and by["Savdo do'konlari"]["count"] == 1 and by["Boshqalar"]["count"] == 3  # idle — sanalmaydi
    assert by["Dorixonalar"]["prefixes_text"] == "47.73"

    # yangi tur — «Boshqalar»dan oldin; takror prefiks — 409
    dup = await admin.post(URL, json={"name_uz": "Ikkinchi dorixona", "prefixes": "47.73"})
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "btype_prefix_dup"
    assert (await admin.post(URL, json={"name_uz": "X", "prefixes": "4"})).json()["error"]["code"] == "btype_prefix_bad"
    assert (await admin.post(URL, json={"name_uz": "X", "prefixes": ""})).json()["error"]["code"] == "btype_prefix_required"
    assert (await admin.post(URL, json={"name_uz": "  ", "prefixes": "62"})).json()["error"]["code"] == "btype_name_required"
    r = await admin.post(URL, json={"name_uz": "IT kompaniyalar", "name_ru": "IT", "prefixes": "62, 63"})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert items[-2]["name_uz"] == "IT kompaniyalar" and items[-2]["count"] == 1 and items[-1]["is_other"] and items[-1]["count"] == 2

    it = items[-2]
    r = await admin.put(f"{URL}/{it['id']}", json={"name_uz": "IT", "prefixes": "62", "visible": False})
    x = next(i for i in r.json()["items"] if i["id"] == it["id"])
    assert (x["name_uz"], x["prefixes"], x["visible"]) == ("IT", ["62"], False)
    other = r.json()["items"][-1]
    r = await admin.put(f"{URL}/{other['id']}", json={"name_uz": "Boshqa", "prefixes": "99"})
    assert next(i for i in r.json()["items"] if i["is_other"])["prefixes"] == []  # «Boshqalar»da prefiks e'tiborsiz
    assert (await admin.delete(f"{URL}/{other['id']}")).json()["error"]["code"] == "btype_other_fixed"

    ids = [i["id"] for i in r.json()["items"]]
    assert (await admin.put(f"{URL}/order", json={"ids": ids[1:]})).json()["error"]["code"] == "btype_order_bad"
    r = await admin.put(f"{URL}/order", json={"ids": ids[::-1]})
    assert [i["id"] for i in r.json()["items"]] == ids[::-1]

    r = await admin.delete(f"{URL}/{it['id']}")
    assert it["id"] not in [i["id"] for i in r.json()["items"]]
    r = await admin.post(f"{URL}/reset")
    assert [i["name_uz"] for i in r.json()["items"]] == [x[0] for x in DEFAULTS] + ["Boshqalar"]
