"""T (2026-12-14): yuridik bo'lim rahbari — tumanni tozalash. Noto'g'ri import (aralash tumanlar) dan keyin: tanlangan tumanlarda
Excel'dan kiritilgan, hali tasdiqlanmagan shartnomalar va shu import yaratgan korxonalar bazadan butunlay o'chiriladi (STIR bo'shaydi,
to'g'ri fayl qayta import qilinadi). Admin har doim xabardor: Vaziyat paneli (`head_cleanup`, xato darajasi) + har adminga bildirishnoma.

Hech qachon o'chirilmaydi: tasdiqlangan / imzolangan / jarayondagi, qo'lda yoki elektron kiritilgan shartnomalar; ariza, murojaat,
kontragent so'rovi bog'langan shartnoma; hisob-faktura, to'lov, ariza, murojaat, so'rov, rasm, filial bor korxona (korxona qoladi)."""
import json

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid
from app.models import (Appeal, Contract, ContractEvent, ContractRequest, Customer, CustomerContact, CustomerPhoto, District, Invoice,
                        Payment, RegistryEntity, Request, RoleJournal, Site, User)
from app.models.enums import Role, SituationLevel
from app.services import access, notifications, situation
from app.services.registry_sync import CONTRACT

STATUSES = ("draft", "returned")  # tasdiqlanmagan, PDF'i yuklanmagan (imzolangan — «signed» — buxgalterda, tegilmaydi)
CHUNK = 500


def _require(actor: User) -> None:
    if not access.is_head(actor) or actor.role != Role.legal:
        raise forbidden("Faqat yuridik bo'lim rahbari uchun")


async def _ids(db: AsyncSession, model, col, ids: list[int]) -> set[int]:
    out: set[int] = set()
    for i in range(0, len(ids), CHUNK):
        out |= {x for (x,) in (await db.execute(select(col).where(col.in_(ids[i:i + CHUNK])).distinct())).all() if x is not None}
    return out


async def plan(db: AsyncSession, district_ids: list[int]) -> dict:
    rows = (await db.execute(select(Contract.id, Contract.customer_id, Contract.status, Contract.source)
                             .join(Customer, Customer.id == Contract.customer_id).where(Customer.district_id.in_(district_ids)))).all()
    cand = [r.id for r in rows if r.source == "import" and r.status in STATUSES]
    linked = (await _ids(db, Request, Request.contract_id, cand)) | (await _ids(db, Appeal, Appeal.contract_id, cand)) \
        | (await _ids(db, ContractRequest, ContractRequest.contract_id, cand))
    del_ct = [c for c in cand if c not in linked]
    kept = {"approved": sum(r.status in ("approved", "signed") for r in rows),
            "other_source": sum(r.source != "import" and r.status not in ("approved", "signed", "deleted") for r in rows),
            "in_process": sum(r.source == "import" and r.status not in STATUSES + ("approved", "signed", "deleted") for r in rows),
            "linked": len(linked)}
    # korxona: barcha shartnomalari o'chiriladigan (yoki arxivdagi) to'plamda, import yaratgan, boshqa bog'lanishsiz
    dset = set(del_ct)
    by_cust: dict[int, list] = {}
    for r in rows:
        by_cust.setdefault(r.customer_id, []).append(r)
    cust_ids = sorted({r.customer_id for r in rows if r.id in dset})
    busy = set()
    for model, col in ((Invoice, Invoice.customer_id), (Payment, Payment.customer_id), (Request, Request.customer_id),
                       (Appeal, Appeal.customer_id), (ContractRequest, ContractRequest.customer_id), (CustomerPhoto, CustomerPhoto.customer_id),
                       (Customer, Customer.parent_id), (Site, Site.customer_id)):
        busy |= await _ids(db, model, col, cust_ids)
    custs = {c.id: c for c in (await db.execute(select(Customer).where(Customer.id.in_(cust_ids or [-1])))).scalars()}
    del_cust = [cid for cid in cust_ids if cid not in busy and custs[cid].source == "import" and not custs[cid].parent_id
                and all(r.id in dset or r.status == "deleted" for r in by_cust[cid])]
    names = dict((await db.execute(select(District.id, District.name).where(District.id.in_(district_ids)))).all())
    per = {}
    for r in rows:
        if r.id in dset:
            d = custs[r.customer_id].district_id
            per[d] = per.get(d, 0) + 1
    return {"contracts": del_ct, "customers": del_cust, "kept": kept, "kept_customers": len(cust_ids) - len(del_cust),
            "by_district": [{"district_id": d, "name": names.get(d, str(d)), "contracts": per.get(d, 0)} for d in district_ids],
            "names": names}


