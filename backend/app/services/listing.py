"""Server sahifalaydigan ro'yxatlar uchun umumiy: ustun bo'yicha tartib va korxona qidiruvi (D, qaror 2026-12-15)."""
from sqlalchemy import case, func, or_, select

from app.core.errors import invalid
from app.models import Customer, District
from app.services.normalize import key


def order(sort: str | None, desc: bool, cols: dict, default: tuple) -> tuple:
    """`order_by(*order(...))`: tanlangan ustun (bo'sh qiymat doim oxirida), keyin — ro'yxatning odatiy tartibi."""
    if not sort:
        return default
    if sort not in cols:
        raise invalid("bad_sort", "Tartib: " + ", ".join(cols))
    e = cols[sort]
    return (case((e.is_(None), 1), else_=0), e.desc() if desc else e.asc(), *default)


def customer_match(q: str):
    """Korxona nomi (kirill / lotin, tirnoqsiz), brend, kod yoki STIR — `select(Customer.id)` sharti. `%` va `_` — oddiy belgi."""
    t, k = q.strip(), key(q)
    cond = [func.lower(Customer.name).contains(t.lower(), autoescape=True), func.lower(Customer.brand).contains(t.lower(), autoescape=True),
            Customer.code == t.upper()]
    if k:
        cond.append(Customer.name_key.contains(k, autoescape=True))
    if t.isdigit() and len(t) >= 3:
        cond.append(Customer.stir.contains(t))
    return or_(*cond)


def district_name(col):
    return select(District.name).where(District.id == col).scalar_subquery()
