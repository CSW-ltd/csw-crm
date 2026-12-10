"""Mahalla nomi va davlat raqami kalitlari — Windows agentdagi (mfy_qamrov.py) qoidalar bilan aynan bir xil.
O'zgartirilsa agent bilan solishtiruv (qamrov natijasi tayoqcha darajasida) qayta tekshiriladi."""
import re

# Kirill/lotin bir xil ko'rinadigan harflar va o'zbek harflari → oddiy kirill (mahalla nomi uchun)
UZ = str.maketrans({"Ў": "У", "Қ": "К", "Ғ": "Г", "Ҳ": "Х", "Ё": "Е", "Ъ": "", "Ь": "",
                    "O": "О", "A": "А", "E": "Е", "K": "К", "M": "М", "H": "Н", "P": "Р",
                    "C": "С", "T": "Т", "X": "Х", "Y": "У", "B": "В"})

# Davlat raqamidagi harflar: kirill/lotin, ko'rinishi va o'qilishi bo'yicha bir sinfga
PLATE_CLS: dict[str, str] = {}
for _grp, _tok in (("AА", "A"), ("BVВБ", "B"), ("CSСЦ", "C"), ("EЕЭ", "E"), ("HNН", "N"), ("KКҚ", "K"),
                   ("MМ", "M"), ("OОЎ", "O"), ("PRРП", "P"), ("TТ", "T"), ("XХҲ", "X"), ("YUУЙ", "Y"),
                   ("JЖ", "J"), ("GГҒ", "G"), ("DД", "D"), ("LЛ", "L"), ("ZЗ", "Z"), ("FФ", "F"), ("IИ", "I"),
                   ("QҚ", "K"), ("WШ", "W")):
    for _ch in _grp:
        PLATE_CLS.setdefault(_ch, _tok)

NOT_MFY = ("НАРЯ", "ТУНГИ", "ЮРИДИК", "ЗАХИРА", "РЕМОНТ", "ТАМИР", "ШАРТНОМА", "ХИЗМАТ")


def plate_key(s) -> str:
    """«01 001 ААА», «HOWO 01 001 AAA», «002 ЖББ» / «002 JBB» → bir xil kalit (qavs ichidagi izohlar tashlanadi)."""
    s = re.sub(r"\(.*?(\)|$)", " ", str(s or "")).upper()
    return "".join(c if c.isdigit() else PLATE_CLS.get(c, "") for c in s)


_L2C = [("O'", "Ў"), ("G'", "Ғ"), ("SH", "Ш"), ("CH", "Ч"), ("YO", "Ё"), ("YU", "Ю"), ("YA", "Я"), ("YE", "Е"),
        ("MFY", "МФЙ"), ("A", "А"), ("B", "Б"), ("D", "Д"), ("E", "Е"), ("F", "Ф"), ("G", "Г"), ("H", "Ҳ"),
        ("I", "И"), ("J", "Ж"), ("K", "К"), ("L", "Л"), ("M", "М"), ("N", "Н"), ("O", "О"), ("P", "П"), ("Q", "Қ"),
        ("R", "Р"), ("S", "С"), ("T", "Т"), ("U", "У"), ("V", "В"), ("X", "Х"), ("Y", "Й"), ("Z", "З"), ("C", "С"),
        ("W", "В")]


def lat2cyr(s) -> str:
    """O'zbek lotin → kirill («Xamkorlik MFY» → «ХАМКОРЛИК МФЙ», «Eski» → «ЭСКИ»). Faqat lotin harflar ko'p bo'lsa (agent f1eb43c)."""
    s = str(s or "")
    if len(re.findall(r"[A-Za-z]", s)) <= len(re.findall(r"[А-Яа-яЁёЎўҚқҒғҲҳ]", s)):
        return s
    s = re.sub(r"[ʻʼ‘’`´]", "'", s.upper())
    s = re.sub(r"(?<![A-Z'])E", "Э", s)  # so'z boshidagi E — Э
    out, i = [], 0
    while i < len(s):
        for a, b in _L2C:
            if s.startswith(a, i) and (a != "MFY" or not re.match(r"[A-Z]", s[i + 3:i + 4] or " ")):
                out.append(b)
                i += len(a)
                break
        else:
            out.append(s[i])
            i += 1
    return "".join(out).replace("'", "Ъ")


