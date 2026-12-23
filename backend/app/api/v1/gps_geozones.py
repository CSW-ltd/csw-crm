"""Dispatch «Geozonalar» (G1a, 2026-12-22): geozonalar guruh daraxti (cheksiz ichma-ich, faqat CRM'da), xarita shakllari,
geozona kartasi, qidiruv; guruhlarni yaratish / ko'chirish / o'chirish va tarkibi. SmartGPS'ga hech narsa yozilmaydi."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, current_user, require_roles
from app.models import User
from app.models.enums import Role
from app.services.gps import boundaries as district_boundaries, zone_requests, zone_rules, zone_tree, zone_writes

router = APIRouter(prefix="/gps/geozones", tags=["gps"])
maps = APIRouter(prefix="/maps", tags=["gps"])  # barcha rollar xaritalari uchun
Gps = Depends(require_roles(Role.gps, Role.admin))


def _ids(raw: str | None) -> list[int]:
    out = []
    for x in (raw or "").split(","):
        x = x.strip()
        if x.isdigit():
            out.append(int(x))
    return out[:500]


@maps.get("/boundaries")
async def map_boundaries(districts: str | None = None, user: User = Depends(current_user), db: AsyncSession = DB) -> dict:
    """M: tuman chegaralari ([[lat, lng], …]) — xarita bo'laklari faqat shu ichida yuklanadi; `districts` bo'sh — o'z tumanlari."""
    return await district_boundaries.boundaries(db, user, _ids(districts))


