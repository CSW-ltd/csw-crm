"""Korxonalar reestri importi (S1c): statistika / soliq reestri Excel'lari → registry_entities.

Fayl va varaq nomlari har xil bo'ladi: tuman faylidan aniqlanmaydi — admin har varaqqa tumanni tanlaydi (taklif — varaq/fayl nomidan).
Ustunlar sarlavha nomidan topiladi (sarlavha birinchi 10 qatorning birida); topilmasa admin qo'lda moslaydi (`mapping`).
Ikki qadam: preview (sonlar; nom va STIR qaytarilmaydi — faqat tanilmagan varaqning birinchi 10 qatori, qo'lda moslash uchun) → import (varaq → tuman, rejim merge | replace).
Tugatilgan (LIK_DATA) — yozilmaydi; faoliyatsiz (BEZD_DATA) — status idle. merge: yangi STIR qo'shiladi, mavjudining bo'sh
maydonlari to'ldiriladi, faylda tugatilgan deb kelgan STIR o'chiriladi; replace: tuman reestri fayldagi bilan almashtiriladi.
"""
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.db.base import utcnow
from app.models import District, RegistryBatch, RegistryEntity, User
from app.services import oked as ok
from app.services.registry_sync import CONTRACT, REGISTRY
from app.services.table_readers import read_tables

HEADER_SCAN = 10
SAMPLE = 300
CHUNK = 1000

FIELDS = ("stir", "name", "oked", "sector", "okpo", "opf", "soato", "address", "street", "phone", "email", "director", "employees",
          "reg_date", "idle_date", "liq_date")
ALIASES: dict[str, set[str]] = {
    "stir": {"inn", "инн", "stir", "стир", "inn/stir"},
    "name": {"name", "название", "наименование", "nomi", "korxona nomi", "корхона номи", "korxona", "tashkilot nomi"},
    "oked": {"oked", "окэд", "оквэд", "oked kodi", "окэд коди"},
    "sector": {"iqtisodiy", "соха", "soha", "iqtisodiy soha", "иқтисодий соҳа", "отрасль"},
    "okpo": {"okpo", "окпо"},
    "opf": {"opf", "опф"},
    "soato": {"soato", "соато", "soato 1", "soato 2", "soato-7"},
    "address": {"adres", "адрес", "manzil", "манзил", "юридический адрес"},
    "street": {"street", "улица", "ko'cha"},
    "phone": {"phone", "телефон", "рабочий телефон", "домашний телефон", "telefon"},
    "email": {"e_mail", "email", "e-mail", "эл. почта", "электронная почта"},
    "director": {"директор", "director", "rahbar", "раҳбар", "руководитель"},
    "employees": {"chisl", "ишчилар сони", "xodimlar soni", "численность", "ishchilar soni"},
    "reg_date": {"reg_data", "дата регистрации", "ro'yxatga olingan sana"},
    "idle_date": {"bezd_data"},
    "liq_date": {"lik_data", "дата ликвидации"},
}
MULTI = {"phone"}  # bir nechta ustun — qiymatlar birlashtiriladi; qolganlarida birinchi bo'sh bo'lmagani
_ALIAS = {a: f for f, names in ALIASES.items() for a in names}
_LEN = {"name": 500, "address": 500, "phone": 100, "email": 150, "director": 200, "okpo": 10, "opf": 10, "soato": 12}
_CYR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяўқғҳ",
                ["a", "b", "v", "g", "d", "e", "yo", "j", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f", "x", "ts",
                 "ch", "sh", "sh", "", "i", "", "e", "yu", "ya", "o'", "q", "g'", "h"]))


def norm(h) -> str:
    return re.sub(r"\s+", " ", str(h or "").strip().lower())


def latin(s: str) -> str:
    return "".join(_CYR.get(c, c) for c in s.lower())


def _key(s: str) -> str:
    return re.sub(r"[^a-z]", "", latin(s).replace("'", "").replace("ʻ", ""))


# ---------- qiymatlar ----------
def _digits(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\D", "", str(v))


def _text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    t = re.sub(r"\s+", " ", str(v)).strip()
    return t or None


def _date(v) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v).strip()
    for rx, order in ((r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})", "dmy"), (r"^(\d{4})-(\d{1,2})-(\d{1,2})", "ymd")):
        m = re.match(rx, t)
        if m:
            a, b, c = (int(x) for x in m.groups())
            try:
                return date(c, b, a) if order == "dmy" else date(a, b, c)
            except ValueError:
                return None
    return None


