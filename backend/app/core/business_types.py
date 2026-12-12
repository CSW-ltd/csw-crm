"""Korxona turlari — standart ro'yxat (qaror 2026-12-12) va OKED prefiksi yozuvini o'qish.

DEFAULTS — 0056 migratsiyasi va «Standart ro'yxatni tiklash» manbasi. Kodlar — O'zbekiston OKED (NACE rev.2 asosida);
admin › Sozlamalar › «Korxona turlari»da tekshirib, kerak bo'lsa o'zgartiriladi.
Prefiks yozuvi: «47.73», «4773», «47» yoki oraliq «10-33» / «10–33» (bir xil uzunlikdagi kodlar); vergul / bo'sh joy bilan ajratiladi.
"""
import re

# (uz, ru, en, prefikslar)
DEFAULTS: list[tuple[str, str, str, str]] = [
    ("Bozorlar", "Рынки", "Markets", "47.81, 47.82, 47.89"),
    ("Dorixonalar", "Аптеки", "Pharmacies", "47.73"),
    ("Maktablar", "Школы", "Schools", "85.20, 85.31"),
    ("Bog'chalar (MTT)", "Детские сады", "Kindergartens", "85.10"),
    ("Davlat tashkilotlari", "Госорганизации", "Government bodies", "84"),
    ("Supermarketlar", "Супермаркеты", "Supermarkets", "47.11"),
    ("Savdo do'konlari", "Магазины", "Shops", "47"),
    ("Ulgurji savdo", "Оптовая торговля", "Wholesale", "46"),
    ("Restoranlar", "Рестораны", "Restaurants", "56.10"),
    ("Kafelar", "Кафе", "Cafes", "56.30"),
    ("Oshxonalar", "Столовые", "Canteens", "56.21, 56.29"),
    ("Mehmonxonalar", "Гостиницы", "Hotels", "55"),
    ("Kasalxona va poliklinikalar", "Больницы и поликлиники", "Hospitals and clinics", "86"),
    ("Avtoservis va yoqilg'i", "Автосервис и АЗС", "Car service and fuel", "45, 47.30"),
    ("Ishlab chiqarish", "Производство", "Manufacturing", "10-33"),
    ("Qurilish", "Строительство", "Construction", "41, 42, 43"),
    ("Transport va omborlar", "Транспорт и склады", "Transport and storage", "49-53"),
    ("Maishiy xizmatlar", "Бытовые услуги", "Personal services", "95, 96"),
    ("Banklar va moliya", "Банки и финансы", "Banks and finance", "64-66"),
]
OTHER = ("Boshqalar", "Прочие", "Other")

_TOKEN = re.compile(r"^(\d[\d.]*)(?:-(\d[\d.]*))?$")


def parse_prefixes(spec: str) -> list[str]:
    """«47.73, 10-33» → ["4773", "10", "11", …, "33"]. Noto'g'ri yozuv — ValueError (xato kodi `btype_prefix_bad`)."""
    out: list[str] = []
    for raw in re.split(r"[,;\s]+", re.sub(r"\s*[-–]\s*", "-", spec.strip())):
        tok = raw.strip()
        if not tok:
            continue
        m = _TOKEN.match(tok)
        if not m:
            raise ValueError(tok)
        a = m.group(1).replace(".", "")
        b = (m.group(2) or "").replace(".", "")
        if not 2 <= len(a) <= 5 or (b and (len(b) != len(a) or int(b) < int(a))):
            raise ValueError(tok)
        rng = [str(i).zfill(len(a)) for i in range(int(a), int(b) + 1)] if b else [a]
        out += [x for x in rng if x not in out]
    return out


def fmt_prefix(p: str) -> str:
    """«4773» → «47.73», «47730» → «47.73.0» (ko'rsatish uchun)."""
    return ".".join(x for x in (p[:2], p[2:4], p[4:]) if x)
