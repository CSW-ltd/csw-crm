"""Mahalla nomi kaliti — agent (f1eb43c): lotincha yozilgan nomlar kirillcha bilan bir xil kalit beradi (sun'iy nomlar)."""
from app.services.gps.names import is_mfy_name, lat2cyr, mfy_key


def test_lat2cyr():
    assert lat2cyr("Xamkorlik MFY") == "ХАМКОРЛИК МФЙ"
    assert lat2cyr("Eski shahar") == "ЭСКИ ШАҲАР"
    assert lat2cyr("O'rta Qo'rg'on") == "ЎРТА ҚЎРҒОН"
    assert lat2cyr("Тест МФЙ") == "Тест МФЙ"  # kirill — o'zgarmaydi
    assert lat2cyr("Тест MFY") == "Тест MFY"  # kirill ko'p — o'zgarmaydi


def test_mfy_key_latin_equals_cyrillic():
    assert mfy_key("Xamkorlik MFY") == mfy_key("(1)Ҳамкорлик МФЙ✅") == mfy_key("ХАМКОРЛИК")
    assert mfy_key("Navbahor-2 MFY") == mfy_key("Навбаҳор-2 МФЙ") != mfy_key("Navbahor-1 MFY")
    assert mfy_key("Sharq yulduzi") == mfy_key("Шарқ юлдузи")
    assert is_mfy_name("Yangi hayot MFY") and not is_mfy_name("Zaxira")
