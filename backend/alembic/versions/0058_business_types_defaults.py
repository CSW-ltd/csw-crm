"""Korxona turlari: standart ro'yxat haqiqiy reestr agregati bo'yicha tuzatildi (fermerlar, kurslar, bozor 68.20.1, ovqatlanish — bitta tur).

Jadval faqat 0056 dagi ro'yxat o'zgarmagan bo'lsa yangilanadi; admin o'zgartirgan bo'lsa — tegilmaydi.

Revision ID: 0058
Revises: 0057
"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

from app.core.business_types import DEFAULTS, OTHER, parse_prefixes

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None

# 0056 yozgan ro'yxat (o'zgarmas nusxa): (name_uz, prefixes)
OLD = [('Bozorlar', '4781,4782,4789'), ('Dorixonalar', '4773'), ('Maktablar', '8520,8531'), ("Bog'chalar (MTT)", '8510'), ('Davlat tashkilotlari', '84'), ('Supermarketlar', '4711'), ("Savdo do'konlari", '47'), ('Ulgurji savdo', '46'), ('Restoranlar', '5610'), ('Kafelar', '5630'), ('Oshxonalar', '5621,5629'), ('Mehmonxonalar', '55'), ('Kasalxona va poliklinikalar', '86'), ("Avtoservis va yoqilg'i", '45,4730'), ('Ishlab chiqarish', '10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33'), ('Qurilish', '41,42,43'), ('Transport va omborlar', '49,50,51,52,53'), ('Maishiy xizmatlar', '95,96'), ('Banklar va moliya', '64,65,66')]


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT name_uz, prefixes, is_other FROM business_types ORDER BY sort, id")).all()
    cur = [(r[0], r[1]) for r in rows if not r[2]]
    if cur != OLD or sum(1 for r in rows if r[2]) != 1:
        return  # admin o'zgartirgan — tegilmaydi (kerak bo'lsa «Standart ro'yxatni tiklash»)
    conn.execute(sa.text("DELETE FROM business_types"))
    t = sa.table("business_types", sa.column("name_uz"), sa.column("name_ru"), sa.column("name_en"), sa.column("prefixes"),
                 sa.column("sort"), sa.column("visible"), sa.column("is_other"), sa.column("created_at"))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    data = [{"name_uz": uz, "name_ru": ru, "name_en": en, "prefixes": ",".join(parse_prefixes(spec)), "sort": i, "visible": True,
             "is_other": False, "created_at": now} for i, (uz, ru, en, spec) in enumerate(DEFAULTS)]
    data.append({"name_uz": OTHER[0], "name_ru": OTHER[1], "name_en": OTHER[2], "prefixes": "", "sort": len(DEFAULTS), "visible": True,
                 "is_other": True, "created_at": now})
    op.bulk_insert(t, data)


def downgrade() -> None:
    pass  # ma'lumot migratsiyasi — qaytarilmaydi (eski ro'yxat «Standart ro'yxatni tiklash» bilan emas, qo'lda)