def _oked(v) -> str | None:
    """5 xonali kod: 47190, «47.19.0», «47190 — Savdo…»; son bo'lib kelsa boshidagi nol tiklanadi (1110 → 01110)."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        d = _digits(v)
        return d.zfill(5) if 4 <= len(d) <= 5 else None
    t = str(v).strip()
    m = re.match(r"^(\d{2})\.?(\d{2})\.?(\d)(?!\d)", t)
    if m:
        return "".join(m.groups())
    m = re.match(r"^(\d{4})(?!\d)", t)
    return m.group(1).zfill(5) if m else None


# ---------- varaq tuzilishi ----------
@dataclass
class Layout:
    header_row: int                                        # 0 dan
    headers: list[str]
    cols: dict[str, list[int]] = field(default_factory=dict)  # maydon → ustun indekslari

    def extra_cols(self) -> list[int]:
        used = {i for v in self.cols.values() for i in v}
        return [i for i, h in enumerate(self.headers) if h and i not in used]


def detect(rows: list[tuple], mapping: dict | None = None) -> Layout | None:
    """Sarlavha qatorini va ustunlarni topadi. mapping: {"header_row": 1-dan, "cols": {maydon: ustun indeksi}} — qo'lda."""
    if mapping and mapping.get("cols"):
        hr = int(mapping.get("header_row") or 1) - 1
        heads = [_text(c) or "" for c in (rows[hr] if hr < len(rows) else ())]
        cols = {f: [int(i)] for f, i in mapping["cols"].items() if f in FIELDS and i is not None and int(i) >= 0}
        return Layout(hr, heads, cols) if "stir" in cols else None
    for hr, r in enumerate(rows[:HEADER_SCAN]):
        heads = [_text(c) or "" for c in r]
        cols: dict[str, list[int]] = {}
        for i, h in enumerate(heads):
            f = _ALIAS.get(norm(h))
            if f:
                cols.setdefault(f, []).append(i)
        if "stir" not in cols:
            continue
        lay = Layout(hr, heads, cols)
        data = [x for x in rows[hr + 1: hr + 1 + SAMPLE] if any(c not in (None, "") for c in x)]
        if "sector" not in cols:  # «OKED 1» / «OKED 2» kabi ustunda «4-Savdo» matni
            for i in lay.extra_cols():
                vals = [x[i] for x in data if i < len(x) and x[i] not in (None, "")]
                if vals and sum(ok.looks_like_sector(v) for v in vals) >= 0.8 * len(vals):
                    cols["sector"] = [i]
                    break
        if "oked" not in cols:  # «47190 - …» matnli ustun
            for i in lay.extra_cols():
                vals = [x[i] for x in data if i < len(x) and x[i] not in (None, "")]
                if vals and sum(isinstance(v, str) and bool(re.match(r"^\s*\d{2}\.?\d{2}\.?\d\D", v)) for v in vals) >= 0.8 * len(vals):
                    cols["oked"] = [i]
                    break
        return lay
    return None


def _get(r: tuple, idx: list[int]):
    for i in idx:
        if i < len(r) and r[i] not in (None, ""):
            return r[i]
    return None


def parse_row(lay: Layout, r: tuple) -> dict:
    c = lay.cols
    g = lambda f: _get(r, c.get(f, []))  # noqa: E731
    phones = []
    for i in c.get("phone", []):
        t = _text(r[i]) if i < len(r) else None
        if t and t not in phones:
            phones.append(t)
    oked_code = _oked(g("oked"))
    sector = ok.sector_of_text(g("sector")) or ok.sector_of_oked(oked_code)
    address = ", ".join(x for x in (_text(g("address")), _text(g("street"))) if x) or None
    emp = _digits(g("employees"))
    extra = {lay.headers[i]: _text(r[i]) for i in lay.extra_cols() if i < len(r) and _text(r[i])}
    row = {"stir": _digits(g("stir")), "name": _text(g("name")) or "", "oked": oked_code, "sector": sector,
           "okpo": _digits(g("okpo")) or None, "opf": _text(g("opf")), "soato": _digits(g("soato")) or None, "address": address,
           "phone": ", ".join(phones) or None, "email": _text(g("email")), "director": _text(g("director")),
           "employees": int(emp) if emp and len(emp) < 8 else None, "reg_date": _date(g("reg_date")), "idle_date": _date(g("idle_date")),
           "liq": g("liq_date") not in (None, ""), "extra": json.dumps(extra, ensure_ascii=False) if extra else None}
    for k, n in _LEN.items():
        if row[k] and len(row[k]) > n:
            row[k] = row[k][:n]
    return row


