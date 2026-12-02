"""GPS PR-E: MFY qamrovi (coverage_days, coverage_vehicles) va МСП/konteyner tashriflari (object_visits) — gps-worker yozadi.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-03 10:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "coverage_days",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("mahalla_id", sa.Integer(), sa.ForeignKey("mahallas.id", ondelete="CASCADE"), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("n_ok", sa.Integer(), nullable=False),
        sa.Column("sticks", sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"), nullable=False),
        sa.Column("vehicle_ids", sa.String(500), nullable=False),
        sa.Column("has_gps", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.Column("final", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("district_id", "day", "mahalla_id", name="uq_coverage_days_district_day_mahalla"),
    )
    op.create_index("ix_coverage_days_day", "coverage_days", ["day"])
    op.create_index("ix_coverage_days_mahalla_id", "coverage_days", ["mahalla_id"])
    op.create_table(
        "coverage_vehicles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("has_gps", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("outside_s", sa.Integer(), nullable=True),
        sa.Column("first_in", sa.Text(), nullable=False),
        sa.Column("inside_s", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("day", "vehicle_id", name="uq_coverage_vehicles_day_vehicle"),
    )
    op.create_index("ix_coverage_vehicles_district_id", "coverage_vehicles", ["district_id"])
    op.create_table(
        "object_visits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("districts.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("object_id", sa.Integer(), sa.ForeignKey("gps_objects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entered_at", sa.DateTime(), nullable=False),
        sa.Column("stay_s", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("computed_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("day", "object_id", name="uq_object_visits_day_object"),
    )
    op.create_index("ix_object_visits_district_id", "object_visits", ["district_id"])
    op.create_index("ix_object_visits_object_id", "object_visits", ["object_id"])


def downgrade() -> None:
    op.drop_index("ix_object_visits_object_id", table_name="object_visits")
    op.drop_index("ix_object_visits_district_id", table_name="object_visits")
    op.drop_table("object_visits")
    op.drop_index("ix_coverage_vehicles_district_id", table_name="coverage_vehicles")
    op.drop_table("coverage_vehicles")
    op.drop_index("ix_coverage_days_mahalla_id", table_name="coverage_days")
    op.drop_index("ix_coverage_days_day", table_name="coverage_days")
    op.drop_table("coverage_days")
