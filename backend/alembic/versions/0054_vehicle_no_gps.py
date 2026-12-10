"""GPS'siz mashinalar (vehicles.no_gps) va ogohlantirish izohi (gps_alerts.note — ТЕХ СВОДКА raqami).

Revision ID: 0054
Revises: 0053
"""
from alembic import op
import sqlalchemy as sa

revision = '0054'
down_revision = '0053'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("vehicles") as b:
        b.add_column(sa.Column("no_gps", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("gps_alerts") as b:
        b.add_column(sa.Column("note", sa.String(150), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("gps_alerts") as b:
        b.drop_column("note")
    with op.batch_alter_table("vehicles") as b:
        b.drop_column("no_gps")