@dataclass
class Sheet:
    index: int
    title: str
    layout: Layout | None
    rows: list[dict] = field(default_factory=list)  # to'g'ri, takrorsiz, tugatilmagan
    total: int = 0
    errors: int = 0
    duplicates: int = 0
    liquidated: list[str] = field(default_factory=list)  # STIR (merge'da o'chirish uchun)
    error_rows: list[int] = field(default_factory=list)
    head: list[list[str]] = field(default_factory=list)  # tanilmagan varaq: birinchi qatorlar — qo'lda moslash uchun


def parse(file_name: str, content: bytes, mapping: dict | None = None, only: set[int] | None = None) -> list[Sheet]:
    """Sinxron (threadpool'da): har varaq → Sheet. mapping: {varaq indeksi (str): {...}}."""
    _, tables = read_tables(file_name, content)
    out = []
    for idx, t in enumerate(tables):
        if only is not None and idx not in only:
            continue
        rows: list[tuple] = []
        for r in t.rows:
            rows.append(tuple(r))
        lay = detect(rows, (mapping or {}).get(str(idx)))
        sh = Sheet(idx, (t.title or f"#{idx + 1}")[:100], lay)
        if lay is None:
            sh.head = [[(_text(c) or "")[:40] for c in r[:40]] for r in rows[:HEADER_SCAN]]
        if lay:
            seen: set[str] = set()
            for n, r in enumerate(rows[lay.header_row + 1:], start=lay.header_row + 2):
                if not any(c not in (None, "") for c in r):
                    continue
                sh.total += 1
                x = parse_row(lay, r)
                if len(x["stir"]) != 9:
                    sh.errors += 1
                    if len(sh.error_rows) < 20:
                        sh.error_rows.append(n)
                    continue
                if x["stir"] in seen:
                    sh.duplicates += 1
                    continue
                seen.add(x["stir"])
                if x.pop("liq"):
                    sh.liquidated.append(x["stir"])
                    continue
                if not x["name"]:
                    x["name"] = "—"
                x["status"] = "idle" if x["idle_date"] else "active"
                sh.rows.append(x)
        out.append(sh)
    return out


def _suggest(title: str, file_name: str, districts: list[District]) -> int | None:
    """Varaq, so'ng fayl nomidagi birinchi so'z tuman nomining birinchi so'zi bilan mos kelsa (lotin/kirill)."""
    for src in (title, re.sub(r"\.\w+$", "", file_name)):
        words = [_key(w) for w in re.split(r"[\s_\-.]+", src) if _key(w)]
        if not words:
            continue
        hits = [d for d in districts if _key(d.name.split()[0]) == words[0]]
        if len(hits) == 1:
            return hits[0].id
        if len(hits) > 1 and len(words) > 1:  # «Termiz shahri» / «Termiz tumani»
            kind = "shah" if words[1].startswith(("shah", "shax")) else "tum" if words[1].startswith("tum") else None
            sel = [d for d in hits if kind and _key(d.name).find(kind) > 0]
            if len(sel) == 1:
                return sel[0].id
    return None


