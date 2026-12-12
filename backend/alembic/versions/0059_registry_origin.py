"""R2: registry_entities.origin (registry | contract) va bazadagi STIR'li korxonalar → reestr (bir martalik).

Revision ID: 0059
Revises: 0058
"""
import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("registry_entities") as b:
        b.add_column(sa.Column("origin", sa.String(10), nullable=False, server_default="registry"))
    from app.services.registry_sync import backfill
    backfill(op.get_bind())


def downgrade() -> None:
    op.execute("DELETE FROM registry_entities WHERE origin = 'contract'")
    with op.batch_alter_table("registry_entities") as b:
        b.drop_column("origin")
