"""D3a: bosh tashkilot va filiallar — customers.parent_id (filialda STIR bo'sh, rekvizitlar bosh tashkilotda).

Revision ID: 0044
Revises: 0043
"""
from alembic import op
import sqlalchemy as sa

revision = '0044'
down_revision = '0043'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("customers") as b:
        b.add_column(sa.Column("parent_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_customers_parent", "customers", ["parent_id"], ["id"])
        b.create_index("ix_customers_parent_id", ["parent_id"])


def downgrade() -> None:
    with op.batch_alter_table("customers") as b:
        b.drop_constraint("fk_customers_parent", type_="foreignkey")
        b.drop_index("ix_customers_parent_id")
        b.drop_column("parent_id")