def summary(sheets: Iterable[Sheet], file_name: str, districts: list[District]) -> dict:
    out = []
    for s in sheets:
        lay = s.layout
        sectors: dict[int, int] = {}
        for x in s.rows:
            if x["sector"]:
                sectors[x["sector"]] = sectors.get(x["sector"], 0) + 1
        out.append({"index": s.index, "title": s.title, "recognized": lay is not None,
                    "header_row": lay.header_row + 1 if lay else None,
                    "columns": [{"index": i, "header": h, "field": next((f for f, v in lay.cols.items() if i in v), None)}
                                for i, h in enumerate(lay.headers) if h] if lay else [],
                    "rows": s.total, "valid": len(s.rows), "errors": s.errors, "error_rows": s.error_rows, "duplicates": s.duplicates,
                    "liquidated": len(s.liquidated), "idle": sum(x["status"] == "idle" for x in s.rows),
                    "with_oked": sum(bool(x["oked"]) for x in s.rows), "with_sector": sum(bool(x["sector"]) for x in s.rows),
                    "sectors": sectors, "suggested_district_id": _suggest(s.title, file_name, districts), "head": s.head,
                    "soato": soato_split(s, districts)})
    return {"file_name": file_name, "sheets": out, "fields": list(FIELDS),
            "district_soato": {d.id: d.soato for d in districts if d.soato}}


# ---------- R4: SOATO bo'yicha tumanga yo'naltirish ----------
def _prefix(x: dict) -> str:
    p = (x.get("soato") or "")[:7]
    return p if len(p) == 7 else ""


def soato_split(sheet: "Sheet", districts: list[District]) -> dict:
    """Varaq qatorlari SOATO boshi bo'yicha: tizimdagi tumanlarga (soni), SOATO'siz va noma'lum tuman (soni)."""
    by = {d.soato: d.id for d in districts if d.soato}
    out: dict[int, int] = {}
    none = unknown = 0
    for x in sheet.rows:
        p = _prefix(x)
        if not p:
            none += 1
        elif p in by:
            out[by[p]] = out.get(by[p], 0) + 1
        else:
            unknown += 1
    return {"by_district": [{"district_id": k, "count": v} for k, v in sorted(out.items(), key=lambda kv: -kv[1])],
            "no_soato": none, "unknown": unknown}


def route(items: list[tuple["Sheet", int, str]], districts: list[District]) -> tuple[list[tuple["Sheet", int, str]], int]:
    """Varaq → tanlangan tuman o'rniga: har qator SOATO'si bo'yicha o'z tumaniga (qaror 2026-12-14 — avtomatik o'tkazish).
    SOATO'siz qator — tanlangan tumanga; SOATO'si tizimdagi hech bir tumanga mos kelmasa — tanlangan tumanning SOATO'si bo'lsa
    yozilmaydi (boshqa tuman), bo'lmasa tanlangan tumanga. O'z tumaniga o'tgan qatorlar — doim merge (o'sha tuman reestri almashtirilmaydi).
    Natija: (tuman bo'yicha varaqlar, yozilmagan qatorlar soni)."""
    by = {d.soato: d.id for d in districts if d.soato}
    own_soato = {d.id: d.soato for d in districts}
    buckets: dict[int, Sheet] = {}
    modes: dict[int, str] = {}
    skipped = 0
    for sh, did, mode in items:
        own = Sheet(sh.index, sh.title, sh.layout, total=sh.total, errors=sh.errors, duplicates=sh.duplicates,
                    liquidated=list(sh.liquidated))
        if did in buckets:  # boshqa varaqdan yo'naltirilganlar oldin kelgan bo'lsa — birlashtiriladi
            own.rows, own.liquidated = buckets[did].rows, own.liquidated + buckets[did].liquidated
        buckets[did], modes[did] = own, mode
        for x in sh.rows:
            p = _prefix(x)
            tgt = by.get(p) if p else did
            if tgt is None:
                if own_soato.get(did):
                    skipped += 1
                    continue
                tgt = did
            if tgt not in buckets:
                buckets[tgt] = Sheet(sh.index, f"{sh.title} (SOATO)"[:100], sh.layout, liquidated=list(sh.liquidated))
                modes[tgt] = "merge"
            buckets[tgt].rows.append(x)
    for b in buckets.values():
        if not b.total:
            b.total = len(b.rows)
    return [(b, d, modes[d]) for d, b in buckets.items()], skipped


async def districts(db: AsyncSession) -> list[District]:
    return list((await db.execute(select(District).where(District.is_active.is_(True)).order_by(District.name))).scalars())


# ---------- yozish ----------
_FILL = ("name", "oked", "sector", "okpo", "opf", "soato", "address", "phone", "email", "director", "employees", "reg_date", "idle_date")


