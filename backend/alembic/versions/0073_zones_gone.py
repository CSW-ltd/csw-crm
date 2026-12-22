"""Ommaviy o'chirishdan himoya (2026-12-22): geozones.gone_at — SmartGPS'da yo'qolgan, lekin admin tasdig'igacha CRM'da faol
qoldirilgan geozona (sinxronda bir ulanishdan birdan >10% yoki >20 geozona yo'qolsa).

Revision ID: 0073
Revises: 0072
"""
import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("geozones") as b:
        b.add_column(sa.Column("gone_at", sa.DateTime, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("geozones") as b:
        b.drop_column("gone_at")