def mfy_key(s) -> str:
    """«(1)Тест МФЙ✅», «ТЕСТ МФЙ», «Тест», «Test MFY» → «ТЕСТ». Mahalla raqami nomning qismi: «Тест-2» ≠ «Тест-1»."""
    s = re.sub(r"\(.*?(\)|$)", " ", lat2cyr(s)).upper().translate(UZ)  # yopilmagan qavs ham
    m0 = re.search(r"\s(\d{1,2})\s*(?:МФЙ|МФУ|MFY)\b", s) or re.search(r"[А-Я]\s+(\d)\s*$", s)
    s = re.sub(r"\bМФЙ\b|\bМФУ\b|\bMFY\b", " ", s)
    # «Тест-2», «Тест маҳалла-1», «Тест №2», «2-Тест» — raqam mahalla nomining qismi.
    # («Тест МФЙ (134) 473» dagi soni/qavsdagi raqamlar hisobga olinmaydi.)
    m = re.search(r"[-–—№]\s*(\d{1,2})(?!\d)", s) or re.match(r"\s*(\d{1,2})\s*[-–—]", s) or m0
    return re.sub(r"[^А-Я]", "", s) + (str(int(m.group(1))) if m else "")


def prefix_key(s) -> str:
    """Maxsus topshiriq prefiksi (sozlamada, «Наряд» / «NARYA») → mfy_key bilan solishtiriladigan ko'rinish («НАРЯД»)."""
    return re.sub(r"[^А-Я]", "", lat2cyr(s).upper().translate(UZ))


def is_mfy_name(s, prefixes: tuple[str, ...] | None = None) -> bool:
    """«Наряд», «Тунги навбатчи», «Юридик», «Захира», «Таъмир» — mahalla emas (prefikslar — sozlamadan, standart NOT_MFY)."""
    k = mfy_key(s)
    return bool(k) and not k.startswith(prefixes or NOT_MFY)


def _parts(text) -> list[str]:
    txt = re.sub(r"(МФЙ|мфй|Мфй|MFY)", r"\1\n", str(text or ""))
    return [s.strip() for s in re.split(r"[\n;,+/]| ва |\s{3,}", txt) if s.strip()]


def special_task(texts, prefixes: tuple[str, ...] | None = None) -> str | None:
    """«Йўналиш»dagi maxsus ish («Наряд», «Нарят», «Тунги навбатчи», «Захира»...) — birinchisi, asl yozuvida (≤40)."""
    for t in texts:
        for s in _parts(t):
            k = mfy_key(s)
            if k and k.startswith(prefixes or NOT_MFY):
                return re.sub(r"\s+", " ", s)[:40]
    return None


def _match_unit(units: dict[int, str], plate: str, warn: list | None = None) -> int | None:
    k = plate_key(plate)
    if not k:
        return None
    hits = [uid for uid, nm in units.items() if k in plate_key(nm)]
    if len(hits) == 1:
        return hits[0]
    exact = [uid for uid in hits if plate_key(units[uid]).endswith(k)]
    if len(exact) == 1:
        return exact[0]
    # harflar xato yozilgan bo'lsa («003 ААА» o'rniga «003 JBA») — raqamlar bo'yicha, faqat yagona bo'lsa
    digits = "".join(re.findall(r"\d+", re.sub(r"\(.*?(\)|$)", " ", str(plate))))
    if len(digits) >= 3 and not hits:
        dh = [uid for uid, nm in units.items() if "".join(re.findall(r"\d+", re.sub(r"\(.*?(\)|$)", " ", nm))) == digits]
        if len(dh) == 1:
            if warn is not None:
                warn.append(f"«{str(plate).strip()}» harflari mos emas — raqam bo'yicha «{units[dh[0]]}» deb olindi")
            return dh[0]
    return None


def match_unit(units: dict[int, str], plate: str, warn: list | None = None) -> int | None:
    """CRM davlat raqami → GPS obyekti (unit id). Topilmasa yoki bir nechta bo'lsa — None (agent match_unit aynan).
    warn — raqamlar bo'yicha (harflari mos emas) olinganida ogohlantirish matni qo'shiladi."""
    uid = _match_unit(units, plate, warn)
    if uid is None:
        # «01 004 AAA» — boshida hudud kodi bo'lsa, usiz ham qidiriladi
        m = re.match(r"^\s*\d{2}\s*[/ ]\s*(\d{3}.*)$", str(plate or ""))
        if m:
            uid = _match_unit(units, m.group(1), warn)
    return uid


def split_mfy_names(text, prefixes: tuple[str, ...] | None = None) -> list[str]:
    """ТЕХ СВОДКА «Йўналиш» katagi / jadval izohi → mahalla nomlari (agentdagidek: har «МФЙ»dan keyin, «,», «;», «+», «/», « ва »).
    «Наряд», «Юридик», «Захира» kabi so'zlar (maxsus topshiriq prefikslari) tashlab ketiladi."""
    return [s for s in _parts(text) if is_mfy_name(s, prefixes)]


