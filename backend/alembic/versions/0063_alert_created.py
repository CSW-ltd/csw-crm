"""Ogohlantirishlar managerga: yaratilgan vaqt (oylik hisobotda javob vaqti uchun), GPS xodimining eski yopilish yozuvlari olinadi.

Revision ID: 0063
Revises: 0062
"""
import sqlalchemy as sa
from alembic import op

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("gps_alerts") as b:
        b.add_column(sa.Column("created_at", sa.DateTime, nullable=True))  # eski yozuvlarda null — started_at olinadi
    # «Ogohlantirishlar» endi GPS xodimi funksiyasi emas — rahbar yopgan bo'lsa yozuvi ma'nosiz qoladi
    op.execute("DELETE FROM role_closures WHERE fn IN ('gps_alerts', 'gps_alerts_ack')")


def downgrade() -> None:
    with op.batch_alter_table("gps_alerts") as b:
        b.drop_column("created_at")
