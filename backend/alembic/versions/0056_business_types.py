"""Korxona turlari (Statistika › Shartnomalar qamrovi): tur ↔ OKED prefikslari, standart ro'yxat bilan.

Revision ID: 0056
Revises: 0055
"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

from app.core.business_types import DEFAULTS, OTHER, parse_prefixes

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    t = op.create_table(
        "business_types",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name_uz", sa.String(100), nullable=False),
        sa.Column("name_ru", sa.String(100), nullable=True),
        sa.Column("name_en", sa.String(100), nullable=True),
        sa.Column("prefixes", sa.String(1000), nullable=False, server_default=""),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("visible", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("is_other", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = [{"name_uz": uz, "name_ru": ru, "name_en": en, "prefixes": ",".join(parse_prefixes(spec)), "sort": i, "visible": True,
             "is_other": False, "created_at": now} for i, (uz, ru, en, spec) in enumerate(DEFAULTS)]
    rows.append({"name_uz": OTHER[0], "name_ru": OTHER[1], "name_en": OTHER[2], "prefixes": "", "sort": len(DEFAULTS), "visible": True,
                 "is_other": True, "created_at": now})
    op.bulk_insert(t, rows)


def downgrade() -> None:
    op.drop_table("business_types")
