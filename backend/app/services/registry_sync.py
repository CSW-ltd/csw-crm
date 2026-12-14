"""Reestr ↔ korxonalar (R2, qaror 2026-12-12): reestr to'liq bazada, Excel yuklash majburiy emas.

Korxona (Customer) STIR bilan yaratilsa yoki uning nomi / OKED / tumani / rekvizitlari o'zgarsa — o'sha tumanning reestrida
(`registry_entities`) shu STIR bo'lmasa, `origin=contract` yozuv qo'shiladi; `contract` yozuvi korxona bilan birga yangilanadi.
Haqiqiy reestr yozuviga (`origin=registry`) tegilmaydi. Reestr keyin yuklanib shu STIR kelsa — yozuv reestrnikiga aylanadi
(`registry_import.apply`). Qaysi yo'l bilan saqlanmasin (shartnoma ustasi, korxona kartasi, importlar) — bitta flush hodisasi.
"""
import re
from datetime import datetime

from sqlalchemy import delete, inspect, insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models import Customer, RegistryEntity
from app.services.oked import sector_of_oked

REGISTRY, CONTRACT = "registry", "contract"
WATCH = ("stir", "name", "oked", "district_id", "legal_address", "address", "phone", "director")
_T = RegistryEntity.__table__


def values(c) -> dict | None:
    """Korxona (yoki shu ustunli qator) → reestr qatori; STIR'siz / noto'g'ri STIR — None."""
    stir = (c.stir or "").strip()
    if not re.fullmatch(r"\d{9}", stir) or not c.district_id:
        return None
    oked = re.sub(r"\D", "", c.oked or "")[:5] or None
    return {"district_id": c.district_id, "stir": stir, "name": (c.name or "—")[:500], "oked": oked, "sector": sector_of_oked(oked),
            "address": ((c.legal_address or c.address) or None), "phone": c.phone or None, "director": c.director or None}


def upsert(conn: Connection, v: dict, now: datetime) -> str:
    """added | updated | kept. Korxona boshqa tumanga o'tgan bo'lsa — eski tumandagi `contract` yozuvi o'chiriladi."""
    conn.execute(delete(_T).where(_T.c.stir == v["stir"], _T.c.origin == CONTRACT, _T.c.district_id != v["district_id"]))
    row = conn.execute(select(_T.c.id, _T.c.origin).where(_T.c.district_id == v["district_id"], _T.c.stir == v["stir"])).first()
    if row is None:
        conn.execute(insert(_T).values(**v, status="active", origin=CONTRACT, updated_at=now))
        return "added"
    if row.origin == CONTRACT:
        conn.execute(update(_T).where(_T.c.id == row.id).values(**v, updated_at=now))
        return "updated"
    return "kept"


def _after_flush(session: Session, _ctx) -> None:
    todo: list[dict] = []
    gone: list[str] = []
    for o in [*session.new, *session.dirty]:
        if not isinstance(o, Customer):
            continue
        if o not in session.new:
            st = inspect(o)
            if not any(st.attrs[a].history.has_changes() for a in WATCH):
                continue
            old = [s for s in st.attrs.stir.history.deleted if s and s != o.stir]
            gone.extend(old)  # STIR almashtirildi / olib tashlandi — eski `contract` yozuvi o'chadi
        v = values(o)
        if v:
            todo.append(v)
    if not todo and not gone:
        return
    conn = session.connection()
    for s in gone:
        conn.execute(delete(_T).where(_T.c.stir == s, _T.c.origin == CONTRACT))
    now = utcnow()
    for v in todo:
        upsert(conn, v, now)


def backfill(conn: Connection, district_id: int | None = None) -> dict:
    """Bazadagi STIR'li korxonalar → reestr (0059, `app.registry_load --from-customers`; R4: yuklama o'chirilgach — shu tuman)."""
    c = Customer.__table__.c
    out = {"added": 0, "updated": 0, "kept": 0}
    now = utcnow()
    rows = conn.execute(select(c.stir, c.name, c.oked, c.district_id, c.legal_address, c.address, c.phone, c.director)
                        .where(c.stir.is_not(None), *([c.district_id == district_id] if district_id else []))).all()
    for r in rows:
        v = values(r)
        if v:
            out[upsert(conn, v, now)] += 1
    return out
