"""B3: jonli statistika — shartnoma tarixiga yangi hodisa (yaratildi, tekshiruv, ruxsat, Didox, imzo, tasdiq, qaytarish, o'chirish)
yozilsa, API'ning 15 soniyalik aylanishi o'sha tumanlar uchun `stats:changed` yuboradi; statistika oynalari o'zi yangilanadi.
Bazadan o'qiladi — Didox tekshiruvi, import va boshqa jarayonlar ham ilinadi (bir nechta API nusxasi bo'lsa ham)."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Contract, ContractEvent, Customer


class Feed:
    def __init__(self) -> None:
        self.last: int | None = None

    async def changes(self, db: AsyncSession) -> set[int]:
        if self.last is None:
            self.last = (await db.execute(select(func.max(ContractEvent.id)))).scalar() or 0
            return set()
        q = (select(ContractEvent.id, Customer.district_id).join(Contract, Contract.id == ContractEvent.contract_id)
             .join(Customer, Customer.id == Contract.customer_id).where(ContractEvent.id > self.last))
        rows = (await db.execute(q)).all()
        if rows:
            self.last = max(r[0] for r in rows)
        return {r[1] for r in rows}
