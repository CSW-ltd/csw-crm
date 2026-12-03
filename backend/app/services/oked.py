"""OKED (ОКЭД, 2-tahrir — NACE Rev.2 asosida, ochiq klassifikator): 2 xonali bo'lim → seksiya (A–U) va 9 iqtisodiy soha.

9 soha — statistika reestridagi «IQTISODIY» / «соха» ustuni: 1 qishloq, o'rmon va baliq xo'jaligi; 2 sanoat; 3 qurilish; 4 savdo;
5 tashish va saqlash; 6 yashash va ovqatlanish; 7 axborot va aloqa; 8 sog'liqni saqlash va ijtimoiy xizmatlar; 9 boshqa.
Nomlar tarjimasi — frontend i18n (`oked_s_<harf>`, `sector_<n>`).
"""
import re

SECTIONS: tuple[tuple[str, int, int], ...] = (
    ("A", 1, 3), ("B", 5, 9), ("C", 10, 33), ("D", 35, 35), ("E", 36, 39), ("F", 41, 43), ("G", 45, 47), ("H", 49, 53),
    ("I", 55, 56), ("J", 58, 63), ("K", 64, 66), ("L", 68, 68), ("M", 69, 75), ("N", 77, 82), ("O", 84, 84), ("P", 85, 85),
    ("Q", 86, 88), ("R", 90, 93), ("S", 94, 96), ("T", 97, 98), ("U", 99, 99),
)
SECTOR_OF_SECTION = {"A": 1, "B": 2, "C": 2, "D": 2, "E": 2, "F": 3, "G": 4, "H": 5, "I": 6, "J": 7, "Q": 8}
SECTORS = tuple(range(1, 10))
# Soha matni raqamsiz bo'lsa (masalan «savdo», «Савдо») — kalit so'z bo'yicha
_SECTOR_WORDS = ((1, ("qishloq", "қишлоқ", "кишлок", "сельск")), (2, ("sanoat", "саноат", "промышл")), (3, ("qurilish", "қурилиш", "курилиш", "строит")),
                 (4, ("savdo", "савдо", "торгов")), (5, ("tashish", "ташиш", "транспорт")), (6, ("yashash", "яшаш", "прожив")),
                 (7, ("axborot", "ахборот", "информ")), (8, ("sog'liq", "sogʻliq", "соғлиқ", "соглик", "здрав")), (9, ("boshqa", "бошқа", "башка", "проч")))
_LEAD = re.compile(r"^\s*([1-9])\s*[.\-)\s]\s*\D")


def section(oked: str | None) -> str | None:
    if not oked or len(oked) < 2 or not oked[:2].isdigit():
        return None
    n = int(oked[:2])
    return next((s for s, lo, hi in SECTIONS if lo <= n <= hi), None)


def sector_of_oked(oked: str | None) -> int | None:
    s = section(oked)
    return None if s is None else SECTOR_OF_SECTION.get(s, 9)


def sector_of_text(v) -> int | None:
    """«4 Савдо», «4.Savdo», «4-Savdo», «savdo» → 4."""
    if v is None:
        return None
    t = str(v).strip()
    if not t:
        return None
    m = _LEAD.match(t)
    if m:
        return int(m.group(1))
    low = t.lower()
    return next((n for n, words in _SECTOR_WORDS if any(w in low for w in words)), None)


def looks_like_sector(v) -> bool:
    return v is not None and bool(_LEAD.match(str(v)))