async def apply(db: AsyncSession, actor: User, file_name: str, sheet: Sheet, district_id: int, mode: str) -> RegistryBatch:
    if mode not in ("merge", "replace"):
        raise invalid("bad_mode", "Rejim: merge yoki replace")
    if sheet.layout is None:
        raise invalid("sheet_not_recognized", f"«{sheet.title}» varag'ida STIR ustuni topilmadi — ustunlarni qo'lda moslang")
    b = RegistryBatch(district_id=district_id, file_name=file_name[:255], sheet=sheet.title, mode=mode, rows=sheet.total,
                      liquidated=len(sheet.liquidated), errors=sheet.errors, duplicates=sheet.duplicates, created_by_id=actor.id)
    db.add(b)
    await db.flush()
    now = utcnow()
    rows = (await db.execute(select(RegistryEntity.stir, RegistryEntity.origin).where(RegistryEntity.district_id == district_id))).all()
    existing = {s: o for s, o in rows}
    new_stirs = {x["stir"] for x in sheet.rows}
    if mode == "replace":  # R2: shartnomadan qo'shilganlar (origin=contract) o'chirilmaydi — faylda bo'lsa reestrnikiga aylanadi
        b.removed = len({s for s, o in existing.items() if o != CONTRACT} - new_stirs)
        await db.execute(delete(RegistryEntity).where(RegistryEntity.district_id == district_id, RegistryEntity.origin != CONTRACT))
        kept = {s for s, o in existing.items() if o == CONTRACT}
        fresh = [x for x in sheet.rows if x["stir"] not in kept]
        overlap = [x for x in sheet.rows if x["stir"] in kept]
    else:
        gone = [s for s in sheet.liquidated if s in existing]
        for i in range(0, len(gone), CHUNK):
            await db.execute(delete(RegistryEntity).where(RegistryEntity.district_id == district_id, RegistryEntity.stir.in_(gone[i:i + CHUNK])))
        b.removed = len(gone)
        fresh = [x for x in sheet.rows if x["stir"] not in existing]
        overlap = [x for x in sheet.rows if x["stir"] in existing]
    for i in range(0, len(fresh), CHUNK):
        await db.execute(insert(RegistryEntity), [{**x, "district_id": district_id, "batch_id": b.id, "updated_at": now} for x in fresh[i:i + CHUNK]])
    b.added = len(fresh) if mode == "merge" else len(set(new_stirs) - set(existing))
    upd = 0
    by = {x["stir"]: x for x in overlap}
    keys = list(by)
    for i in range(0, len(keys), CHUNK):
        q = select(RegistryEntity).where(RegistryEntity.district_id == district_id, RegistryEntity.stir.in_(keys[i:i + CHUNK]))
        for e in (await db.execute(q)).scalars():
            x, changed = by[e.stir], False
            if e.origin == CONTRACT:  # reestrda keldi — reestr ma'lumoti ustun
                for f in _FILL:
                    if x[f] not in (None, ""):
                        setattr(e, f, x[f])
                e.origin, e.status, changed = REGISTRY, x["status"], True
            for f in _FILL:
                if getattr(e, f) in (None, "", "—") and x[f] not in (None, ""):
                    setattr(e, f, x[f])
                    changed = True
            if x["extra"]:
                old = json.loads(e.extra) if e.extra else {}
                merged = {**json.loads(x["extra"]), **old}
                if merged != old:
                    e.extra, changed = json.dumps(merged, ensure_ascii=False), True
            if changed:
                e.batch_id, upd = b.id, upd + 1
    b.updated = upd if mode == "merge" else len(new_stirs & set(existing))
    return b


