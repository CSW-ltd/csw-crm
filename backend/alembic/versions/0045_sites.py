"""D3b: umumiy nuqtalar (bozor) — sites; korxona nuqtaga bog'lanadi (customers.site_id), joylashuv nuqtadan.

Revision ID: 0045
Revises: 0044
"""
from alembic import op
import sqlalchemy as sa

revision = '0045'
down_revision = '0044'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="market"),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("geofence", sa.Text(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_sites_district_id", "sites", ["district_id"])
    with op.batch_alter_table("customers") as b:
        b.add_column(sa.Column("site_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_customers_site", "sites", ["site_id"], ["id"])
        b.create_index("ix_customers_site_id", ["site_id"])


def downgrade() -> None:
    with op.batch_alter_table("customers") as b:
        b.drop_constraint("fk_customers_site", type_="foreignkey")
        b.drop_index("ix_customers_site_id")
        b.drop_column("site_id")
    op.drop_table("sites")
