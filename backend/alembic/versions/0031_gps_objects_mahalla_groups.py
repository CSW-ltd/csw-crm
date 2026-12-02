"""GPS PR-E1: МСП va konteynerlar (gps_objects, SmartGPS hisobot shablonidan), ularni jadvalga biriktirish
(work_schedule_objects) va GPS xodimining mahalla to'plamlari (mahalla_groups).

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-02 22:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gps_objects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("gps_sources.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("geozone_id", sa.Integer(), sa.ForeignKey("geozones.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("group_name", sa.String(200), nullable=False),
        sa.Column("mahalla_id", sa.Integer(), sa.ForeignKey("mahallas.id", ondelete="SET NULL"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("district_id", "kind", "geozone_id", name="uq_gps_objects_district_kind_zone"),
    )
    op.create_index("ix_gps_objects_district_id", "gps_objects", ["district_id"])
    op.create_table(
        "work_schedule_objects",
        sa.Column("work_schedule_id", sa.Integer(), sa.ForeignKey("work_schedule.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("object_id", sa.Integer(), sa.ForeignKey("gps_objects.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_work_schedule_objects_object_id", "work_schedule_objects", ["object_id"])
    op.create_table(
        "mahalla_groups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("district_id", "name", name="uq_mahalla_groups_district_name"),
    )
    op.create_index("ix_mahalla_groups_district_id", "mahalla_groups", ["district_id"])
    op.create_table(
        "mahalla_group_items",
        sa.Column("group_id", sa.Integer(), sa.ForeignKey("mahalla_groups.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("mahalla_id", sa.Integer(), sa.ForeignKey("mahallas.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_mahalla_group_items_mahalla_id", "mahalla_group_items", ["mahalla_id"])


def downgrade() -> None:
    op.drop_index("ix_mahalla_group_items_mahalla_id", table_name="mahalla_group_items")
    op.drop_table("mahalla_group_items")
    op.drop_index("ix_mahalla_groups_district_id", table_name="mahalla_groups")
    op.drop_table("mahalla_groups")
    op.drop_index("ix_work_schedule_objects_object_id", table_name="work_schedule_objects")
    op.drop_table("work_schedule_objects")
    op.drop_index("ix_gps_objects_district_id", table_name="gps_objects")
    op.drop_table("gps_objects")