async def overview(db: AsyncSession) -> dict:
    ds = await districts(db)
    cnt = {(d, s): n for d, s, n in (await db.execute(select(RegistryEntity.district_id, RegistryEntity.status, func.count())
                                                       .group_by(RegistryEntity.district_id, RegistryEntity.status))).all()}
    oked_n = dict((await db.execute(select(RegistryEntity.district_id, func.count()).where(RegistryEntity.oked.is_not(None))
                                    .group_by(RegistryEntity.district_id))).all())
    from_ct = dict((await db.execute(select(RegistryEntity.district_id, func.count()).where(RegistryEntity.origin == CONTRACT)
                                     .group_by(RegistryEntity.district_id))).all())
    last: dict[int, RegistryBatch] = {}
    for b in (await db.execute(select(RegistryBatch).where(RegistryBatch.deleted_at.is_(None)).order_by(RegistryBatch.id))).scalars():
        last[b.district_id] = b
    users = {u.id: u.full_name for u in (await db.execute(select(User).where(User.id.in_({b.created_by_id for b in last.values()} or {-1})))).scalars()}
    foreign = await foreign_counts(db)
    return {"districts": [{"district_id": d.id, "name": d.name, "soato": d.soato, "foreign": foreign.get(d.id, 0),
                           "active": cnt.get((d.id, "active"), 0), "idle": cnt.get((d.id, "idle"), 0),
                           "with_oked": oked_n.get(d.id, 0), "from_contracts": from_ct.get(d.id, 0),
                           "last": ({"at": last[d.id].created_at.isoformat(), "by": users.get(last[d.id].created_by_id), "file_name": last[d.id].file_name,
                                     "mode": last[d.id].mode} if d.id in last else None)} for d in ds]}


async def delete_batch(db: AsyncSession, actor: User, batch_id: int) -> RegistryBatch:
    """R4: yuklamani o'chirish — shu yuklama yozgan (yoki oxirgi marta yangilagan) reestr qatorlari bazadan olib tashlanadi;
    shartnomadan kelgan yozuvlar (`contract`) shu tuman uchun qayta tiklanadi. Yuklama tarixda «o'chirilgan» bo'lib qoladi."""
    from app.core.errors import conflict, not_found
    from app.services import situation
    from app.services.registry_sync import backfill
    b = await db.get(RegistryBatch, batch_id)
    if not b:
        raise not_found("batch")
    if b.deleted_at:
        raise conflict("batch_deleted", "Yuklama allaqachon o'chirilgan")
    res = await db.execute(delete(RegistryEntity).where(RegistryEntity.batch_id == b.id, RegistryEntity.origin == REGISTRY))
    b.deleted_at, b.deleted_by_id, b.deleted_rows = utcnow(), actor.id, res.rowcount or 0
    conn = await db.connection()
    await conn.run_sync(lambda c: backfill(c, b.district_id))
    d = await db.get(District, b.district_id)
    situation.activity(db, "act_registry_batch_deleted", f"Reestr yuklamasi o'chirildi: {d.name if d else b.district_id} — {b.file_name} "
                       f"«{b.sheet}», {b.deleted_rows} qator", params={"district": d.name if d else "", "file": b.file_name,
                                                                       "rows": b.deleted_rows}, district_id=b.district_id, actor_id=actor.id)
    await db.commit()
    return b


async def foreign_counts(db: AsyncSession) -> dict[int, int]:
    """Tumanda o'z SOATO'siga mos kelmaydigan reestr qatorlari soni (tuman SOATO'si qo'yilgan bo'lsa)."""
    own = {d.id: d.soato for d in await districts(db) if d.soato}
    if not own:
        return {}
    E = RegistryEntity
    q = (select(E.district_id, func.substr(E.soato, 1, 7), func.count()).where(E.origin == REGISTRY, E.soato.is_not(None),
                                                                               E.district_id.in_(own))
         .group_by(E.district_id, func.substr(E.soato, 1, 7)))
    out: dict[int, int] = {}
    for d, p, n in (await db.execute(q)).all():
        if p and len(p) == 7 and p != own[d]:
            out[d] = out.get(d, 0) + n
    return out