@router.get("/tree")
async def tree(district_id: int | None = None, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_tree.tree(db, user, district_id)


@router.get("/shapes")
async def shapes(folders: str | None = None, ungrouped: str | None = None, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Xarita: tanlangan guruhlar (ichidagilar bilan, vergul bilan id'lar) va tumanlarning «Guruhsiz» geozonalari."""
    return await zone_tree.shapes(db, user, _ids(folders), _ids(ungrouped))


@router.get("/search")
async def search(q: str = Query("", max_length=100), district_id: int | None = None, user: User = Gps, db: AsyncSession = DB) -> list[dict]:
    return await zone_tree.search(db, user, q, district_id)


class FolderIn(BaseModel):
    parent_id: int
    name: str = Field(max_length=200)


class FolderPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    parent_id: int | None = None


class FolderDelete(BaseModel):
    note: str = Field(max_length=500)


class ItemsIn(BaseModel):
    add: list[int] = Field(default_factory=list, max_length=2000)
    remove: list[int] = Field(default_factory=list, max_length=2000)


@router.post("/folders")
async def create_folder(body: FolderIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_tree.create(db, user, body.parent_id, body.name)


@router.patch("/folders/{folder_id}")
async def update_folder(folder_id: int, body: FolderPatch, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_tree.update(db, user, folder_id, body.name, body.parent_id)


@router.post("/folders/{folder_id}/delete")
async def delete_folder(folder_id: int, body: FolderDelete, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Guruhni o'chirish (izoh ≥15): ichidagi guruh va geozonalar ota guruhga o'tadi."""
    return await zone_tree.remove(db, user, folder_id, body.note)


@router.put("/folders/{folder_id}/items")
async def folder_items(folder_id: int, body: ItemsIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_tree.set_items(db, user, folder_id, body.add, body.remove)


class NodeIn(BaseModel):
    geozone_id: int
    parent_id: int


class ShapeIn(BaseModel):
    geozone_id: int | None = None


class PlaceItem(BaseModel):
    zone_id: int
    folder_id: int


class PlaceIn(BaseModel):
    items: list[PlaceItem] = Field(max_length=5000)


@router.post("/nodes")
async def make_node(body: NodeIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """G1b-1: «Papkaga aylantirish» — geozona tugunga aylanadi, ichiga boshqa geozonalar qo'yiladi."""
    return await zone_tree.make_node(db, user, body.geozone_id, body.parent_id)


@router.put("/folders/{folder_id}/shape")
async def folder_shape(folder_id: int, body: ShapeIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Tugunning o'z chizmasi — mavjud geozona (respublika / viloyat / tuman chegarasi …); null — olib tashlash."""
    return await zone_tree.set_shape(db, user, folder_id, body.geozone_id)


@router.get("/placement")
async def placement(district_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    """«Joylashtirish» takliflari: tasniflanmagan geozona → uni o'z ichiga oladigan eng chuqur chizmali tugun."""
    return await zone_tree.placement(db, user, district_id)


@router.post("/placement")
async def place(body: PlaceIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_tree.place(db, user, [(i.zone_id, i.folder_id) for i in body.items])


class RuleItem(BaseModel):
    action: str = Field(max_length=10)
    allow: bool | None = None
    scope: str = Field(default="both", max_length=10)


class RulesIn(BaseModel):
    folder_id: int | None = None
    geozone_id: int | None = None
    user_id: int | None = None
    items: list[RuleItem] = Field(max_length=5)


@router.get("/rules")
async def rules(folder_id: int | None = None, geozone_id: int | None = None, user_id: int | None = None, user: User = Gps,
                db: AsyncSession = DB) -> dict:
    """G1b-2: papka yoki geozona huquqlari (faqat GPS rol rahbari / admin); user_id bo'sh — barcha dispetcherlar."""
    return await zone_rules.get(db, user, folder_id, geozone_id, user_id)


@router.put("/rules")
async def put_rules(body: RulesIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_rules.put(db, user, body.folder_id, body.geozone_id, body.user_id, [(i.action, i.allow, i.scope) for i in body.items])


class NoteIn(BaseModel):
    note: str = Field(max_length=500)


class GrantIn(BaseModel):
    folder_id: int
    user_id: int | None = None


@router.get("/changes")
async def changes(state: str = Query("pending", pattern="^(pending|done)$"), district_id: int | None = None, user: User = Gps,
                  db: AsyncSession = DB) -> dict:
    """G1b-3: geozona so'rovlari — rahbar / adminga hammasi, dispetcherga faqat o'ziniki."""
    return await zone_requests.listing(db, user, state, district_id)


@router.post("/changes")
async def save_change(body: zone_requests.ChangeIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Geozona yaratish / o'zgartirish / o'chirish: rahbar, admin va «Tasdiqsiz» — darhol (applied), qolgani — so'rov (pending)."""
    return await zone_requests.save(db, user, body)


@router.post("/changes/{change_id}/approve")
async def approve_change(change_id: int, body: zone_requests.ApproveIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_requests.approve(db, user, change_id, body)


@router.post("/changes/{change_id}/reject")
async def reject_change(change_id: int, body: NoteIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_requests.reject(db, user, change_id, body.note)


@router.post("/changes/{change_id}/cancel")
async def cancel_change(change_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_requests.cancel(db, user, change_id)


@router.post("/changes/{change_id}/restore")
async def restore_change(change_id: int, body: NoteIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """«Tiklash» (G1b-4): o'zgarishdan oldingi shakl yoki o'chirilgan geozona — rahbar / admin, darhol."""
    return await zone_requests.restore(db, user, change_id, body.note)


@router.get("/writes")
async def writes(district_id: int | None = None, user: User = Gps, db: AsyncSession = DB) -> dict:
    """G1b-4: SmartGPS'ga yozilmaganlar — navbat, xato, farq (rahbar / admin)."""
    return await zone_writes.listing(db, user, district_id)


@router.post("/writes/{write_id}/retry")
async def retry_write(write_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_writes.retry(db, user, write_id)


@router.post("/writes/{write_id}/push")
async def push_write(write_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Farqda «CRM'dagisini yozish»."""
    return await zone_writes.push(db, user, write_id)


@router.post("/writes/{write_id}/take")
async def take_write(write_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    """Farqda «SmartGPS'dagisini olish»."""
    return await zone_writes.take(db, user, write_id)


@router.post("/grants")
async def give_once(body: GrantIn, user: User = Gps, db: AsyncSession = DB) -> dict:
    """«Bir marta»: mahalla chegarasi / tayoqchasini bitta o'zgartirish ruxsati (rahbar / admin)."""
    return await zone_requests.give(db, user, body.folder_id, body.user_id)


@router.delete("/grants/{grant_id}")
async def revoke_once(grant_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_requests.revoke(db, user, grant_id)


@router.get("/{geozone_id}")
async def zone(geozone_id: int, user: User = Gps, db: AsyncSession = DB) -> dict:
    return await zone_tree.zone(db, user, geozone_id)