def resolve_mfy(keys, name) -> str | None:
    """Nom → `keys` ichidagi mahalla kaliti (mfy_key). Avval aniq, keyin o'xshashlik (≥0.8, ikkinchisidan ≥0.05 farq) —
    agentdagi resolve_mfy bilan bir xil. Raqamli mahallalar («Сарой-1» / «Сарой-2») hech qachon bir-biriga moslanmaydi;
    raqam faqat bir tomonda bo'lsa — shu nomli mahalla yagona bo'lsagina. Topilmasa yoki noaniq — None."""
    import difflib
    k = mfy_key(name)
    if not k:
        return None
    if k in keys:
        return k
    soft = lambda x: re.sub(r"[ОУ]", "У", re.sub(r"[ИЕЫ]", "И", x))  # noqa: E731
    num = lambda x: re.sub(r"\D", "", x)  # noqa: E731
    letters = lambda x: re.sub(r"\d", "", x)  # noqa: E731
    same = [c for c in keys if letters(c) == letters(k)]
    if len(same) == 1 and (not num(k) or not num(same[0])):
        return same[0]
    if len(same) > 1:
        return None
    best, best_r, second = None, 0.0, 0.0
    for cand in keys:
        if num(cand) != num(k):
            continue
        r = max(difflib.SequenceMatcher(None, k, cand).ratio(), difflib.SequenceMatcher(None, soft(k), soft(cand)).ratio())
        if r > best_r:
            best, best_r, second = cand, r, best_r
        elif r > second:
            second = r
    return best if (best and best_r >= 0.8 and best_r - second >= 0.05) else None


def match_plate(vehicles: dict[int, str], text, warn: list | None = None, gps_names: dict[int, str] | None = None) -> int | None:
    """ТЕХ СВОДКА «Техника» katagi → CRM mashinasi. Katakda model ham bo'lishi mumkin («ISUZU 60 101 AB»):
    avval odatiy moslash (agent match_unit), keyin CRM raqami katak ichida yagona uchrasa, keyin SmartGPS'dagi to'liq nom
    («HOWO 75 123 TAA») bo'yicha; oxiri — GPS'siz ro'yxatdagidek kalit oxiri (hudud kodisiz / kodli yozuv)."""
    w: list = []
    vid = match_unit(vehicles, text, w)
    if vid is not None:
        if warn is not None:
            warn += w
        return vid
    k = plate_key(text)
    hits = [i for i, p in vehicles.items() if plate_key(p) and plate_key(p) in k]
    if len(hits) == 1:
        return hits[0]
    if gps_names:
        vid = match_unit({i: n for i, n in gps_names.items() if n}, text, warn)
        if vid is not None:
            return vid
    if len(k) >= 5:
        ends = [i for i, p in vehicles.items() if plate_key(p) and (plate_key(p).endswith(k) or k.endswith(plate_key(p)))]
        if len(ends) == 1:
            return ends[0]
    return None


_LAT = str.maketrans({"а": "a", "б": "b", "в": "v", "г": "g", "ғ": "g", "д": "d", "е": "e", "ё": "e", "ж": "j", "з": "z", "и": "i",
                      "й": "y", "к": "k", "қ": "q", "л": "l", "м": "m", "н": "n", "о": "o", "ў": "o", "п": "p", "р": "r", "с": "s",
                      "т": "t", "у": "u", "ф": "f", "х": "x", "ҳ": "h", "ц": "s", "ч": "c", "ш": "s", "щ": "s", "ъ": "", "ь": "",
                      "ы": "i", "э": "e", "ю": "yu", "я": "ya"})


def person_key(s) -> str:
    """Ism-familiya (kirill yoki lotin) → solishtirish kaliti: lotin harflari, so'zlar alifbo tartibida."""
    t = str(s or "").lower().translate(_LAT)
    t = t.replace("sh", "s").replace("ch", "c").replace("o'", "o").replace("g'", "g").replace("ʻ", "").replace("'", "")
    return " ".join(sorted(w for w in re.split(r"[^a-z]+", t) if len(w) > 1))


def match_person(people: dict[int, str], name) -> int | None:
    """ТЕХ СВОДКА «Ҳайдовчи» → CRM haydovchisi: aniq kalit yoki o'xshashlik ≥0.85 (yagona)."""
    import difflib
    k = person_key(name)
    if not k:
        return None
    keys = {i: person_key(n) for i, n in people.items()}
    exact = [i for i, v in keys.items() if v == k]
    if len(exact) == 1:
        return exact[0]
    scored = sorted(((difflib.SequenceMatcher(None, k, v).ratio(), i) for i, v in keys.items() if v), reverse=True)
    if scored and scored[0][0] >= 0.85 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.05):
        return scored[0][1]
    return None
