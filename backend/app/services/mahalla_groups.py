"""GPS xodimining mahalla to'plamlari (PR-E1): tuman ichida nomli guruh («1-marshrut» — 5 ta MFY). Jadvaldagi «+ MFY»
oynasida guruh bitta belgi bilan qo'shiladi. Faqat shu tumanning faol mahallalari."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid, not_found
from app.models import MahallaGroup, MahallaGroupItem, User
from app.services import schedule


def out(g: MahallaGroup, active: dict[int, str] | None = None) -> dict:
    ids = [i for i in g.mahalla_ids if active is None or i in active]
    return {"id": g.id, "name": g.name, "mahalla_ids": ids}


async def list_(db: AsyncSession, district_id: int) -> list[MahallaGroup]:
    q = select(MahallaGroup).where(MahallaGroup.district_id == district_id).order_by(MahallaGroup.name)
    return list((await db.execute(q)).scalars())


async def _check(db: AsyncSession, district_id: int, name: str, mahalla_ids: list[int], skip_id: int | None = None) -> tuple[str, list[int]]:
    name = " ".join((name or "").split())[:100]
    if not name:
        raise invalid("group_name_required", "Guruh nomini kiriting")
    ids = list(dict.fromkeys(mahalla_ids))
    if not ids:
        raise invalid("group_empty", "Guruhga kamida bitta mahalla tanlang")
    names = await schedule.mahalla_map(db, district_id)
    if any(i not in names for i in ids):
        raise invalid("bad_mahalla", "Mahalla shu tumanga tegishli emas yoki faol emas")
    same = (await db.execute(select(MahallaGroup.id).where(MahallaGroup.district_id == district_id,
                                                           MahallaGroup.name == name))).scalar_one_or_none()
    if same is not None and same != skip_id:
        raise conflict("group_exists", "Bu nomli guruh bor")
    return name, ids


async def create(db: AsyncSession, actor: User, district_id: int, name: str, mahalla_ids: list[int]) -> MahallaGroup:
    name, ids = await _check(db, district_id, name, mahalla_ids)
    g = MahallaGroup(district_id=district_id, name=name, created_by_id=actor.id,
                     items=[MahallaGroupItem(mahalla_id=i) for i in ids])
    db.add(g)
    await db.commit()
    return g


async def _get(db: AsyncSession, district_id: int, group_id: int) -> MahallaGroup:
    g = await db.get(MahallaGroup, group_id)
    if not g or g.district_id != district_id:
        raise not_found("group")
    return g


async def update(db: AsyncSession, district_id: int, group_id: int, name: str, mahalla_ids: list[int]) -> MahallaGroup:
    g = await _get(db, district_id, group_id)
    name, ids = await _check(db, district_id, name, mahalla_ids, skip_id=g.id)
    g.name = name
    g.items = [MahallaGroupItem(mahalla_id=i) for i in ids]
    await db.commit()
    return g


async def delete(db: AsyncSession, district_id: int, group_id: int) -> None:
    await db.delete(await _get(db, district_id, group_id))
    await db.commit()
