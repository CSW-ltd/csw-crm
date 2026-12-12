"""Korxona turlari (qaror 2026-12-12): admin tahrirlaydi, Statistika › Shartnomalar qamrovi shu turlar bo'yicha.

Tasnif: reestrdagi OKED (5 xona) eng uzun mos prefiks bo'yicha turga tushadi; hech biriga mos kelmasa yoki OKED bo'sh — «Boshqalar»
(`is_other`, bitta, o'chirilmaydi, prefiksi yo'q). Bir prefiks ikki turda bo'lmaydi.
"""
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.business_types import DEFAULTS, OTHER, fmt_prefix, parse_prefixes
from app.core.errors import AppError, invalid, not_found
from app.models import BusinessType, RegistryEntity


async def _rows(db: AsyncSession) -> list[BusinessType]:
    return list((await db.execute(select(BusinessType).order_by(BusinessType.sort, BusinessType.id))).scalars())


async def _seed(db: AsyncSession) -> None:
    for i, (uz, ru, en, spec) in enumerate(DEFAULTS):
        db.add(BusinessType(name_uz=uz, name_ru=ru, name_en=en, prefixes=",".join(parse_prefixes(spec)), sort=i))
    db.add(BusinessType(name_uz=OTHER[0], name_ru=OTHER[1], name_en=OTHER[2], prefixes="", sort=len(DEFAULTS), is_other=True))
    await db.flush()


async def load(db: AsyncSession) -> list[BusinessType]:
    """Turlar tartib bo'yicha. Jadval bo'sh bo'lsa (migratsiyasiz baza — testlar) — standart ro'yxat yoziladi."""
    rows = await _rows(db)
    if not rows:
        await _seed(db)
        await db.commit()
        rows = await _rows(db)
    return rows


@dataclass
class Classifier:
    by_prefix: dict[str, int]
    other_id: int

    def __call__(self, oked: str | None) -> int:
        if oked:
            for n in range(min(5, len(oked)), 1, -1):
                t = self.by_prefix.get(oked[:n])
                if t is not None:
                    return t
        return self.other_id


def classifier(rows: list[BusinessType]) -> Classifier:
    other = next(r.id for r in rows if r.is_other)
    return Classifier({p: r.id for r in rows if not r.is_other for p in r.prefixes.split(",") if p}, other)


async def registry_counts(db: AsyncSession, rows: list[BusinessType]) -> tuple[dict[int, int], int]:
    """Reestrdagi faol subyektlar soni har tur bo'yicha va OKED'siz subyektlar soni."""
    q = select(RegistryEntity.oked, func.count()).where(RegistryEntity.status == "active").group_by(RegistryEntity.oked)
    cls = classifier(rows)
    out: dict[int, int] = {r.id: 0 for r in rows}
    no_oked = 0
    for oked, n in (await db.execute(q)).all():
        out[cls(oked)] += n
        if not oked:
            no_oked += n
    return out, no_oked


def out(r: BusinessType, count: int | None = None) -> dict:
    p = [x for x in r.prefixes.split(",") if x]
    return {"id": r.id, "name_uz": r.name_uz, "name_ru": r.name_ru, "name_en": r.name_en, "prefixes": p,
            "prefixes_text": ", ".join(fmt_prefix(x) for x in p), "sort": r.sort, "visible": r.visible, "is_other": r.is_other,
            **({"count": count} if count is not None else {})}


async def overview(db: AsyncSession) -> dict:
    rows = await load(db)
    counts, no_oked = await registry_counts(db, rows)
    return {"items": [out(r, counts[r.id]) for r in rows], "no_oked": no_oked}


def _prefixes(spec: str) -> list[str]:
    try:
        return parse_prefixes(spec)
    except ValueError as e:
        raise invalid("btype_prefix_bad", f"OKED prefiksi noto'g'ri: {e}") from e


def _check_dup(rows: list[BusinessType], prefixes: list[str], own_id: int | None) -> None:
    taken = {p: r for r in rows if r.id != own_id for p in r.prefixes.split(",") if p}
    for p in prefixes:
        if p in taken:
            raise AppError(409, "btype_prefix_dup", f"{fmt_prefix(p)} — «{taken[p].name_uz}» turida bor",
                           {"prefix": fmt_prefix(p), "type": taken[p].name_uz})


def _name(v: str | None) -> str | None:
    v = (v or "").strip()
    return v[:100] or None


async def create(db: AsyncSession, name_uz: str, name_ru: str | None, name_en: str | None, prefixes: str, visible: bool = True) -> dict:
    rows = await load(db)
    uz = _name(name_uz)
    if not uz:
        raise invalid("btype_name_required", "Tur nomi kiritilmagan")
    ps = _prefixes(prefixes)
    if not ps:
        raise invalid("btype_prefix_required", "Kamida bitta OKED prefiksi kiriting")
    _check_dup(rows, ps, None)
    other = next(r for r in rows if r.is_other)
    r = BusinessType(name_uz=uz, name_ru=_name(name_ru), name_en=_name(name_en), prefixes=",".join(ps), sort=other.sort, visible=visible)
    other.sort += 1  # yangi tur «Boshqalar»dan oldin
    db.add(r)
    await db.flush()
    await db.commit()
    return await overview(db)


async def update(db: AsyncSession, type_id: int, name_uz: str, name_ru: str | None, name_en: str | None, prefixes: str | None,
                 visible: bool) -> dict:
    rows = await load(db)
    r = next((x for x in rows if x.id == type_id), None)
    if r is None:
        raise not_found("btype")
    uz = _name(name_uz)
    if not uz:
        raise invalid("btype_name_required", "Tur nomi kiritilmagan")
    r.name_uz, r.name_ru, r.name_en, r.visible = uz, _name(name_ru), _name(name_en), visible
    if not r.is_other and prefixes is not None:
        ps = _prefixes(prefixes)
        if not ps:
            raise invalid("btype_prefix_required", "Kamida bitta OKED prefiksi kiriting")
        _check_dup(rows, ps, r.id)
        r.prefixes = ",".join(ps)
    await db.commit()
    return await overview(db)


async def remove(db: AsyncSession, type_id: int) -> dict:
    rows = await load(db)
    r = next((x for x in rows if x.id == type_id), None)
    if r is None:
        raise not_found("btype")
    if r.is_other:
        raise invalid("btype_other_fixed", "«Boshqalar» o'chirilmaydi")
    await db.delete(r)
    await db.commit()
    return await overview(db)


async def reorder(db: AsyncSession, ids: list[int]) -> dict:
    rows = await load(db)
    if sorted(ids) != sorted(r.id for r in rows):
        raise invalid("btype_order_bad", "Tartib ro'yxati barcha turlarni o'z ichiga olishi kerak")
    pos = {i: n for n, i in enumerate(ids)}
    for r in rows:
        r.sort = pos[r.id]
    await db.commit()
    return await overview(db)


async def reset(db: AsyncSession) -> dict:
    await db.execute(delete(BusinessType))
    await _seed(db)
    await db.commit()
    return await overview(db)
