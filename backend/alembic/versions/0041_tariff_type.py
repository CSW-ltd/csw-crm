"""D2a: ta'rif shartnoma turi bo'yicha (by_volume / per_trip / monthly / one_off); mavjud ta'riflar — by_volume (1 m³).

Revision ID: 0041
Revises: 0040
"""
from alembic import op
import sqlalchemy as sa

revision = '0041'
down_revision = '0040'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tariffs") as b:
        b.add_column(sa.Column("type", sa.String(20), nullable=False, server_default="by_volume"))
        b.create_index("ix_tariffs_type", ["type"])


def downgrade() -> None:
    with op.batch_alter_table("tariffs") as b:
        b.drop_index("ix_tariffs_type")
        b.drop_column("type")
