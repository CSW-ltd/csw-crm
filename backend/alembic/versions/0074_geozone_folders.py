"""Geozonalar guruh daraxti (G1a, 2026-12-22): geozone_folders (cheksiz ichma-ich, faqat CRM'da) va geozone_folder_items
(guruh ↔ geozona, bitta geozona bir nechta guruhda).

Revision ID: 0074
Revises: 0073
"""
import sqlalchemy as sa
from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "geozone_folders",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("geozone_folders.id"), nullable=True, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("level", sa.String(10), nullable=False, server_default="group"),
        sa.Column("region_id", sa.Integer, sa.ForeignKey("regions.id"), nullable=True),
        sa.Column("district_id", sa.Integer, sa.ForeignKey("districts.id"), nullable=True, index=True),
        sa.Column("geozone_group_id", sa.Integer, sa.ForeignKey("geozone_groups.id"), nullable=True, unique=True),
        sa.Column("auto", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "geozone_folder_items",
        sa.Column("folder_id", sa.Integer, sa.ForeignKey("geozone_folders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("geozone_id", sa.Integer, sa.ForeignKey("geozones.id", ondelete="CASCADE"), primary_key=True, index=True),
        sa.Column("added_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("geozone_folder_items")
    op.drop_table("geozone_folders")
