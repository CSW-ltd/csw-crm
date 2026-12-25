"""To'xtab qolgan texnika (T1, 2026-12-25): vehicle_idle — qo'lda kiritilgan kun (manual_set: shu kungacha yozilgan yurishlardan ustun),
joyi (manual_place) va min_since (tarixda yurgani topilmagan: kamida shu kundan beri turibdi). Oxirgi harakat sanasi barcha
mashinalar uchun GPS tarixidan bir marta qayta qidiriladi (checked = false).

Revision ID: 0081
Revises: 0080
"""
import sqlalchemy as sa
from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("vehicle_idle") as b:
        b.add_column(sa.Column("manual_set", sa.Date, nullable=True))
        b.add_column(sa.Column("manual_place", sa.String(200), nullable=True))
        b.add_column(sa.Column("min_since", sa.Date, nullable=True))
    op.execute(sa.text("UPDATE vehicle_idle SET checked = :f").bindparams(sa.bindparam("f", False, sa.Boolean)))


def downgrade() -> None:
    with op.batch_alter_table("vehicle_idle") as b:
        b.drop_column("min_since")
        b.drop_column("manual_place")
        b.drop_column("manual_set")
