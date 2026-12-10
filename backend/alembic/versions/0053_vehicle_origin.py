"""Mashina manbai: manual (admin) / gps (SmartGPS «Мониторинг» ro'yxatidan sinxron yaratgan) va SmartGPS obyekt nomi.

Revision ID: 0053
Revises: 0052
"""
from alembic import op
import sqlalchemy as sa

revision = '0053'
down_revision = '0052'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("vehicles") as b:
        b.add_column(sa.Column("origin", sa.String(10), nullable=False, server_default="manual"))
        b.add_column(sa.Column("gps_name", sa.String(150), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("vehicles") as b:
        b.drop_column("gps_name")
        b.drop_column("origin")