async def cleanup(db: AsyncSession, actor: User, district_ids: list[int], dry_run: bool, reason: str | None, confirm: str | None) -> dict:
    _require(actor)
    district_ids = sorted(set(district_ids))
    if not district_ids:
        raise invalid("district_required", "Tumanni tanlang")
    p = await plan(db, district_ids)
    if len(p["names"]) != len(district_ids):
        raise invalid("bad_district", "Tuman topilmadi")
    out = {"dry_run": dry_run, "contracts": len(p["contracts"]), "customers": len(p["customers"]), "kept": p["kept"],
           "kept_customers": p["kept_customers"], "by_district": p["by_district"]}
    if dry_run:
        return out
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise invalid("reason_required", "Izoh kamida 10 belgi")
    want = ", ".join(p["names"][d] for d in district_ids)
    if (confirm or "").strip().lower() != want.lower():
        raise invalid("confirm_mismatch", "Tasdiqlash uchun tuman nomini aynan yozing")
    cts, custs = p["contracts"], p["customers"]
    stirs = [(d, s) for d, s in (await db.execute(select(Customer.district_id, Customer.stir).where(
        Customer.id.in_(custs or [-1]), Customer.stir.is_not(None)))).all()]
    archived = [i for (i,) in (await db.execute(select(Contract.id).where(Contract.customer_id.in_(custs or [-1]),
                                                                           Contract.status == "deleted"))).all()]
    all_ct = cts + archived
    for i in range(0, len(all_ct), CHUNK):
        part = all_ct[i:i + CHUNK]
        await db.execute(delete(ContractEvent).where(ContractEvent.contract_id.in_(part)))
        await db.execute(delete(Contract).where(Contract.id.in_(part)))
    for i in range(0, len(custs), CHUNK):
        part = custs[i:i + CHUNK]
        await db.execute(delete(CustomerContact).where(CustomerContact.customer_id.in_(part)))
        await db.execute(delete(Customer).where(Customer.id.in_(part)))
    for d, s in stirs:
        await db.execute(delete(RegistryEntity).where(RegistryEntity.district_id == d, RegistryEntity.stir == s,
                                                      RegistryEntity.origin == CONTRACT))
    text = (f"{actor.full_name} tumanni tozaladi: {want} — {len(cts)} ta import shartnoma va {len(custs)} ta korxona "
            f"bazadan o'chirildi. Izoh: {reason}")
    params = {"head": actor.full_name, "districts": want, "contracts": len(cts), "customers": len(custs), "reason": reason}
    db.add(RoleJournal(role=actor.role.value, actor_id=actor.id, kind="cleanup", text=text[:1000], params=json.dumps(params, ensure_ascii=False)))
    situation.add(db, SituationLevel.error, "head_cleanup", text, params=params, district_id=district_ids[0], actor_id=actor.id)
    await notify_admins(db, "head_cleanup", text, params, actor.id)
    await db.commit()
    await notifications.publish(db)
    return {**out, "dry_run": False}


async def notify_admins(db: AsyncSession, kind: str, text: str, params: dict, actor_id: int | None) -> None:
    """Shartnoma o'chirilishi — har faol adminga shaxsiy bildirishnoma (qo'ng'iroqcha)."""
    for (uid,) in (await db.execute(select(User.id).where(User.role == Role.admin, User.is_active.is_(True)))).all():
        notifications.add(db, uid, kind, text, params=params, actor_id=actor_id)