async def move_foreign(db: AsyncSession, actor: User, district_id: int) -> dict:
    """R4: tumandagi boshqa tuman SOATO'li reestr qatorlari — o'z tumaniga ko'chiriladi (u yerda shu STIR bo'lsa — bu yerdagisi o'chadi);
    SOATO'si tizimdagi hech bir tumanga mos kelmasa — o'chiriladi."""
    from app.core.errors import not_found
    from app.services import situation
    ds = await districts(db)
    d = next((x for x in ds if x.id == district_id), None)
    if not d:
        raise not_found("district")
    if not d.soato:
        raise invalid("soato_required", "Avval tumanning SOATO kodini kiriting")
    by = {x.soato: x.id for x in ds if x.soato}
    E = RegistryEntity
    rows = (await db.execute(select(E.id, E.stir, func.substr(E.soato, 1, 7)).where(
        E.district_id == d.id, E.origin == REGISTRY, E.soato.is_not(None), func.substr(E.soato, 1, 7) != d.soato))).all()
    moved = dropped = 0
    by_target: dict[int, list[tuple[int, str]]] = {}
    gone: list[int] = []
    for rid, stir, p in rows:
        tgt = by.get(p) if p and len(p) == 7 else None
        if tgt is None:
            if p and len(p) == 7:
                gone.append(rid)
            continue
        by_target.setdefault(tgt, []).append((rid, stir))
    for tgt, items in by_target.items():
        stirs = [s for _, s in items]
        have: dict[str, str] = {}
        for i in range(0, len(stirs), CHUNK):
            have.update(dict((await db.execute(select(E.stir, E.origin).where(E.district_id == tgt, E.stir.in_(stirs[i:i + CHUNK])))).all()))
        dup = [rid for rid, s in items if s in have and have[s] != CONTRACT]
        # u yerda shartnomadan kelgan yozuv bo'lsa — reestr qatori ustun: contract yozuvi o'chadi, reestr qatori ko'chadi
        ct = [s for s in stirs if have.get(s) == CONTRACT]
        for i in range(0, len(ct), CHUNK):
            await db.execute(delete(E).where(E.district_id == tgt, E.stir.in_(ct[i:i + CHUNK]), E.origin == CONTRACT))
        mv = [rid for rid, s in items if not (s in have and have[s] != CONTRACT)]
        gone.extend(dup)
        for i in range(0, len(mv), CHUNK):
            await db.execute(E.__table__.update().where(E.id.in_(mv[i:i + CHUNK])).values(district_id=tgt))
        moved += len(mv)
    for i in range(0, len(gone), CHUNK):
        await db.execute(delete(E).where(E.id.in_(gone[i:i + CHUNK])))
    dropped = len(gone)
    from app.services.registry_sync import backfill
    conn = await db.connection()
    await conn.run_sync(lambda c: backfill(c, d.id))
    situation.activity(db, "act_registry_moved", f"Reestr: {d.name} — boshqa tuman qatorlari: {moved} ko'chirildi, {dropped} o'chirildi",
                       params={"district": d.name, "moved": moved, "dropped": dropped}, district_id=d.id, actor_id=actor.id)
    await db.commit()
    return {"moved": moved, "dropped": dropped}


async def set_soato(db: AsyncSession, actor: User, district_id: int, soato: str | None) -> District:
    from app.core.errors import conflict, not_found
    d = await db.get(District, district_id)
    if not d:
        raise not_found("district")
    if soato and (await db.execute(select(District.id).where(District.soato == soato, District.id != d.id))).first():
        raise conflict("soato_taken", "Bu SOATO kodi boshqa tumanda")
    d.soato = soato or None
    await db.commit()
    return d


async def batches(db: AsyncSession, district_id: int | None = None, limit: int = 100) -> list[dict]:
    q = select(RegistryBatch).order_by(RegistryBatch.id.desc()).limit(limit)
    if district_id:
        q = q.where(RegistryBatch.district_id == district_id)
    rows = list((await db.execute(q)).scalars())
    users = {u.id: u.full_name for u in (await db.execute(select(User).where(User.id.in_({b.created_by_id for b in rows} or {-1})))).scalars()}
    live = dict((await db.execute(select(RegistryEntity.batch_id, func.count()).where(
        RegistryEntity.batch_id.in_([b.id for b in rows] or [-1]), RegistryEntity.origin == REGISTRY).group_by(RegistryEntity.batch_id))).all())
    return [{"id": b.id, "district_id": b.district_id, "file_name": b.file_name, "sheet": b.sheet, "mode": b.mode, "rows": b.rows,
             "added": b.added, "updated": b.updated, "removed": b.removed, "liquidated": b.liquidated, "errors": b.errors,
             "duplicates": b.duplicates, "by": users.get(b.created_by_id), "at": b.created_at.isoformat(),
             "live": live.get(b.id, 0), "deleted_at": b.deleted_at.isoformat() if b.deleted_at else None, "deleted_rows": b.deleted_rows}
            for b in rows]
