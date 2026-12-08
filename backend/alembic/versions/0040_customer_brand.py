"""D1: korxonaning brend (ko'chadagi) nomi — ixtiyoriy; shartnomada yuridik nomdan keyin qavsda.

Revision ID: 0040
Revises: 0039
"""
from alembic import op
import sqlalchemy as sa

revision = '0040'
down_revision = '0039'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("customers") as b:
        b.add_column(sa.Column("brand", sa.String(150), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("customers") as b:
        b.drop_column("brand")
